import base64
from datetime import datetime, timedelta
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from main import App
from inventory import apply_tool
from connections import ServiceError


class FollowupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = App(self.temp.name)
        self.s = self.app.store

    def test_day_only_and_default_alert_shift(self):
        self.s.save_task({"title": "날짜만", "due": "2026-12-07"})
        first = self.s.tasks()[0]
        self.assertEqual((first["due"], first["remind"]), ("2026-12-07", ""))
        tid = self.s.save_task({"title": "회의", "due": "2026-12-07T09:00"})
        row = next(t for t in self.s.tasks() if t["id"] == tid)
        self.s.save_task({**row, "due": "2026-12-08T09:00"})
        row = next(t for t in self.s.tasks() if t["id"] == tid)
        self.assertEqual(row["remind"], "2026-12-08T09:00")

    def test_scheduled_agent_runs_once_and_respects_disable(self):
        item = dict(
            id="demo",
            name="회의",
            kind="Agent",
            instructions="안건을 정리",
            analysis="회의",
            blocked=[],
            digest="test",
            origin="테스트",
        )
        apply_tool(self.s, item)
        self.app.dispatch(
            "tool.options", {"id": "demo", "scheduled": True, "pet": True}
        )
        self.s.save_task(
            {
                "title": "정기 회의",
                "due": (datetime.now() + timedelta(minutes=8)).isoformat(
                    timespec="minutes"
                ),
            }
        )
        with patch("main.ai.ask", return_value="준비 완료") as ask:
            self.app.run_scheduled_tool()
            self.app.run_scheduled_tool()
            self.assertEqual(ask.call_count, 1)
            self.app.dispatch("tool.toggle", {"id": "demo", "enabled": False})
            self.app.run_scheduled_tool()
            self.assertEqual(ask.call_count, 1)
        self.assertEqual(len(self.s.listing("messages")), 1)

    def test_gmail_incremental_and_expired_history(self):
        con = self.app.conn
        profile = {"emailAddress": "test@example.invalid", "historyId": "50"}
        msg = {
            "internalDate": "1743822000000",
            "payload": {
                "mimeType": "text/plain",
                "headers": [],
                "body": {"data": base64.urlsafe_b64encode("회의".encode()).decode()},
            },
        }
        values = {"client_id": "fixture", "refresh_token": "fixture"}
        with patch(
            "connections.request_json",
            side_effect=[
                {"access_token": "fixture"},
                profile,
                {"threads": [{"id": "t1"}]},
                {"messages": [msg]},
            ],
        ):
            rows, cursor = con.gmail(values)
        self.assertEqual(len(rows), 1)
        self.s.set("cursor_Gmail", cursor)
        with patch(
            "connections.request_json",
            side_effect=[{"access_token": "fixture"}, profile, {"historyId": "55"}],
        ) as fetch:
            rows, advanced = con.gmail(values)
        self.assertEqual(rows, [])
        self.assertEqual(advanced["last"], "55")
        self.assertIn("startHistoryId=50", fetch.call_args_list[-1].args[0])
        with patch(
            "connections.request_json",
            side_effect=[
                {"access_token": "fixture"},
                profile,
                ServiceError(404),
                {"threads": []},
            ],
        ):
            rows, cursor = con.gmail(values)
        self.assertEqual(rows, [])

    def test_file_query_is_reviewed_locally(self):
        with patch("main.ai.ask", return_value='{"action":"search","query":"견적"}'):
            result = self.app.chat({"text": "견적 파일 찾아줘"})
        self.assertEqual(result["action"], {"action": "search", "query": "견적"})


if __name__ == "__main__":
    unittest.main()
