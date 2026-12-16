"""Confirmed schedule changes, a durable Google outbox, and a bounded calendar cache."""

from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import re
import threading
import uuid
from urllib.parse import quote

from connections import ServiceError
from google_workspace import CALENDAR
from storage import now

SEOUL = timezone(timedelta(hours=9))
TIME_ZONE = "Asia/Seoul"


def seoul_now():
    return datetime.now(SEOUL)


def date_value(value):
    return date.fromisoformat(value).isoformat()


def google_time(value):
    return datetime.fromisoformat(value).replace(tzinfo=SEOUL).isoformat()


def seoul_stamp(value):
    moment = datetime.fromisoformat(value)
    if moment.tzinfo:
        moment = moment.astimezone(SEOUL).replace(tzinfo=None)
    return moment.isoformat(timespec="minutes")


def proposal(data):
    operation = data.get("action", "create")
    kind = data.get("kind", "meeting")
    if operation not in ("create", "update", "delete") or kind not in ("meeting", "deadline"):
        raise ValueError("일정 종류를 확인해 주세요.")
    ident = str(data.get("id", ""))
    if operation == "delete":
        return {"action": operation, "id": ident, "kind": kind}
    title = str(data.get("title", "")).strip()
    start = str(data.get("start") or data.get("due") or "").strip()
    end = str(data.get("end") or "").strip()
    if not title or len(title) > 240 or not start:
        raise ValueError("제목과 절대 날짜를 입력해 주세요.")
    all_day = data.get("all_day") is True or len(start) == 10
    if all_day:
        start = date_value(start)
        end = date_value(end) if end and kind == "meeting" else (date.fromisoformat(start) + timedelta(days=1)).isoformat()
    else:
        start = seoul_stamp(start)
        end = seoul_stamp(end) if end and kind == "meeting" else (datetime.fromisoformat(start) + timedelta(minutes=30)).isoformat(timespec="minutes")
    if end <= start or (all_day and len(end) != 10) or (not all_day and len(start) == 10):
        raise ValueError("종료 시각은 시작 시각 이후여야 합니다.")
    return {"action": operation, "kind": kind, "id": ident, "title": title,
            "start": start, "end": end, "all_day": all_day}


def event_body(item, ident, title=None):
    if item["all_day"]:
        begin, end = {"date": item["start"]}, {"date": item["end"]}
    else:
        begin = {"dateTime": google_time(item["start"]), "timeZone": TIME_ZONE}
        end = {"dateTime": google_time(item["end"]), "timeZone": TIME_ZONE}
    return {"summary": title or item["title"], "start": begin, "end": end,
            "extendedProperties": {"private": {"haru": ident, "haruKind": item["kind"]}}}


