from datetime import date, timedelta
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import dashboard
import labor_news
from main import App


class DashboardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = App(tmp.name)
        self.dash = self.app.dashboard

    def test_pilot_uses_its_own_installers(self):
        with patch.dict("os.environ", {"SUPPORTER_UPDATE_CHANNEL": "pilot"}):
            app = App(self.app.store.folder)
        with patch("updates.check") as check:
            self.assertEqual(app.state()["update"]["state"], "pilot")
            self.assertEqual(app.dispatch("update.check", {})["state"], "pilot")
            with self.assertRaises(ValueError):
                app.dispatch("update.apply", {})
            check.assert_not_called()

    def test_installation_is_not_login(self):
        with patch("ai.find_codex", return_value=None):
            self.assertEqual(dashboard.login_status(), "missing")
        for rc, message, expected in [(1, b"Not logged in", "signed_out"),
                                      (0, b"Logged in using ChatGPT", "ready"),
                                      (1, b"config error", "error")]:
            result = subprocess.CompletedProcess([], rc, b"", message)
            with patch("ai.find_codex", return_value="codex"), patch("subprocess.run", return_value=result):
                self.assertEqual(dashboard.login_status(), expected)

    def test_theme_persists_for_web_and_pet(self):
        self.assertEqual(self.app.store.settings()["theme"], "codex")
        for theme in ("desk", "dark", "codex"):
            self.app.dispatch("settings", {"theme": theme})
            self.assertEqual(self.app.state()["settings"]["theme"], theme)
            self.assertEqual(self.app.dispatch("native.poll", {})["theme"], theme)
        with self.assertRaises(ValueError):
            self.app.dispatch("settings", {"theme": "unknown"})

    def test_workspace_ui_migration_once_and_pet_preference(self):
        store = self.app.store
        store.set("theme", "lounge")
        store.set("home_layout", {"pinned": ["followups"], "folded": ["news"]})
        store.save_task({"title": "기존 일정"})
        with store.db() as db:
            db.execute("DELETE FROM settings WHERE k='workspace_ui_1'")
        updated = App(store.folder)
        self.assertEqual(updated.state()["settings"]["theme"], "codex")
        self.assertEqual(updated.state()["settings"]["workspace_previous_theme"], "lounge")
        self.assertEqual(updated.state()["settings"]["home_layout"]["folded"], ["news"])
        self.assertEqual(updated.state()["tasks"][0]["title"], "기존 일정")
        updated.dispatch("settings", {"theme": "lounge", "pet_visible": False})
        restarted = App(store.folder)
        self.assertEqual(restarted.state()["settings"]["theme"], "lounge")
        self.assertFalse(restarted.dispatch("native.poll", {})["pet_visible"])
        with self.assertRaises(ValueError):
            restarted.dispatch("settings", {"pet_visible": "false"})

    def test_briefing_grounding_cache_and_invalidation(self):
        store = self.app.store
        today = date.today().isoformat()
        a = store.save_task({"title": "먼저 검토", "due": today, "note": "전송하지 않을 메모"})
        b = store.save_task({"title": "회신 확인", "status": "waiting"})
        store.save_task({"title": "다음 달", "due": (date.today() + timedelta(days=30)).isoformat()})
        store.save_task({"title": "이미 완료", "status": "done"})
        rows = dashboard.candidates(store.tasks(), today)
        key = dashboard.briefing_key(rows, today)
        out = {"summary": "먼저 검토하세요.", "order": [{"id": "invented", "reason": "허위"},
                {"id": a, "reason": "오늘 마감"}, {"id": a, "reason": "중복"}]}
        self.dash.auth = "ready"
        with patch("ai.ask", return_value=json.dumps(out)) as ask:
            self.dash.make_brief(rows, today, key)
            self.assertNotIn("전송하지 않을 메모", ask.call_args.args[0])
            self.assertEqual([r["id"] for r in self.dash.view(store.tasks())["briefing"]["order"]], [a, b])
            self.dash.auth = "signed_out"
            self.assertEqual(self.dash.view(store.tasks())["briefing"], {})
            self.dash.auth = "ready"
            store.save_task({"id": a, "title": "검토 완료", "status": "done"})
            self.assertEqual(self.dash.view(store.tasks())["briefing"], {})
            self.assertNotEqual(key, dashboard.briefing_key(rows, "2000-01-01"))

    def test_memo_retry_edit_cancel_and_old_chat(self):
        request = {"request_id": "test-message-1", "text": "금요일까지 규정 검토"}
        out = {"answer": "기록했습니다.", "memo": {"body": "규정 검토", "quote": "규정 검토"}}
        with patch("ai.ask", return_value=json.dumps(out)) as ask:
            first = self.app.chat(request)
            self.assertEqual(self.app.chat(request), first)
            self.assertEqual(ask.call_count, 1)
            note, = self.app.state()["memos"]
            self.app.dispatch("memo.update", {"id": note["message_id"], "body": "검토 후 회신"})
            restarted = App(self.app.store.folder)
            self.assertEqual(restarted.state()["memos"][0]["body"], "검토 후 회신")
            restarted.dispatch("memo.delete", {"id": note["message_id"]})
            self.assertEqual(restarted.chat(request), first)
            self.assertFalse(restarted.state()["memos"])
            self.assertEqual(len(restarted.state()["messages"]), 2)
            with self.assertRaises(ValueError):
                restarted.chat({**request, "text": "다른 메시지"})

    def test_questions_and_ungrounded_memos(self):
        for response in [{"answer": "답변", "memo": None},
                         {"answer": "답변", "memo": {"body": "회의 참석", "quote": "내일 회의 참석"}}]:
            with patch("ai.ask", return_value=json.dumps(response)):
                self.assertEqual(self.app.chat({"text": "연차가 뭐야?"})["answer"], "답변")
                self.assertFalse(self.app.state()["memos"])

    def test_feed_parsing_and_source_outage(self):
        xml = """<rss><channel><item><title>근로기준법 일부개정안 입법예고</title>
              <link>https://www.moel.go.kr/info/abc</link><pubDate>Wed, 09 Dec 2026 12:00:00 +0900</pubDate>
              </item><item><title>가짜</title><link>javascript:fake</link></item></channel></rss>""".encode()
        rows = labor_news.rss_items("notices", xml)
        self.assertEqual([r["stage"] for r in rows], ["입법예고"])
        with patch("labor_news.fetch", return_value=rows):
            self.dash.source("notices")
        with patch("labor_news.fetch", side_effect=TimeoutError()):
            self.dash.source("notices")
        entry = self.dash.cached()["notices"]
        self.assertEqual(entry["rows"], rows)
        self.assertTrue(entry["at"] and entry["error"])

    def test_date_and_ministry_from_official_record(self):
        def row(title, ministry):
            return f"""<tr><td>1</td><td><a onclick="lawInfoPop('12','20260610','01','20270101')">{title}</a></td>
            <td>날짜</td><td>법률</td><td>1</td><td>날짜</td><td>개정</td><td>{ministry}</td></tr>"""
        page = (row("근로기준법", "고용노동부") + row("의료법", "보건복지부")).encode()
        for key, label, expected in [("effective", "시행", "2027-01-01"), ("promulgated", "공포", "2026-06-10")]:
            result, = labor_news.law_items(key, page)
            self.assertEqual((result["stage"], result["date"]), (label, expected))
            self.assertEqual(result["title"], "근로기준법")
            self.assertEqual(result["announced"], "2026-06-10")
            self.assertEqual(result["effective"], "2027-01-01")

    def test_restoring_pre_dashboard_database(self):
        dest = str(self.app.store.folder / "older.sqlite")
        self.app.store.save_task({"title": "이전 일정"})
        self.app.store.message("user", "이전 대화")
        self.app.dispatch("native.backup", {"path": dest})
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(dest)) as db:
            for table in ("memos", "chat_requests", "dashboard_cache"):
                db.execute("DROP TABLE " + table)
            db.commit()
        self.app.dispatch("native.restore", {"path": dest})
        state = self.app.state()
        self.assertEqual(state["tasks"][0]["title"], "이전 일정")
        self.assertEqual(state["messages"][0]["body"], "이전 대화")
        self.assertEqual(state["memos"], [])
