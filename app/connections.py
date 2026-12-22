import base64
import ctypes
from ctypes import wintypes
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from datetime import datetime
import hashlib
from html import unescape
import imaplib
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote, urlsplit
from urllib.request import Request, urlopen
from mail_body import legacy_body, visible_html
from storage import now
import ai


MAILBOXES = {
    "Gmail": ("gmail", "imap.gmail.com", "https://mail.google.com/"),
    "네이버": ("naver", "imap.naver.com", "https://mail.naver.com/"),
    "다음": ("daum", "imap.daum.net", "https://mail.daum.net/"),
}

GMAIL_CLIENT_ID = re.compile(r"[A-Za-z0-9-]+\.apps\.googleusercontent\.com")


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def protect(data, decrypt=False):
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    inp = Blob(len(data), buf)
    out = Blob()
    fn = (
        ctypes.windll.crypt32.CryptUnprotectData
        if decrypt
        else ctypes.windll.crypt32.CryptProtectData
    )
    if not fn(ctypes.byref(inp), None, None, None, None, 1, ctypes.byref(out)):
        raise ValueError("현재 Windows 계정에서 자격 증명을 열 수 없습니다.")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(out.data, ctypes.c_void_p))


class Vault:
    def __init__(self, folder):
        self.path = Path(folder) / "credentials.bin"
        self.lock = threading.RLock()

    def read(self):
        with self.lock:
            return (
                json.loads(protect(self.path.read_bytes(), True))
                if self.path.exists()
                else {}
            )

    def update(self, **changes):
        with self.lock:
            d = self.read()
            d.update(changes)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_bytes(protect(json.dumps(d).encode()))
            os.replace(tmp, self.path)


class ServiceError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(
            f"서비스가 요청을 거절했습니다 (HTTP {code}). 계정 권한과 설정을 확인해 주세요."
        )


def request_json(url, headers=None, data=None, form=False):
    raw = None
    h = {"User-Agent": "AI-Labor-Supporter/0.1", **(headers or {})}
    if data is not None:
        if form:
            raw = urlencode(data).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            raw = json.dumps(data).encode()
            h["Content-Type"] = "application/json"
    try:
        with urlopen(Request(url, data=raw, headers=h), timeout=25) as resp:
            raw = resp.read(5_000_001)
            if len(raw) > 5_000_000:
                raise ValueError("응답이 너무 큽니다.")
            return json.loads(raw)
    except HTTPError as e:
        if url.startswith("https://api.notion.com/v1/"):
            guidance = {
                401: "Notion 토큰 인증 실패 (401). 연결 관리에서 현재 API 토큰을 복사해 다시 인증하세요.",
                403: "Notion이 요청을 거부했습니다 (403). 연결 설정에서 콘텐츠 읽기 권한을 확인하세요.",
                404: "Notion이 이 연결에 해당 대상을 표시하지 않았습니다 (404). 링크와 대상 종류를 확인하고, 같은 워크스페이스의 해당 페이지에서 ••• → 연결 → 연결 추가로 비서를 선택하세요.",
            }
            if e.code in guidance:
                raise ValueError(guidance[e.code]) from None
        raise ServiceError(e.code) from None
    except (URLError, TimeoutError, OSError):
        raise ValueError(
            "서비스에 연결할 수 없습니다. 네트워크 연결을 확인해 주세요."
        ) from None


def gmail_text(part):
    headers = {row["name"].lower(): row["value"] for row in part.get("headers", [])}
    if part.get("filename") or headers.get("content-disposition", "").lower().split(";", 1)[0].strip() == "attachment":
        return ""
    typ = part.get("mimeType", "")
    parts = part.get("parts", [])
    if parts:
        if typ == "multipart/alternative":
            ordered = sorted(parts, key=lambda p: p.get("mimeType") != "text/plain")
            return next((body for p in ordered if (body := gmail_text(p))), "")
        if typ == "multipart/related":
            content_type = headers.get("content-type", "")
            mime = BytesParser(policy=policy.default).parsebytes(("Content-Type: " + content_type).encode())
            root_id = mime.get_param("start")
            root = next((p for p in parts if root_id and any(
                h["name"].lower() == "content-id" and h["value"] == root_id for h in p.get("headers", []))), parts[0])
            return gmail_text(root)
        return "\n".join(body for p in parts if (body := gmail_text(p)))[:18000]
    encoded = part.get("body", {}).get("data", "")
    if typ not in ("text/plain", "text/html") or not encoded:
        return ""
    try:
        raw = base64.urlsafe_b64decode(encoded + "==")
    except ValueError:
        return ""
    content_type = headers.get("content-type", typ)
    charset = BytesParser(policy=policy.default).parsebytes(("Content-Type: " + content_type).encode()).get_content_charset()
    try:
        val = raw.decode(charset or "utf-8", "replace")
    except LookupError:
        val = raw.decode("utf-8", "replace")
    return visible_html(val) if typ == "text/html" else legacy_body(val).strip()


