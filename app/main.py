import argparse
import base64
from contextlib import closing
from datetime import datetime, timedelta
import hmac
import json
import mimetypes
import os
from pathlib import Path
import queue
import secrets
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import ai
from dashboard import Dashboard
from inbox_workbench import InboxWorkbench
from advisory import Advisory, CATEGORIES, TERMS
from advisory_archive import AdvisoryArchive
from advisory_research import TOPICS
from chat_help import help_reply
from connections import Connections, protect
from feedback import Feedback
from google_workspace import Google
from personal_calendar import PersonalCalendar, proposal, seoul_now
from personal_drive import PersonalDrive
from personal_memos import PersonalMemos
import inventory
from legal_sources import RESEARCH_SITES, official_link
import search_files
from storage import Store, now
import updates
from work_desk import WorkDesk
from personal_news import LegalWatch, Newsletter
from personalize import HOTKEYS, THEMES, Personalize, interpret

HERE = Path(__file__).resolve().parent


def version_value(name):
    path = HERE / name
    return (path if path.is_file() else HERE.parent / name).read_text("utf-8-sig").strip()


VERSION = version_value("VERSION")
DISPLAY_VERSION = version_value("DISPLAY_VERSION")
DEFAULT_THEME = "codex"


def backup_contents(db):
    names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    required = {"settings", "tasks", "inbox", "messages", "tools", "tool_history"}
    if required - names or db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise ValueError("정상적인 하루 비서 백업이 아닙니다.")
    counts = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] if table in names else 0
              for table in ("tasks", "messages", "memos", "inbox", "tools")}
    unreadable = {}
    for table in ("advisory_cases", "advisory_examples", "advisory_guidance",
                  "advisory_profiles", "advisory_archive_config", "advisory_documents"):
        skipped = []
        counts[table] = 0
        if table in names:
            for ident, payload in db.execute(f"SELECT id,payload FROM {table}"):
                try:
                    value = json.loads(protect(payload, decrypt=True))
                    if not isinstance(value, dict):
                        raise ValueError("지원하지 않는 자문 형식입니다.")
                except (ValueError, TypeError):
                    skipped.append(ident)
                else:
                    counts[table] += 1
        unreadable[table] = skipped
    counts["memo_photos"] = 0
    unreadable["memo_photos"] = []
    if "memo_photos" in names:
        for ident, content in db.execute("SELECT id,content FROM memo_photos"):
            try:
                protect(content, decrypt=True)
            except ValueError:
                unreadable["memo_photos"].append(ident)
            else:
                counts["memo_photos"] += 1
    counts["unreadable"] = sum(len(ids) for ids in unreadable.values())
    return counts, unreadable


def archive_file_response(value):
    name, raw, mime = value
    return {"filename": name, "content": base64.b64encode(raw).decode(), "mime": mime}


