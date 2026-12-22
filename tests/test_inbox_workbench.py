import json
import tempfile
import unittest
from unittest.mock import patch

from main import App


class MailWorkbenchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = App(folder.name)
        self.inbox = self.app.inbox_workbench
        self.configured = patch.object(self.app.conn, "configured", return_value={
            "Gmail": True, "네이버": True, "다음": True, "Notion": False,
        })
        self.configured.start()
        self.addCleanup(self.configured.stop)

    def record(self, provider, n, body=None):
        self.app.store.record_items([{
            "id": f"{provider}:{n}", "provider": provider, "title": f"{provider} 업무 {n:03}",
            "body": body or "원문 근거 문장입니다. 회신을 요청합니다.",
            "origin": "", "updated": f"2026-12-20T12:{n//60:02}:{n%60:02}",
        }])

    def reply(self, prompt, engine, **kwargs):
        mails = json.loads(prompt.split("\n")[-1])
        groups = {}
        for mail in mails:
            groups.setdefault(mail["provider"], []).append(mail)
        return json.dumps({"mailboxes":[{"provider":p, "items":[
            {"ref":rows[0]["ref"],"priority":"action","quote":"회신을 요청합니다.",
             "summary":p + " 업무 회신 요청","action":"회신 확인"}]} for p,rows in groups.items()]}, ensure_ascii=False)

    def test_balanced_batch_cache_and_only_changed_provider(self):
        for provider in ("Gmail","네이버","다음"):
            for n in range(26):
                self.record(provider,n)
        with patch.object(self.app.conn,"ask_mail",side_effect=self.reply) as ask:
            self.assertTrue(self.inbox.briefing()["needs_refresh"])
            self.assertTrue(self.app.dispatch("inbox.brief",{})["started"])
            payload = json.loads(ask.call_args.args[0].split("\n")[-1])
            self.assertEqual(len(payload),60)
            for p in ("Gmail","네이버","다음"):
                self.assertEqual(len([r for r in payload if r["provider"]==p]),20)
            self.assertTrue(all(g["status"]=="ready" and g["items"] for g in self.inbox.briefing()["groups"]))
            self.assertFalse(self.app.dispatch("inbox.brief",{})["started"])
            self.assertEqual(ask.call_count,1)
            self.record("네이버",27)
            self.assertTrue(self.inbox.briefing()["needs_refresh"])
            self.app.dispatch("inbox.brief",{})
            self.assertEqual({r["provider"] for r in json.loads(ask.call_args.args[0].split("\n")[-1])},{"네이버"})
            self.assertEqual(ask.call_count,2)

    def test_invalid_source_and_failure_backoff(self):
        self.record("Gmail",1)
        wrong={"mailboxes":[{"provider":"Gmail","items":[{"ref":"M1","priority":"action","quote":"없는 내용입니다","summary":"허위"}]}]}
        with patch.object(self.app.conn,"ask_mail",return_value=json.dumps(wrong)) as ask:
            with self.assertRaises(ValueError):
                self.app.dispatch("inbox.brief",{})
            self.assertEqual(self.inbox.briefing()["groups"][0]["status"],"error")
            self.assertFalse(self.inbox.briefing()["groups"][0]["items"])
            self.assertFalse(self.app.dispatch("inbox.brief",{})["started"])
            self.assertEqual(ask.call_count,1)

    def test_new_input_invalidates_old_record_and_auto_off(self):
        self.record("Gmail",1)
        with patch.object(self.app.conn,"ask_mail",side_effect=self.reply) as ask:
            self.app.dispatch("inbox.brief",{})
            self.app.dispatch("settings",{"inbox_auto_brief":False})
            self.record("Gmail",1,"변경된 원문입니다. 회신을 요청합니다.")
            self.assertFalse(self.inbox.briefing()["groups"][0]["items"])
            self.assertFalse(self.app.dispatch("inbox.brief",{})["started"])
            self.app.dispatch("inbox.brief",{"force":True})
            self.assertEqual(ask.call_count,2)

    def test_local_pagination_and_body_search_beyond_dashboard_limit(self):
        for n in range(260):
            self.record("Gmail",n, "찾을 본문 특수 문자 % 기호" if n==0 else "일반 메일")
        self.record("다음",1)
        state=self.app.dispatch("state",{"inbox":{"provider":"Gmail","page":13}})
        listing=state["inbox_workspace"]["listing"]
        self.assertEqual((listing["total"],listing["pages"],listing["page"],len(listing["rows"])),(260,13,13,20))
        found=self.inbox.listing({"provider":"전체","query":"특수 문자 %","page":1})
        self.assertEqual(found["rows"][0]["id"],"Gmail:0")
        self.assertEqual(found["total"],1)
        self.assertEqual(found["counts"]["다음"],1)
