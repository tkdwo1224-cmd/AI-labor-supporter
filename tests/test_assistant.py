import base64
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from main import App
from connections import gmail_text
from inventory import inspect_package, apply_tool
from search_files import search
from storage import Store


class AssistantTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = App(self.tmp.name)
        self.store = self.app.store

    def test_task_persistence_and_delete(self):
        tid = self.store.save_task({"title": "견적 회신", "due": "2026-12-07T15:00"})
        other = Store(self.tmp.name)
        self.assertEqual(other.tasks()[0]["title"], "견적 회신")
        self.app.dispatch("task.delete", {"id": tid})
        self.assertEqual(other.tasks(), [])

    def test_rescheduled_notification_survives_old_ack(self):
        t = {"title": "회의", "remind": "2001-01-01T09:00", "source": "demo:1"}
        tid = self.store.save_task(t)
        old = self.store.alerts()
        self.assertEqual(self.store.save_task({**t, "remind": "2001-01-02T09:00"}), tid)
        self.store.ack_alerts(old)
        self.assertEqual(len(self.store.alerts()), 1)
        self.store.ack_alerts(self.store.alerts())
        self.assertEqual(self.store.alerts(), [])

    def test_completed_task_stops_alerts(self):
        self.store.save_task(
            {"title": "회의", "remind": "2001-01-01T09:00", "status": "done"}
        )
        self.assertFalse(self.store.alerts())

    def test_gmail_thread_updates_in_place(self):
        def part(text, typ):
            return {
                "mimeType": typ,
                "body": {"data": base64.urlsafe_b64encode(text.encode()).decode()},
            }

        self.assertEqual(
            gmail_text(
                {
                    "mimeType": "multipart/alternative",
                    "parts": [part("원문", "text/plain"), part("HTML", "text/html")],
                }
            ),
            "원문",
        )
        row = dict(
            id="gmail:thread",
            title="견적",
            provider="Gmail",
            origin="",
            body="금요일",
            updated="2026-01-01",
        )
        self.store.record_items([row])
        with patch(
            "connections.ai.ask",
            return_value='{"summary":"금요일까지","title":"견적 회신","due":"2026-01-02"}',
        ):
            self.app.conn.summarize(row["id"], "Codex")
        self.store.record_items([{**row, "body": "월요일"}])
        rows = self.store.listing("inbox")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["summary"], "")

    def test_local_document_search(self):
        folder = Path(self.tmp.name) / "자료"
        folder.mkdir()
        (folder / "견적.txt").write_text("회의 자료입니다", encoding="utf-8")
        self.assertEqual(len(search(str(folder), "견적")["files"]), 1)
        self.assertEqual(search(str(folder), "회의")["files"], [])
        self.assertEqual(len(search(str(folder), "회의", True)["files"]), 1)

    def test_tool_history_and_toggle(self):
        def skill(body):
            src = "---\nname: 회의\ndescription: 준비\n---\n" + body
            return {
                **inspect_package([("SKILL.md", src.encode())]),
                "analysis": "회의 준비",
                "origin": "로컬 파일",
            }

        first = skill("안건 정리")
        apply_tool(self.store, first)
        apply_tool(self.store, skill("안건과 기한 정리"))
        self.app.dispatch("tool.rollback", {"id": first["id"]})
        self.assertEqual(self.store.listing("tools")[0]["digest"], first["digest"])
        self.app.dispatch("tool.toggle", {"id": first["id"], "enabled": False})
        self.assertFalse(self.store.listing("tools")[0]["enabled"])

    def test_agent_definition_and_script_dependency(self):
        s = inspect_package(
            [
                (
                    "meeting.toml",
                    b'name="meeting"\ndescription="Agendas"\ndeveloper_instructions="Create an agenda"',
                )
            ]
        )
        self.assertEqual(s["kind"], "Agent")
        s = inspect_package(
            [
                ("SKILL.md", b"---\nname: agenda\ndescription: meeting\n---\nRead"),
                ("run.py", b""),
            ]
        )
        self.assertEqual(s["blocked"], ["run.py"])
        with self.assertRaises(ValueError):
            apply_tool(self.store, s)

    def test_credential_roundtrip(self):
        self.app.conn.vault.update(notion_key="temporary-test-value")
        self.assertNotIn(b"temporary-test-value", self.app.conn.vault.path.read_bytes())
        self.assertEqual(
            self.app.conn.vault.read()["notion_key"], "temporary-test-value"
        )

    def test_backup_restore(self):
        first = self.store.save_task({"title": "이전 일정"})
        dest = str(Path(self.tmp.name) / "test-backup.sqlite3")
        self.app.dispatch("native.backup", {"path": dest})
        self.app.dispatch("task.delete", {"id": first})
        self.app.dispatch("native.restore", {"path": dest})
        self.assertEqual(self.store.tasks()[0]["id"], first)

    def test_chat_proposal_requires_review(self):
        response = '{"answer":"일정을 확인해 주세요.","action":"create","title":"회의","due":"2026-12-07T14:00"}'
        with patch("main.ai.ask", return_value=response):
            r = self.app.dispatch("chat", {"text": "월요일 두 시 회의 추가"})
        self.assertEqual(r["action"]["title"], "회의")
        self.assertFalse(self.store.tasks())
        self.assertEqual(len(self.store.listing("messages")), 2)


if __name__ == "__main__":
    unittest.main()
