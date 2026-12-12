"""Regression checks for personal data, confirmed writes, and encrypted moves."""

import base64
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.parser import BytesParser
from io import BytesIO
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from connections import ServiceError
from google_workspace import CALENDAR, TOKEN, GoogleRequestError, google_request_error
from main import App, run
from portable_crypto import seal, unseal


class GoogleFixture:
    def __init__(self):
        self.events = {}
        self.files = {}
        self.counter = 0
        self.lost_ack = False

    def identity(self, feature):
        return "test-user", "test-project"

    def status(self):
        return {f: {"email": "test@example.test"} for f in ("calendar", "memo", "drive", "drive_write")}

    def call(self, feature, url, *, method="GET", params=None, body=None, **d):
        if feature == "calendar":
            if url.endswith("/acl"):
                return {"items": [{"role": "owner"}]}
            if url.endswith("/calendarList"):
                return {"items": [{"id": key, "summary": key, "accessRole": "owner"}
                                  for key in ("primary", "deadlines")]}
            item = url.rsplit("/", 1)[-1]
            if url.endswith("/events"):
                if method == "GET":
                    return {"items": [r for r in self.events.values() if r["calendar"] in url]}
                if body["id"] in self.events:
                    raise ServiceError(409)
                self.events[body["id"]] = {**body, "etag": "initial", "calendar": url.split("/")[-2]}
                if self.lost_ack:
                    self.lost_ack = False
                    raise ValueError("응답 유실")
                return self.events[body["id"]]
            if method == "PATCH":
                self.events[item].update(body)
            if method == "DELETE":
                self.events.pop(item, None)
                return {}
            return self.events[item]
        if feature == "memo":
            if url.endswith("/generateIds"):
                self.counter += 1
                return {"ids": [f"file-{self.counter}"]}
            if url.endswith("/files"):
                if method == "GET":
                    return {"files": [{"id": ident, "appProperties": row[0]["appProperties"]}
                                      for ident, row in self.files.items()]}
                msg = BytesParser(policy=policy.default).parsebytes(
                    b"Content-Type: " + d["content_type"].encode() + b"\r\n\r\n" + body)
                meta, data = [section.get_payload(decode=True) for section in msg.iter_parts()]
                meta = json.loads(meta)
                if "id" not in meta:
                    self.counter += 1
                ident = meta.get("id", f"file-{self.counter}")
                if ident in self.files:
                    raise ServiceError(409)
                self.files[ident] = meta, data
                return {"id": ident}
            return self.files[url.rsplit("/", 1)[-1]][1]
        if feature == "drive":
            if url.endswith("/files"):
                return {"files": [{"id": "document", "name": "직원 교육.md", "parents": [], "mimeType": "text/markdown"}]}
            if params.get("alt") == "media":
                return "# 교육\n내용 예시".encode()
            return {"id": "document", "name": "직원 교육.md", "mimeType": "text/markdown"}
        if feature == "drive_write":
            if d.get("location"):
                self.upload_metadata = body
                return "https://www.googleapis.com/upload/drive/v3/files?upload_id=test-session"
            if method == "PUT":
                self.counter += 1
                ident = f"file-{self.counter}"
                self.files[ident] = self.upload_metadata, body
                return {"id": ident}
            if method == "GET":
                query = params["q"]
                return {"files": [{"id": ident} for ident, (meta, _) in self.files.items()
                                  if any(value in query for value in meta.get("appProperties", {}).values())]}
            if isinstance(body, dict):
                metadata, content = body, b""
            else:
                message = BytesParser(policy=policy.default).parsebytes(
                    b"Content-Type: " + d["content_type"].encode() + b"\r\n\r\n" + body)
                metadata, content = [part.get_payload(decode=True) for part in message.iter_parts()]
                metadata = json.loads(metadata)
            self.counter += 1
            ident = f"file-{self.counter}"
            self.files[ident] = metadata, content
            return {"id": ident}
        raise AssertionError((feature, url))


