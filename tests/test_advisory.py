import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from advisory import Advisory, CHECKS
from connections import Vault
from legal_sources import BODY_FIELDS, LawGoKr, SOURCES, official_link
from main import App
from storage import Store


class AdvisoryTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = Store(self.folder.name)
        self.vault = Vault(self.store.folder)
        self.flow = Advisory(self.store, self.vault)

    def case(self):
        case = self.flow.save_case(
            {
                "category": "wages",
                "event_date": "2026-03-01",
                "question": "합성고객의 근로시간 질의",
                "facts": "연락처 010-1234-5678",
                "redact_terms": "합성고객",
            }
        )
        return self.flow.record_counter_search(
            {
                **self.ref(case),
                "checked": True,
                "notes": "형식 검증용 반대 근거 확인",
                "source_url": "https://www.law.go.kr/LSW/precInfoP.do?precSeq=1",
            }
        )

    def attach(self, case, **changes):
        entry = {
            "document_type": "법령",
            "title": "형식 검증용 예시",
            "reference_number": "예시 1",
            "source_url": "https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq=1",
            "effective_date": "2026-01-01",
            "original_text": "테스트용 원문 문장입니다. 원문 전체용 문장.",
            "excerpt": "테스트용 원문 문장입니다.",
            "allow_ai": True,
            "checked": True,
        }
        return self.flow.attach(
            {**entry, **changes, "id": case["id"], "revision": case["revision"]}
        )

    @staticmethod
    def ref(case):
        return {"id": case["id"], "revision": case["revision"]}

    def start(self, case, mode="generate"):
        options = {**self.ref(case), "mode": mode}
        preview = self.flow.preview(options)
        return self.flow.reserve(
            {**options, "proof": preview["proof"], "confirmed": True}
        )

    @staticmethod
    def draft(case, quote=None):
        source = case["sources"][0]
        return {
            "claims": [
                {
                    "analysis": "기록을 확인한 뒤 판단합니다.",
                    "citations": [
                        {
                            "evidence_id": source["evidence_id"],
                            "quote": quote or source["excerpt"],
                        }
                    ],
                }
            ],
            "follow_up": ["기록 확인"],
        }

    def test_preview_only_contains_allowed_redacted_payload_and_bound_revision(self):
        case = self.attach(self.case())
        case = self.attach(
            case,
            allow_ai=False,
            title="로컬 자료",
            original_text="로컬 참고 전용",
            excerpt="로컬 참고 전용",
        )
        snapshot = self.flow.preview(self.ref(case))
        payload = json.dumps(snapshot["payload"], ensure_ascii=False)
        for secret in (
            "합성고객",
            "010-1234-5678",
            "로컬 참고 전용",
            "원문 전체용 문장",
        ):
            self.assertNotIn(secret, payload)
            self.assertNotIn(secret.encode(), self.store.path.read_bytes())
        self.assertNotIn("original_text", case["sources"][0])
        self.assertEqual(len(snapshot["payload"]["evidence"]), 1)
        new = self.attach(case, original_text="다른 원문", excerpt="다른 원문")
        with self.assertRaisesRegex(ValueError, "미리보기"):
            self.flow.reserve(
                {**self.ref(new), "proof": snapshot["proof"], "confirmed": True}
            )
        with self.assertRaisesRegex(ValueError, "원문 링크"):
            self.attach(new, source_url="https://lbox.kr/v2/private")

    def test_repair_independent_review_and_human_approval_invalidation(self):
        case = self.attach(self.case())
        candidate = self.draft(case)
        checks = {"checks": {key: True for key in CHECKS}, "issues": []}
        with patch.object(
            self.flow,
            "_call",
            side_effect=[
                {"issues": []},
                self.draft(case, "판례 원문에 존재하지 않는 문구"),
                candidate,
                checks,
            ],
        ) as proc:
            self.flow.run(*self.start(case))
        self.assertEqual(
            [x.args[0] for x in proc.call_args_list],
            ["쟁점 분석", "초안 작성", "초안 수정", "독립 법률 검수"],
        )
        case = self.flow.get(case["id"])
        self.assertEqual(case["status"], "reviewed")
        with self.assertRaises(ValueError):
            self.flow.export({**self.ref(case), "approved": True})
        case = self.flow.approve(
            {
                **self.ref(case),
                "dates": True,
                "counter": True,
                "originals": True,
                "notes": "원문과 시행일 대조",
            }
        )
        exported = self.flow.export({**self.ref(case), "approved": True})["markdown"]
        self.assertIn("노무자문 승인본", exported)
        self.assertIn("lsiSeq=1", exported)
        case = self.flow.edit(
            {**self.ref(case), "claims": ["판단 문구를 수정했습니다."]}
        )
        self.assertEqual(case["status"], "edited")
        self.assertFalse(case["approved_at"])
        with patch.object(self.flow, "_call", return_value=checks) as proc:
            self.flow.run(*self.start(case, mode="verify"))
        proc.assert_called_once()
        self.assertEqual(self.flow.get(case["id"])["status"], "reviewed")

    def test_future_statute_and_restart_prevent_approval(self):
        case = self.attach(self.case(), effective_date="2026-10-01")
        with patch.object(
            self.flow, "_call", side_effect=[{}, self.draft(case), self.draft(case)]
        ):
            self.flow.run(*self.start(case))
        stopped = self.flow.get(case["id"])
        self.assertEqual(stopped["status"], "blocked")
        with self.assertRaises(ValueError):
            self.flow.approve(self.ref(stopped))
        self.start(stopped)
        recovered = Advisory(self.store, self.vault).get(stopped["id"])
        self.assertEqual(recovered["status"], "interrupted")
        self.assertEqual(len(recovered["sources"]), 1)

    def test_counter_evidence_failure_leads_to_one_rewrite_then_hold(self):
        case = self.attach(self.case())
        check = {
            "checks": {key: key != "counter_evidence" for key in CHECKS},
            "issues": [],
        }
        candidate = self.draft(case)
        with patch.object(
            self.flow, "_call", side_effect=[{}, candidate, check, candidate, check]
        ) as proc:
            self.flow.run(*self.start(case))
        self.assertEqual(proc.call_count, 5)
        stopped = self.flow.get(case["id"])
        self.assertEqual(stopped["status"], "blocked")
        self.assertIn("반대 근거·후속 해석 확인 필요", stopped["report"])

    def test_auth_failure_keeps_case_and_works_with_manual_fallback(self):
        current = self.case()
        result = self.flow.search(
            {
                **self.ref(current),
                "target": "law",
                "query": "근로기준법",
                "public_query": True,
            }
        )
        self.assertFalse(result["rows"])
        self.assertIn("인증값", result["error"])
        self.assertEqual(
            self.attach(result["case"])["sources"][0]["verification"], "reviewer"
        )

    def test_clause_effective_date_overrides_document_effective_date(self):
        case = self.case()
        self.vault.update(law_oc="fixture")
        with patch("advisory.LawGoKr") as connector:
            connector.return_value.fetch.return_value = {
                "document_type": "법령",
                "source": "국가법령정보센터",
                "title": "시행일 테스트",
                "document_id": "1",
                "reference_number": "예시 1",
                "target": "law",
                "source_url": "https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq=1",
                "issued_date": "",
                "effective_date": "2026-01-01",
                "original_text": "기존 조문\n새 조문",
                "effective_parts": [[0, 5, "2026-01-01"], [6, 10, "2026-10-01"]],
            }
            data = self.flow.attach(
                {
                    **self.ref(case),
                    "target": "law",
                    "document_id": "1",
                    "excerpt": "새 조문",
                    "allow_ai": True,
                }
            )
        self.assertEqual(data["sources"][0]["effective_date"], "2026-10-01")

    def test_older_backup_recreates_advisory_tables_without_losing_tasks(self):
        archive = self.store.folder / "old.db"
        with self.store.db() as src, closing(sqlite3.connect(archive)) as old, old:
            src.backup(old)
            old.execute("DROP TABLE advisory_cases")
            old.execute("DROP TABLE advisory_examples")
            old.execute(
                "INSERT INTO tasks(id,title,status,updated) VALUES ('old','legacy task','open','2026-01-01')"
            )
        app = App(self.store.folder)
        app.dispatch("native.restore", {"path": str(archive)})
        self.assertEqual(app.advisory.list()["cases"], [])
        self.assertEqual(app.store.tasks()[0]["title"], "legacy task")

    def test_worker_completion_does_not_mutate_start_response(self):
        case = self.attach(self.case())
        app = App(self.store.folder)
        request = self.ref(case)
        preview = app.advisory.preview(request)
        with patch("main.ai.find_codex", return_value="fixture"), patch(
            "main.threading.Thread"
        ) as thread:

            def finish():
                case_in_worker = thread.call_args.kwargs["args"][0]
                case_in_worker["status"] = "reviewed"

            thread.return_value.start.side_effect = finish
            started = app.dispatch(
                "advisory.run",
                {**request, "proof": preview["proof"], "confirmed": True},
            )
        self.assertEqual(started["status"], "running")


