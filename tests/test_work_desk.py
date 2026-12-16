import base64
from datetime import datetime
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from main import App, backup_contents
from personal_calendar import SEOUL


PNG = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
       "/x8AAwMCAO+jRaoAAAAASUVORK5CYII=")
PAGE = "6fc9ab1da71a42049722ae7307c71af1"
CHILD = "3864db8229394e979fcd3d4e0714fe51"


def paragraph(text, **extra):
    return {"type": "paragraph", "paragraph": {"rich_text": [{"plain_text": text}]}, **extra}


class WorkDeskTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = App(folder.name)
        self.api = self.app.dispatch

    def mail(self, timestamp=10, inbound=0, message="12월 31일까지 회신해 주세요."):
        source = "gmail:test:thread1"
        self.app.store.record_items([{
            "id": source, "provider": "Gmail", "title": "계약서",
            "body": message, "updated": "2026-12-16T13:00",
            "origin": "https://mail.google.com/",
            "context": ("account1", "client@example.invalid", timestamp, inbound, message),
        }])
        return source

    def test_review_has_origin_priority_and_idempotent_confirmation(self):
        self.mail()
        view = self.api("desk.view", {})
        candidate = view["items"][0]
        self.assertEqual(candidate["due"], "2026-12-31")
        preview = self.api("desk.rules", {"contact": "client@example.invalid", "preview": True})
        self.assertEqual(preview["sample"][0]["reason"], "중요 발신자")
        request = {"choice": "save", "id": candidate["id"]}
        first = self.api("desk.decide", request)
        self.mail()
        self.assertEqual(self.api("desk.decide", request), first)
        self.assertEqual(len(self.app.store.tasks()), 1)
        self.assertEqual(self.api("desk.view", {})["items"], [])

    def test_reply_arrival_does_not_complete_waiting_task(self):
        source = self.mail()
        request = {"source": source, "due": "2026-12-17"}
        followup = self.api("desk.track", request)
        self.assertEqual(self.api("desk.track", request), followup)
        self.mail(timestamp=11, inbound=0)
        self.assertEqual(self.api("desk.view", {})["followups"][0]["status"], "waiting")
        self.mail(timestamp=12, inbound=12, message="회신 드립니다.")
        reply = self.api("desk.view", {})["followups"][0]
        self.assertEqual((reply["status"], reply["reply_source"]), ("replied", source))
        self.assertEqual(self.app.store.tasks()[0]["status"], "waiting")
        self.api("desk.followup", {**followup, "choice": "done"})
        self.assertEqual(self.api("desk.view", {})["followups"], [])
        self.assertEqual(self.app.store.tasks()[0]["status"], "done")

    def test_photo_only_memo_encrypted_and_recoverable_from_database_backup(self):
        self.api("memo.update", {"body": "", "photos": [PNG]})
        memo = self.api("memo.list", {})["notes"][0]
        self.assertEqual(memo["body"], "")
        photo = memo["photos"][0]
        self.assertEqual(self.api("memo.photo", {"id": photo}), {"mime": "image/png", "content": PNG})
        with self.app.store.db() as db, sqlite3.connect(":memory:") as backup:
            self.assertNotEqual(db.execute("SELECT content FROM memo_photos").fetchone()[0], base64.b64decode(PNG))
            db.backup(backup)
            self.assertEqual(backup_contents(backup)[0]["memo_photos"], 1)
        with self.assertRaises(ValueError):
            self.api("memo.update", {"id": memo["message_id"], "body": "", "keep_photos": []})
        self.api("memo.update", {"id": memo["message_id"], "body": "문자", "keep_photos": []})
        with self.assertRaises(ValueError):
            self.api("memo.photo", {"id": photo})

    def test_notion_nested_preview_and_retains_last_success(self):
        self.app.conn.vault.update(notion_key="fixture-token")
        metadata = {"id": PAGE, "properties": {"title": {"type": "title", "title": [{"plain_text": "노동뉴스"}]}},
                    "last_edited_time": "2026-12-16T02:00:00Z", "url": "https://www.notion.so/" + PAGE}
        with patch("personal_news.request_json", side_effect=[
            metadata, {"results": [paragraph("첫 문단", has_children=True, id=CHILD)]},
            {"results": [paragraph("접힌 내용")]},
        ]):
            row = self.api("newsletter.save", {"source": "https://newsletter.example.invalid/" + PAGE + "?source=share",
                                                "kind": "page"})
        self.assertEqual(row["issues"][0]["body"], "첫 문단\n접힌 내용")
        with patch("personal_news.request_json", side_effect=ValueError("공유 권한 확인")):
            row = self.api("newsletter.refresh", {})
        self.assertEqual(row["error"], "공유 권한 확인")
        self.assertEqual(row["issues"][0]["body"], "첫 문단\n접힌 내용")
        self.app.conn.vault.update(notion_key="other-token")
        self.assertFalse(self.app.newsletter.view()["configured"])

    def test_drive_picker_callback_and_policy_errors(self):
        google = self.app.google
        flow = google.start({"feature": "drive_pick", "client_id": "123456789-abc.apps.googleusercontent.com"})
        query = parse_qs(urlparse(flow["url"]).query)
        self.assertEqual(query["trigger_onepick"], ["true"])
        self.assertIn("https://www.googleapis.com/auth/drive.file", query["scope"][0].split())
        token = {"scope": "openid email https://www.googleapis.com/auth/drive.file", "access_token": "access",
                 "refresh_token": "refresh"}
        with patch.object(google, "exchange", return_value=token), patch("google_workspace.request", return_value={
            "sub": "fixture", "email": "fixture@example.invalid", "email_verified": True,
        }):
            google.callback(flow["flow"], "code", picked="file_1")
        self.assertEqual(google.picked_files(flow["flow"]), ["file_1"])
        with patch.object(google, "call", side_effect=[
            {"id": "file_1", "name": "sample.md", "mimeType": "text/markdown", "capabilities": {"canDownload": True}},
            "Sample advice for the archive.".encode(),
        ]) as drive_call:
            imported = self.api("archive.drive.import", {"confirmed": True, "picker": flow["flow"], "id": "file_1"})
        self.assertTrue(all(call.args[0] == "drive_pick" for call in drive_call.call_args_list))
        self.assertEqual(self.api("archive.get", {"id": imported["id"]})["drive_id"], "file_1")
        with self.assertRaises(ValueError):
            self.api("archive.drive.import", {"confirmed": True, "picker": flow["flow"], "id": "other_file"})
        flow = google.start({"feature": "drive_pick", "use_saved": True})
        with self.assertRaisesRegex(ValueError, "정책"):
            google.callback(flow["flow"], "", error="admin_policy_enforced")
        self.assertEqual(google.progress(flow["flow"])["status"], "failed")

    def test_focus_blocks_existing_events_and_rechecks_before_booking(self):
        clock = datetime(2026, 12, 16, 8, 30, tzinfo=SEOUL)
        task = self.app.store.save_task({"title": "검토", "due": "2026-12-16"})
        self.app.store.set("calendar_preferences", {"account": "fixture-account", "calendar": "primary"})
        cal = self.app.calendar
        event = {"id": "busy", "start": {"dateTime": "2026-12-16T09:00:00+09:00"},
                 "end": {"dateTime": "2026-12-16T10:00:00+09:00"}}
        with patch("personal_calendar.seoul_now", return_value=clock), patch.object(
            cal, "identity", return_value=(("client", "sub"), "fixture-account")
        ), patch.object(cal, "pages", return_value=[event]) as fetch:
            slots = self.api("calendar.focus.slots", {"task": task, "minutes": 60})["slots"]
            self.assertEqual(slots[0]["start"], "2026-12-16T10:00")
            request = {"confirmed": True, "request_id": "focus-request-123",
                       "task": task, "minutes": 60, **slots[0]}
            fetch.return_value = [{**event, "start": {"dateTime": "2026-12-16T10:30:00+09:00"},
                                   "end": {"dateTime": "2026-12-16T11:30:00+09:00"}}]
            with self.assertRaisesRegex(ValueError, "일정이 추가"):
                self.api("calendar.focus.book", request)
            fetch.return_value = [event]
            self.assertTrue(self.api("calendar.focus.book", request)["queued"])
            self.assertTrue(self.api("calendar.focus.book", request)["queued"])
            later_slots = self.api("calendar.focus.slots", {"task": task, "minutes": 60})["slots"]
            self.assertEqual(later_slots[0]["start"], "2026-12-16T11:00")
        with self.app.store.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM calendar_changes").fetchone()[0], 1)

    def test_law_versions_are_deduplicated_and_acked(self):
        self.app.conn.vault.update(law_oc="fixture")
        self.api("legal.watch", {"title": "근로기준법", "article": "제23조"})
        def edition(ident, body):
            return {"document_id": ident, "title": "근로기준법", "issued_date": "2026-12-16",
                    "effective_date": "2027-01-01", "source_url": "https://www.law.go.kr/",
                    "original_text": "제23조(" + body + ")\n제24조(관련 없음)"}
        old, new = edition("1", "과거"), edition("2", "개정")
        with patch("personal_news.LawGoKr") as source:
            source.return_value.search.return_value = [old]
            source.return_value.fetch.return_value = old
            self.assertEqual(self.api("legal.watch.refresh", {})["notices"], [])
            source.return_value.search.return_value = [new]
            source.return_value.fetch.return_value = new
            self.api("legal.watch.refresh", {})
            row = self.api("legal.watch.refresh", {})["notices"]
        self.assertEqual(len(row), 1)
        self.assertEqual((row[0]["published"], row[0]["effective"], row[0]["text"]),
                         ("2026-12-16", "2027-01-01", "제23조(개정)"))
        self.app.legal_watch.ack([self.app.legal_watch.alerts()[0]["id"]])
        self.assertEqual(self.app.legal_watch.alerts(), [])