@unittest.skipUnless(sys.platform == "win32", "Windows DPAPI and CNG")
class PersonalWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.app = App(self.root / "first")
        self.google = GoogleFixture()
        self.app.calendar.google = self.google
        self.app.memos.google = self.google
        self.app.drive.google = self.google

    def test_confirmed_calendar_retry_and_private_deadline(self):
        calendar = self.app.calendar
        calendar.configure({"calendar": "primary", "deadlines": "deadlines"})
        request = {"request_id": "unique-request-1", "items": [
            {"kind": "meeting", "title": "회의", "start": "2030-01-01", "all_day": True},
            {"kind": "deadline", "title": "고객사 내부 사안", "start": "2030-01-02", "mobile_label": "검토 마감"}]}
        with self.assertRaises(ValueError):
            calendar.submit(request)
        request["confirmed"] = True
        self.assertTrue(calendar.submit(request)["queued"])
        calendar.submit(request)
        self.assertEqual(len(self.app.store.tasks()), 1)
        self.google.lost_ack = True
        calendar.sync()
        with self.app.store.db() as db:
            db.execute("UPDATE calendar_changes SET retry_at=0")
        calendar.sync()
        self.assertEqual(len(self.google.events), 2)
        self.assertIn({"date": "2030-01-02"}, [e["end"] for e in self.google.events.values()])
        self.assertEqual({r["summary"] for r in self.google.events.values()}, {"회의", "검토 마감"})
        task = self.app.store.tasks()[0]
        calendar.task_change({**task, "status": "done"})
        calendar.sync()
        self.assertTrue(any(e["summary"].startswith("[하루비서 완료]") for e in self.google.events.values()))
        calendar.task_change({**task, "status": "open"})
        calendar.sync()
        self.assertEqual(len(self.google.events), 2)

    def test_http_calendar_list_sends_a_complete_json_array(self):
        def fetch(port):
            request = Request(f"http://127.0.0.1:{port}/api", b'{"op":"calendar.calendars"}',
                              {"Authorization": "Bearer test-handler-token", "Content-Type": "application/json"})
            with urlopen(request, timeout=5) as response:
                raw = response.read()
                self.assertEqual(int(response.headers["Content-Length"]), len(raw))
                self.assertEqual(response.status, 200)
            return json.loads(raw)

        class TestServer(ThreadingHTTPServer):
            def serve_forever(server):
                with server, ThreadPoolExecutor(max_workers=1) as executor:
                    server.timeout = 5
                    result = executor.submit(fetch, server.server_port)
                    server.handle_request()
                    rows = result.result(timeout=6)
                    self.assertEqual([row["id"] for row in rows], ["primary", "deadlines"])

        args = ["main.py", "--data", str(self.root / "first"),
                "--ready", str(self.root / "http-ready"), "--no-background"]
        with (patch("main.App", return_value=self.app), patch("main.ThreadingHTTPServer", TestServer),
              patch.object(sys, "argv", args), patch.dict("os.environ", {"SUPPORTER_TOKEN": "test-handler-token"})):
            run()

    def test_calendar_connection_checks_the_service_and_reuses_saved_credentials(self):
        google = self.app.google
        self.app.calendar.google = google
        client = "personal-test.apps.googleusercontent.com"
        saved = {"client_id": client, "client_secret": "test-local-value",
                 "refresh_token": "test-saved-token", "sub": "test-user", "email": "test@example.invalid"}
        self.app.conn.vault.update(workspace_google={"calendar": saved})
        api_url = CALENDAR + "/users/me/calendarList"
        denied = google_request_error(api_url, 403, json.dumps({"error": {"details": [
            {"reason": "SERVICE_DISABLED",
             "metadata": {"service": "calendar-json.googleapis.com", "consumer": "projects/12345",
                          "activationUrl": "https://invalid.example/redirect"}}]}}).encode())
        with patch.object(google, "call", side_effect=denied):
            status = self.app.dispatch("google.check", {"feature": "calendar"})
        self.assertEqual(status["state"], "api_disabled")
        self.assertTrue(status["setup_url"].endswith("calendar-json.googleapis.com?project=12345"))
        self.assertEqual(google.accounts()["calendar"], saved)
        with patch.object(google, "exchange", side_effect=google_request_error(TOKEN, 400, b'{"error":"invalid_grant"}')):
            self.assertEqual(google.check("calendar", self.app.calendar.calendars)["state"], "reauthorize")
        self.assertEqual(google.accounts()["calendar"], saved)
        flow = google.start({"feature": "calendar", "use_saved": True})
        params = parse_qs(urlsplit(flow["url"]).query)
        self.assertEqual(params["client_id"], [client])
        self.assertEqual(params["login_hint"], [saved["email"]])
        self.assertNotIn(saved["client_secret"], flow["url"])
        self.assertEqual(google.flows[flow["flow"]]["client_secret"], saved["client_secret"])
        with patch.dict("os.environ", {"SUPPORTER_GOOGLE_CLIENT_ID": "managed-test.apps.googleusercontent.com",
                                       "SUPPORTER_GOOGLE_CLIENT_SECRET": "test-managed-value"}):
            self.assertTrue(self.app.state()["google_managed"])
            managed = google.start({"feature": "calendar", "managed": True})
            self.assertEqual(parse_qs(urlsplit(managed["url"]).query)["client_id"],
                             ["managed-test.apps.googleusercontent.com"])
            self.assertNotIn("test-managed-value", managed["url"])
        google.tokens["calendar"] = ("expired-early", float("inf"))
        with (patch.object(google, "exchange", return_value={"access_token":"fresh","expires_in":3600}) as refresh,
              patch("google_workspace.request", side_effect=[
                  GoogleRequestError(401, "reauthorize", "invalid access token"),
                  {"items":[{"id":"primary","accessRole":"owner","primary":True}]}]) as request):
            result = self.app.dispatch("google.check", {"feature": "calendar"})
        self.assertEqual(result["calendars"][0]["id"], "primary")
        self.assertEqual([call.kwargs["token"] for call in request.call_args_list], ["expired-early", "fresh"])
        refresh.assert_called_once()

    def test_personal_memo_pair_offline_edit_and_ciphertext(self):
        first = self.app.memos
        second = App(self.root / "second").memos
        second.google = self.google
        key = first.setup({"confirm": True})["key"]
        first.change({"body": "개인 원문"})
        first.sync()
        second.setup({"confirm": True, "key": key})
        second.sync()
        self.assertEqual(second.view()["notes"][0]["body"], "개인 원문")
        for app, body in ((first, "첫째 수정"), (second, "둘째 수정")):
            row = app.view()["notes"][0]
            app.change({"id": row["message_id"], "body": body})
        first.sync()
        second.sync()
        first.sync()
        note = first.view()["notes"][0]
        self.assertEqual({r["body"] for r in note["conflicts"]}, {"첫째 수정", "둘째 수정"})
        first.change({"id": note["message_id"], "body": "확정한 메모", "heads": note["heads"]})
        first.sync()
        second.sync()
        self.assertEqual(second.view()["notes"][0]["body"], "확정한 메모")
        self.assertFalse(any("개인 원문".encode() in framed for _, framed in self.google.files.values()))
        note = first.view()["notes"][0]
        first.change({"id": note["message_id"]}, delete=True)
        first.sync()
        second.sync()
        self.assertEqual(second.view()["notes"], [])

    def test_advisory_history_fields_and_portable_move(self):
        workflow = self.app.advisory
        category = next(iter(__import__("advisory").CATEGORIES))
        case = workflow.save_case({"category": category, "workflow": True, "client": "가나다식품",
                                   "question": "가나다식품 수당 문의", "facts": "지급 내역", "inquiry_on": "2026-12-01"})
        self.assertNotIn("가나다식품", case["question"])
        case.update(status="approved", approved_at="2026-12-04", draft={"claims": [{"analysis": "승인 답변"}]})
        approved = workflow._write(case, "collecting")
        archive = self.app.archive
        archive.define({"kind": "fields", "name": "사업부", "type": "select", "options": "생산, 총무"})
        field = archive.get(case["id"])["fields"][0]["id"]
        archive.save_profile({"id": case["id"], "client": "가나다식품", "inquiry_on": "2026-12-01",
                              "issues": "수당, 근로시간", "properties": {field: "생산"}})
        workflow.save_case({"id": case["id"], "revision": approved["revision"], "category": category,
                            "workflow": True, "question": "새 질의"})
        detail = archive.get(case["id"])
        self.assertTrue(any(r["answer"] == "승인 답변" for r in detail["history"]))
        self.assertEqual(archive.find({"field": field, "value": "생산"})["total"], 1)
        password = "portable test password"
        blob = archive.export({"password": password})["content"]
        other = App(self.root / "newpc").archive
        token = other.import_chunk({"offset": 0, "content": blob})["token"]
        self.assertEqual(other.import_data({"token": token, "confirmed": True, "password": password})["cases"], 1)
        self.assertEqual(other.get(case["id"])["client"], "가나다식품")

    def test_drive_output_and_lbox_exact_reference(self):
        drive = self.app.drive
        self.assertEqual(drive.query({"query": "교육"})["files"][0]["id"], "document")
        staged = drive.read({"id": "document"})
        with self.assertRaises(ValueError):
            drive.draft({"token": staged["token"]})
        result = {"title": "교육계획", "sections": [{"heading": "일정", "paragraphs": ["준비"],
                                                       "tables": [[["시간", "내용"], ["오전", "교육"]]]}]}
        with patch("personal_drive.ai.ask", return_value=json.dumps(result)) as ask:
            drafted = drive.draft({"token": staged["token"], "confirmed": True,
                                   "excerpt": staged["excerpt"], "brief": "비슷한 양식으로 계획서 작성"})
            self.assertTrue(ask.call_args.kwargs["isolated"])
        raw = base64.b64decode(drive.save({"token": drafted["token"]})["content"])
        with ZipFile(BytesIO(raw)) as archive:
            self.assertIn(b"<w:tbl>", archive.read("word/document.xml"))
        workflow = self.app.advisory
        category = next(iter(__import__("advisory").CATEGORIES))
        case = workflow.save_case({"category": category, "workflow": True, "question": "근거 조회"})
        with patch("advisory.LawGoKr.search", return_value=[
            {"reference_number": "2023다 12345"}, {"reference_number": "2023다123456"}]):
            rows = workflow.lbox_case({"id": case["id"], "revision": case["revision"], "number": "2023다12345"})
        self.assertEqual(len(rows["rows"]), 1)

    def test_cng_rejects_changed_ciphertext(self):
        key = b"k" * 32
        data = seal(key, b"private data", b"memo")
        self.assertEqual(unseal(key, data, b"memo"), b"private data")
        with self.assertRaises(ValueError):
            unseal(key, data[:-1] + bytes([data[-1] ^ 1]), b"memo")

    def test_archive_original_markdown_drive_and_portable_round_trip(self):
        dispatch = self.app.dispatch
        original = "# 연차유급휴가\n\n회신은 다음 주에 진행합니다.\n".encode()
        token = None
        for offset in range(0, len(original), 18):
            token = dispatch("archive.chunk", {"token": token, "offset": offset,
                              "content": base64.b64encode(original[offset:offset + 18]).decode()})["token"]
        with self.assertRaises(ValueError):
            dispatch("archive.document.import", {"token": token, "filename": "기존 자문.md"})
        document = dispatch("archive.document.import", {"token": token, "filename": "기존 자문.md", "confirmed": True})
        ident = document["id"]
        with self.app.store.db() as db:
            self.assertNotIn("연차유급휴가".encode(), db.execute("SELECT payload FROM advisory_documents").fetchone()[0])
            self.assertNotEqual(db.execute("SELECT original FROM advisory_documents").fetchone()[0], original)
        self.assertEqual(base64.b64decode(dispatch("archive.document.original", {"id": ident})["content"]), original)
        self.assertEqual(dispatch("archive.find", {"query": "회신은 다음 주에"})["records"][0]["id"], ident)
        rendered = base64.b64decode(dispatch("archive.markdown", {"filters": {"query": "연차유급"}})["content"])
        self.assertIn("회신은 다음 주에".encode(), rendered)
        with self.assertRaises(ValueError):
            dispatch("archive.drive.upload", {"id": ident, "format": "original"})
        upload = {"id": ident, "format": "original", "confirmed": True}
        sent = dispatch("archive.drive.upload", upload)
        self.assertEqual(dispatch("archive.drive.upload", upload), sent)
        self.assertEqual(self.google.files[sent["id"]][1], original)
        large_file = b"x" * 5_000_001
        large_upload = self.app.drive.archive_upload("large.txt", large_file)
        self.assertEqual(self.google.files[large_upload["id"]][1], large_file)
        self.assertEqual(dispatch("archive.drive.search", {"query": ""})["files"][0]["id"], "document")
        remote = dispatch("archive.drive.import", {"id": "document", "confirmed": True})
        self.assertIn("내용 예시", dispatch("archive.get", {"id": remote["id"]})["answer"])
        case = self.app.advisory.save_case({"category": "leave", "workflow": True, "question": "비공개고객 연차 수당"})
        related = dispatch("advisory.related", {"id": case["id"]})
        self.assertEqual(related["records"][0]["id"], ident)
        with patch.object(self.app.drive, "query", wraps=self.app.drive.query) as query:
            dispatch("advisory.related", {"id": case["id"], "drive": True})
            self.assertNotIn("비공개고객", query.call_args.args[0]["query"])
        other = App(self.root / "archive-target").archive
        password = "move archive fixture"
        backup = self.app.archive.export({"password": password})["content"]
        token = other.import_chunk({"offset": 0, "content": backup})["token"]
        self.assertEqual(other.import_data({"token": token, "confirmed": True, "password": password})["documents"], 2)
        self.assertEqual(other.original(ident)[1], original)

    def test_inbox_keeps_recent_rows_for_every_provider(self):
        self.app.store.record_items([{"id": f"m-{i}", "provider": "Gmail", "title": "메일", "body": "시험",
                                      "origin": "", "updated": f"2026-12-01T{i // 60:02d}:{i % 60:02d}:00"}
                                     for i in range(260)] +
                                    [{"id": "daum", "provider": "다음", "title": "이전 메일", "body": "12월 17일까지 회신",
                                      "origin": "", "updated": "2026-11-28T10:00:00"}])
        rows = self.app.store.listing("inbox")
        self.assertEqual(len(rows), 250)
        self.assertEqual(next(row for row in rows if row["id"] == "daum")["preview"], "12월 17일까지 회신")

    def test_chat_feature_help_uses_current_product_guidance(self):
        examples = {
            "자문 보관함 설명해줘": ("archive", "생성·수정·승인한 답변"),
            "하루 비서의 자문보관함 기능 설명해": ("archive", "자문 보관함"),
            "구글 계정 로그인으로 자동 동기화 불가한가": ("google", "최초 권한 승인"),
            "Notion 페이지 어떻게 가져와?": ("notion", "연결 추가"),
            "PC가 꺼지면 Gmail 일일 요약 받는 방법": ("reminder", "Apps Script"),
            "VOC는 어디서 입력할 수 있어?": ("feedback", "VOC 입력"),
        }
        with patch("main.ai.ask") as ask:
            for prompt, (topic, detail) in examples.items():
                with self.subTest(prompt=prompt):
                    result = self.app.chat({"text": prompt})
                    self.assertIn(topic, result["action"]["topics"])
                    self.assertIn(detail, result["answer"])
            self.assertIn("메모", self.app.chat({"text": "하루 비서 기능 알려줘"})["answer"])
            self.assertIn("기능 목록", self.app.chat({"text": "하루 비서에서 Slack 연동이 가능해?"})["answer"])
            ask.assert_not_called()

    def test_new_chat_isolates_history_and_exports_the_selected_conversation(self):
        app = self.app
        app.store.message("user", "예전 대화의 별도 내용")
        first = {"text":"하루 비서 기능 알려줘", "request_id":"original-chat-request"}
        self.assertTrue(app.chat(first)["answer"])
        thread = app.dispatch("chat.new", {})["thread"]
        self.assertEqual(app.state()["messages"], [])
        with self.assertRaisesRegex(ValueError, "전송 ID"):
            app.chat({**first, "thread":thread})
        with patch("main.ai.ask", return_value='{"answer":"새 대화 응답"}') as ask:
            same_thread = {"thread":thread, "text":"별도의 질문입니다.", "request_id":"new-chat-request"}
            self.assertEqual(app.chat(same_thread), app.chat(same_thread))
            self.assertNotIn("예전 대화의 별도 내용", ask.call_args.args[0])
            ask.assert_called_once()
        self.assertEqual(App(self.root / "first").state()["chat_thread"], thread)
        old = app.dispatch("chat.export", {"thread":"legacy"})
        plain = base64.b64decode(old["content"]).decode()
        self.assertIn("예전 대화의 별도 내용", plain)
        self.assertIn("하루 비서 기능 알려줘", plain)
        self.assertNotIn("새 대화 응답", plain)
        app.dispatch("chat.open", {"thread":"legacy"})
        self.assertEqual(app.state()["chat_thread"], "legacy")
        self.assertEqual(app.state(thread)["messages"][-1]["body"], "새 대화 응답")

    def test_delete_chat_removes_only_selected_history_and_preserves_memos(self):
        app = self.app
        app.save_chat("남길 질문", "남길 답변", None, "keep", "")
        thread = app.dispatch("chat.new", {})["thread"]
        app.save_chat("비공개 삭제 질문", "비공개 삭제 답변", {"action": "test"}, "erase", "",
                      thread=thread, memo="독립 메모", private=True)
        before = app.chat_messages(thread)
        old_ids = {row["id"] for row in before}
        with self.assertRaisesRegex(ValueError, "확인"):
            app.dispatch("chat.delete", {"thread":thread})
        self.assertEqual(app.chat_messages(thread), before)
        request = {"thread":thread, "confirmed":True}
        with app.chat_lock, self.assertRaisesRegex(ValueError, "진행 중"):
            app.dispatch("chat.delete", request)
        self.assertEqual(app.dispatch("chat.delete", request), {"thread":"legacy"})
        self.assertEqual([r["body"] for r in app.state(thread)["messages"]], ["남길 질문", "남길 답변"])
        with self.assertRaisesRegex(ValueError, "저장할"):
            app.dispatch("chat.export", {"thread":thread})
        with self.assertRaisesRegex(ValueError, "다시 선택"):
            app.chat({"text":"삭제된 대화의 늦은 재시도", "thread":thread, "request_id":"erase"})
        with app.store.db() as db:
            self.assertFalse(db.execute("SELECT 1 FROM chat_requests WHERE token='erase'").fetchone())
            self.assertEqual(db.execute("SELECT count(*) FROM chat_private").fetchone()[0], 0)
            self.assertTrue(db.execute("SELECT 1 FROM chat_requests WHERE token='keep'").fetchone())
        self.assertEqual(app.dispatch("memo.list", {})["notes"][0]["body"], "독립 메모")
        replacement = app.dispatch("chat.delete", {"thread":"legacy", "confirmed":True})["thread"]
        restarted = App(self.root / "first")
        self.assertEqual([row["id"] for row in restarted.state()["chat_threads"]], [replacement])
        self.assertEqual(restarted.state()["messages"], [])
        restarted.save_chat("새 질문", "새 답변", None, "new", "")
        self.assertGreater(restarted.state()["messages"][0]["id"], max(old_ids))
        self.assertEqual(restarted.dispatch("memo.list", {})["notes"][0]["body"], "독립 메모")

    def test_chat_archive_lookup_and_answers_are_private(self):
        workflow = self.app.advisory
        category = next(iter(__import__("advisory").CATEGORIES))
        case = workflow.save_case({"category": category, "workflow": True,
                                   "client": "테스트자문사", "question": "통상임금 질의"})
        case.update(status="approved", draft={"claims": [{"analysis": "보관된 테스트 승인 답변"}]})
        workflow._write(case, "collecting")
        request = {"text": "테스트자문사 임금 자문 찾아줘", "request_id": "archive-lookup-retry"}
        with patch("main.ai.ask") as ask:
            result = self.app.chat(request)
            self.assertEqual(result["action"]["action"], "archive_search")
            self.assertEqual(result["action"]["records"][0]["id"], case["id"])
            restarted = App(self.root / "first")
            self.assertEqual(restarted.chat(request), result)
            self.assertEqual(restarted.state()["messages"][-1]["action"], result["action"])
            followup = restarted.chat({"text": "첫 번째 답변 보여줘"})
            self.assertIn("보관된 테스트 승인 답변", followup["answer"])
            self.assertIn("승인본", followup["answer"])
            self.assertEqual(followup["action"]["id"], case["id"])
            ask.assert_not_called()
        with self.app.store.db() as db:
            self.assertEqual([row[0] for row in db.execute("SELECT body FROM messages")], [""] * 4)
        with patch("main.ai.ask", return_value='{"answer":"등록된 일정입니다."}') as ask:
            self.assertEqual(self.app.chat({"text": "오늘 일정 알려줘"})["answer"], "등록된 일정입니다.")
            prompt = ask.call_args.args[0]
            self.assertNotIn("테스트자문사", prompt)
            self.assertNotIn("보관된 테스트 승인 답변", prompt)

    def test_voc_draft_persists_and_validates_before_preview(self):
        self.assertEqual(self.app.dispatch("feedback.draft", {}), {})
        draft = {"kind": "오류", "title": "테스트 요청", "details": "채팅에서 확인한 동작", "expected": "기능 안내"}
        self.assertEqual(self.app.dispatch("feedback.save", {**draft, "preview": True}), draft)
        self.assertEqual(App(self.root / "first").dispatch("feedback.draft", {}), draft)
        with self.app.store.db() as db:
            stored = db.execute("SELECT payload FROM feedback_draft").fetchone()[0]
        self.assertNotIn(draft["details"].encode(), stored)
        with self.assertRaises(ValueError):
            self.app.dispatch("feedback.save", {**draft, "title": "", "preview": True})

    def test_voc_submits_only_after_confirmation_and_preserves_retry(self):
        endpoint = "https://script.google.com/macros/s/test-voc-receiver/exec"
        form = {"kind": "오류", "title": "테스트 요청", "details": "테스트 상황", "expected": "정상 실행"}
        self.app.feedback.endpoint = ""
        prepared = self.app.dispatch("feedback.prepare", form)
        ident = prepared["request_id"]
        self.assertFalse(prepared["configured"])
        with patch("feedback.deliver") as deliver:
            with self.assertRaisesRegex(ValueError, "접수처"):
                self.app.dispatch("feedback.submit", {"request_id": ident, "confirmed": True})
            deliver.assert_not_called()
        self.app.feedback.endpoint = endpoint
        with patch("feedback.deliver", side_effect=ValueError("응답 유실")) as deliver:
            with self.assertRaisesRegex(ValueError, "확인"):
                self.app.dispatch("feedback.submit", {"request_id": ident})
            deliver.assert_not_called()
            with self.assertRaisesRegex(ValueError, "응답 유실"):
                self.app.dispatch("feedback.submit", {"request_id": ident, "confirmed": True})
            first = deliver.call_args.args[1]
        restarted = App(self.root / "first")
        restarted.feedback.endpoint = endpoint
        restarted.store.set("browser", "chrome")
        self.assertEqual(restarted.dispatch("feedback.draft", {}), form)
        self.assertEqual(restarted.dispatch("feedback.prepare", form)["request_id"], ident)
        with patch("feedback.deliver", return_value=ident) as deliver:
            self.assertEqual(restarted.dispatch("feedback.submit", {"request_id": ident, "confirmed": True}), {"receipt": ident})
            deliver.assert_called_once_with(endpoint, first)
            self.assertEqual(restarted.dispatch("feedback.submit", {"request_id": ident, "confirmed": True}), {"receipt": ident})
            self.assertEqual(deliver.call_count, 1)
        self.assertEqual(restarted.dispatch("feedback.draft", {}), {})