class OfficialAdapterTests(unittest.TestCase):
    def test_list_and_body_for_each_document_type(self):
        for kind, (_, ids, titles, parameter) in SOURCES.items():
            with self.subTest(kind=kind):
                fixture = {
                    ids[0]: "123",
                    titles[0]: "공식 응답 형식 예시",
                    "시행일자": "20260301",
                }
                with patch("legal_sources._request", autospec=True) as request:
                    request.side_effect = [
                        {"search": {"totalCnt": "1", "records": [fixture]}},
                        {
                            "detail": {
                                **fixture,
                                BODY_FIELDS[kind][0]: "형식 검증<br>발췌 원문",
                            }
                        },
                    ]
                    connector = LawGoKr("fixture-oc", request)
                    results = connector.search(
                        kind,
                        "합성 검색어",
                        as_of="2026-03-01",
                        exact_ref=kind == "prec",
                    )
                    self.assertEqual(results[0]["effective_date"], "2026-03-01")
                    data = connector.fetch(kind, results[0]["document_id"])
                    self.assertIn("발췌 원문", data["original_text"])
                    self.assertNotIn("fixture-oc", data["source_url"])
                    self.assertEqual(request.call_args.args[1][parameter], "123")
                    if kind == "lsHistory":
                        self.assertEqual(
                            request.call_args_list[0].args[1]["efYd"],
                            "19000101~20260301",
                        )
                    if kind == "prec":
                        self.assertIn("nb", request.call_args_list[0].args[1])

    def test_auth_error_is_not_a_zero_result(self):
        with patch("legal_sources.build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = (
                '{"result":"사용자 정보 검증에 실패하였습니다."}'.encode()
            )
            with self.assertRaisesRegex(ValueError, "사용자 검증"):
                LawGoKr("fixture").search("law", "근로기준법")

    def test_public_reference_links_strip_credentials_and_reject_bad_hosts(self):
        cleaned, agency = official_link(
            "https://www.law.go.kr/LSW/precInfoP.do?precSeq=123&OC=hidden"
        )
        self.assertEqual(cleaned, "https://www.law.go.kr/LSW/precInfoP.do?precSeq=123")
        self.assertEqual(agency, "국가법령정보센터")
        for value in (
            "https://law.go.kr.example.net/x",
            "https://law.go.kr@elsewhere.net/x",
            "https://www.law.go.kr/",
        ):
            with self.assertRaises(ValueError):
                official_link(value)


if __name__ == "__main__":
    unittest.main()
