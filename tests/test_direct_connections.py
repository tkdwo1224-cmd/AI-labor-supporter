import base64
from email.message import EmailMessage
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from connections import Connections, gmail_text
from storage import Store


class DirectConnectionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = Store(self.directory.name)
        self.conn = Connections(self.store)

    def test_html_mail_collects_visible_text_without_signatures_from_markup(self):
        markup = """<!DOCTYPE html><html><head><title>템플릿 제목</title><style>
        #outlook a { padding:0; } div { margin:0; }</style></head><body>
        <!--[if mso]><xml><o:PixelsPerInch>96</o:PixelsPerInch></xml><![endif]-->
        <style>@media only screen { p { color: teal; } }</style>
        <div style="display: none !important">미리보기용 숨김</div>
        <script>show('실행 코드');</script><p>결제가 &amp; 취소되었습니다.</p>
        <table><tr><td>취소 금액</td><td>5,000원</td></tr></table>
        <img src="https://example.invalid/track"><p><a href="https://example.invalid/?code=1">상세 내역</a></p>
        </body></html>"""
        mime = EmailMessage()
        mime["Subject"] = "HTML 영수증"
        mime.set_content(markup, subtype="html")
        mime.add_attachment("첨부 문서")
        with patch("connections.imaplib.IMAP4_SSL") as server:
            box = server.return_value.__enter__.return_value
            box.select.return_value = "OK", [b"1"]
            box.response.return_value = "UIDVALIDITY", [b"12"]
            box.uid.side_effect = [("OK", [b"19"]), ("OK", [(b"1", mime.as_bytes())])]
            self.conn.setup({"service":"다음", "daum_user":"demo@example.invalid", "daum_password":"app-pass"})
        expected = "결제가 & 취소되었습니다.\n취소 금액 5,000원\n상세 내역"
        self.assertEqual(self.store.listing("inbox")[0]["preview"], expected)

        def part(mime_type, value, name=""):
            return {"mimeType": mime_type, "filename": name,
                    "body": {"data": base64.urlsafe_b64encode(value.encode()).decode()}}
        html = part("text/html", markup)
        payload = {"mimeType": "multipart/mixed", "parts": [
            {"mimeType": "multipart/alternative", "parts": [part("text/plain", ""), html]},
            part("text/plain", "첨부 문서", "첨부.txt"),
        ]}
        self.assertEqual(gmail_text(payload), expected)
        payload["parts"][0]["parts"][0] = part("text/plain", "직접 작성한 본문")
        self.assertEqual(gmail_text(payload), "직접 작성한 본문")

    def test_existing_mail_style_is_cleaned_without_fetching_again(self):
        body = """  #outlook a { padding:0; }
        body { margin:0;padding:0;-webkit-text-size-adjust:100%; }
        table, td { border-collapse:collapse;mso-table-lspace:0pt; }

        96

        .mj-outlook-group-fix { width:100% !important; }
        @import url(https://example.invalid/fonts.css);
        @media only screen and (min-width:480px) { .mj-column-per-100 { width:100%; } }
        결제 취소가 완료되었습니다.
        96
        """
        row = {"id":"receipt","provider":"다음","title":"결제","body":body,"origin":"","updated":"2030-01-01"}
        self.store.record_items([row, {**row, "id":"legit", "body":"CSS 작성 예시\n#outlook a { padding:0; }"},
                                 {**row, "id":"notion", "provider":"Notion"}])
        with self.store.db() as db:
            db.execute("DELETE FROM settings WHERE k='mail_body_cleanup_1'")
            db.execute("UPDATE inbox SET summary='이전 요약' WHERE id='receipt'")
        migrated = {item["id"]: item for item in Store(self.directory.name).listing("inbox")}
        self.assertEqual(migrated["receipt"]["preview"], "결제 취소가 완료되었습니다.\n        96")
        self.assertEqual(migrated["receipt"]["summary"], "")
        self.assertEqual(migrated["legit"]["preview"], "CSS 작성 예시\n#outlook a { padding:0; }")
        self.assertEqual(migrated["notion"]["preview"], body)

    def test_three_imap_services_authenticate_and_import(self):
        for service, prefix, host in [
            ("Gmail", "gmail", "imap.gmail.com"),
            ("네이버", "naver", "imap.naver.com"),
            ("다음", "daum", "imap.daum.net"),
        ]:
            with (
                self.subTest(service=service),
                patch("connections.imaplib.IMAP4_SSL") as server,
            ):
                box = server.return_value.__enter__.return_value
                box.select.return_value = "OK", [b"1"]
                box.response.return_value = "UIDVALIDITY", [b"12"]
                msg = b"Subject: Meeting\r\nMessage-ID: <1@example.invalid>\r\n\r\nMeeting at 2."
                box.uid.side_effect = [("OK", [b"7"]), ("OK", [(b"1", msg)])]
                result = self.conn.setup(
                    {
                        "service": service,
                        prefix + "_user": "demo@example.invalid",
                        prefix + "_password": "abcd efgh ijkl mnop"
                        if prefix == "gmail"
                        else "app-pass",
                    }
                )
                self.assertEqual(server.call_args.args[:2], (host, 993))
                box.select.assert_called_once_with("INBOX", readonly=True)
                box.login.assert_called_once_with(
                    "demo@example.invalid",
                    "abcdefghijklmnop" if prefix == "gmail" else "app-pass",
                )
                self.assertEqual(result["count"], 1)
                self.assertTrue(self.conn.status()[service])
        self.assertEqual(
            {x["provider"] for x in self.store.listing("inbox")},
            {"Gmail", "네이버", "다음"},
        )

    def test_failed_replacement_retains_previous_credentials(self):
        self.conn.vault.update(daum_user="existing", daum_password="saved")
        self.assertFalse(self.conn.status()["다음"])
        with patch.object(self.conn, "imap_mail", side_effect=ValueError("인증 거절")):
            with self.assertRaisesRegex(ValueError, "인증 거절"):
                self.conn.setup(
                    {"service": "다음", "daum_user": "new", "daum_password": "new-pass"}
                )
        self.assertEqual(self.conn.vault.read()["daum_user"], "existing")
        self.assertFalse(self.conn.status()["다음"])

    def test_notion_picker_and_confirmation(self):
        result = {
            "results": [
                {
                    "id": "abc",
                    "object": "page",
                    "properties": {
                        "n": {"type": "title", "title": [{"plain_text": "회의록"}]}
                    },
                },
                {
                    "id": "def",
                    "object": "data_source",
                    "title": [{"plain_text": "업무"}],
                },
            ]
        }
        with patch("connections.request_json", return_value=result):
            pages = self.conn.notion_pages("fixture")["pages"]
        self.assertEqual([p["title"] for p in pages], ["회의록", "업무"])
        self.assertFalse(self.conn.vault.read())
        with patch.object(self.conn, "notion", return_value=[]):
            self.conn.setup(
                {
                    "service": "Notion",
                    "notion_key": "test",
                    "notion_id": "0" * 32,
                    "notion_type": "page",
                }
            )
        self.assertTrue(self.conn.status()["Notion"])

    def test_notion_rejects_email_or_missing_target_without_contacting_notion(self):
        with patch("connections.request_json") as request:
            for value, message in [("reader@example.invalid", "이메일"), ("", "페이지를 선택")]:
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, message):
                    self.conn.setup({"service": "Notion", "notion_key": "test", "notion_id": value})
            request.assert_not_called()
        self.assertFalse(self.conn.status()["Notion"])
        self.assertFalse(self.conn.vault.read())

    def test_notion_page_link_ignores_view_and_block_ids(self):
        page_id, other = "a" * 32, "b" * 32
        link = f"https://www.notion.so/team/Plan-{page_id}?v={other}#{other}"
        responses = [{"id": page_id}, {"results": []}]
        with patch("connections.request_json", side_effect=responses) as request:
            self.conn.setup({"service": "Notion", "notion_key": "test", "notion_id": link})
        self.assertEqual(request.call_args_list[0].args[0], f"https://api.notion.com/v1/pages/{page_id}")
        self.assertTrue(self.conn.status()["Notion"])

    def test_notion_authenticated_account_survives_empty_search_and_restart(self):
        profile = {"type": "bot", "id": "bot-id", "name": "하루 비서", "bot": {"workspace_name": "테스트"}}
        with patch("connections.request_json", return_value=profile) as request:
            account = self.conn.notion_authenticate("fixture-token")
        request.assert_called_once_with("https://api.notion.com/v1/users/me", self.conn.notion_headers("fixture-token"))
        reopened = Connections(self.store)
        self.assertEqual(reopened.notion_state()["account"], account)
        self.assertNotIn("fixture-token", str(reopened.notion_state()))
        with patch("connections.request_json", return_value={"results": [], "has_more": False}):
            self.assertEqual(reopened.notion_pages("", ref=account["ref"])["pages"], [])
        self.assertFalse(reopened.configured()["Notion"])
        page_id = "a" * 32
        with patch("connections.request_json", side_effect=[{"id": page_id}, {"results": []}]):
            self.assertEqual(reopened.setup({"service":"Notion","notion_ref":account["ref"],"notion_id":page_id,"notion_type":"page"})["count"], 1)
        self.assertTrue(reopened.status()["Notion"])

    def test_notion_failed_auth_and_failed_replacement_preserve_working_target(self):
        self.conn.vault.update(notion_key="working-token", notion_id="a" * 32)
        profile = {"type":"bot","id":"test","bot":{}}
        with patch("connections.request_json", return_value=profile):
            old = self.conn.notion_authenticate("")
            new = self.conn.notion_authenticate("candidate-token")
        with patch("connections.request_json", side_effect=ValueError("Notion denied")):
            with self.assertRaisesRegex(ValueError, "denied"):
                self.conn.notion_authenticate("bad-token")
            with self.assertRaisesRegex(ValueError, "denied"):
                self.conn.setup({"service":"Notion","notion_ref":new["ref"],"notion_id":"b"*32})
        with self.assertRaisesRegex(ValueError, "변경"):
            self.conn.notion_pages("", ref=old["ref"])
        self.assertEqual(self.conn.vault.read()["notion_key"], "working-token")
        self.assertEqual(self.conn.notion_saved_key(new["ref"]), "candidate-token")

    def test_unexpected_notion_response_is_not_reported_as_zero_pages(self):
        for response in [{}, {"results":[{"object":"unknown"}]}]:
            with patch("connections.request_json", return_value=response), self.assertRaises(ValueError):
                self.conn.notion_pages("fixture")

    def test_oauth_changes_only_after_successful_exchange(self):
        self.conn.vault.update(client_id="previous", refresh_token="previous-token")
        self.conn.port = 1234
        result = self.conn.setup(
            {
                "service": "Gmail",
                "method": "oauth",
                "client_id": "123-demo.apps.googleusercontent.com",
                "client_secret": "fixture",
            }
        )
        self.assertIn("code_challenge=", result["url"])
        self.assertEqual(self.conn.vault.read()["client_id"], "previous")
        with (
            patch(
                "connections.request_json", return_value={"refresh_token": "new-token"}
            ),
            patch.object(self.conn, "gmail", return_value=([], {"last": "1"})),
        ):
            self.conn.callback(next(iter(self.conn.oauth)), "code")
        self.assertEqual(self.conn.vault.read()["gmail_mode"], "oauth")
        self.assertTrue(self.conn.status()["Gmail"])
