import tempfile
import unittest
from unittest.mock import patch

from main import App


class PersonalizeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = App(folder.name)
        self.api = self.app.dispatch

    def apply(self, changes):
        review = self.api("personal.preview", {"changes": changes})
        return self.api("personal.apply", {"changes": changes, "baseline": review["baseline"], "confirmed": True})

    def test_chat_layout_proposal_is_local_and_requires_confirmation(self):
        with patch("main.ai.ask", side_effect=AssertionError("Preference requests must stay local")):
            answer = self.api("chat", {"text": "오늘 화면에서 뉴스는 접어두고 회신 대기를 맨 위로 올려줘"})
        change = answer["action"]
        self.assertEqual(change["action"], "personal_change")
        self.assertNotIn("home_layout", self.app.store.settings())
        preview = self.api("personal.preview", {"changes": change["changes"]})
        self.assertEqual(len(preview["rows"]), 1)
        with self.assertRaises(ValueError):
            self.api("personal.apply", {"changes": change["changes"], "baseline": preview["baseline"]})
        self.apply(change["changes"])
        self.assertEqual(self.app.store.settings()["home_layout"], {"pinned": ["followups"], "folded": ["news"]})
        entry = self.api("personal.history", {})["history"][0]
        self.api("personal.undo", {"id": entry["id"]})
        self.assertEqual(self.app.store.settings()["home_layout"], {"pinned": [], "folded": []})

    def test_stale_preview_and_older_same_setting_undo_are_rejected(self):
        dark = [{"key": "theme", "value": "midnight"}]
        preview = self.api("personal.preview", {"changes": dark})
        self.api("settings", {"theme": "desk"})
        with self.assertRaisesRegex(ValueError, "설정이 달라졌습니다"):
            self.api("personal.apply", {"changes": dark, "baseline": preview["baseline"], "confirmed": True})
        self.apply(dark)
        self.apply([{"key": "theme", "value": "lounge"}])
        self.apply(dark)
        latest, _, earliest = self.api("personal.history", {})["history"]
        self.assertTrue(latest["can_undo"])
        self.assertFalse(earliest["can_undo"])
        with self.assertRaisesRegex(ValueError, "최근 변경"):
            self.api("personal.undo", {"id": earliest["id"]})

    def test_newsletter_is_distinct_from_news_and_unknown_settings_cannot_be_changed(self):
        change = self.api("chat", {"customize": True, "text": "노동뉴스레터를 접어줘"})["action"]
        self.assertEqual(change["changes"], [{"key": "panel", "panel": "newsletter", "value": "fold"}])
        for changes in ([{"key": "browser", "value": "anything"}], [{"key": "panel", "panel": ["news"], "value": "pin"}]):
            with self.assertRaises(ValueError):
                self.api("personal.preview", {"changes": changes})

    def test_chat_feedback_prepares_content_without_submitting_or_replacing_draft(self):
        with patch.object(self.app.feedback, "submit", side_effect=AssertionError("Do not submit a chat draft")):
            result = self.api("chat", {"text": "개선 요청: Drive 파일 선택 버튼 이름을 바꿔 주세요."})
        self.assertEqual(result["action"], {"action": "personal_feedback", "detail": "Drive 파일 선택 버튼 이름을 바꿔 주세요."})
        self.assertEqual(self.app.feedback.draft().get("title", ""), "")
