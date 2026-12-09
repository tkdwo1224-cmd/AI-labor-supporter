import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from connections import protect
from main import App


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.app = App(self.folder.name)

    def test_first_run_skip_survives_restart_and_existing_tasks_skip(self):
        self.assertTrue(self.app.state()["onboarding"])
        task = self.app.dispatch("task.save", {"title": "이전 버전의 일정"})["id"]
        self.assertFalse(App(self.folder.name).state()["onboarding"])
        self.app.dispatch("onboarding.done", {})
        self.app.dispatch("task.delete", {"id": task})
        self.assertFalse(App(self.folder.name).state()["onboarding"])

    def test_managed_google_only_appears_with_valid_registration(self):
        with patch.dict("os.environ", {"SUPPORTER_GMAIL_CLIENT_ID": "invalid"}):
            self.assertFalse(self.app.state()["gmail_managed"])
            with self.assertRaises(ValueError):
                self.app.dispatch("connection.save", {"service": "Gmail", "method": "managed"})
        with patch.dict("os.environ", {"SUPPORTER_GMAIL_CLIENT_ID": "synthetic.apps.googleusercontent.com",
                                       "SUPPORTER_GMAIL_CLIENT_SECRET": "synthetic-secret"}):
            self.assertTrue(self.app.state()["gmail_managed"])
            result = self.app.dispatch("connection.save", {"service": "Gmail", "method": "managed"})
            params = parse_qs(urlsplit(result["url"]).query)
            self.assertEqual(params["client_id"], ["synthetic.apps.googleusercontent.com"])
            self.assertIn("code_challenge", params)
            self.assertNotIn("synthetic-secret", str(self.app.state()))
            self.assertEqual(self.app.conn.gmail_progress(result["flow"]), {"status": "pending"})
            with patch.object(self.app.conn, "finish_oauth", return_value={"count": 3}):
                self.app.conn.callback(params["state"][0], "synthetic-code")
            self.assertEqual(self.app.conn.gmail_progress(result["flow"]), {"status": "connected", "count": 3})
            self.app.dispatch("connection.disconnect", {"service": "Gmail"})
            with self.assertRaises(ValueError):
                self.app.conn.callback(params["state"][0], "stale-code")

    def test_disconnect_leaves_local_mail_and_stops_sync(self):
        self.app.conn.vault.update(naver_user="fixture", naver_password="fake")
        rows = [dict(id="naver:1", provider="네이버", title="가상 메일", body="예시",
                     origin="", updated="2026-12-10")]
        with patch.object(self.app.conn, "imap_mail", return_value=(rows, {"last": 1})) as poll:
            self.app.conn.sync("네이버")
            self.app.dispatch("connection.disconnect", {"service":"네이버"})
            with self.assertRaises(ValueError):
                self.app.conn.sync("네이버")
            poll.assert_called_once()
        state = self.app.state()
        self.assertFalse(state["configured"]["네이버"])
        self.assertNotIn("sync_네이버", state["settings"])
        self.assertNotIn("cursor_네이버", state["settings"])
        self.assertEqual(state["inbox"][0]["title"], "가상 메일")

    def test_backup_preview_counts_and_skips_unreadable_user_data(self):
        dest = str(Path(self.folder.name) / "test-backup.sqlite3")
        self.app.store.save_task({"title": "백업 일정"})
        self.app.store.message("user", "백업 대화")
        self.app.conn.vault.update(daum_user="another-user", daum_password="fake")
        self.app.store.set("sync_다음", {"at": "2026-12-10"})
        with self.app.store.db() as db:
            db.execute("INSERT INTO memos VALUES(1,'업무 메모','2026-12-10')")
            db.executemany("INSERT INTO advisory_examples VALUES (?,?)",
                           [("readable", protect(b"{}")), ("foreign", b"unreadable")])
        self.app.dispatch("native.backup", {"path": dest})
        self.app.store.save_task({"title": "현재 일정"})
        preview = self.app.dispatch("native.backup_preview", {"path": dest})
        self.assertEqual((preview["tasks"], preview["messages"], preview["memos"]), (1, 1, 1))
        self.assertEqual((preview["advisory_examples"], preview["unreadable"]), (1, 1))
        self.assertEqual(len(self.app.store.tasks()), 2)
        self.app.dispatch("native.restore", {"path": dest})
        state = self.app.state()
        self.assertEqual([t["title"] for t in state["tasks"]], ["백업 일정"])
        self.assertEqual(state["memos"][0]["body"], "업무 메모")
        self.assertNotIn("sync_다음", state["settings"])
        self.assertEqual(self.app.advisory.list()["example_count"], 1)
        self.assertFalse(state["onboarding"])
