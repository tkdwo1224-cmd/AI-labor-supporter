"""User-owned desktop OAuth clients and official Google Workspace REST calls."""

import base64
import hashlib
import json
import os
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
    "drive_pick": ("drive.file",),
    "memo": ("drive.appdata",),
}
API_SERVICES = (
    ((CALENDAR,), "calendar-json.googleapis.com", "Google Calendar API"),
    ((DRIVE, UPLOAD), "drive.googleapis.com", "Google Drive API"),
)


class GoogleRequestError(ServiceError):
    def __init__(self, code, state, message, setup_url=""):
        super().__init__(code)
        self.state = state
        self.setup_url = setup_url
        self.args = (message,)


def google_request_error(url, code, raw):
    try:
        content = json.loads(raw)
    except ValueError:
        content = {}
    value = content.get("error") if isinstance(content, dict) else None
    reason = value if isinstance(value, str) else ""
    parts = []
    if isinstance(value, dict):
        for field in ("errors", "details"):
            items = value.get(field)
            if isinstance(items, list):
                parts.extend(item for item in items if isinstance(item, dict))
    reasons = {item.get("reason") for item in parts if isinstance(item.get("reason"), str)}
    if reason in {"invalid_client", "deleted_client", "disabled_client", "unauthorized_client"}:
        return GoogleRequestError(code, "client_setup", "저장된 Google 앱 등록 정보를 사용할 수 없습니다. 데스크톱 앱의 클라이언트 정보를 확인해 주세요.")
    if code in (408, 429) or 500 <= code <= 599 or reasons & {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded", "RATE_LIMIT_EXCEEDED"}:
        return GoogleRequestError(code, "retry", "Google이 잠시 요청을 처리하지 못했습니다. 잠시 후 다시 확인해 주세요.")
    if code == 403 and reasons & {"SERVICE_DISABLED", "accessNotConfigured"}:
        service, title = next(((name, title) for roots, name, title in API_SERVICES
                               if any(url.startswith(root + "/") for root in roots)), ("", "Google API"))
        base = "https://console.cloud.google.com/apis/library"
        link = base + ("/" + service if service else "")
        for item in parts:
            metadata = item.get("metadata")
            if not isinstance(metadata, dict):
                continue
            project = re.fullmatch(r"projects/(\d{1,20})", str(metadata.get("consumer", "")))
            if project and metadata.get("service") == service:
                link += "?project=" + project[1]
                break
        return GoogleRequestError(code, "api_disabled", title + "가 꺼져 있습니다. OAuth 클라이언트를 만든 프로젝트에서 사용 설정한 뒤 다시 확인해 주세요.", link)
    if reason == "invalid_grant" or code == 401 or reasons & {"ACCESS_TOKEN_SCOPE_INSUFFICIENT", "insufficientPermissions"}:
        return GoogleRequestError(code, "reauthorize", "저장된 Google 권한을 갱신할 수 없습니다. Google에서 다시 승인해 주세요.")
    if code == 403 or reason in ("admin_policy_enforced", "access_denied"):
        return GoogleRequestError(code, "permission", "Google이 이 기능의 접근을 제한했습니다. 선택한 계정의 권한과 조직의 관리자 설정을 확인해 주세요.")
    return ServiceError(code)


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
        with exc:
            error = google_request_error(url, exc.code, exc.read(16_384))
        raise error from None
    except (OSError, URLError, TimeoutError):
        raise GoogleRequestError(0, "retry", "Google에 연결할 수 없습니다. 잠시 후 다시 확인해 주세요.") from None
    if len(result) > limit:
        raise ValueError("Google 응답이 지원 크기를 초과했습니다.")
    try:
        return result if binary else (json.loads(result) if result else {})
    except ValueError:
        raise GoogleRequestError(502, "retry", "Google 응답을 읽지 못했습니다. 잠시 후 다시 확인해 주세요.") from None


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

    @staticmethod
    def managed_client():
        client = os.environ.get("SUPPORTER_GOOGLE_CLIENT_ID", "").strip()
        secret = os.environ.get("SUPPORTER_GOOGLE_CLIENT_SECRET", "").strip()
        return {"client_id": client, "client_secret": secret} if GMAIL_CLIENT_ID.fullmatch(client) and len(secret) <= 512 else {}

    def start(self, d):
        feature = d.get("feature")
        if feature not in SCOPES:
            raise ValueError("연결할 Google 기능을 선택해 주세요.")
        saved = self.accounts().get(feature, {})
        source = saved if d.get("use_saved") is True else self.managed_client() if d.get("managed") is True else d
        if feature == "drive_pick" and d.get("use_saved") is True and not source:
            accounts = self.accounts()
            source = next((accounts[key] for key in ("drive_write", "drive", "calendar") if key in accounts), {})
        client = str(source.get("client_id", "")).strip()
        secret = str(source.get("client_secret", "")).strip()
        if feature not in SCOPES or not GMAIL_CLIENT_ID.fullmatch(client) or len(secret) > 512:
            raise ValueError("Google Cloud의 데스크톱 앱 클라이언트 정보를 확인해 주세요.")
        if feature == "drive_pick":
            saved = source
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
        options = {
            "client_id": client, "redirect_uri": redirect, "response_type": "code",
            "code_challenge": challenge, "code_challenge_method": "S256", "state": state,
            "scope": "openid email " + " ".join("https://www.googleapis.com/auth/" + s for s in SCOPES[feature]),
            "access_type": "offline", "prompt": "consent select_account",
        }
        if saved.get("email") and saved.get("client_id") == client:
            options.update(login_hint=saved["email"], prompt="consent")
        if feature == "drive_pick":
            options.update(prompt="consent", trigger_onepick="true")
        return {"flow": state, "url": AUTH + "?" + urlencode(options)}

    def progress(self, state):
        with self.lock:
            row = self.flows.get(state)
            if not row or row["expires"] <= time.monotonic():
                return {"status": "expired"}
            return {k: row[k] for k in ("status", "message", "feature", "files") if k in row}

    def callback(self, state, code, *, error="", picked=""):
        with self.lock:
            row = self.flows.get(state)
            if not row or row["status"] != "pending" or row["expires"] <= time.monotonic():
                raise ValueError("만료된 Google 연결 요청입니다.")
            row["status"] = "working"
        try:
            if error:
                messages = {
                    "access_denied": "선택이 취소되었거나 Google 계정이 권한을 거부했습니다.",
                    "admin_policy_enforced": "조직의 Google Workspace 정책이 이 앱을 차단했습니다. 관리자에게 앱 접근 허용을 문의하거나 로컬 파일을 가져오세요.",
                    "org_internal": "이 앱은 지정된 Google Workspace 조직의 계정만 사용할 수 있습니다.",
                    "invalid_scope": "이 Google Cloud 프로젝트가 요청한 권한을 허용하는지 확인해 주세요.",
                    "invalid_client": "등록된 데스크톱 OAuth 클라이언트를 확인해 주세요.",
                }
                raise ValueError(messages.get(error, "Google이 연결을 완료하지 못했습니다. Google 화면의 오류 코드를 확인해 주세요."))
            if not code:
                raise ValueError("Google 권한 부여가 취소되었습니다.")
            files = []
            if row["feature"] == "drive_pick":
                files = list(dict.fromkeys(file_id(value) for value in picked.split(",") if value))
                if not 1 <= len(files) <= 20:
                    raise ValueError("Drive에서 보관할 파일을 1~20개 선택해 주세요.")
            result = self.exchange(row, authorization_code=code)
            if not isinstance(result, dict):
                raise GoogleRequestError(502, "retry", "Google 인증 응답을 읽지 못했습니다. 잠시 후 다시 확인해 주세요.")
            granted = set(result.get("scope", "").split())
            if any(
                "https://www.googleapis.com/auth/" + scope not in granted for scope in SCOPES[row["feature"]]
            ):
                raise GoogleRequestError(403, "reauthorize", "필요한 Google 권한에 모두 동의한 뒤 다시 연결해 주세요.")
            profile = request(PROFILE, token=result["access_token"])
            if not profile.get("sub") or not profile.get("email") or not profile.get("email_verified"):
                raise ValueError("Google 계정을 확인할 수 없습니다.")
            with self.lock:
                accounts = self.accounts()
                feature = row["feature"]
                existing = accounts.get(feature, {})
                refresh = result.get("refresh_token")
                if not refresh and existing.get("sub") == profile["sub"] and existing.get("client_id") == row["client_id"]:
                    refresh = existing.get("refresh_token")
                if not refresh:
                    raise ValueError("Google 연결을 유지할 권한을 받지 못했습니다. 다시 승인해 주세요.")
                accounts[feature] = {k: row[k] for k in ("client_id", "client_secret")}
                accounts[feature].update(sub=profile["sub"], email=profile["email"],
                                         refresh_token=refresh)
                self.vault.update(workspace_google=accounts)
                self.tokens.pop(feature, None)
                row.update(files=files, sub=profile["sub"])
                row["status"] = "connected"
        except (ValueError, KeyError) as exc:
            with self.lock:
                row["status"] = "failed"
                row["message"] = str(exc) if isinstance(exc, ValueError) else "Google 연결에 실패했습니다. 앱 설정과 선택한 계정·권한을 확인해 주세요."
            raise ValueError(row["message"]) from None
        finally:
            with self.lock:
                self.flows[state] = {k: row[k] for k in ("status", "message", "expires", "feature", "files", "sub") if k in row}

    def picked_files(self, state):
        with self.lock:
            row = self.flows.get(state) or {}
            if (row.get("status") != "connected" or row.get("feature") != "drive_pick"
                    or row["expires"] <= time.monotonic()
                    or self.accounts().get("drive_pick", {}).get("sub") != row.get("sub")):
                raise ValueError("Drive 파일 선택이 만료되었습니다. 다시 선택해 주세요.")
            return row["files"]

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
            result = self.exchange(row)
            if not isinstance(result, dict) or not result.get("access_token"):
                raise GoogleRequestError(502, "retry", "Google 인증 응답을 읽지 못했습니다. 잠시 후 다시 확인해 주세요.")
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
        token = self.access(feature, identity)
        try:
            return request(url, token=token, **kwargs)
        except ServiceError as exc:
            if exc.code != 401 or kwargs.get("method", "GET") != "GET":
                raise
            with self.lock:
                if self.tokens.get(feature, (None,))[0] == token:
                    self.tokens.pop(feature, None)
            return request(url, token=self.access(feature, identity), **kwargs)

    def check(self, feature, calendar_list):
        if feature not in SCOPES:
            raise ValueError("확인할 Google 기능을 선택해 주세요.")
        if feature not in self.accounts():
            return {"state": "connect"}
        try:
            if feature == "calendar":
                return {"state": "ready", "calendars": calendar_list()}
            params = {"pageSize": 1, "fields": "kind"}
            if feature == "memo":
                params["spaces"] = "appDataFolder"
            self.call(feature, DRIVE + "/files", params=params)
        except GoogleRequestError as exc:
            return {"state": exc.state, "message": str(exc), "setup_url": exc.setup_url}
        except ServiceError as exc:
            return {"state": "error", "message": str(exc)}
        return {"state": "ready"}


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