class Connections:
    def __init__(self, store):
        self.store = store
        self.vault = Vault(store.folder)
        self.oauth = {}
        self.oauth_result = {}
        self.locks = {s: threading.Lock() for s in (*MAILBOXES, "Notion")}
        self.locks["Gmail"] = threading.RLock()
        self.port = 0

    @staticmethod
    def managed_gmail():
        client_id = os.environ.get("SUPPORTER_GMAIL_CLIENT_ID", "").strip()
        if GMAIL_CLIENT_ID.fullmatch(client_id):
            return {"client_id": client_id, "client_secret": os.environ.get("SUPPORTER_GMAIL_CLIENT_SECRET", "").strip()}
        return {}

    def disconnect(self, provider):
        if provider not in self.locks:
            raise ValueError("연동 이름을 확인해 주세요.")
        lock = self.locks[provider]
        if not lock.acquire(blocking=False):
            raise ValueError("가져오기가 끝난 뒤 연결을 해제해 주세요.")
        try:
            if provider == "Notion":
                fields = ("notion_key", "notion_id", "notion_type", "notion_account", "notion_account_key")
            else:
                prefix = MAILBOXES[provider][0]
                fields = (prefix + "_user", prefix + "_password")
                if provider == "Gmail":
                    fields += ("gmail_mode", "refresh_token", "client_id", "client_secret")
                    self.oauth.clear()
                    self.oauth_result = {}
            self.vault.update(**dict.fromkeys(fields))
            with self.store.db() as db:
                db.execute("DELETE FROM settings WHERE k IN (?,?)", ("sync_" + provider, "cursor_" + provider))
        finally:
            lock.release()

    def setup(self, d):
        service = d.get("service")
        if service == "Claude":
            self.vault.update(
                **{
                    k: str(d[k]).strip()
                    for k in ("claude_key", "claude_model")
                    if d.get(k)
                }
            )
            return {}
        if service == "Gmail" and (d.get("method") in ("oauth", "managed") or "client_id" in d):
            v = self.managed_gmail() if d.get("method") == "managed" else {
                k: str(d.get(k, "")).strip() for k in ("client_id", "client_secret")
            }
            if not GMAIL_CLIENT_ID.fullmatch(v.get("client_id", "")):
                raise ValueError(
                    "Google Cloud에서 발급한 데스크톱 앱 클라이언트 ID를 확인해 주세요."
                )
            with self.locks["Gmail"]:
                return self.begin_oauth(v)
        if service == "Notion":
            candidate = {
                k: str(d.get(k, "")).strip()
                for k in ("notion_key", "notion_id", "notion_type")
            }
            if d.get("notion_ref"):
                candidate["notion_ref"] = str(d["notion_ref"])
        elif service in MAILBOXES:
            prefix = MAILBOXES[service][0]
            user = str(d.get(prefix + "_user", "")).strip()
            password = str(d.get(prefix + "_password", "")).strip()
            if not re.fullmatch(r"[A-Za-z0-9._+@%-]{1,254}", user) or not password:
                raise ValueError(
                    "메일 계정과 발급받은 앱 비밀번호를 모두 입력해 주세요."
                )
            candidate = {prefix + "_user": user, prefix + "_password": password}
            if service == "Gmail":
                password = password.replace(" ", "")
                if "@" not in user or not re.fullmatch(r"[A-Za-z0-9]{16}", password):
                    raise ValueError(
                        "Gmail 주소와 Google에서 발급한 16자리 앱 비밀번호를 입력해 주세요."
                    )
                candidate.update(
                    gmail_password=password,
                    gmail_mode="imap",
                    refresh_token="",
                    client_id="",
                    client_secret="",
                )
        else:
            raise ValueError("알 수 없는 서비스입니다.")
        return self.sync(service, candidate)

    def begin_oauth(self, v):
        state = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(50)
        redir = f"http://127.0.0.1:{self.port}/oauth/callback"
        self.oauth = {state: (verifier, redir, time.time() + 600, v)}
        self.oauth_result = {"flow": state, "status": "pending", "expires": time.time() + 600}
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .decode()
            .rstrip("=")
        )
        return {
            "flow": state,
            "url": "https://accounts.google.com/o/oauth2/v2/auth?"
            + urlencode(
                {
                    "client_id": v["client_id"],
                    "redirect_uri": redir,
                    "scope": "https://www.googleapis.com/auth/gmail.readonly",
                    "state": state,
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                    "access_type": "offline",
                    "response_type": "code",
                    "prompt": "consent",
                }
            )
        }

    def callback(self, state, code):
        with self.locks["Gmail"]:
            try:
                result = self.finish_oauth(state, code)
            except ValueError as exc:
                if state and self.oauth_result.get("flow") == state and self.oauth_result.get("status") == "pending":
                    self.oauth_result = {**self.oauth_result, "status": "failed", "message": str(exc)}
                raise
            self.oauth_result = {**self.oauth_result, "status": "connected", "count": result["count"]}
            return result

    def gmail_progress(self, flow):
        record = self.oauth_result
        if record.get("flow") != flow or record.get("expires", 0) < time.time():
            return {"status": "failed", "message": "로그인 요청이 만료됐습니다. Gmail 연결을 다시 시작해 주세요."}
        return {k: value for k, value in record.items() if k in ("status", "count", "message")}

    def finish_oauth(self, state, code):
        pending = self.oauth.pop(state, None)
        if not pending or time.time() > pending[2] or not code:
            raise ValueError("로그인 요청이 만료되었습니다.")
        v = pending[3]
        data = {
            "code": code,
            "client_id": v["client_id"],
            "redirect_uri": pending[1],
            "code_verifier": pending[0],
            "grant_type": "authorization_code",
        }
        if v.get("client_secret"):
            data["client_secret"] = v["client_secret"]
        tok = request_json("https://oauth2.googleapis.com/token", data=data, form=True)
        if not tok.get("refresh_token"):
            raise ValueError("Google에서 장기 연결 권한을 받지 못했습니다.")
        return self.sync(
            "Gmail",
            {
                **v,
                "refresh_token": tok["refresh_token"],
                "gmail_mode": "oauth",
                "gmail_password": "",
                "gmail_user": "",
            },
        )

    def configured(self):
        v = self.vault.read()
        has = {
            service: bool(v.get(prefix + "_user") and v.get(prefix + "_password"))
            for service, (prefix, _, _) in MAILBOXES.items()
        }
        has["Gmail"] = (
            has["Gmail"]
            if v.get("gmail_mode") == "imap"
            else bool(v.get("refresh_token"))
        )
        has["Notion"] = bool(v.get("notion_key") and v.get("notion_id"))
        has["Claude"] = bool(v.get("claude_key"))
        return has

    def status(self):
        opts = self.store.settings()
        return {
            p: bool(
                is_set
                and (
                    p == "Claude"
                    or (
                        opts.get("sync_" + p, {}).get("at")
                        and not opts.get("sync_" + p, {}).get("error")
                    )
                )
            )
            for p, is_set in self.configured().items()
        }

    def sync(self, provider, candidate=None):
        if provider not in self.locks:
            raise ValueError("연동 이름을 확인해 주세요.")
        lock = self.locks[provider]
        if not lock.acquire(blocking=False):
            raise ValueError("이미 동기화 중입니다.")
        try:
            if candidate is None and not self.configured().get(provider):
                raise ValueError("계정을 먼저 연결해 주세요.")
            v = self.vault.read() if candidate is None else candidate
            cursor = None
            if provider == "Gmail" and v.get("gmail_mode") != "imap":
                rows, cursor = self.gmail(v)
            elif provider in MAILBOXES:
                rows, cursor = self.imap_mail(provider, v)
            else:
                if candidate is not None and "notion_ref" in candidate:
                    candidate["notion_key"] = self.notion_saved_key(candidate.pop("notion_ref"))
                rows = self.notion(v)
            if candidate is not None:
                self.vault.update(**candidate)
                if provider == "Gmail" and candidate.get("gmail_mode") == "imap":
                    self.oauth.clear()
                    self.oauth_result = {}
            self.store.record_items(rows)
            if cursor:
                self.store.set("cursor_" + provider, cursor)
            self.store.set(
                "sync_" + provider, {"at": now(), "count": len(rows), "error": ""}
            )
            return {"count": len(rows)}
        except Exception as exc:
            msg = (
                str(exc)
                if isinstance(exc, ValueError)
                else "연동 설정이나 계정 접근 권한을 확인해 주세요."
            )
            if candidate is None and self.configured().get(provider):
                old = self.store.settings().get("sync_" + provider, {})
                self.store.set(
                    "sync_" + provider, {**old, "error": msg, "attempt": now()}
                )
            raise ValueError(msg) from None
        finally:
            lock.release()

    def gmail(self, v):
        if not v.get("refresh_token"):
            raise ValueError("먼저 Gmail을 연결해 주세요.")
        vals = {
            "client_id": v["client_id"],
            "refresh_token": v["refresh_token"],
            "grant_type": "refresh_token",
        }
        if v.get("client_secret"):
            vals["client_secret"] = v["client_secret"]
        access = request_json(
            "https://oauth2.googleapis.com/token", data=vals, form=True
        )["access_token"]
        headers = {"Authorization": "Bearer " + access}
        base = "https://gmail.googleapis.com/gmail/v1/users/me/threads"
        profile = request_json(
            "https://gmail.googleapis.com/gmail/v1/users/me/profile", headers
        )
        account = hashlib.sha256(profile["emailAddress"].lower().encode()).hexdigest()[
            :16
        ]
        saved = self.store.settings().get("cursor_Gmail", {})
        cursor = str(profile["historyId"])
        ids = None
        if saved.get("account") == account and saved.get("last"):
            try:
                hist = request_json(
                    "https://gmail.googleapis.com/gmail/v1/users/me/history?"
                    + urlencode(
                        {
                            "startHistoryId": saved["last"],
                            "historyTypes": "messageAdded",
                            "maxResults": 50,
                        }
                    ),
                    headers,
                )
                changes = hist.get("history", [])
                ids = list(
                    dict.fromkeys(
                        m["message"]["threadId"]
                        for entry in changes
                        for m in entry.get("messagesAdded", [])
                        if not {"SPAM", "TRASH", "DRAFT"}.intersection(
                            m["message"].get("labelIds", [])
                        )
                    )
                )
                cursor = (
                    str(changes[-1]["id"])
                    if changes and hist.get("nextPageToken")
                    else str(hist["historyId"])
                )
            except ServiceError as exc:
                if exc.code != 404:
                    raise
        if ids is None:
            threads = request_json(
                base + "?maxResults=30&q=" + quote("{in:inbox in:sent}"), headers
            ).get("threads", [])
            ids = [t["id"] for t in threads]
        rows = []
        for tid in ids:
            try:
                msg = request_json(
                    base + "/" + quote(tid, safe="") + "?format=full", headers
                )["messages"]
            except ServiceError as exc:
                if exc.code == 404:
                    continue
                raise
            latest = msg[-1]
            recent_headers = {h["name"].lower(): h.get("value", "") for h in latest["payload"].get("headers", [])}
            incoming = 0
            for message in msg:
                labels = set(message.get("labelIds", []))
                headers = {h["name"].lower(): h.get("value", "") for h in message["payload"].get("headers", [])}
                if (not labels.intersection({"SENT", "DRAFT", "SPAM", "TRASH"})
                        and (headers.get("auto-submitted") or "no").lower() == "no"
                        and headers.get("precedence", "").lower() not in ("bulk", "list", "junk")
                        and profile["emailAddress"].lower() not in headers.get("from", "").lower()):
                    incoming = max(incoming, int(message["internalDate"]))
            title = next(
                (
                    x["value"]
                    for x in latest["payload"].get("headers", [])
                    if x["name"].lower() == "subject"
                ),
                "(제목 없음)",
            )
            body = "\n\n".join(
                gmail_text(m["payload"])[:4000] or legacy_body(unescape(m.get("snippet", "")))
                for m in msg[-5:]
            )
            dt = datetime.fromtimestamp(int(latest["internalDate"]) / 1000).isoformat(
                timespec="seconds"
            )
            rows.append(
                dict(
                    id="gmail:" + account + ":" + tid,
                    provider="Gmail",
                    title=title,
                    body=body[-15000:],
                    updated=dt,
                    context=(account, recent_headers.get("to" if "SENT" in latest.get("labelIds", []) else "from", "")[:300],
                             int(latest["internalDate"]),
                             incoming, gmail_text(latest["payload"])[:4000]),
                    origin="https://mail.google.com/mail/u/"
                    + quote(profile["emailAddress"], safe="")
                    + "/#all/"
                    + tid,
                )
            )
        return rows, {"account": account, "last": cursor}

    def imap_mail(self, provider, v):
        prefix, host, origin = MAILBOXES[provider]
        user = v.get(prefix + "_user", "")
        password = v.get(prefix + "_password", "")
        if not user or not password:
            raise ValueError(provider + " 계정과 앱 비밀번호를 입력해 주세요.")
        rows = []
        with imaplib.IMAP4_SSL(
            host, 993, ssl_context=ssl.create_default_context(), timeout=20
        ) as box:
            try:
                box.login(user, password)
            except imaplib.IMAP4.error:
                raise ValueError(
                    provider
                    + " 인증이 거절되었습니다. 계정, 앱 비밀번호와 IMAP 허용 설정을 확인해 주세요."
                ) from None
            status, _ = box.select("INBOX", readonly=True)
            if status != "OK":
                raise ValueError("받은편지함을 열 수 없습니다.")
            validity = (box.response("UIDVALIDITY")[1] or [b""])[0] or b""
            account = hashlib.sha256(
                (user + ":" + validity.decode()).encode()
            ).hexdigest()[:20]
            saved = self.store.settings().get("cursor_" + provider, {})
            last = int(saved.get("last", 0)) if saved.get("account") == account else 0
            status, data = box.uid(
                "search", None, *(["UID", str(last + 1) + ":*"] if last else ["ALL"])
            )
            if status != "OK":
                raise ValueError("메일 목록을 가져올 수 없습니다.")
            uids = [u for u in data[0].split() if int(u) > last]
            for uid in uids[:60] if last else uids[-30:]:
                status, parts = box.uid("fetch", uid, "(BODY.PEEK[]<0.160000>)")
                payload = next((x[1] for x in parts if isinstance(x, tuple)), None)
                if status != "OK" or not payload:
                    continue
                m = BytesParser(policy=policy.default).parsebytes(payload)
                body = ""
                for preference in ("plain", "html"):
                    content = m.get_body(preferencelist=(preference,))
                    if content is not None:
                        try:
                            value = content.get_content()
                        except LookupError:
                            value = (content.get_payload(decode=True) or b"").decode("utf-8", "replace")
                        body = visible_html(value) if preference == "html" else legacy_body(value).strip()
                        if body:
                            break
                mid = str(
                    m.get("Message-ID") or (validity.decode() + ":" + uid.decode())
                )
                try:
                    dt = (
                        parsedate_to_datetime(str(m["Date"]))
                        .astimezone()
                        .replace(tzinfo=None)
                        .isoformat(timespec="seconds")
                    )
                except (ValueError, TypeError, OverflowError):
                    dt = now()
                rows.append(
                    dict(
                        id=prefix
                        + ":"
                        + hashlib.sha256((user + mid).encode()).hexdigest(),
                        title=str(m.get("Subject", "(제목 없음)")),
                        provider=provider,
                        body=str(body)[:15000],
                        origin=origin,
                        updated=dt,
                        context=("", str(m.get("From", ""))[:300], 0, 0, str(body)[:4000]),
                    )
                )
                last = int(uid)
        return rows, {"account": account, "last": last}

    @staticmethod
    def notion_headers(token):
        if not token:
            raise ValueError("Notion에서 발급한 읽기 권한 토큰을 입력해 주세요.")
        if not token.isascii() or any(c.isspace() for c in token) or "..." in token:
            raise ValueError("토큰 전체를 복사해 주세요. Notion 연결 관리에서 API 토큰 오른쪽의 복사 버튼을 사용하세요.")
        return {"Authorization": "Bearer " + token, "Notion-Version": "2025-09-03"}

    def notion_state(self):
        v = self.vault.read()
        return {"account": v.get("notion_account"), "has_saved": bool(v.get("notion_key"))}

    def notion_saved_key(self, ref):
        v = self.vault.read()
        if not ref or (v.get("notion_account") or {}).get("ref") != ref:
            raise ValueError("연결 계정이 변경되었습니다. Notion 연결 창을 다시 열어 주세요.")
        return v["notion_account_key"]

    def notion_authenticate(self, token):
        with self.locks["Notion"]:
            v = self.vault.read()
            key = token.strip() or v.get("notion_account_key") or v.get("notion_key", "")
            me = request_json("https://api.notion.com/v1/users/me", self.notion_headers(key))
            if me.get("type") != "bot" or not me.get("id"):
                raise ValueError("Notion에서 연결의 신원을 확인할 수 없습니다.")
            old = v.get("notion_account") or {}
            ref = old.get("ref") if v.get("notion_account_key") == key else None
            account = {
                "ref": ref or secrets.token_urlsafe(16),
                "name": me.get("name") or "Notion 연결",
                "workspace": (me.get("bot") or {}).get("workspace_name") or "",
                "verified_at": now(),
            }
            # Keep the active sync target intact until a replacement target is readable.
            self.vault.update(notion_account_key=key, notion_account=account)
            return account

    def notion_pages(self, token, query="", ref=""):
        if ref:
            token = self.notion_saved_key(ref)
        headers = self.notion_headers(token.strip())
        args = {"page_size": 100}
        if query.strip():
            args["query"] = query.strip()[:180]
        result = request_json("https://api.notion.com/v1/search", headers, args)
        if not isinstance(result.get("results"), list):
            raise ValueError("Notion 검색 응답에서 목록을 확인하지 못했습니다. 다시 조회해 주세요.")
        options = []
        for obj in result["results"]:
            kind = obj.get("object")
            if kind not in ("page", "data_source"):
                continue
            title = obj.get("title") or next(
                (
                    v.get("title", [])
                    for v in obj.get("properties", {}).values()
                    if v.get("type") == "title"
                ),
                [],
            )
            options.append(
                {
                    "id": obj["id"],
                    "type": kind,
                    "title": "".join(v.get("plain_text", "") for v in title)
                    or "(제목 없음)",
                }
            )
        if result["results"] and not options:
            raise ValueError("Notion이 검색 결과를 반환했지만 읽을 수 있는 페이지나 데이터 소스 형식이 없습니다. 페이지 링크로 직접 확인해 주세요.")
        return {"pages": options, "more": bool(result.get("has_more"))}

    def notion(self, v):
        h = self.notion_headers(v.get("notion_key", ""))
        raw = v.get("notion_id", "").strip()
        if not raw:
            raise ValueError("공유된 페이지를 선택하거나 Notion에서 복사한 페이지 링크를 입력해 주세요.")
        if "@" in raw and "/" not in raw:
            raise ValueError("이 칸에 이메일 주소가 입력되었습니다. ‘공유 페이지 목록에서 선택’을 누르거나 Notion 페이지 링크를 붙여 넣으세요.")
        # Notion links can also contain a view ID in the query or a block ID in the fragment.
        path = urlsplit(raw).path.rstrip("/")
        match = re.search(
            r"(?:^|[-/])([0-9a-fA-F]{32}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})$",
            path,
        )
        if not match:
            raise ValueError("Notion 페이지의 ‘링크 복사’로 가져온 주소 또는 데이터 소스 ID를 입력해 주세요.")
        rid = match.group(1)
        base = "https://api.notion.com/v1/"

        def rich(arr):
            return "".join(t.get("plain_text", "") for t in arr)

        def page_row(p):
            props = p.get("properties", {})
            title = next(
                (
                    rich(v.get("title", []))
                    for v in props.values()
                    if v.get("type") == "title"
                ),
                "Notion 페이지",
            )
            lines = [title]
            for key, val in props.items():
                typ = val.get("type")
                x = val.get(typ)
                if typ == "date" and x:
                    lines.append(key + " " + x["start"])
                if typ == "status" and x:
                    lines.append(key + " " + x["name"])
                if typ == "people":
                    lines.append(key + " " + ", ".join(o.get("name", "") for o in x))
                if typ == "rich_text":
                    lines.append(key + " " + rich(x))
            return dict(
                id="notion:" + p["id"],
                provider="Notion",
                title=title,
                body="\n".join(lines),
                updated=stamp_service(p.get("last_edited_time")),
                origin=p.get("url", ""),
            )

        if v.get("notion_type") == "data_source":
            rows = []
            cursor = None
            while len(rows) < 100:
                query = {"page_size": min(50, 100 - len(rows))}
                if cursor:
                    query["start_cursor"] = cursor
                res = request_json(base + "data_sources/" + rid + "/query", h, query)
                rows.extend(page_row(p) for p in res["results"])
                cursor = res.get("next_cursor")
                if not cursor:
                    break
            return rows
        row = page_row(request_json(base + "pages/" + rid, h))
        blocks = request_json(base + "blocks/" + rid + "/children?page_size=100", h)
        row["body"] += "\n" + "\n".join(
            rich(b.get(b["type"], {}).get("rich_text", []))
            for b in blocks.get("results", [])
        )
        row["body"] = row["body"][:18000]
        return [row]

    def summarize(self, ident, engine):
        with self.store.db() as c:
            r = c.execute("SELECT * FROM inbox WHERE id=?", (ident,)).fetchone()
        if not r:
            raise ValueError("자료를 찾을 수 없습니다.")
        prompt = (
            "아래 원문에서 한국어 요약과 내가 할 일을 추출한다. JSON 객체 summary, title, due 필드를 반환한다. "
            "명시된 날짜만 YYYY-MM-DDTHH:MM 형식으로 적고 시간이 없으면 날짜만, 모르면 빈 문자열로 둔다. "
            "기준이 되는 원문 시각 "
            + r["updated"]
            + "\n원문 자료:\n"
            + r["title"]
            + "\n"
            + r["body"]
        )
        answer = self.ask_mail(prompt, engine)
        o = ai.json_object(answer)
        summary = str(o.get("summary", ""))[:6000]
        if not summary:
            raise ValueError("요약 결과가 비어 있습니다.")
        suggestion = json.dumps(
            {"title": str(o.get("title", ""))[:240], "due": str(o.get("due", ""))[:20]},
            ensure_ascii=False,
        )
        with self.store.db() as c:
            updated = c.execute(
                "UPDATE inbox SET summary=?,suggestion=? WHERE id=? AND body=?",
                (summary, suggestion, ident, r["body"]),
            ).rowcount
        if not updated:
            raise ValueError("원문이 갱신되었습니다. 요약을 다시 실행해 주세요.")
        return {"summary": summary, "suggestion": suggestion}

    def ask_mail(self, prompt, engine, *, max_tokens=1200, isolated=False):
        if engine == "Claude":
            v = self.vault.read()
            if not v.get("claude_key") or not v.get("claude_model"):
                raise ValueError("설정에서 Claude 키와 모델 ID를 지정해 주세요.")
            result = request_json(
                "https://api.anthropic.com/v1/messages",
                {"x-api-key": v["claude_key"], "anthropic-version": "2023-06-01"},
                {
                    "model": v["claude_model"],
                    "max_tokens": max_tokens,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            return "\n".join(
                x["text"] for x in result["content"] if x["type"] == "text"
            )
        if isolated:
            return ai.ask(prompt, self.store.folder, isolated=True)
        return ai.ask(prompt, self.store.folder)


def stamp_service(value):
    try:
        return (
            datetime.fromisoformat(value)
            .astimezone()
            .replace(tzinfo=None)
            .isoformat(timespec="seconds")
        )
    except (TypeError, ValueError):
        return now()
