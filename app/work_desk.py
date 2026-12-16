"""Local review queue, mail follow-ups, and links between existing work records."""

import hashlib
import json
import re
import uuid
from datetime import date, timedelta

from personal_calendar import seoul_now
from storage import now


def plain(value, limit):
    return str(value or "").strip()[:limit]


def local_day():
    return seoul_now().date()


def mail_due(quote, stamp):
    match = re.search(r"(?<!\d)(20\d{2})[-./년]\s*(\d{1,2})[-./월]\s*(\d{1,2})(?:일)?", quote)
    if match:
        try:
            return date(*(int(part) for part in match.groups())).isoformat()
        except ValueError:
            return ""
    try:
        received = date.fromisoformat(stamp[:10])
    except ValueError:
        return ""
    match = re.search(r"(?<!\d)(\d{1,2})월\s*(\d{1,2})일", quote)
    if match:
        try:
            value = date(received.year, *map(int, match.groups()))
            return (value.replace(year=value.year + 1) if (received - value).days > 180 else value).isoformat()
        except ValueError:
            return ""
    match = re.search(r"(오늘|내일|모레)(?:\s|까지)", quote)
    return (received + timedelta(days=("오늘", "내일", "모레").index(match[1]))).isoformat() if match else ""


class WorkDesk:
    def __init__(self, store, archive):
        self.store, self.archive = store, archive
        self.load_schema()

    def load_schema(self):
        with self.store.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS desk_candidates(
                    id TEXT PRIMARY KEY, source TEXT NOT NULL, kind TEXT NOT NULL,
                    title TEXT NOT NULL, quote TEXT NOT NULL, due TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open', task TEXT NOT NULL DEFAULT '',
                    resume TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS desk_followups(
                    id TEXT PRIMARY KEY, source TEXT NOT NULL, task TEXT NOT NULL,
                    account TEXT NOT NULL, anchor INTEGER NOT NULL, title TEXT NOT NULL,
                    contact TEXT NOT NULL, due TEXT NOT NULL, status TEXT NOT NULL,
                    replied INTEGER NOT NULL DEFAULT 0, notified INTEGER NOT NULL DEFAULT 0,
                    updated TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS desk_active_followup ON desk_followups(source)
                    WHERE status <> 'done';
                CREATE TABLE IF NOT EXISTS desk_case_links(
                    case_id TEXT NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, linked TEXT NOT NULL,
                    PRIMARY KEY(case_id,kind,ref));
            """)

    @staticmethod
    def candidate(db, source, kind, title, quote, due, stamp):
        identity = (kind, source, " ".join(quote.split()).casefold(), title if kind == "chat" else "")
        key = hashlib.sha256("\n".join(identity).encode()).hexdigest()
        db.execute("""INSERT OR IGNORE INTO desk_candidates(id,source,kind,title,quote,due,updated)
                      VALUES(?,?,?,?,?,?,?)""",
                   (key, source, kind, title[:240], quote[:280], due, stamp))

    @classmethod
    def capture_chat(cls, db, source, text, stamp, action, memo):
        if not memo and (action or {}).get("action") not in ("calendar", "create"):
            return
        calendar = action or {}
        items = calendar.get("items", []) if calendar.get("action") == "calendar" else [calendar]
        items = [item for item in items if item.get("action") == "create" and item.get("title")]
        for item in items or [{"title": memo, "due": mail_due(text, stamp)}]:
            if item["title"]:
                due = plain(item.get("due") or item.get("start"), 16)
                try:
                    if due:
                        date.fromisoformat(due[:10])
                except ValueError:
                    due = ""
                cls.candidate(db, str(source), "chat", item["title"], text, due, stamp)

    def rules(self):
        defaults = {"contact": "", "keyword": "", "exclude": "", "wait_days": 2, "review": ""}
        return {**defaults, **self.store.settings().get("desk_rules", {})}

    @staticmethod
    def rule_label(row, rules):
        content = (row["title"] + "\n" + row["quote"]).casefold()
        if rules["exclude"] and any(word.strip().casefold() in content
                                    for word in rules["exclude"].split(",") if word.strip()):
            return "제외 키워드"
        if rules["contact"] and rules["contact"].casefold() in row.get("contact", "").casefold():
            return "중요 발신자"
        if rules["keyword"] and rules["keyword"].casefold() in content:
            return "중요 키워드"
        return ""

    def configure(self, d):
        rules = {key: plain(d.get(key), 240) for key in ("contact", "keyword", "exclude", "review")}
        rules["wait_days"] = int(d.get("wait_days", 2))
        if not 1 <= rules["wait_days"] <= 30 or rules["review"] and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", rules["review"]):
            raise ValueError("대기 일수와 점검 시각을 확인해 주세요.")
        if d.get("preview") is True:
            return {"rules": rules, "sample": self.view(rules=rules, preview=True)["items"][:6]}
        if rules["review"] != self.rules()["review"]:
            self.store.set("desk_review_since", now())
        self.store.set("desk_rules", rules)
        return self.view()

    def refresh_mail(self, db):
        query = """SELECT i.id,i.title,i.body,i.updated,i.suggestion,m.latest_body
                   FROM inbox i LEFT JOIN mail_context m ON m.source=i.id
                   WHERE i.provider IN ('Gmail','네이버','다음') ORDER BY i.updated DESC LIMIT 100"""
        for row in db.execute(query).fetchall():
            try:
                suggestion = json.loads(row["suggestion"] or "{}")
            except ValueError:
                suggestion = {}
            if not isinstance(suggestion, dict):
                suggestion = {}
            body = row["latest_body"] or row["body"] or ""
            phrase = next((line.strip() for line in re.split(r"\r?\n|(?<=[.!?。])\s+", body[:8000])
                           if 5 <= len(line.strip()) <= 360 and
                           re.search(r"까지.{0,30}(?:제출|회신|전달|발송|신청|확인|보내|드리)|마감일|회신\s*기한|회의\s*(?:일정|시각)", line)
                           and not re.search(r"수신거부|구독\s*해지|unsubscribe", line, re.I)), "")
            if not phrase and not suggestion.get("title"):
                continue
            quote = phrase or " ".join(body.split())[:240]
            if not quote:
                continue
            due = mail_due(quote, row["updated"])
            label = plain(suggestion.get("title"), 240) or quote
            self.candidate(db, row["id"], "mail", label, quote, due, row["updated"])

    def view(self, *, rules=None, preview=False):
        rules = self.rules() if rules is None else rules
        day = local_day()
        with self.store.db() as db:
            self.refresh_mail(db)
            self.detect_replies(db)
            items = []
            for record in db.execute("""SELECT c.*,i.origin,m.contact FROM desk_candidates c
                LEFT JOIN inbox i ON c.kind='mail' AND i.id=c.source
                LEFT JOIN mail_context m ON m.source=c.source
                WHERE (c.status='open' OR (c.status='hold' AND c.resume<=?))
                AND ((c.kind='mail' AND i.id IS NOT NULL) OR (c.kind='chat' AND EXISTS(
                    SELECT 1 FROM messages WHERE id=CAST(c.source AS INTEGER))))
                ORDER BY c.updated DESC LIMIT 100""", (day.isoformat(),)):
                row = dict(record)
                row["reason"] = self.rule_label(row, rules)
                if preview or row["reason"] != "제외 키워드":
                    items.append(row)
            replies = [dict(r) for r in db.execute("""SELECT f.*,i.origin FROM desk_followups f
                       LEFT JOIN inbox i ON i.id=f.source WHERE f.status<>'done'
                       ORDER BY f.status,f.due,f.updated LIMIT 50""")]
            manual = self.store.settings().get("desk_manual_replies", {})
            for reply in replies:
                reply["reply_source"] = manual.get(reply["id"], reply["source"] if reply["replied"] else "")
        items.sort(key=lambda row: (row["reason"] not in ("중요 발신자", "중요 키워드"), not row["due"], row["due"]))
        return {"items": items[:30], "followups": replies, "rules": rules,
                "next_due": (day + timedelta(days=rules["wait_days"])).isoformat()}

    def decide(self, d):
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM desk_candidates WHERE id=?", (d.get("id"),)).fetchone()
            if not row:
                raise ValueError("확인할 제안을 다시 열어 주세요.")
            if row["status"] in ("saved", "ignored"):
                return {"status": row["status"], "task": row["task"]}
            choice = d.get("choice")
            task = resume = ""
            if choice == "save":
                original = db.execute("SELECT id FROM tasks WHERE source=?", (row["source"],)).fetchone() if row["kind"] == "mail" else None
                task = original[0] if original else self.store.save_task({
                    "title": d.get("title", row["title"]), "due": d.get("due", row["due"]),
                    "source": "review:" + row["id"],
                }, db=db)
                status = "saved"
            elif choice == "link":
                task = plain(d.get("task"), 100)
                if not db.execute("SELECT 1 FROM tasks WHERE id=?", (task,)).fetchone():
                    raise ValueError("연결할 업무를 선택해 주세요.")
                status = "saved"
            elif choice == "hold":
                status, resume = "hold", (local_day() + timedelta(days=1)).isoformat()
            elif choice == "ignore":
                status = "ignored"
            else:
                raise ValueError("확인함에서 처리할 동작을 선택해 주세요.")
            db.execute("UPDATE desk_candidates SET status=?,task=?,resume=? WHERE id=?",
                       (status, task, resume, row["id"]))
        return {"status": status, "task": task}

    def track(self, d):
        source = plain(d.get("source"), 300)
        due = date.fromisoformat(str(d.get("due", ""))).isoformat()
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT i.title,i.provider,m.account,m.latest_at,m.contact FROM inbox i
                LEFT JOIN mail_context m ON i.id=m.source WHERE i.id=?""", (source,)).fetchone()
            if not row or row["provider"] not in ("Gmail", "네이버", "다음"):
                raise ValueError("회신을 기다릴 메일을 먼저 열어 주세요.")
            saved = db.execute("SELECT id FROM desk_followups WHERE source=? AND status<>'done'", (source,)).fetchone()
            if saved:
                db.execute("UPDATE desk_followups SET due=?,contact=?,notified=CASE WHEN due=? THEN notified ELSE 0 END WHERE id=?",
                           (due, plain(d.get("contact") or row["contact"], 180), due, saved["id"]))
                return {"id": saved["id"]}
            account = row["account"] or ""
            ident = uuid.uuid4().hex
            task = self.store.save_task({"title": "회신 확인 · " + row["title"][:220],
                                         "status": "waiting", "source": "followup:" + ident}, db=db)
            db.execute("""INSERT INTO desk_followups(id,source,task,account,anchor,title,contact,due,status,updated)
                          VALUES(?,?,?,?,?,?,?,?,?,?)""",
                       (ident, source, task, account, row["latest_at"] or 0,
                        row["title"], plain(d.get("contact") or row["contact"], 180), due, "waiting", now()))
            return {"id": ident}

    @staticmethod
    def detect_replies(db):
        db.execute("""UPDATE desk_followups SET status='replied',updated=?,replied=(
            SELECT max(m.latest_inbound) FROM mail_context m WHERE m.source=desk_followups.source)
            WHERE status='waiting' AND account<>'' AND EXISTS (
              SELECT 1 FROM mail_context m WHERE m.source=desk_followups.source AND m.account=desk_followups.account
              AND m.latest_inbound>desk_followups.anchor)""", (now(),))
        db.execute("""UPDATE desk_followups SET status='done',updated=? WHERE status<>'done'
                      AND (NOT EXISTS(SELECT 1 FROM tasks t WHERE t.id=desk_followups.task)
                           OR EXISTS(SELECT 1 FROM tasks t WHERE t.id=desk_followups.task AND t.status='done'))""", (now(),))

    def followup(self, d):
        choice = d.get("choice")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM desk_followups WHERE id=?", (d.get("id"),)).fetchone()
            if not row or row["status"] == "done":
                return {}
            if choice == "reply":
                source = plain(d.get("source"), 300)
                mail = db.execute("SELECT provider FROM inbox WHERE id=?", (source,)).fetchone()
                if not mail or mail["provider"] not in ("Gmail", "네이버", "다음"):
                    raise ValueError("도착한 회신 메일을 선택해 주세요.")
                db.execute("UPDATE desk_followups SET status='replied',updated=? WHERE id=?", (now(), row["id"]))
                self.link_reply(db, row["id"], source)
            elif choice == "done":
                db.execute("UPDATE desk_followups SET status='done',updated=? WHERE id=?", (now(), row["id"]))
                db.execute("UPDATE tasks SET status='done',updated=? WHERE id=?", (now(), row["task"]))
            else:
                raise ValueError("회신 확인 동작을 선택해 주세요.")
        return {}

    def link_reply(self, db, ident, source):
        saved = db.execute("SELECT v FROM settings WHERE k='desk_manual_replies'").fetchone()
        links = json.loads(saved[0]) if saved else {}
        links[ident] = source
        db.execute("INSERT OR REPLACE INTO settings VALUES('desk_manual_replies',?)", (json.dumps(links),))

    def chat_source(self, ident):
        with self.store.db() as db:
            message = db.execute("SELECT thread FROM messages WHERE id=? AND role='user'", (ident,)).fetchone()
        if not message:
            raise ValueError("이 대화가 삭제되었습니다.")
        return {"thread": message["thread"]}

    def notices(self):
        day = local_day().isoformat()
        rules = self.rules()
        with self.store.db() as db:
            self.detect_replies(db)
            alerts = [dict(r) for r in db.execute("""SELECT id,title FROM desk_followups
                WHERE status='waiting' AND notified=0 AND due<=? ORDER BY due LIMIT 5""", (day,))]
        review = {}
        last = self.store.settings().get("desk_review_ack", "")
        clock = seoul_now().strftime("%H:%M")
        scheduled = day if clock >= rules["review"] else (local_day() - timedelta(days=1)).isoformat()
        since = self.store.settings().get("desk_review_since", "")
        if rules["review"] and last < scheduled and since <= scheduled + "T" + rules["review"]:
            state = self.view()
            waiting = sum(r["status"] == "waiting" for r in state["followups"])
            review = {"day": scheduled, "text": f"확인할 업무 {len(state['items'])}건 · 회신 대기 {waiting}건"}
        return {"alerts": alerts, "review": review}

    def ack(self, d):
        with self.store.db() as db:
            db.executemany("UPDATE desk_followups SET notified=1 WHERE id=?",
                           [(ident,) for ident in d.get("alerts", [])[:5]])
        if d.get("day") in (local_day().isoformat(), (local_day() - timedelta(days=1)).isoformat()):
            self.store.set("desk_review_ack", d["day"])
        return {}

    def links(self, case_id):
        self.archive.get(case_id)
        with self.store.db() as db:
            rows = [dict(r) for r in db.execute("""SELECT l.*,i.origin,i.title mail_title,
                m.body memo_body,t.title task_title,e.payload event_json FROM desk_case_links l
                LEFT JOIN inbox i ON l.kind='mail' AND i.id=l.ref
                LEFT JOIN memos m ON l.kind='memo' AND m.message_id=CAST(l.ref AS INTEGER)
                LEFT JOIN tasks t ON l.kind='task' AND t.id=l.ref
                LEFT JOIN calendar_events e ON l.kind='calendar' AND e.id=l.ref
                  AND e.account=json_extract((SELECT v FROM settings WHERE k='calendar_preferences'), '$.account')
                  AND e.calendar=json_extract((SELECT v FROM settings WHERE k='calendar_preferences'), '$.calendar')
                WHERE case_id=? ORDER BY linked DESC""", (case_id,))]
        for row in rows:
            event = row.pop("event_json")
            if event:
                item = json.loads(event)
                row["event_title"] = item["title"] + " · " + item["start"]
                row["event_url"] = item.get("url", "")
            if row["kind"] == "document":
                try:
                    row["doc_title"] = self.archive.get(row["ref"])["question"]
                except ValueError:
                    pass
        return rows

    def case_link(self, d):
        case_id, kind, ref = (plain(d.get(key), 300) for key in ("case", "kind", "ref"))
        self.archive.get(case_id)
        with self.store.db() as db:
            if d.get("remove") is True:
                db.execute("DELETE FROM desk_case_links WHERE case_id=? AND kind=? AND ref=?", (case_id, kind, ref))
            else:
                lookup = {
                    "mail": "SELECT 1 FROM inbox WHERE id=?",
                    "memo": "SELECT 1 FROM memos WHERE message_id=?",
                    "task": "SELECT 1 FROM tasks WHERE id=?",
                    "document": "SELECT 1 FROM advisory_documents WHERE id=?",
                    "calendar": "SELECT 1 FROM calendar_events WHERE id=?",
                }.get(kind)
                if not lookup or not db.execute(lookup, (ref,)).fetchone():
                    raise ValueError("연결할 자료를 확인해 주세요.")
                db.execute("INSERT OR IGNORE INTO desk_case_links VALUES(?,?,?,?)", (case_id, kind, ref, now()))
        return self.links(case_id)