class PersonalCalendar:
    def __init__(self, store, google):
        self.store, self.google = store, google
        self.lock = threading.Lock()
        self.load_schema()

    def load_schema(self):
        with self.store.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS calendar_changes(
                    id TEXT PRIMARY KEY, account TEXT NOT NULL, calendar TEXT NOT NULL,
                    event TEXT NOT NULL, operation TEXT NOT NULL, payload TEXT NOT NULL,
                    etag TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0, retry_at INTEGER NOT NULL DEFAULT 0,
                    problem TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS calendar_events(
                    account TEXT NOT NULL, calendar TEXT NOT NULL, id TEXT NOT NULL,
                    payload TEXT NOT NULL, PRIMARY KEY(account,calendar,id));
                CREATE TABLE IF NOT EXISTS calendar_tasks(
                    id TEXT PRIMARY KEY, account TEXT NOT NULL, calendar TEXT NOT NULL,
                    label TEXT NOT NULL, remote TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS calendar_confirmations(
                    id TEXT PRIMARY KEY, result TEXT NOT NULL);
            """)

    def identity(self):
        identity = self.google.identity("calendar")
        return identity, json.dumps(identity, separators=(",", ":"))

    def prefs(self):
        return self.store.settings().get("calendar_preferences", {})

    def calendars(self):
        identity, _ = self.identity()
        items = self.pages(identity, CALENDAR + "/users/me/calendarList",
                           {"minAccessRole": "owner", "maxResults": 250})
        return [{"id": r["id"], "title": r.get("summaryOverride") or r.get("summary", r["id"]),
                 "primary": r.get("primary", False)}
                for r in items if r.get("accessRole") == "owner"]

    def configure(self, d):
        _, account = self.identity()
        available = {row["id"]: row for row in self.calendars()}
        target, deadlines = d.get("calendar"), d.get("deadlines", "")
        if target not in available or (deadlines and (deadlines not in available or deadlines == target)):
            raise ValueError("일정 캘린더와 별도의 비공개 마감 캘린더를 선택해 주세요.")
        if deadlines:
            ident, _ = self.identity()
            self.check_private(ident, deadlines)
        self.store.set("calendar_preferences", {"calendar": target, "deadlines": deadlines, "account": account})
        return self.view()

    @staticmethod
    def event_url(calendar, event=""):
        return CALENDAR + "/calendars/" + quote(calendar, safe="") + "/events" + (
            "/" + quote(event, safe="") if event else "")

    def pages(self, identity, url, params):
        items = []
        for _ in range(24):
            result = self.google.call("calendar", url, identity=identity, params=params)
            items.extend(result.get("items", []))
            if not result.get("nextPageToken"):
                return items
            params = {**params, "pageToken": result["nextPageToken"]}
        raise ValueError("조회 범위에 일정이 너무 많습니다. 캘린더를 확인해 주세요.")

    def check_private(self, identity, calendar):
        rules = self.pages(identity, self.event_url(calendar).removesuffix("/events") + "/acl", {"maxResults": 250})
        if any(r.get("role") not in (None, "none", "owner") for r in rules):
            raise ValueError("마감 캘린더에 공유 권한이 있습니다. 공유 권한을 해제한 뒤 다시 동기화해 주세요.")

    def view(self):
        try:
            _, account = self.identity()
        except ValueError:
            return {"configured": False, "events": [], "changes": [], "settings": {}}
        prefs = self.prefs()
        if prefs.get("account") != account:
            prefs = {}
        with self.store.db() as db:
            events = [json.loads(r[0]) for r in db.execute(
                "SELECT payload FROM calendar_events WHERE account=? AND calendar=?",
                (account, prefs.get("calendar", "")))]
            changes = [dict(r) for r in db.execute(
                """SELECT id,state,problem FROM calendar_changes WHERE account=? AND state<>'done'
                   ORDER BY rowid DESC LIMIT 20""", (account,))]
        sync = self.store.settings().get("calendar_sync", {})
        if sync.get("account") != account or sync.get("calendar") != prefs.get("calendar"):
            sync = {}
        return {"configured": bool(prefs), "events": sorted(events, key=lambda r: r["start"]),
                "changes": changes, "settings": prefs, "sync": sync}

    def submit(self, d):
        if d.get("confirmed") is not True:
            raise ValueError("등록할 내용을 먼저 확인해 주세요.")
        items = d.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 8:
            raise ValueError("한 번에 일정과 업무를 1~8개까지 등록할 수 있습니다.")
        request_id = str(d.get("request_id", ""))
        if not re.fullmatch(r"[A-Za-z0-9_-]{12,100}", request_id):
            raise ValueError("확인 요청을 다시 열어 주세요.")
        prepared = [(proposal(row), str(row.get("mobile_label", "")).strip())
                    for row in items if isinstance(row, dict)]
        if len(prepared) != len(items) or any(len(label) > 160 for _, label in prepared):
            raise ValueError("일정과 휴대전화 표시 제목을 확인해 주세요.")
        need_google = any(item["kind"] == "meeting" or label for item, label in prepared)
        prefs = self.prefs() if need_google else {}
        account = self.identity()[1] if need_google else ""
        if need_google and (prefs.get("account") != account or not prefs.get("calendar")):
            raise ValueError("설정에서 Google 캘린더를 연결하고 등록할 캘린더를 선택해 주세요.")
        if any(label for _, label in prepared) and not prefs.get("deadlines"):
            raise ValueError("설정에서 휴대전화 마감 알림용 캘린더를 선택해 주세요.")
        fingerprint = hashlib.sha256(json.dumps(prepared, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT result FROM calendar_confirmations WHERE id=?", (request_id,)).fetchone()
            if previous:
                result = json.loads(previous[0])
                if result["fingerprint"] != fingerprint:
                    raise ValueError("이미 확인된 요청입니다. 새 요청을 열어 주세요.")
                return result
            for item, label in prepared:
                if item["kind"] == "deadline":
                    if item["action"] != "create":
                        raise ValueError("기존 마감 업무는 일정 목록에서 수정하거나 삭제해 주세요.")
                    ident = self.store.save_task({"title": item["title"], "due": item["start"]}, db=db)
                    if label:
                        db.execute("INSERT INTO calendar_tasks VALUES(?,?,?,?,?)",
                                   (ident, account, prefs["deadlines"], label, ident))
                        self.enqueue(db, account, prefs["deadlines"], ident, "upsert", event_body(item, ident, label))
                else:
                    calendar = prefs["calendar"]
                    ident, etag = item["id"], ""
                    if item["action"] == "create":
                        ident = uuid.uuid4().hex
                    else:
                        cached = db.execute("SELECT payload FROM calendar_events WHERE account=? AND calendar=? AND id=?",
                                            (account, calendar, ident)).fetchone()
                        event = json.loads(cached[0]) if cached else {}
                        if not event.get("editable") or not event.get("etag"):
                            raise ValueError("비서에서 만든 최신 일정을 선택해 주세요.")
                        etag = event["etag"]
                    payload = event_body(item, ident) if item["action"] != "delete" else {}
                    self.enqueue(db, account, calendar, ident, item["action"], payload, etag)
            result = {"count": len(prepared), "fingerprint": fingerprint, "queued": need_google}
            db.execute("INSERT INTO calendar_confirmations VALUES(?,?)", (request_id, json.dumps(result)))
            return result

    def work_settings(self, d):
        start, end = (str(d.get(key, "")) for key in ("start", "end"))
        if not all(re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value) for value in (start, end)) or end <= start:
            raise ValueError("업무 시간의 시작과 종료를 확인해 주세요.")
        self.store.set("focus_hours", {"start": start, "end": end})
        return {}

    def busy_between(self, identity, account, calendar, start, end):
        events = self.pages(identity, self.event_url(calendar), {
            "timeMin": google_time(start), "timeMax": google_time(end), "singleEvents": "true",
            "showDeleted": "false", "maxResults": 2500,
        })
        busy = []
        for row in events:
            if row.get("status") == "cancelled" or row.get("transparency") == "transparent":
                continue
            event = self.cache_event(row)
            if event["end"]:
                busy.append((datetime.fromisoformat(event["start"]), datetime.fromisoformat(event["end"])))
        with self.store.db() as db:
            queued = db.execute("""SELECT payload FROM calendar_changes WHERE account=? AND calendar=?
                                    AND state='pending' AND operation IN ('create','update','upsert')""",
                                (account, calendar))
            for row in queued:
                event = json.loads(row["payload"])
                begin, finish = (event[key].get("dateTime") or event[key].get("date") for key in ("start", "end"))
                busy.append((datetime.fromisoformat(seoul_stamp(begin)), datetime.fromisoformat(seoul_stamp(finish))))
        return sorted(busy)

    def focus_inputs(self, d):
        task = next((row for row in self.store.tasks() if row["id"] == d.get("task") and row["status"] != "done"), None)
        if not task:
            raise ValueError("검토 시간을 잡을 진행 중인 업무를 선택해 주세요.")
        try:
            minutes = int(d.get("minutes", 60))
        except (ValueError, TypeError):
            minutes = 0
        if not 15 <= minutes <= 480:
            raise ValueError("소요 시간은 15~480분 사이로 입력해 주세요.")
        identity, account = self.identity()
        prefs = self.prefs()
        if prefs.get("account") != account or not prefs.get("calendar"):
            raise ValueError("설정에서 사용할 Google 캘린더를 선택해 주세요.")
        current = seoul_now().replace(tzinfo=None, second=0, microsecond=0) + timedelta(minutes=1)
        horizon = current + timedelta(days=7)
        due = task["due"]
        if due:
            cutoff = datetime.fromisoformat(due)
            if len(due) == 10:
                cutoff += timedelta(days=1)
            horizon = min(horizon, cutoff)
        hours = self.store.settings().get("focus_hours", {"start": "09:00", "end": "18:00"})
        return task, timedelta(minutes=minutes), identity, account, prefs["calendar"], current, horizon, hours

    def focus_slots(self, d):
        _, length, identity, account, calendar, current, horizon, hours = self.focus_inputs(d)
        if current + length > horizon:
            return {"slots": []}
        busy = self.busy_between(identity, account, calendar, current.isoformat(), horizon.isoformat())
        slots = []
        day = current.date()
        while day <= horizon.date() and len(slots) < 3:
            if day.weekday() < 5:
                cursor = max(current, datetime.fromisoformat(f"{day}T{hours['start']}"))
                close = min(horizon, datetime.fromisoformat(f"{day}T{hours['end']}"))
                for start, end in busy + [(close, close)]:
                    if end <= cursor:
                        if start == close:
                            break
                        continue
                    gap_end = min(close, start)
                    while cursor + length <= gap_end and len(slots) < 3:
                        slots.append({"start": cursor.isoformat(timespec="minutes"),
                                      "end": (cursor + length).isoformat(timespec="minutes")})
                        cursor += length
                    cursor = max(cursor, end)
                    if cursor >= close or len(slots) == 3:
                        break
            day += timedelta(days=1)
        return {"slots": slots}

    def focus_book(self, d):
        if d.get("confirmed") is not True:
            raise ValueError("등록할 검토 시간을 확인해 주세요.")
        task, length, identity, account, calendar, current, horizon, hours = self.focus_inputs(d)
        request_id = str(d.get("request_id", ""))
        if not re.fullmatch(r"[A-Za-z0-9_-]{12,100}", request_id):
            raise ValueError("확인 요청을 다시 열어 주세요.")
        with self.lock:
            with self.store.db() as db:
                previous = db.execute("SELECT result FROM calendar_confirmations WHERE id=?", (request_id,)).fetchone()
            if previous:
                return json.loads(previous[0])
            chosen = datetime.fromisoformat(seoul_stamp(str(d.get("start", ""))))
            end = chosen + length
            day = chosen.date()
            if (chosen < current or end > horizon or chosen.weekday() >= 5
                    or chosen < datetime.fromisoformat(f"{day}T{hours['start']}")
                    or end > datetime.fromisoformat(f"{day}T{hours['end']}")):
                raise ValueError("시작 시간이나 마감 기한이 바뀌었습니다. 빈 시간을 다시 확인해 주세요.")
            conflicts = self.busy_between(identity, account, calendar, chosen.isoformat(), end.isoformat())
            if any(a < end and b > chosen for a, b in conflicts):
                raise ValueError("그 시간에 일정이 추가되었습니다. 빈 시간을 다시 확인해 주세요.")
            return self.submit({"confirmed": True, "request_id": request_id, "items": [{
                "kind": "meeting", "title": ("검토 · " + task["title"])[:240],
                "start": chosen.isoformat(), "end": end.isoformat(),
            }]})

    @staticmethod
    def enqueue(db, account, calendar, ident, operation, payload, etag=""):
        db.execute("""INSERT INTO calendar_changes(id,account,calendar,event,operation,payload,etag)
                   VALUES(?,?,?,?,?,?,?)""",
                   (uuid.uuid4().hex, account, calendar, ident, operation, json.dumps(payload), etag))

    def task_change(self, d, delete=False):
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            ident = d.get("id")
            previous = db.execute("SELECT * FROM calendar_tasks WHERE id=?", (ident,)).fetchone()
            if delete:
                db.execute("DELETE FROM tasks WHERE id=?", (ident,))
                db.execute("DELETE FROM calendar_tasks WHERE id=?", (ident,))
            else:
                ident = self.store.save_task(d, db=db)
            task = db.execute("SELECT * FROM tasks WHERE id=?", (ident,)).fetchone()
            mobile = str(d["mobile_label"]).strip() if "mobile_label" in d else previous["label"] if previous else ""
            if len(mobile) > 160:
                raise ValueError("휴대전화 표시 제목은 160자 이하여야 합니다.")
            if previous and (not task or not task["due"] or not mobile):
                self.enqueue(db, previous["account"], previous["calendar"], previous["remote"], "delete", {})
                db.execute("DELETE FROM calendar_tasks WHERE id=?", (ident,))
            elif task and mobile:
                if not task["due"]:
                    raise ValueError("휴대전화로 보낼 업무의 기한을 입력해 주세요.")
                if previous:
                    account, calendar, remote = previous["account"], previous["calendar"], previous["remote"]
                else:
                    _, account = self.identity()
                    prefs = self.prefs()
                    if prefs.get("account") != account or not prefs.get("deadlines"):
                        raise ValueError("휴대전화 마감 알림용 캘린더를 먼저 선택해 주세요.")
                    calendar, remote = prefs["deadlines"], uuid.uuid4().hex
                db.execute("INSERT OR REPLACE INTO calendar_tasks VALUES(?,?,?,?,?)", (ident, account, calendar, mobile, remote))
                item = proposal({"title": task["title"], "start": task["due"], "kind": "deadline"})
                display = ("[하루비서 완료] " if task["status"] == "done" else "") + mobile
                self.enqueue(db, account, calendar, remote, "upsert", event_body(item, remote, display))
            return {"id": ident}

    def mobile_labels(self):
        with self.store.db() as db:
            return dict(db.execute("SELECT id,label FROM calendar_tasks"))

    def flush(self, identity, account):
        current = int(seoul_now().timestamp())
        with self.store.db() as db:
            rows = db.execute("""SELECT c.* FROM calendar_changes c WHERE account=? AND state='pending'
                              AND retry_at<=? ORDER BY rowid LIMIT 12""", (account, current)).fetchall()
        blocked = set()
        private_checks = {}
        for row in rows:
            key = row["calendar"], row["event"]
            if key in blocked:
                continue
            with self.store.db() as db:
                predecessor = db.execute("""SELECT 1 FROM calendar_changes WHERE account=? AND calendar=? AND event=?
                    AND state='pending' AND rowid<(SELECT rowid FROM calendar_changes WHERE id=?)""",
                    (account, *key, row["id"])).fetchone()
            if predecessor:
                continue
            try:
                if row["operation"] == "upsert":
                    if row["calendar"] not in private_checks:
                        try:
                            self.check_private(identity, row["calendar"])
                        except ValueError as exc:
                            private_checks[row["calendar"]] = exc
                        else:
                            private_checks[row["calendar"]] = None
                    if private_checks[row["calendar"]]:
                        raise private_checks[row["calendar"]]
                self.send_change(identity, row)
            except (ValueError, TimeoutError) as exc:
                code = getattr(exc, "code", None)
                terminal = code in (400, 404, 410, 412)
                with self.store.db() as db:
                    db.execute("""UPDATE calendar_changes SET state=?,problem=?,attempts=attempts+1,retry_at=?
                                  WHERE id=?""",
                               ("failed" if terminal else "pending",
                                "Google에서 일정이 먼저 변경되었습니다. 새로 읽고 다시 수정해 주세요." if code == 412 else str(exc),
                                current + min(3600, 20 * 2 ** min(row["attempts"], 8)), row["id"]))
                blocked.add(key)
            else:
                with self.store.db() as db:
                    db.execute("UPDATE calendar_changes SET state='done',problem='' WHERE id=?", (row["id"],))

    def send_change(self, identity, row):
        operation, ident, calendar = row["operation"], row["event"], row["calendar"]
        base, url = self.event_url(calendar), self.event_url(calendar, ident)
        body = json.loads(row["payload"])
        headers = {"If-Match": row["etag"]} if row["etag"] else {}
        opts = dict(identity=identity, params={"sendUpdates": "none"})
        if operation == "delete":
            try:
                self.google.call("calendar", url, method="DELETE", headers=headers, **opts)
            except ServiceError as exc:
                if exc.code not in (404, 410):
                    raise
        elif operation == "update":
            self.google.call("calendar", url, method="PATCH", headers=headers, body=body, **opts)
        else:
            try:
                self.google.call("calendar", base, method="POST", body={**body, "id": ident}, **opts)
            except ServiceError as exc:
                if exc.code != 409:
                    raise
                existing = self.google.call("calendar", url, identity=identity)
                if existing.get("extendedProperties", {}).get("private", {}).get("haru") != ident:
                    raise ValueError("Google 일정의 등록 ID가 충돌했습니다.") from None
                if operation == "upsert":
                    self.google.call("calendar", url, method="PATCH", body=body, **opts)

    def sync(self):
        if not self.lock.acquire(False):
            return self.view()
        try:
            prefs = self.prefs()
            if not prefs.get("calendar"):
                return self.view()
            identity, account = self.identity()
            if account != prefs.get("account"):
                return self.view()
            self.flush(identity, account)
            local = seoul_now()
            url = self.event_url(prefs["calendar"])
            sync = {"account": account, "calendar": prefs["calendar"]}
            try:
                items = self.pages(identity, url, dict(
                    timeMin=(local - timedelta(days=30)).isoformat(), timeMax=(local + timedelta(days=90)).isoformat(),
                    singleEvents="true", showDeleted="false", maxResults=2500))
                with self.store.db() as db:
                    db.execute("DELETE FROM calendar_events WHERE account=? AND calendar=?", (account, prefs["calendar"]))
                    db.executemany("INSERT INTO calendar_events VALUES(?,?,?,?)", (
                        (account, prefs["calendar"], r["id"], json.dumps(self.cache_event(r), ensure_ascii=False))
                        for r in items if r.get("id") and r.get("start") and r.get("status") != "cancelled"))
                sync["at"] = now()
            except ValueError as exc:
                old = self.view().get("sync", {})
                sync.update(at=old.get("at", ""), error=str(exc))
            self.store.set("calendar_sync", sync)
            return self.view()
        finally:
            self.lock.release()

    @staticmethod
    def cache_event(r):
        start, end = r["start"], r.get("end", {})
        local = lambda value: datetime.fromisoformat(value).astimezone(SEOUL).strftime("%Y-%m-%dT%H:%M")
        private = r.get("extendedProperties", {}).get("private", {})
        return {"id": r["id"], "title": r.get("summary") or "(제목 없음)",
                "url": r.get("htmlLink", ""),
                "start": start.get("date") or local(start["dateTime"]),
                "end": end.get("date") or (local(end["dateTime"]) if end.get("dateTime") else ""),
                "all_day": bool(start.get("date")), "etag": r.get("etag"),
                "editable": private.get("haru") == r["id"] and not r.get("attendees") and not r.get("recurringEventId")}
