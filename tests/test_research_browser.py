from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from main import App


class ResearchBrowserTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = App(folder.name)
        self.advice = self.app.advisory
        self.case = self.new_case()

    def new_case(self):
        return self.advice.save_case(
            {
                "category": "wages",
                "question": "합성 문서 조회",
                "facts": "익명 테스트",
                "event_date": "2026-01-10",
            }
        )

    def test_native_browser_opens_only_validated_destination_and_reports_completion(
        self,
    ):
        for request in [
            {"site": "lbox", "url": "https://example.invalid/?foo=private"},
            {
                "site": "document",
                "url": "https://www.law.go.kr/LSW/precInfoP.do?precSeq=1&OC=private",
            },
        ]:
            with self.subTest(site=request["site"]):
                result = self.app.dispatch("advisory.browser", request)
                ident = {"id": result["id"]}
                self.assertNotIn("private", result["url"])
                self.assertEqual(
                    self.app.dispatch("advisory.browser_status", ident)["status"],
                    "queued",
                )
                self.assertEqual(
                    self.app.dispatch("native.poll", {})["command"],
                    {
                        "action": "research-browser",
                        "id": result["id"],
                        "url": result["url"],
                    },
                )
                self.assertEqual(self.app.dispatch("native.poll", {})["command"], {})
                self.app.dispatch("native.research_result", {**ident, "opened": True})
                self.assertEqual(
                    self.app.dispatch("advisory.browser_status", ident)["status"],
                    "opened",
                )
        with self.assertRaises(ValueError):
            self.app.dispatch(
                "advisory.browser",
                {"site": "document", "url": "https://lbox.kr/private"},
            )

    def test_expired_browser_request_is_never_launched(self):
        with patch("main.time.monotonic", return_value=100):
            result = self.app.dispatch("advisory.browser", {"site": "law"})
        with patch("main.time.monotonic", return_value=110.1):
            self.assertEqual(self.app.dispatch("native.poll", {})["command"], {})
            self.assertEqual(
                self.app.dispatch("advisory.browser_status", result)["status"],
                "expired",
            )

    def test_popup_browser_uses_current_saved_selection_after_restart(self):
        self.assertIsNone(self.app.dispatch("native.popup_browser", {})["browser"])
        self.app.dispatch("settings", {"browser": "edge"})
        self.app.dispatch("desktop", {"action": "popup", "page": "settings"})
        self.app.dispatch("settings", {"browser": "chrome"})
        self.assertEqual(self.app.dispatch("native.popup_browser", {}), {"browser": "chrome"})
        self.assertEqual(self.app.dispatch("native.poll", {})["command"],
                         {"action": "popup", "page": "settings"})
        restarted = App(self.app.store.folder)
        self.assertEqual(restarted.dispatch("native.popup_browser", {}), {"browser": "chrome"})
        self.assertEqual(restarted.state()["settings"]["browser"], "chrome")

    def test_document_registration_reuses_only_the_case_bound_public_read(self):
        record = {
            "target": "prec",
            "document_id": "4",
            "title": "합성 판례",
            "document_type": "판례",
            "source": "국가법령정보센터",
            "reference_number": "확인번호",
            "issued_date": "2022-09-01",
            "effective_date": "",
            "source_url": "https://www.law.go.kr/LSW/precInfoP.do?precSeq=4",
            "original_text": "합성 테스트 문구를 등록했습니다.",
        }
        with patch.object(self.advice, "_fetch_source", return_value=record) as fetch:
            key = {"id": self.case["id"], "target": "prec", "document_id": "4"}
            with patch("advisory.monotonic", return_value=100):
                view = self.advice.fetch(key)
            token = {
                **key,
                "source_token": view["source_token"],
                "excerpt": "합성 테스트 문구",
            }
            other = self.new_case()
            with patch("advisory.monotonic", return_value=105):
                with self.assertRaisesRegex(ValueError, "문서가 바뀌었습니다"):
                    self.advice.attach(
                        {**token, "id": other["id"], "revision": other["revision"]}
                    )
                with self.assertRaisesRegex(ValueError, "문서가 바뀌었습니다"):
                    self.advice.attach(
                        {**token, "revision": self.case["revision"], "document_id": "5"}
                    )
                merged = self.advice.attach(
                    {**token, "revision": self.case["revision"]}
                )
            self.assertEqual(merged["sources"][0]["verification"], "api")
            with patch("advisory.monotonic", return_value=701):
                with self.assertRaisesRegex(ValueError, "확인 시간이 지났거나"):
                    self.advice.attach({**token, "revision": merged["revision"]})
            fetch.assert_called_once()

    def test_late_search_does_not_replace_results_or_change_record_revision(self):
        with patch("advisory.monotonic", side_effect=[120, 130]), patch(
            "advisory.LawGoKr"
        ) as source:
            source.return_value.search.return_value = [{"title": "늦은 응답"}]
            response = self.advice.search(
                {
                    "id": self.case["id"],
                    "revision": self.case["revision"],
                    "target": "prec",
                    "query": "합성",
                    "public_query": True,
                }
            )
        self.assertEqual(response["rows"], [])
        self.assertIn("대기", response["error"])
        after = self.advice.get(self.case["id"])
        self.assertEqual(after["revision"], self.case["revision"])
        self.assertEqual(after["searches"], [])


if __name__ == "__main__":
    unittest.main()