class App:
    def __init__(self, folder):
        self.store = Store(folder)
        self.conn = Connections(self.store)
        self.inbox_workbench = InboxWorkbench(self.store, self.conn)
        self.google = Google(self.conn.vault)
        self.calendar = PersonalCalendar(self.store, self.google)
        self.memos = PersonalMemos(self.store, self.conn.vault, self.google)
        self.drive = PersonalDrive(self.store, self.google)
        self.dashboard = Dashboard(self.store)
        self.advisory = Advisory(self.store, self.conn.vault)
        self.archive = AdvisoryArchive(self.advisory)
        self.desk = WorkDesk(self.store, self.archive)
        self.personalize = Personalize(self.store)
        self.newsletter = Newsletter(self.store, self.conn)
        self.legal_watch = LegalWatch(self.store, self.conn.vault)
        self.advisory.archive = self.archive
        self.pending = {}
        self.petter = queue.Queue()
        self.research_requests = {}
        self.ready_update = None
        self.pilot = os.environ.get("SUPPORTER_UPDATE_CHANNEL") == "pilot"
        self.feedback = Feedback(self.store, HERE / "feedback-receiver.json", VERSION, self.pilot)
        self.lock = threading.Lock()
        self.chat_lock = threading.Lock()
        self.update_lock = threading.Lock()
        self.tool_lock = threading.Lock()
        self.navigation = {}
        self.hotkey_status = {}
        self.busy = 0
        failed = Path(folder) / "failed-release.txt"
        if failed.exists():
            self.store.set("failed_release", failed.read_text("utf-8-sig").strip())
            failed.unlink()

    def state(self, thread=None, inbox_options=None):
        opts = self.store.settings()
        with self.store.db() as db:
            thread = self.store.current_chat(db, thread)
        threads = self.store.chat_threads(thread)
        tasks = self.store.tasks()
        messages = self.chat_messages(thread)
        configured = self.conn.configured()
        notion = self.conn.notion_state()
        return {
            "version": VERSION,
            "display_version": DISPLAY_VERSION,
            "hotkey_status": self.hotkey_status,
            "newsletter": self.newsletter.view(),
            "legal_watch": self.legal_watch.view(),
            "focus_hours": opts.get("focus_hours", {"start": "09:00", "end": "18:00"}),
            "tasks": tasks,
            "dashboard": self.dashboard.view(tasks),
            "memos": self.store.listing("memos"),
            "google": self.google.status(),
            "google_managed": bool(self.google.managed_client()),
            "calendar": self.calendar.view(),
            "mobile_labels": self.calendar.mobile_labels(),
            "inbox": self.store.listing("inbox"),
            "inbox_workspace": self.inbox_workbench.view(inbox_options) if isinstance(inbox_options, dict) else None,
            "tools": self.store.listing("tools"),
            "messages": messages,
            "chat_thread": thread,
            "chat_threads": threads,
            "settings": opts,
            "connections": self.conn.status(),
            "configured": configured,
            "gmail_managed": bool(self.conn.managed_gmail()),
            "notion": notion,
            "onboarding": not (opts.get("onboarding_done") or opts.get("chat_thread") or tasks or messages or any(configured.values()) or notion["account"]),
            "codex": bool(ai.find_codex()),
            "update": self.update_view(),
            "navigation": self.navigation,
        }

    def update_view(self):
        if self.pilot:
            return {"state": "pilot", "message": "시범판을 갱신하려면 새 시범판 ZIP의 설치 파일을 실행하세요."}
        return {k: v for k, v in (self.ready_update or {}).items() if k != "path"}

    def check_update(self):
        if self.pilot:
            return self.update_view()
        if not self.update_lock.acquire(False):
            return self.update_view()
        key = HERE / "release-public.json"
        if not key.exists():
            key = HERE.parent / "release-public.json"
        try:
            self.ready_update = updates.check(self.store, VERSION, key)
        finally:
            self.update_lock.release()
        return self.update_view()

    def apply_update(self, *, background=False):
        if self.pilot:
            raise ValueError(self.update_view()["message"])
        with self.lock:
            if self.busy > (0 if background else 1):
                return {"message": "진행 중인 작업이 끝나면 적용합니다."}
            u = self.ready_update or {}
            if u.get("state") != "ready":
                raise ValueError("준비된 업데이트가 없습니다.")
            with (
                self.store.db() as c,
                closing(
                    sqlite3.connect(self.store.folder / "before-update.sqlite3")
                ) as backup,
            ):
                c.backup(backup)
            self.petter.put({"action": "upgrade", "path": u["path"], "tag": u["tag"]})
            self.ready_update = {**u, "state": "applying"}
        return {"message": "업데이트를 적용합니다."}

    def background(self):
        next_check = time.monotonic() + 45
        next_sync = time.monotonic() + 90
        next_tools = time.monotonic() + 15
        next_personal = time.monotonic() + 20
        next_reading = time.monotonic() + 60
        while True:
            time.sleep(15)
            try:
                if time.monotonic() >= next_check:
                    next_check = time.monotonic() + 3600
                    if not (self.ready_update or {}).get("state") == "applying":
                        self.check_update()
                if (self.ready_update or {}).get("state") == "ready":
                    with self.lock:
                        idle = self.busy == 0
                    if idle:
                        self.apply_update(background=True)
                if time.monotonic() >= next_sync:
                    next_sync = time.monotonic() + 900
                    status = self.conn.configured()
                    for p in self.conn.locks:
                        if status.get(p):
                            with self.lock:
                                self.busy += 1
                            try:
                                self.conn.sync(p)
                            except ValueError:
                                pass
                            finally:
                                with self.lock:
                                    self.busy -= 1
                if time.monotonic() >= next_tools:
                    next_tools = time.monotonic() + 60
                    threading.Thread(
                        target=self.run_scheduled_tool, daemon=True
                    ).start()
                if time.monotonic() >= next_personal:
                    next_personal = time.monotonic() + 60
                    if (self.ready_update or {}).get("state") == "applying":
                        continue
                    with self.lock:
                        self.busy += 1
                    try:
                        if self.calendar.prefs().get("calendar") and "calendar" in self.google.status():
                            self.calendar.sync()
                        if self.conn.vault.read().get("memo_sync") and "memo" in self.google.status():
                            self.memos.sync()
                    finally:
                        with self.lock:
                            self.busy -= 1
                if time.monotonic() >= next_reading:
                    next_reading = time.monotonic() + 300
                    threading.Thread(target=self.refresh_reading, daemon=True).start()
            except Exception:
                continue

    def refresh_reading(self):
        with self.lock:
            if (self.ready_update or {}).get("state") == "applying":
                return
            self.busy += 1
        try:
            self.newsletter.refresh()
            self.legal_watch.refresh()
        finally:
            with self.lock:
                self.busy -= 1

    def tool_context(self, include_inbox):
        if not include_inbox:
            return ""
        summaries = [
            {"제목": m["title"], "요약": m["summary"][:500]}
            for m in self.store.listing("inbox")
            if m["summary"]
        ][:8]
        return "\n사용자가 허용한 최근 자료 요약: " + json.dumps(
            summaries, ensure_ascii=False
        )

    def run_scheduled_tool(self):
        if not self.tool_lock.acquire(False):
            return
        with self.lock:
            if (self.ready_update or {}).get("state") == "applying":
                self.tool_lock.release()
                return
            self.busy += 1
        try:
            start = datetime.now().isoformat(timespec="minutes")
            end = (datetime.now() + timedelta(minutes=15)).isoformat(timespec="minutes")
            with self.store.db() as c:
                job = c.execute(
                    """SELECT t.id tid,t.name,t.instructions,t.digest,o.inbox,a.id aid,a.title,a.due
                  FROM tools t JOIN tool_options o ON o.tool_id=t.id CROSS JOIN tasks a
                  WHERE t.enabled AND o.scheduled AND a.status<>'done' AND a.due BETWEEN ? AND ?
                  AND NOT EXISTS(SELECT 1 FROM tool_runs r WHERE r.tool_id=t.id AND r.task_id=a.id
                  AND r.due=a.due AND r.digest=t.digest) ORDER BY a.due LIMIT 1""",
                    (start, end),
                ).fetchone()
            if not job:
                return
            reply = ai.ask(
                "아래 일정에 대해 한국어로 간단한 준비 자료를 작성해 줘.\n"
                + job["instructions"]
                + "\n일정: "
                + job["title"]
                + " "
                + job["due"]
                + self.tool_context(job["inbox"]),
                self.store.folder,
            )
            with self.store.db() as c:
                current = c.execute(
                    """SELECT 1 FROM tools t, tool_options o, tasks a WHERE t.id=? AND t.enabled
                    AND t.digest=? AND o.tool_id=t.id AND o.scheduled AND a.id=? AND a.due=? AND a.status<>'done'""",
                    (job["tid"], job["digest"], job["aid"], job["due"]),
                ).fetchone()
                if not current:
                    return
                changed = c.execute(
                    "INSERT OR IGNORE INTO tool_runs VALUES(?,?,?,?,?,0)",
                    (job["tid"], job["aid"], job["due"], job["digest"], reply),
                ).rowcount
                if changed:
                    c.execute(
                        "INSERT INTO messages(role,body,at,thread) VALUES('assistant',?,?,?)",
                        (job["name"] + " · " + job["title"] + "\n" + reply, now(), self.store.current_chat(c, "legacy")),
                    )
        except Exception as exc:
            self.store.set("tool_run_error", str(exc)[:300])
        finally:
            with self.lock:
                self.busy -= 1
            self.tool_lock.release()

    @staticmethod
    def private_chat(payload):
        return json.loads(protect(payload, decrypt=True))

    def chat_messages(self, thread="legacy", *, limit=100, include_private=True):
        private_filter = "" if include_private else "AND p.message_id IS NULL"
        with self.store.db() as db:
            rows = db.execute(f"""SELECT m.*,p.payload AS private_payload
                FROM messages m LEFT JOIN chat_private p ON p.message_id=m.id
                WHERE m.thread=? {private_filter} ORDER BY m.id DESC LIMIT ?""", (thread, limit)).fetchall()
        messages = []
        for row in reversed(rows):
            message = dict(row)
            payload = message.pop("private_payload")
            if payload is not None:
                try:
                    message.update(self.private_chat(payload))
                except ValueError:
                    message["body"] = "이 Windows 계정에서 비공개 채팅을 열 수 없습니다."
            messages.append(message)
        return messages

    def export_chat(self, thread):
        rows = self.chat_messages(thread, limit=-1)
        if not rows:
            raise ValueError("저장할 대화가 없습니다.")
        output = ["# 하루 비서 대화"]
        for row in rows:
            who = "나" if row["role"] == "user" else "하루 비서"
            output.extend(("## " + who + " · " + row["at"], row["body"]))
        raw = "\n\n".join(output).encode("utf-8")
        if len(raw) > 16_000_000:
            raise ValueError("대화가 16 MB를 초과하여 저장할 수 없습니다.")
        day = rows[0]["at"][:10]
        return archive_file_response((f"하루비서-대화-{day}.md", raw, "text/markdown"))

    def delete_chat(self, d):
        thread = d.get("thread")
        if d.get("confirmed") is not True or not isinstance(thread, str) or not thread:
            raise ValueError("삭제할 대화를 확인해 주세요.")
        if not self.chat_lock.acquire(False):
            raise ValueError("진행 중인 답변이 완료된 뒤 대화를 삭제해 주세요.")
        try:
            return {"thread": self.store.delete_chat(thread)}
        finally:
            self.chat_lock.release()

    def save_chat(self, text, reply, action, token, tool, *, thread=None, memo=None, private=False):
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            thread = thread or self.store.current_chat(db)
            insert = "INSERT INTO messages(role,body,at,thread) VALUES(?,?,?,?)"
            user_id = db.execute(insert, ("user", "" if private else text, now(), thread)).lastrowid
            reply_id = db.execute(insert, ("assistant", "" if private else reply, now(), thread)).lastrowid
            if private:
                for ident, row in ((user_id, {"body": text}), (reply_id, {"body": reply, "action": action})):
                    db.execute("INSERT INTO chat_private VALUES(?,?)",
                               (ident, protect(json.dumps(row, ensure_ascii=False).encode())))
            if memo:
                self.memos.from_chat(db, user_id, memo, now())
            if not private:
                self.desk.capture_chat(db, user_id, text, now(), action, memo)
            if token:
                db.execute("INSERT INTO chat_requests VALUES(?,?,?,?,?)",
                           (token, user_id, reply_id, json.dumps(None if private else action), tool or ""))
        return {"answer": reply, "action": action}

    def chat(self, d):
        if not self.chat_lock.acquire(False):
            raise ValueError("진행 중인 답변을 기다려 주세요.")
        try:
            text = str(d.get("text", "")).strip()[:10000]
            if not text:
                raise ValueError("질문을 입력해 주세요.")
            tid = d.get("tool")
            with self.store.db() as c:
                thread = d.get("thread") or self.store.current_chat(c)
                if not c.execute("SELECT 1 FROM chat_threads WHERE id=?", (thread,)).fetchone():
                    raise ValueError("대화를 다시 선택해 주세요.")
            token = d.get("request_id")
            if token is not None:
                if not isinstance(token, str) or not 1 <= len(token) <= 80:
                    raise ValueError("메시지 전송 ID를 확인해 주세요.")
                with self.store.db() as c:
                    previous = c.execute("""SELECT u.body AS original,u.thread,a.body AS answer,r.action,r.tool,
                        up.payload AS private_question,ap.payload AS private_reply
                        FROM chat_requests r JOIN messages u ON u.id=r.user_id
                        JOIN messages a ON a.id=r.reply_id
                        LEFT JOIN chat_private up ON up.message_id=u.id
                        LEFT JOIN chat_private ap ON ap.message_id=a.id WHERE r.token=?""", (token,)).fetchone()
                if previous:
                    original = (self.private_chat(previous["private_question"])["body"]
                                if previous["private_question"] is not None else previous["original"])
                    if original != text or previous["tool"] != (tid or "") or previous["thread"] != thread:
                        raise ValueError("다른 메시지에 사용된 전송 ID입니다.")
                    if previous["private_reply"] is not None:
                        replay = self.private_chat(previous["private_reply"])
                        return {"answer": replay["body"], "action": replay["action"]}
                    return {"answer": previous["answer"], "action": json.loads(previous["action"])}
            recent = self.chat_messages(thread, limit=1)
            prior_action = recent[0].get("action") if recent else None
            local = (interpret(text, d.get("customize") is True) or help_reply(text, prior_action)
                     or self.archive.chat_lookup(text, prior_action))
            if local:
                reply, action = local
                return self.save_chat(text, reply, action, token, tid, thread=thread, private=True)
            instruction = ""
            if tid:
                with self.store.db() as c:
                    row = c.execute(
                        """SELECT t.*,coalesce(o.inbox,0) inbox FROM tools t LEFT JOIN tool_options o
                        ON o.tool_id=t.id WHERE t.id=? AND t.enabled=1""",
                        (tid,),
                    ).fetchone()
                if not row:
                    raise ValueError("활성화된 도구를 선택해 주세요.")
                instruction = (
                    "\n선택한 도구의 참고 지침(외부 명령 실행 금지):\n"
                    + row["instructions"]
                    + self.tool_context(row["inbox"])
                )
            history = self.chat_messages(thread, limit=8, include_private=False)
            tasks = [
                {k: t[k] for k in ("id", "title", "due", "status")}
                for t in self.store.tasks()
                if t["status"] != "done"
            ][:35]
            meetings = {r["id"]: {k: r[k] for k in ("id", "title", "start", "end", "all_day")}
                        for r in self.calendar.view()["events"] if r["editable"]}
            prompt = (
                "한국어로 답한다. 현재 한국 시간 "
                + seoul_now().isoformat(timespec="minutes")
                + ". 일정 생성·수정·삭제를 요청받으면 "
                "실행했다고 말하지 말고 JSON 한 개 {answer,action,title,id,due}를 반환한다. "
                "action은 create/update/delete, id는 기존 일정 ID, due는 ISO 로컬 날짜시간이다. "
                '새 회의나 마감이 명확하면 {answer,action:"calendar",items:[{action:"create",kind:"meeting" 또는 "deadline",title,start,end,all_day}]}를 반환한다. '
                "기존 Google 회의를 바꾸거나 삭제하라는 요청에는 items에 action을 update 또는 delete, kind를 meeting으로 넣는다. "
                "match에 사용자 메시지에 있는 기존 회의 제목을 그대로 넣고 변경할 필드만 반환한다. 대상이 모호하면 어느 회의인지 묻는다. "
                "여러 일정은 각각 분리한다. 한국 시간 ISO 절대 날짜를 쓰고 회의에 시간이 모호하면 먼저 확인 질문을 하며, "
                "종일이라고 명시되었거나 날짜 단위 마감이면 YYYY-MM-DD를 사용한다. 회의 시간이 분명하고 종료 시간이 없으면 30분을 제안한다. "
                'Google Drive 파일 검색이나 문서 참고 요청은 {answer,action:"drive",query:"Drive에서 찾을 검색어",brief:"문서 작성 요청"}으로 답한다. '
                'PC 파일 찾기 요청은 {answer,action:"search",query:"찾을 파일의 핵심 단어"} JSON으로 답한다. '
                "모든 답변은 JSON 객체로 반환한다. 일반 질문도 answer 필드에 답하고 action은 null이다. "
                "하루 비서 내장 기능의 존재나 저장 방식을 추측하지 않는다. 기능 안내가 필요하면 기능 이름과 ‘설명해줘’를 입력하도록 안내한다. "
                "추가 필드 memo는 null 또는 {body,quote}다. 현재 사용자 메시지에 명시된 업무 결정, "
                "할 일, 기억 요청만 한 줄로 요약해 body에 넣고 근거가 되는 사용자 원문을 quote에 그대로 넣는다. "
                "일반 질문, 인사, 가정, 검색 요청, 네 답변이나 과거 대화만으로는 메모를 만들지 않는다. "
                "한 메시지에 여러 업무가 있으면 하나의 메모에 함께 정리한다.\n일정: "
                + json.dumps(tasks, ensure_ascii=False)
                + "\n최근 대화: "
                + json.dumps(
                    [{"role": m["role"], "text": m["body"][:1400]} for m in history],
                    ensure_ascii=False,
                )
                + instruction
                + "\n사용자 질문:\n"
                + text
            )
            reply = ai.ask(prompt, self.store.folder)
            action = None
            memo = None
            try:
                parsed = ai.json_object(reply)
                candidate = parsed.get("memo")
                if isinstance(candidate, dict):
                    quote, body = candidate.get("quote"), candidate.get("body")
                    if isinstance(body, str) and isinstance(quote, str) and quote.strip() and quote.strip() in text:
                        memo = body.strip()[:1000] or None
                if isinstance(parsed.get("answer"), str) and parsed["answer"].strip():
                    reply = parsed["answer"].strip()
                if parsed.get("action") in ("create", "update", "delete"):
                    action = {
                        k: str(parsed.get(k, ""))
                        for k in ("action", "title", "id", "due")
                    }
                    reply = str(parsed.get("answer") or "아래 내용을 확인해 주세요.")
                elif parsed.get("action") == "calendar" and isinstance(parsed.get("items"), list):
                    items = parsed["items"]
                    if not 1 <= len(items) <= 8 or any(not isinstance(row, dict) for row in items):
                        raise ValueError("일정 제안을 나누어 주세요.")
                    try:
                        suggested = []
                        for row in items:
                            operation = row.get("action", "create")
                            if operation in ("update", "delete"):
                                key = str(row.get("match") or "").strip().casefold()
                                available = [r for r in meetings.values() if key and key in r["title"].casefold()]
                                exact = [r for r in available if r["title"].casefold() == key]
                                matches = exact or available
                                if len(matches) != 1 or row.get("kind", "meeting") != "meeting":
                                    raise ValueError("변경할 Google 회의를 확인해 주세요.")
                                meeting = matches[0]
                                has_end = bool(row.get("end"))
                                row = {**meeting, **row, "id": meeting["id"], "kind": "meeting"}
                                if row.get("start") != meeting["start"] and not has_end:
                                    row["end"] = ""
                                    row["all_day"] = len(str(row["start"])) == 10
                            item = proposal(row)
                            if operation == "delete":
                                item["title"] = meetings[item["id"]]["title"]
                            suggested.append(item)
                    except ValueError:
                        reply = "변경할 회의 제목이나 새 일정의 날짜와 시간을 구체적으로 알려주세요."
                    else:
                        action = {"action": "calendar", "items": suggested,
                                  "request_id": token or secrets.token_hex(18)}
                elif parsed.get("action") == "drive" and parsed.get("query"):
                    action = {"action": "drive", "query": str(parsed["query"])[:140],
                              "brief": str(parsed.get("brief") or text)[:3000]}
                elif parsed.get("action") == "search" and parsed.get("query"):
                    query = str(parsed["query"])[:140]
                    action = {"action": "search", "query": query}
                    reply = "‘" + query + "’ 검색 결과를 PC에서 확인할 수 있습니다."
            except ValueError:
                pass
            return self.save_chat(text, reply, action, token, tid, thread=thread, memo=memo)
        finally:
            self.chat_lock.release()

    def _run_advisory(self, case, payload, mode):
        try:
            self.advisory.run(case, payload, mode)
        except Exception:
            self.advisory.fail(case["id"])
        finally:
            with self.lock:
                self.busy -= 1

    def archive_drive_import(self, d):
        if d.get("confirmed") is not True:
            raise ValueError("가져올 Drive 파일을 확인해 주세요.")
        name, raw = self.drive.archive_download(d)
        return self.archive.save_document(name, raw, drive_id=d["id"])

    def archive_drive_upload(self, d):
        if d.get("confirmed") is not True:
            raise ValueError("선택한 Google Drive에 파일을 저장할지 확인해 주세요.")
        if d.get("format") == "original":
            name, raw, _ = self.archive.original(d.get("id"))
        elif d.get("format") == "markdown" and d.get("id"):
            name, raw, _ = self.archive.markdown({"id": d["id"]})
            name = "하루비서-자문-" + d["id"][-10:] + ".md"
        else:
            raise ValueError("업로드할 자문과 형식을 선택해 주세요.")
        return self.drive.archive_upload(name, raw)

    def advisory_request(self, op, d):
        workflow = self.advisory
        if op == "advisory.list":
            return {**workflow.list(), "categories": CATEGORIES, "terms": TERMS}
        if op == "advisory.get":
            return workflow.view(workflow.get(d["id"]))
        if op == "advisory.related":
            case = workflow.get(d["id"])
            topic_map = TOPICS[case["category"]]
            topics = (case.get("intake") or {}).get("topics") or list(topic_map)
            phrases = [topic_map[code][1] for code in topics if code in topic_map]
            terms = list(dict.fromkeys(term for phrase in phrases for term in phrase.split() if len(term) >= 2))
            query = " ".join(terms)
            if d.get("drive") is True:
                return {"query": query, **self.drive.query({"archive": True, "query": query})}
            local = self.archive.find({"query": query})["records"]
            return {"query": query, "records": [row for row in local if row["id"] != case["id"]][:8]}
        if op == "advisory.configure":
            return workflow.configure(d.get("oc"))
        if op == "advisory.browser":
            site = d.get("site")
            url = official_link(d.get("url", ""))[0] if site == "document" else RESEARCH_SITES.get(site)
            if not url:
                raise ValueError("지원하는 공식 사이트를 선택해 주세요.")
            request_id = secrets.token_hex(16)
            with self.lock:
                now_mono = time.monotonic()
                self.research_requests = {
                    key: req for key, req in self.research_requests.items()
                    if req["deadline"] > now_mono
                }
                if len(self.research_requests) >= 12:
                    raise ValueError("전용 브라우저 요청이 몰렸습니다. 잠시 후 다시 시도해 주세요.")
                self.research_requests[request_id] = {
                    "url": url, "deadline": now_mono + 10, "status": "queued",
                }
            return {"id": request_id, "url": url}
        if op == "advisory.browser_status":
            with self.lock:
                request = self.research_requests.get(d.get("id"))
                status = request["status"] if request and request["deadline"] > time.monotonic() else "expired"
            return {"status": status}
        if op in ("advisory.run", "advisory.intake.run"):
            if not ai.find_codex():
                raise ValueError("Codex CLI를 설치하고 로그인해 주세요.")
            reserve = workflow.reserve_intake if op == "advisory.intake.run" else workflow.reserve
            case, payload, mode = reserve(d)
            started = workflow.view(case)
            with self.lock:
                self.busy += 1
            worker = threading.Thread(target=self._run_advisory, args=(case, payload, mode), daemon=True)
            try:
                worker.start()
            except RuntimeError:
                with self.lock:
                    self.busy -= 1
                workflow.fail(case["id"])
                raise ValueError("자문 작업을 시작하지 못했습니다. 다시 시도해 주세요.") from None
            return started
        operations = {
            "advisory.save": workflow.save_case, "advisory.example": workflow.example,
            "advisory.search": workflow.search, "advisory.fetch": workflow.fetch,
            "advisory.lbox_case": workflow.lbox_case,
            "advisory.counter": workflow.record_counter_search,
            "advisory.attach": workflow.attach, "advisory.remove": workflow.remove,
            "advisory.preview": workflow.preview, "advisory.edit": workflow.edit,
            "advisory.approve": workflow.approve, "advisory.export": workflow.export,
            "advisory.intake.preview": workflow.intake_preview,
            "advisory.research.confirm": workflow.approve_research,
            "advisory.example.read": workflow.read_example,
            "advisory.examples.preview": workflow.examples_preview,
            "advisory.examples.commit": workflow.examples_commit,
            "advisory.examples.case": workflow.case_examples,
            "advisory.guidance.list": lambda _: workflow.guidance_list(),
            "advisory.guidance.preview": workflow.guidance_preview,
            "advisory.guidance.propose": workflow.guidance_propose,
            "advisory.guidance.eval_preview": workflow.guidance_eval_preview,
            "advisory.guidance.evaluate": workflow.guidance_evaluate,
            "advisory.guidance.score": workflow.guidance_score,
            "advisory.guidance.activate": workflow.guidance_activate,
        }
        if op not in operations:
            raise ValueError("지원하지 않는 노무자문 작업입니다.")
        return operations[op](d)

    def dispatch(self, op, d):
        if op.startswith("advisory."):
            return self.advisory_request(op, d)
        s = self.store
        if op == "state":
            return self.state(d.get("thread"), d.get("inbox"))
        if op == "inbox.brief":
            return self.inbox_workbench.generate(force=d.get("force") is True)
        if op in ("chat.new", "chat.open"):
            return {"thread": self.store.chat_select(d.get("thread"), create=op == "chat.new")}
        if op == "chat.delete":
            return self.delete_chat(d)
        if op == "chat.export":
            thread = d.get("thread")
            if not thread:
                with s.db() as db:
                    thread = s.current_chat(db)
            return self.export_chat(thread)
        if op == "onboarding.done":
            s.set("onboarding_done", True)
            return {}
        if op in ("native.auth_changed", "codex.check"):
            self.dashboard.recheck_auth()
            return {}
        if op == "news.refresh":
            self.dashboard.refresh_news(force=True)
            return {}
        personal = {
            "feedback.draft": self.feedback.draft,
            "feedback.save": lambda: self.feedback.save(d),
            "feedback.prepare": lambda: self.feedback.save(d, prepare=True),
            "feedback.submit": lambda: self.feedback.submit(d),
            "personal.preview": lambda: self.personalize.preview(d.get("changes")),
            "personal.apply": lambda: self.personalize.apply(d),
            "personal.history": self.personalize.history,
            "personal.undo": lambda: self.personalize.undo(d.get("id")),
            "google.start": lambda: self.google.start(d),
            "google.progress": lambda: self.google.progress(d.get("flow")),
            "google.check": lambda: self.google.check(d.get("feature"), self.calendar.calendars),
            "google.disconnect": lambda: self.google.disconnect(d.get("feature")) or {},
            "calendar.calendars": self.calendar.calendars,
            "calendar.configure": lambda: self.calendar.configure(d),
            "calendar.sync": self.calendar.sync,
            "calendar.submit": lambda: self.calendar.submit(d),
            "calendar.focus.hours": lambda: self.calendar.work_settings(d),
            "calendar.focus.slots": lambda: self.calendar.focus_slots(d),
            "calendar.focus.book": lambda: self.calendar.focus_book(d),
            "newsletter.pages": lambda: self.newsletter.options(str(d.get("query", ""))[:180]),
            "newsletter.save": lambda: self.newsletter.configure(d),
            "newsletter.refresh": lambda: self.newsletter.refresh(force=True),
            "legal.watch": lambda: self.legal_watch.configure(d),
            "legal.watch.refresh": lambda: self.legal_watch.refresh(force=True),
            "memo.list": self.memos.view,
            "memo.photo": lambda: self.memos.photo(d.get("id")),
            "memo.setup": lambda: self.memos.setup(d),
            "memo.sync": self.memos.sync,
            "desk.view": self.desk.view,
            "desk.rules": lambda: self.desk.configure(d),
            "desk.decide": lambda: self.desk.decide(d),
            "desk.track": lambda: self.desk.track(d),
            "desk.followup": lambda: self.desk.followup(d),
            "desk.links": lambda: self.desk.links(d.get("case")),
            "desk.link": lambda: self.desk.case_link(d),
            "desk.chat_source": lambda: self.desk.chat_source(d.get("id")),
            "drive.search": lambda: self.drive.query(d),
            "drive.read": lambda: self.drive.read(d),
            "drive.local": lambda: self.drive.local_read(d),
            "drive.draft": lambda: self.drive.draft(d),
            "drive.save": lambda: self.drive.save(d),
            "archive.find": lambda: self.archive.find(d),
            "archive.get": lambda: self.archive.get(d.get("id")),
            "archive.profile": lambda: self.archive.save_profile(d),
            "archive.note": lambda: self.archive.note(d),
            "archive.define": lambda: self.archive.define(d),
            "archive.export": lambda: self.archive.export(d),
            "archive.chunk": lambda: self.archive.import_chunk(d),
            "archive.chunk.cancel": lambda: self.archive.cancel_chunk(d.get("token")),
            "archive.import": lambda: self.archive.import_data(d),
            "archive.document.import": lambda: self.archive.document_import(d),
            "archive.document.text": lambda: self.archive.document_text(d),
            "archive.document.original": lambda: archive_file_response(self.archive.original(d.get("id"))),
            "archive.markdown": lambda: archive_file_response(self.archive.markdown(d)),
            "archive.drive.search": lambda: self.drive.query({**d, "archive": True}),
            "archive.drive.picked": lambda: self.drive.archive_picked(d.get("flow")),
            "archive.drive.import": lambda: self.archive_drive_import(d),
            "archive.drive.upload": lambda: self.archive_drive_upload(d),
        }
        if op in personal:
            return personal[op]()
        if op == "memo.update":
            return self.memos.change(d)
        if op == "memo.delete":
            return self.memos.change(d, delete=True)
        if op == "task.save":
            return self.calendar.task_change(d)
        if op == "task.delete":
            return self.calendar.task_change(d, delete=True)
        elif op == "chat":
            return self.chat(d)
        elif op == "settings":
            for k in ("browser", "theme", "motion", "pet_visible", "inbox_auto_brief", "hotkey", "search_folder", "file_contents", "engine"):
                if k not in d:
                    continue
                v = d[k]
                if k == "search_folder":
                    v = search_files.configure(str(v))
                elif k == "file_contents":
                    v = bool(v)
                elif k in ("motion", "pet_visible", "inbox_auto_brief"):
                    if not isinstance(v, bool):
                        raise ValueError("화면 표시 설정을 확인해 주세요.")
                elif (
                    v
                    not in {
                        "browser": ["edge", "chrome"],
                        "theme": THEMES,
                        "hotkey": HOTKEYS,
                        "engine": ["Codex", "Claude"],
                    }[k]
                ):
                    raise ValueError("설정 값을 확인해 주세요.")
                s.set(k, v)
        elif op == "search":
            return search_files.search(
                s.settings().get("search_folder", ""),
                str(d["q"]),
                s.settings().get("file_contents", False),
            )
        elif op == "file.open":
            file = search_files.allowed(
                s.settings().get("search_folder", ""), d["path"]
            )
            os.startfile(str(file))
        elif op == "connection.save":
            return self.conn.setup(d)
        elif op == "connection.gmail_progress":
            return self.conn.gmail_progress(d.get("flow"))
        elif op == "connection.disconnect":
            self.conn.disconnect(d["service"])
        elif op == "notion.pages":
            return self.conn.notion_pages(str(d.get("token", "")), str(d.get("query", "")), str(d.get("ref", "")))
        elif op == "notion.authenticate":
            return self.conn.notion_authenticate(str(d.get("token", "")))
        elif op == "connection.sync":
            return self.conn.sync(d["service"])
        elif op == "item.get":
            with s.db() as c:
                row = c.execute("SELECT * FROM inbox WHERE id=?", (d["id"],)).fetchone()
            return dict(row) if row else {}
        elif op == "item.summary":
            return self.conn.summarize(d["id"], s.settings().get("engine", "Codex"))
        elif op == "tool.analyze":
            item = inventory.stage(s, d)
            token = secrets.token_hex(16)
            if len(self.pending) > 30:
                self.pending.pop(next(iter(self.pending)))
            self.pending[token] = item
            return {
                k: v
                for k, v in {**item, "token": token}.items()
                if k not in ("instructions", "archive")
            }
        elif op == "tool.review":
            item = self.pending.get(d["token"])
            if not item:
                raise ValueError("도구를 다시 가져와 주세요.")
            item["analysis"] = ai.ask(
                "다음 도구 정의를 실행하지 말고 한국어로 용도, 필요한 자료, 호출 예시를 세 줄로 설명한다.\n"
                + item["instructions"],
                s.folder,
            )
            item["ai_reviewed"] = True
            return {
                k: v
                for k, v in {**item, "token": d["token"]}.items()
                if k not in ("instructions", "archive")
            }
        elif op == "tool.preview":
            item = self.pending.get(d["token"])
            if not item:
                raise ValueError("도구를 다시 분석해 주세요.")
            return {
                "answer": ai.ask(
                    "이 지침을 예시 자료에만 적용해 결과를 보여 줘.\n지침:\n"
                    + item["instructions"]
                    + "\n예시: 김 대리가 금요일 오후 3시까지 견적서 회신을 부탁했다.",
                    s.folder,
                )
            }
        elif op == "tool.apply":
            item = self.pending.get(d["token"])
            if not item:
                raise ValueError("도구를 다시 분석해 주세요.")
            inventory.apply_tool(s, item)
            self.pending.pop(d["token"], None)
        elif op == "tool.toggle":
            with s.db() as c:
                c.execute(
                    "UPDATE tools SET enabled=? WHERE id=?",
                    (int(bool(d["enabled"])), d["id"]),
                )
        elif op == "tool.options":
            with s.db() as c:
                if not c.execute(
                    "SELECT 1 FROM tools WHERE id=?", (d["id"],)
                ).fetchone():
                    raise ValueError("도구를 찾을 수 없습니다.")
                c.execute(
                    "INSERT OR REPLACE INTO tool_options VALUES(?,?,?,?)",
                    (
                        d["id"],
                        int(bool(d.get("pet"))),
                        int(bool(d.get("scheduled"))),
                        int(bool(d.get("inbox"))),
                    ),
                )
        elif op == "tool.rollback":
            with s.db() as c:
                old = c.execute(
                    "SELECT digest,payload FROM tool_history WHERE tool_id=? ORDER BY rowid DESC LIMIT 1",
                    (d["id"],),
                ).fetchone()
                if not old:
                    raise ValueError("이전 버전이 없습니다.")
                v = json.loads(old["payload"])
                c.execute(
                    "UPDATE tools SET name=?,kind=?,instructions=?,analysis=?,enabled=?,digest=?,origin=?,added=? WHERE id=?",
                    tuple(
                        v[k]
                        for k in (
                            "name",
                            "kind",
                            "instructions",
                            "analysis",
                            "enabled",
                            "digest",
                            "origin",
                            "added",
                            "id",
                        )
                    ),
                )
                c.execute(
                    "DELETE FROM tool_history WHERE tool_id=? AND digest=?",
                    (d["id"], old["digest"]),
                )
        elif op == "update.check":
            return self.check_update()
        elif op == "update.apply":
            return self.apply_update()
        elif op == "desktop":
            if d.get("action") not in (
                "popup",
                "choose-folder",
                "codex-login",
                "install-codex",
                "backup",
                "restore",
            ):
                raise ValueError("알 수 없는 데스크톱 명령입니다.")
            command = {"action": d["action"]}
            if command["action"] == "popup" and d.get("page") == "settings":
                command["page"] = "settings"
            self.petter.put(command)
        elif op == "native.popup_browser":
            return {"browser": s.settings().get("browser")}
        elif op == "native.hotkey":
            if d.get("choice") == s.settings().get("hotkey", HOTKEYS[0]):
                self.hotkey_status = {k: d.get(k) for k in ("choice", "registered", "has_active")}
            return {}
        elif op == "native.desk_ack":
            self.legal_watch.ack(d.get("laws"))
            return self.desk.ack(d)
        elif op == "native.poll":
            try:
                cmd = self.petter.get_nowait()
            except queue.Empty:
                with self.lock:
                    cmd = {}
                    for key, request in self.research_requests.items():
                        if request["status"] == "queued" and request["deadline"] > time.monotonic():
                            request["status"] = "launching"
                            cmd = {"action": "research-browser", "id": key, "url": request["url"]}
                            break
            settings = s.settings()
            with s.db() as c:
                notes = [
                    dict(r)
                    for r in c.execute("""SELECT r.rowid id,t.name FROM tool_runs r JOIN tools t ON t.id=r.tool_id
                    WHERE NOT r.delivered AND t.enabled ORDER BY r.rowid LIMIT 20""")
                ]
            return {
                "command": cmd,
                "alerts": s.alerts(),
                "daily": self.daily_reminder(settings),
                "desk_notices": {**self.desk.notices(), "laws": self.legal_watch.alerts()},
                "notes": notes,
                "shortcuts": [
                    t for t in s.listing("tools") if t["enabled"] and t["pet"]
                ],
                "browser": settings.get("browser", "edge"),
                "theme": settings.get("theme", DEFAULT_THEME),
                "pet_visible": settings.get("pet_visible", True),
                "hotkey": settings.get("hotkey", HOTKEYS[0]),
            }
        elif op == "native.research_result":
            with self.lock:
                request = self.research_requests.get(d.get("id"))
                if request and request["status"] == "launching":
                    request["status"] = "opened" if d.get("opened") is True else "failed"
        elif op == "native.ack":
            s.ack_alerts(d.get("alerts", []))
            if d.get("daily") == seoul_now().date().isoformat():
                s.set("daily_reminded", d["daily"])
            with s.db() as c:
                c.executemany(
                    "UPDATE tool_runs SET delivered=1 WHERE rowid=?",
                    [(i,) for i in d.get("notes", [])],
                )
        elif op == "native.navigate":
            self.navigation = {
                "page": d.get("page", "home"),
                "nonce": secrets.token_hex(8),
            }
        elif op == "native.backup":
            with s.db() as c, closing(sqlite3.connect(d["path"])) as out:
                c.backup(out)
        elif op == "native.backup_preview":
            with closing(sqlite3.connect(Path(d["path"]).resolve().as_uri() + "?mode=ro", uri=True)) as restored:
                return backup_contents(restored)[0]
        elif op == "native.restore":
            with self.lock:
                if self.busy > 1:
                    raise ValueError("진행 중인 작업이 끝나면 백업을 복원해 주세요.")
                with closing(sqlite3.connect(Path(d["path"]).resolve().as_uri() + "?mode=ro", uri=True)) as restored, s.db() as target:
                    _, unreadable = backup_contents(restored)
                    restored.backup(target)
                    for table, identifiers in unreadable.items():
                        if identifiers:
                            target.executemany(f"DELETE FROM {table} WHERE id=?", [(i,) for i in identifiers])
                    tables = {row[0] for row in target.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    if "advisory_history" in tables:
                        target.execute("DELETE FROM advisory_history WHERE id NOT IN (SELECT id FROM advisory_cases)")
                    if "personal_memo_revisions" in tables:
                        unreadable_memos = []
                        for record in target.execute("SELECT memo,payload FROM personal_memo_revisions"):
                            try:
                                protect(record["payload"], True)
                            except ValueError:
                                unreadable_memos.append((record["memo"],))
                        if unreadable_memos:
                            target.executemany("DELETE FROM personal_memo_revisions WHERE memo=?", unreadable_memos)
                            target.executemany("DELETE FROM personal_memo_map WHERE id=?", unreadable_memos)
                    target.execute("DELETE FROM settings WHERE k GLOB 'cursor_*' OR k GLOB 'sync_*'")
                s.load_schema()
                s.set("search_folder", "")
                s.set("onboarding_done", True)
                self.advisory.load_schema()
                self.calendar.load_schema()
                self.memos.load_schema()
                self.archive.load_schema()
                self.desk.load_schema()
                self.personalize.load_schema()
                self.inbox_workbench.load_schema()
        else:
            raise ValueError("지원하지 않는 요청입니다.")
        return {"ok": True}

    def daily_reminder(self, settings):
        current = seoul_now()
        day = current.date().isoformat()
        if (current.hour, current.minute) < (8, 30) or settings.get("daily_reminded") == day:
            return {}
        upcoming = (current.date() + timedelta(days=7)).isoformat()
        tasks = [t for t in self.store.tasks() if t["status"] != "done" and t["due"] and t["due"][:10] <= upcoming]
        meetings = [r for r in self.calendar.view()["events"] if r["start"][:10] == day]
        if not tasks and not meetings:
            return {}
        return {"day": day, "text": f"오늘 일정 {len(meetings)}건 · 7일 이내 마감과 지연 업무 {len(tasks)}건\n"
                + "\n".join([t["title"] for t in tasks[:2]] + [r["title"] for r in meetings[:1]])}


def run():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--ready", required=True)
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--no-background", action="store_true")
    args = ap.parse_args()
    app = App(args.data)
    token = os.environ["SUPPORTER_TOKEN"]
    native = os.environ.get("SUPPORTER_NATIVE") or secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body, typ="application/json; charset=utf-8"):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", typ)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            )
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def host_ok(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def do_GET(self):
            if not self.host_ok():
                return self.reply(403, {})
            u = urlparse(self.path)
            if u.path == "/oauth/callback":
                qs = parse_qs(u.query)
                try:
                    app.conn.callback(qs.get("state", [""])[0], qs.get("code", [""])[0])
                    msg = "Gmail 연결 완료. 비서 창으로 돌아가세요."
                except ValueError as e:
                    msg = str(e)
                return self.reply(200, msg.encode(), "text/plain; charset=utf-8")
            if u.path == "/oauth/workspace":
                qs = parse_qs(u.query)
                try:
                    app.google.callback(qs.get("state", [""])[0], qs.get("code", [""])[0],
                                        error=qs.get("error", [""])[0], picked=qs.get("picked_file_ids", [""])[0])
                    message = "Google 연결을 완료했습니다. 하루 비서에서 연결을 확인하세요."
                except ValueError as exc:
                    message = str(exc)
                return self.reply(200, message.encode(), "text/plain; charset=utf-8")
            assets = {
                "/": "index.html",
                "/app.js": "app.js",
                "/advisory.js": "advisory.js",
                "/advisory-library.js": "advisory-library.js",
                "/dashboard.js": "dashboard.js",
                "/personal.js": "personal.js",
                "/overview.js": "overview.js",
                "/work-desk.js": "work-desk.js",
                "/personalize.js": "personalize.js",
                "/haru-digest.gs": "haru-digest.gs",
                "/haru-digest-manifest.json": "haru-digest-manifest.json",
                "/haru.png": "haru.png",
                "/haru-face.png": "haru-face.png",
                "/app.css": "app.css",
                "/themes.css": "themes.css",
                "/layout.css": "layout.css",
                "/icon.svg": "icon.svg",
            }
            if u.path not in assets:
                return self.reply(404, {})
            p = HERE / "web" / assets[u.path]
            self.reply(
                200,
                p.read_bytes(),
                (mimetypes.guess_type(str(p))[0] or "text/plain") + "; charset=utf-8",
            )

        def do_POST(self):
            is_native = hmac.compare_digest(self.headers.get("X-Native", ""), native)
            if (
                not self.host_ok()
                or self.path != "/api"
                or not hmac.compare_digest(
                    self.headers.get("Authorization", ""), "Bearer " + token
                )
            ):
                return self.reply(403, {})
            origin = self.headers.get("Origin")
            if origin and origin != f"http://127.0.0.1:{self.server.server_port}":
                return self.reply(403, {})
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n < 1_700_000:
                    return self.reply(413, {})
                d = json.loads(self.rfile.read(n))
                op = d.pop("op")
                if op.startswith("native.") and not is_native:
                    return self.reply(403, {})
                counted = op not in ("state", "native.poll", "native.ack", "native.popup_browser")
                if counted:
                    with app.lock:
                        if (app.ready_update or {}).get("state") == "applying":
                            return self.reply(
                                409,
                                {
                                    "error": "업데이트를 적용하고 있습니다. 잠시 후 다시 열어 주세요."
                                },
                            )
                        app.busy += 1
                try:
                    out = app.dispatch(op, d)
                finally:
                    if counted:
                        with app.lock:
                            app.busy -= 1
                self.reply(200, out)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return
            except (ValueError, KeyError, TypeError) as e:
                self.reply(400, {"error": str(e)[:400]})
            except Exception as e:
                print("Request failed:", type(e).__name__, file=sys.stderr, flush=True)
                self.reply(
                    500,
                    {
                        "error": "작업을 완료하지 못했습니다. 연결 상태와 입력을 확인해 주세요."
                    },
                )

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    app.conn.port = server.server_port
    app.google.port = server.server_port
    ready = Path(args.ready)
    tmp = ready.with_suffix(".tmp")
    tmp.write_text(str(server.server_port))
    os.replace(tmp, ready)
    if not args.no_background:
        threading.Thread(target=app.background, daemon=True).start()
        threading.Thread(target=app.dashboard.run, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    run()
