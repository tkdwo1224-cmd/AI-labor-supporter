"""User-owned desktop OAuth clients and official Google Workspace REST calls."""

import base64
import hashlib
import json
import re
import secrets
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

from connections import GMAIL_CLIENT_ID, ServiceError

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
PROFILE = "https://openidconnect.googleapis.com/v1/userinfo"
CALENDAR = "https://www.googleapis.com/calendar/v3"
DRIVE = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3"
SCOPES = {
    "calendar": ("calendar.events.owned", "calendar.calendarlist.readonly", "calendar.acls.readonly"),
    "drive": ("drive.readonly",),
    "drive_write": ("drive.file",),
    "memo": ("drive.appdata",),
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(url, *, token=None, method="GET", params=None, body=None,
            content_type="application/json", headers=None, binary=False, limit=10_000_000, location=False):
    if params:
        url += "?" + urlencode(params)
    if isinstance(body, dict):
        body = (urlencode(body) if content_type.endswith("urlencoded") else json.dumps(body)).encode()
    headers = {"Content-Type": content_type, **(headers or {})}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        with build_opener(NoRedirect()).open(Request(url, body, headers, method=method), timeout=15) as resp:
            if location:
                return resp.headers.get("Location", "")
            result = resp.read(limit + 1)
    except HTTPError as exc:
        raise ServiceError(exc.code) from None
    except (OSError, URLError, TimeoutError):
        raise ValueError("Google에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요.") from None
    if len(result) > limit:
        raise ValueError("Google 응답이 지원 크기를 초과했습니다.")
    return result if binary else (json.loads(result) if result else {})


class Google:
    def __init__(self, vault):
        self.vault = vault
        self.port = 0
        self.flows = {}
        self.tokens = {}
        self.lock = threading.RLock()

    def accounts(self):
        return self.vault.read().get("workspace_google", {})

    def status(self):
        return {feature: {"email": row["email"], "project": row["client_id"]}
                for feature, row in self.accounts().items()}

    def start(self, d):
        feature = d.get("feature")
        client = str(d.get("client_id", "")).strip()
        secret = str(d.get("client_secret", "")).strip()
        if feature not in SCOPES or not GMAIL_CLIENT_ID.fullmatch(client) or len(secret) > 512:
            raise ValueError("Google Cloud의 데스크톱 앱 클라이언트 정보를 확인해 주세요.")
        state = secrets.token_urlsafe(28)
        verifier = secrets.token_urlsafe(64)
        redirect = f"http://127.0.0.1:{self.port}/oauth/workspace"
        with self.lock:
            cutoff = time.monotonic()
            self.flows = {key: row for key, row in self.flows.items() if row["expires"] > cutoff}
            if len(self.flows) >= 12:
                raise ValueError("열려 있는 연결 작업을 마친 뒤 다시 시도해 주세요.")
            self.flows[state] = dict(feature=feature, client_id=client, client_secret=secret,
                                     verifier=verifier, redirect=redirect, status="pending", expires=cutoff + 600)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        return {"flow": state, "url": AUTH + "?" + urlencode({
            "client_id": client, "redirect_uri": redirect, "response_type": "code",
            "code_challenge": challenge, "code_challenge_method": "S256", "state": state,
            "scope": "openid email " + " ".join("https://www.googleapis.com/auth/" + s for s in SCOPES[feature]),
            "access_type": "offline", "prompt": "consent select_account",
        })}

    def progress(self, state):
        with self.lock:
            row = self.flows.get(state)
            if not row or row["expires"] <= time.monotonic():
                return {"status": "expired"}
            return {k: row[k] for k in ("status", "message") if k in row}

    def callback(self, state, code):
        with self.lock:
            row = self.flows.get(state)
            if not row or row["status"] != "pending" or row["expires"] <= time.monotonic():
                raise ValueError("만료된 Google 연결 요청입니다.")
            row["status"] = "working"
        try:
            if not code:
                raise ValueError("Google 권한 부여가 취소되었습니다.")
            result = self.exchange(row, authorization_code=code)
            granted = set(result.get("scope", "").split())
            if not result.get("refresh_token") or any(
                "https://www.googleapis.com/auth/" + scope not in granted for scope in SCOPES[row["feature"]]
            ):
                raise ValueError("필요한 Google 권한에 모두 동의한 뒤 다시 연결해 주세요.")
            profile = request(PROFILE, token=result["access_token"])
            if not profile.get("sub") or not profile.get("email") or not profile.get("email_verified"):
                raise ValueError("Google 계정을 확인할 수 없습니다.")
            with self.lock:
                accounts = self.accounts()
                feature = row["feature"]
                accounts[feature] = {k: row[k] for k in ("client_id", "client_secret")}
                accounts[feature].update(sub=profile["sub"], email=profile["email"],
                                         refresh_token=result["refresh_token"])
                self.vault.update(workspace_google=accounts)
                self.tokens.pop(feature, None)
                row["status"] = "connected"
        except (ValueError, KeyError):
            with self.lock:
                row["status"] = "failed"
                row["message"] = "Google 연결에 실패했습니다. 앱 설정과 선택한 계정·권한을 확인해 주세요."
            raise ValueError(row["message"]) from None
        finally:
            with self.lock:
                self.flows[state] = {k: row[k] for k in ("status", "message", "expires") if k in row}

    @staticmethod
    def exchange(row, *, authorization_code=None):
        fields = {"client_id": row["client_id"]}
        if row.get("client_secret"):
            fields["client_secret"] = row["client_secret"]
        if authorization_code:
            fields.update(code=authorization_code, redirect_uri=row["redirect"],
                          code_verifier=row["verifier"], grant_type="authorization_code")
        else:
            fields.update(refresh_token=row["refresh_token"], grant_type="refresh_token")
        return request(TOKEN, method="POST", body=fields, content_type="application/x-www-form-urlencoded")

    def identity(self, feature):
        row = self.accounts().get(feature)
        if not row:
            raise ValueError("설정에서 해당 Google 기능을 먼저 연결해 주세요.")
        return row["sub"], row["client_id"]

    def access(self, feature, identity=None):
        with self.lock:
            row = self.accounts().get(feature)
            if not row:
                raise ValueError("설정에서 해당 Google 기능을 먼저 연결해 주세요.")
            if identity is not None and identity != (row["sub"], row["client_id"]):
                raise ValueError("Google 연결 계정이 변경되었습니다. 화면을 다시 열어 주세요.")
            saved = self.tokens.get(feature)
            if saved and saved[1] > time.monotonic():
                return saved[0]
            try:
                result = self.exchange(row)
            except ServiceError as exc:
                if exc.code in (400, 401):
                    raise ValueError("Google 인증이 만료되었습니다. 설정에서 다시 연결해 주세요.") from None
                raise
            token = result["access_token"]
            self.tokens[feature] = token, time.monotonic() + max(0, int(result.get("expires_in", 0)) - 60)
            return token

    def disconnect(self, feature):
        with self.lock:
            accounts = self.accounts()
            accounts.pop(feature, None)
            self.vault.update(workspace_google=accounts)
            self.tokens.pop(feature, None)

    def call(self, feature, url, *, identity=None, **kwargs):
        return request(url, token=self.access(feature, identity), **kwargs)


def multipart(metadata, data, mime):
    boundary = "haru-" + secrets.token_hex(20)
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
            + json.dumps(metadata, ensure_ascii=False).encode()
            + f"\r\n--{boundary}\r\nContent-Type: {mime}\r\n\r\n".encode()
            + data + f"\r\n--{boundary}--\r\n".encode())
    return body, "multipart/related; boundary=" + boundary


def file_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,180}", value):
        raise ValueError("Google Drive 파일을 다시 선택해 주세요.")
    return value
