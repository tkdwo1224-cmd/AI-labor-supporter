"""Local VOC drafts and delivery to the maintainer's intake endpoint."""

from http.client import HTTPException
import json
from pathlib import Path
import re
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from connections import protect


ENDPOINT = re.compile(r"https://script\.google\.com/macros/s/[A-Za-z0-9_-]{10,250}/exec")
REQUEST_ID = re.compile(r"[a-f0-9]{32}")
FIELDS = {"kind": 20, "title": 120, "details": 2400, "expected": 600}
KINDS = ("오류", "사용성 개선", "기능 제안")


class ReceiverRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Apps Script returns its JSON through a Google-hosted, single-use GET URL.
        target = urlsplit(newurl)
        if (code not in (301, 302, 303) or not ENDPOINT.fullmatch(req.full_url)
                or target.scheme != "https" or target.netloc != "script.googleusercontent.com"
                or target.path != "/macros/echo"):
            raise HTTPError(req.full_url, code, "Unrecognized VOC response redirect", headers, fp)
        return Request(newurl, method="GET")


def deliver(endpoint, packet):
    request = Request(endpoint, data=json.dumps(packet, ensure_ascii=False).encode(),
                      headers={"Content-Type": "application/json; charset=utf-8",
                               "Accept": "application/json"}, method="POST")
    try:
        with build_opener(ReceiverRedirect()).open(request, timeout=15) as response:
            raw = response.read(4097)
        if len(raw) > 4096:
            raise ValueError
        result = json.loads(raw)
    except HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308, 401, 403, 404):
            raise ValueError("관리자 접수 주소 또는 접근 설정을 확인해 주세요. 초안을 보관했습니다.") from None
        raise ValueError("접수처 응답을 받지 못했습니다. 잠시 후 같은 초안으로 다시 제출해 주세요.") from None
    except (OSError, URLError, HTTPException, ValueError):
        raise ValueError("접수 확인을 받지 못했습니다. 같은 초안으로 다시 제출해 주세요.") from None
    if not isinstance(result, dict) or result.get("service") != "haru-voc":
        raise ValueError("접수처 응답을 확인하지 못했습니다. 초안을 보관했습니다.")
    if result.get("code") in ("busy", "capacity"):
        raise ValueError("접수처가 잠시 혼잡합니다. 초안을 보관했으니 나중에 다시 제출해 주세요.")
    if result.get("ok") is not True or result.get("receipt") != packet["request_id"]:
        raise ValueError("관리자 접수를 확인하지 못했습니다. 초안을 보관했습니다.")
    return result["receipt"]


class Feedback:
    def __init__(self, store, config, version, pilot):
        self.store, self.version, self.pilot = store, version, pilot
        self.lock = Lock()
        self.endpoint = ""
        try:
            value = json.loads(Path(config).read_text(encoding="utf-8-sig")).get("url", "")
            if isinstance(value, str) and ENDPOINT.fullmatch(value):
                self.endpoint = value
        except (OSError, ValueError, AttributeError):
            pass

    @staticmethod
    def values(data, required=False):
        values = {key: str(data.get(key) or "").strip() for key in FIELDS}
        if values["kind"] not in KINDS:
            raise ValueError("VOC 유형을 선택해 주세요.")
        if any(len(values[key]) > limit for key, limit in FIELDS.items()):
            raise ValueError("VOC 제목 또는 본문의 길이를 확인해 주세요.")
        if required and not (values["title"] and values["details"]):
            raise ValueError("제목과 수정 요청 내용을 입력해 주세요.")
        return values

    @staticmethod
    def read(db):
        row = db.execute("SELECT payload FROM feedback_draft WHERE id=1").fetchone()
        if row:
            try:
                record = json.loads(protect(row[0], decrypt=True))
                if isinstance(record, dict):
                    return record if "form" in record else {"form": record}
            except ValueError:
                pass  # An imported Windows backup may be bound to another account.
        return {}

    def draft(self):
        with self.store.db() as db:
            return self.read(db).get("form", {})

    def save(self, data, *, prepare=False):
        form = self.values(data, required=prepare or data.get("preview") is True)
        if not self.lock.acquire(False):
            raise ValueError("제출 중인 VOC를 먼저 확인해 주세요.")
        try:
            with self.store.db() as db:
                db.execute("BEGIN IMMEDIATE")
                old = self.read(db)
                ident = old.get("request_id") if old.get("form") == form else None
                if not ident:
                    ident = uuid4().hex
                    self.write(db, {"form": form, "request_id": ident})
        finally:
            self.lock.release()
        if prepare:
            return {"form": form, "request_id": ident, "configured": bool(self.endpoint)}
        return form

    @staticmethod
    def write(db, record):
        payload = protect(json.dumps(record, ensure_ascii=False).encode())
        db.execute("INSERT OR REPLACE INTO feedback_draft VALUES(1,?)", (payload,))

    def submit(self, data):
        ident = data.get("request_id")
        if data.get("confirmed") is not True or not isinstance(ident, str) or not REQUEST_ID.fullmatch(ident):
            raise ValueError("접수 내용을 확인한 뒤 제출해 주세요.")
        if not self.lock.acquire(False):
            raise ValueError("이미 VOC를 제출하고 있습니다.")
        try:
            with self.store.db() as db:
                current = self.read(db)
                last = db.execute("SELECT v FROM settings WHERE k='feedback_last_receipt'").fetchone()
            if last and json.loads(last[0]) == ident:
                return {"receipt": ident}
            if current.get("request_id") != ident:
                raise ValueError("초안이 변경되었습니다. 접수 내용을 다시 확인해 주세요.")
            if not self.endpoint:
                raise ValueError("관리자 접수처가 아직 연결되지 않았습니다. 초안을 이 PC에 보관했습니다.")
            # Persist the destination when the first attempt starts. Ambiguous failures retry
            # against the same intake to avoid creating a second row in a different sheet.
            if current.get("destination", self.endpoint) != self.endpoint:
                raise ValueError("접수처가 변경되었습니다. 내용을 수정해 새 초안으로 제출해 주세요.")
            packet = current.get("packet")
            if packet is None:
                browser = self.store.settings().get("browser", "edge")
                packet = {**self.values(current["form"], required=True), "request_id": ident,
                          "version": self.version, "channel": "pilot" if self.pilot else "release",
                          "browser": browser if browser in ("edge", "chrome") else "edge"}
                with self.store.db() as db:
                    self.write(db, {**current, "destination": self.endpoint, "packet": packet})
            receipt = deliver(self.endpoint, packet)
            with self.store.db() as db:
                db.execute("INSERT OR REPLACE INTO settings VALUES ('feedback_last_receipt',?)",
                           (json.dumps(receipt),))
                db.execute("DELETE FROM feedback_draft WHERE id=1")
            return {"receipt": receipt}
        finally:
            self.lock.release()
