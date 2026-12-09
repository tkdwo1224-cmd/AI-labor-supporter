import base64
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from advisory import BASE_RULES, CHECKS
from advisory_documents import file_text, word_document
from main import App


class AdvisoryWorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = App(tmp.name)
        self.ad = self.app.advisory

    def new(self, date="2026-01-19"):
        return self.ad.save_case({
            "workflow": True, "category": "wages", "event_date": date,
            "question": "홍길동의 합성 근로시간 검토", "facts": "합성 사실 010-1234-5678",
            "redact_terms": "홍길동",
        })

    @staticmethod
    def key(case):
        return {"id": case["id"], "revision": case["revision"]}

    def intake(self, case):
        key = self.key(case)
        preview = self.ad.intake_preview(key)
        self.assertNotIn("홍길동", str(preview))
        self.assertNotIn("010-1234-5678", str(preview))
        with self.assertRaises(ValueError):
            self.ad.reserve_intake({**key, "proof": preview["proof"]})
        started, payload, mode = self.ad.reserve_intake({**key, "confirmed": True, "proof": preview["proof"]})
        with self.assertRaises(ValueError):
            self.ad.reserve_intake({**key, "confirmed": True, "proof": preview["proof"]})
        with patch.object(self.ad, "_call", return_value={
            "issues": ["근로시간"], "blocking": [], "follow_up": ["자료 확인"], "topics": ["hours", "홍길동"],
        }) as ask:
            self.ad.run(started, payload, mode)
        self.assertEqual(ask.call_args.args[2], preview["payload"])
        return self.ad.get(case["id"])

    def attach(self, case):
        case = self.ad.attach({
            **self.key(case), "source_url": "https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq=1",
            "document_type": "법령", "title": "합성 법령", "reference_number": "공포 1",
            "effective_date": "2025-01-01", "original_text": "합성 원문입니다.\n외부에 전송하지 않을 전문",
            "excerpt": "합성 원문입니다.", "checked": True, "allow_ai": True,
        })
        return self.ad.record_counter_search({
            **self.key(case), "source_url": "https://www.law.go.kr/LSW/precInfoP.do?precSeq=4",
            "checked": True, "notes": "반대 근거 합성 대조를 했습니다.",
        })

    def draft_and_approve(self, case):
        case = self.attach(case)
        preview = self.ad.preview(self.key(case))
        self.assertNotIn("전송하지 않을 전문", str(preview))
        self.assertEqual(preview["payload"]["issues_for_writer"]["issues"], ["근로시간"])
        started, payload, mode = self.ad.reserve({**self.key(case), "confirmed": True, "proof": preview["proof"]})
        source = payload["evidence"][0]
        draft = {
            "claims": [{"analysis": "기록을 검토하는 것이 필요합니다.",
                        "citations": [{"evidence_id": source["evidence_id"], "quote": source["excerpt"]}]}],
            "practical_steps": ["출퇴근 기록을 확인하세요."], "follow_up": ["추가 자료를 확인하세요."],
        }
        passed = {"checks": dict.fromkeys(CHECKS, True), "issues": []}
        with patch.object(self.ad, "_call", side_effect=[draft, passed]) as ask:
            self.ad.run(started, payload, mode)
        self.assertEqual([entry.args[0] for entry in ask.call_args_list], ["초안 작성", "독립 법률 검수"])
        self.assertNotIn("reference_examples", ask.call_args_list[1].args[2])
        reviewed = self.ad.get(case["id"])
        self.assertEqual(reviewed["status"], "reviewed")
        self.assertEqual(reviewed["review_log"][0]["issues"], [])
        with self.assertRaises(ValueError):
            self.ad.export({**self.key(reviewed), "format": "docx"})
        return self.ad.approve({
            **self.key(reviewed), "originals": True, "dates": True, "counter": True, "notes": "합성 검증",
        })

    def test_approval_gates_word_and_verified_citations(self):
        approved = self.draft_and_approve(self.intake(self.new()))
        data = self.ad.export({**self.key(approved), "format": "docx"})
        with ZipFile(io.BytesIO(base64.b64decode(data["content"]))) as archive:
            xml = archive.read("word/document.xml").decode()
            self.assertIn("노무자문 승인본", xml)
            self.assertIn("출퇴근 기록을 확인하세요", xml)
            self.assertNotIn("합성 검증", xml)
            self.assertIn("https://", archive.read("word/_rels/document.xml.rels").decode())
        clipboard = self.ad.export({**self.key(approved), "format": "copy"})["text"]
        self.assertIn("공식 출처", clipboard)
        latest = self.ad.edit({**self.key(approved), "claims": ["수정한 결론"], "practical_steps": ""})
        with self.assertRaises(ValueError):
            self.ad.export({**self.key(latest), "format": "docx"})
        self.assertEqual(latest["status"], "edited")

    def test_missing_date_and_restart_resume(self):
        case = self.intake(self.new(""))
        self.assertEqual(case["status"], "blocked")
        self.assertEqual(case["candidates"], [])
        with self.assertRaises(ValueError):
            self.ad.preview(self.key(case))
        key = self.key(case)
        proof = self.ad.intake_preview(key)["proof"]
        self.ad.reserve_intake({**key, "proof": proof, "confirmed": True})
        restarted = App(self.app.store.folder).advisory.get(case["id"])
        self.assertEqual((restarted["status"], restarted["stage"]), ("interrupted", "analysis"))

    def test_automatic_queries_exclude_untrusted_values_and_preserve_errors(self):
        self.app.conn.vault.update(law_oc="test-only")
        laws = []

        class FakeLaw:
            def __init__(self, credential):
                if credential != "test-only":
                    raise AssertionError("configuration")

            def search(self, target, query, *, as_of):
                laws.append((query, as_of))
                if target == "moelCgmExpc":
                    raise ValueError("인증 실패")
                return [{"document_id": "1", "target": target, "title": "공식 후보"}]

        with patch("advisory.LawGoKr", FakeLaw):
            case = self.intake(self.new())
        self.assertTrue(any("근로시간" in query for query, _ in laws))
        self.assertFalse(any("홍길동" in query for query, _ in laws))
        self.assertTrue(case["candidates"])
        self.assertTrue(any(entry["error"] for entry in case["searches"]))
        self.assertFalse(any(entry.get("confirmed") for entry in case["searches"]))
        confirmed = self.ad.approve_research({**self.key(case), "checked": True})
        self.assertTrue(any(entry.get("confirmed") for entry in confirmed["searches"]))

    def test_batch_import_search_and_roundtrip(self):
        raw = word_document([("질의", [("합성 근로시간 010-1234-5678", None)]),
                             ("답변", [("합성 답변", None)])])
        read = self.ad.read_example({"name": "fixture.docx", "content": base64.b64encode(raw).decode()})
        values = [{**read, "category": "wages", "authored_on": "2025-12-01", "issues": "근로시간"},
                  {**read, "answer": "평가 전용 정답", "category": "wages", "evaluation": True}]
        preview = self.ad.examples_preview({"items": values})
        self.assertNotIn("010-1234-5678", str(preview))
        self.assertEqual(self.ad.examples_commit({**preview, "confirmed": True})["count"], 2)
        self.assertEqual(self.ad.examples_commit({**preview, "confirmed": True})["count"], 0)
        found = self.ad.case_examples(self.key(self.new()))["items"]
        self.assertEqual(len(found), 1)
        self.assertIn("합성 답변", found[0]["answer"])
        with self.assertRaises(ValueError):
            file_text("broken.docx", base64.b64encode(b"invalid").decode())

    def test_guidance_proposal_requires_held_out_scores_and_can_rollback(self):
        approved = self.draft_and_approve(self.intake(self.new()))
        args = self.key(approved)
        proof = self.ad.guidance_preview(args)["proof"]
        rules = {**BASE_RULES, "writing": ["두 문장으로 결론을 시작한다."]}
        with patch.object(self.ad, "_call", return_value={"summary": "제안", "rules": rules}):
            candidate = self.ad.guidance_propose({**args, "confirmed": True, "proof": proof})
        ident = candidate["id"]
        self.assertEqual(self.ad.active_guidance()["id"], "base")
        with self.assertRaises(ValueError):
            self.ad.guidance_activate({"version": ident, "confirmed": True})
        for i in range(10):
            self.ad.example({"category": "wages", "question": f"합성 근로시간 별도 사례 {i}",
                             "answer": f"합성 평가 답변 {i}", "evaluation": True, "confirmed": True})
        with patch.object(self.ad, "_call", return_value={"baseline": "기본 결과", "candidate": "비교 결과"}):
            for row in self.ad.guidance_list()["evaluation"]:
                request = {"version": ident, "example_id": row["id"]}
                p = self.ad.guidance_eval_preview(request)
                self.ad.guidance_evaluate({**request, "confirmed": True, "proof": p["proof"]})
                self.ad.guidance_score({**request, "safe": True, "style": True, "issues": True})
        self.assertEqual(self.ad.guidance_activate({"version": ident, "confirmed": True})["id"], ident)
        self.assertEqual(self.ad.guidance_activate({"version": "base", "confirmed": True})["id"], "base")
        self.assertEqual(self.ad.guidance_activate({"version": ident, "confirmed": True})["id"], ident)
        self.assertEqual(self.ad.case_examples(self.key(approved))["items"], [])


if __name__ == "__main__":
    unittest.main()
