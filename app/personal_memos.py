"""Replicate only memo revisions using encrypted Google Drive app data."""

import base64
import hashlib
import json
import re
import secrets
import threading
import uuid
from urllib.parse import quote

from connections import ServiceError, protect
from google_workspace import DRIVE, UPLOAD, multipart
from portable_crypto import seal, unseal
from storage import now


def encoded(row):
    return json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()


def revision_id():
    return uuid.uuid4().hex


PHOTO_LIMIT = 380_000
PHOTO_COUNT = 3


def photo_data(value):
    if not isinstance(value, str) or len(value) > PHOTO_LIMIT * 4 // 3 + 4:
        raise ValueError("사진 크기를 줄여 다시 첨부해 주세요.")
    try:
        raw = base64.b64decode(value, validate=True)
    except ValueError:
        raise ValueError("사진 파일을 읽을 수 없습니다.") from None
    if len(raw) > PHOTO_LIMIT:
        raise ValueError("사진 크기를 줄여 다시 첨부해 주세요.")
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", raw
    if raw.startswith(b"\xff\xd8\xff") and raw.endswith(b"\xff\xd9"):
        return "image/jpeg", raw
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp", raw
    raise ValueError("PNG, JPEG 또는 WebP 사진을 선택해 주세요.")


class PersonalMemos:
    def __init__(self, store, vault, google):
        self.store, self.vault, self.google = store, vault, google
        self.lock = threading.RLock()
        self.load_schema()

    def load_schema(self):
        with self.store.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS personal_memo_map(
                    id TEXT PRIMARY KEY, local INTEGER NOT NULL UNIQUE);
                CREATE TABLE IF NOT EXISTS personal_memo_revisions(
                    id TEXT PRIMARY KEY, memo TEXT NOT NULL, payload BLOB NOT NULL,
                    remote TEXT NOT NULL DEFAULT '', uploaded INTEGER NOT NULL DEFAULT 0);
                CREATE INDEX IF NOT EXISTS personal_memo_history ON personal_memo_revisions(memo);
                CREATE TABLE IF NOT EXISTS memo_photos(
                    id TEXT PRIMARY KEY, memo TEXT NOT NULL, mime TEXT NOT NULL, content BLOB NOT NULL);
                CREATE INDEX IF NOT EXISTS memo_photos_memo ON memo_photos(memo);
            """)
            db.execute("BEGIN IMMEDIATE")
            for row in db.execute("""SELECT * FROM memos WHERE message_id NOT IN
                                      (SELECT local FROM personal_memo_map)""").fetchall():
                self.from_chat(db, row["message_id"], row["body"], row["at"], existing=True)

    def from_chat(self, db, ident, body, at, existing=False):
        memo = revision_id()
        if not existing:
            db.execute("INSERT INTO memos VALUES(?,?,?)", (ident, body, at))
        db.execute("INSERT INTO personal_memo_map VALUES(?,?)", (memo, ident))
        self.record(db, {"id": revision_id(), "memo": memo, "parents": [], "body": body, "at": at})
        return memo

    @staticmethod
    def record(db, data, remote=""):
        db.execute("INSERT OR IGNORE INTO personal_memo_revisions VALUES(?,?,?,?,?)",
                   (data["id"], data["memo"], protect(encoded(data)), remote, bool(remote)))

    @staticmethod
    def heads(db, memo):
        items = [json.loads(protect(row[0], True)) for row in db.execute(
            "SELECT payload FROM personal_memo_revisions WHERE memo=?", (memo,))]
        parents = {p for row in items for p in row["parents"]}
        return sorted((row for row in items if row["id"] not in parents),
                      key=lambda row: (row["at"], row["id"]), reverse=True)

    @staticmethod
    def local_id(db):
        return db.execute("SELECT min(coalesce(min(local),0),0)-1 FROM personal_memo_map").fetchone()[0]

    def project(self, db, memo):
        row = db.execute("SELECT local FROM personal_memo_map WHERE id=?", (memo,)).fetchone()
        ident = row[0] if row else self.local_id(db)
        if not row:
            db.execute("INSERT INTO personal_memo_map VALUES(?,?)", (memo, ident))
        heads = self.heads(db, memo)
        visible = next((r for r in heads if r["body"] is not None), None)
        has_photo = db.execute("SELECT 1 FROM memo_photos WHERE memo=?", (memo,)).fetchone()
        if visible and (visible["body"] or has_photo):
            db.execute("INSERT OR REPLACE INTO memos VALUES(?,?,?)", (ident, visible["body"], visible["at"]))
        else:
            db.execute("DELETE FROM memos WHERE message_id=?", (ident,))
            if not visible:
                db.execute("DELETE FROM memo_photos WHERE memo=?", (memo,))

    def change(self, d, *, delete=False):
        body = None if delete else str(d.get("body", "")).strip()
        photos = d.get("photos", [])
        if not isinstance(photos, list) or len(photos) > PHOTO_COUNT:
            raise ValueError("사진은 메모마다 3장까지 첨부할 수 있습니다.")
        additions = [photo_data(value) for value in photos]
        if not delete and len(body) > 1000:
            raise ValueError("메모는 1000자까지 입력할 수 있습니다.")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            ident = d.get("id")
            if ident is None and not delete:
                if not body and not additions:
                    raise ValueError("메모나 사진을 넣어 주세요.")
                memo = self.from_chat(db, self.local_id(db), body, now())
                self.change_photos(db, memo, [], additions)
                return {"memo": memo}
            row = db.execute("SELECT id FROM personal_memo_map WHERE local=?", (ident,)).fetchone()
            if not row or not db.execute("SELECT 1 FROM memos WHERE message_id=?", (ident,)).fetchone():
                raise ValueError("삭제된 메모입니다.")
            memo = row[0]
            heads = self.heads(db, memo)
            parents = sorted(r["id"] for r in heads)
            if "expected_heads" in d and sorted(d["expected_heads"]) != parents:
                raise ValueError("이 메모가 다른 PC에서 바뀌었습니다. 최신 내용을 확인해 주세요.")
            if len(parents) > 1 and sorted(d.get("heads", [])) != parents:
                raise ValueError("메모에 서로 다른 수정본이 있습니다. 메모 관리에서 사용할 내용을 확인해 주세요.")
            if not delete:
                existing = [r[0] for r in db.execute("SELECT id FROM memo_photos WHERE memo=?", (memo,))]
                keep = d.get("keep_photos", existing)
                if not isinstance(keep, list) or any(not isinstance(x, str) or x not in existing for x in keep):
                    raise ValueError("메모의 사진 목록을 다시 열어 주세요.")
                if not (body or keep or additions):
                    raise ValueError("메모나 사진을 넣어 주세요.")
                self.change_photos(db, memo, list(dict.fromkeys(keep)), additions)
            self.record(db, {"id": revision_id(), "memo": memo, "parents": parents, "body": body, "at": now()})
            self.project(db, memo)
            return {"memo": memo}

    @staticmethod
    def change_photos(db, memo, keep, additions):
        if len(keep) + len(additions) > PHOTO_COUNT:
            raise ValueError("사진은 메모마다 3장까지 첨부할 수 있습니다.")
        for row in db.execute("SELECT id FROM memo_photos WHERE memo=?", (memo,)).fetchall():
            if row[0] not in keep:
                db.execute("DELETE FROM memo_photos WHERE id=?", (row[0],))
        db.executemany("INSERT INTO memo_photos VALUES(?,?,?,?)",
                       [(revision_id(), memo, mime, protect(raw)) for mime, raw in additions])

    def photo(self, ident):
        with self.store.db() as db:
            row = db.execute("SELECT mime,content FROM memo_photos WHERE id=?", (ident,)).fetchone()
        if not row:
            raise ValueError("사진을 찾을 수 없습니다.")
        return {"mime": row["mime"], "content": base64.b64encode(protect(row["content"], True)).decode()}

    def view(self):
        with self.store.db() as db:
            notes = []
            for row in db.execute("""SELECT m.*,p.id FROM memos m JOIN personal_memo_map p ON p.local=m.message_id
                                   ORDER BY at DESC,message_id DESC"""):
                heads = self.heads(db, row["id"])
                photos = [p[0] for p in db.execute("SELECT id FROM memo_photos WHERE memo=? ORDER BY rowid", (row["id"],))]
                notes.append({**dict(row), "heads": [r["id"] for r in heads], "photos": photos,
                              "conflicts": heads if len(heads) > 1 else []})
            pending = db.execute("SELECT count(*) FROM personal_memo_revisions WHERE uploaded=0").fetchone()[0]
        info = self.vault.read().get("memo_sync", {})
        try:
            active = list(self.google.identity("memo")) == info.get("account")
        except ValueError:
            active = False
        return {"notes": notes, "sync": self.store.settings().get("memo_sync_status", {}) if active else {},
                "enabled": active, "pending": pending, "paired": bool(info)}

    @staticmethod
    def workspace(key):
        return hashlib.sha256(b"haru-memo-workspace-v1:" + key).hexdigest()

    def remote_files(self, identity, workspace=None):
        q = "trashed = false and appProperties has { key='haruType' and value='memo1' }"
        if workspace:
            q += " and appProperties has { key='workspace' and value='" + workspace + "' }"
        params = {"spaces": "appDataFolder", "q": q,
                  "fields": "nextPageToken,files(id,appProperties)", "pageSize": 1000}
        files = []
        for _ in range(50):
            page = self.google.call("memo", DRIVE + "/files", identity=identity, params=params)
            files.extend(page.get("files", []))
            if not page.get("nextPageToken"):
                return files
            params["pageToken"] = page["nextPageToken"]
        raise ValueError("동기화 기록이 많습니다. 메모 보관함을 확인해 주세요.")

    def setup(self, d):
        if d.get("confirm") is not True:
            raise ValueError("다른 PC와 동기화할 개인 메모를 확인해 주세요.")
        with self.lock:
            identity = self.google.identity("memo")
            info = self.vault.read().get("memo_sync", {})
            if info:
                if info["account"] != list(identity):
                    raise ValueError("이 PC의 메모는 먼저 연결한 Google 계정과 프로젝트로 동기화할 수 있습니다.")
                return {"key": info["key"]}
            raw = str(d.get("key", "")).strip()
            try:
                key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)) if raw else secrets.token_bytes(32)
            except (ValueError, TypeError):
                raise ValueError("복구 키를 다시 붙여넣어 주세요.") from None
            if len(key) != 32:
                raise ValueError("복구 키를 다시 붙여넣어 주세요.")
            workspace = self.workspace(key)
            existing = self.remote_files(identity)
            if existing and workspace not in {r.get("appProperties", {}).get("workspace") for r in existing}:
                raise ValueError("이 Google 계정의 기존 메모 복구 키를 입력해 주세요.")
            if raw and not existing:
                raise ValueError("첫 PC에서 메모를 한 번 동기화한 뒤 다른 PC를 연결해 주세요.")
            key_text = base64.urlsafe_b64encode(key).decode().rstrip("=")
            self.vault.update(memo_sync={"account": list(identity), "key": key_text})
            return {"key": key_text}

    def create_workspace(self, identity, key, workspace):
        metadata = {"name": "haru-memo-workspace.bin", "parents": ["appDataFolder"],
                    "appProperties": {"haruType": "memo1", "workspace": workspace}}
        marker, mime = multipart(metadata, seal(key, b"haru-memo-v1", workspace.encode()),
                                 "application/octet-stream")
        self.google.call("memo", UPLOAD + "/files", identity=identity, method="POST",
                         params={"uploadType": "multipart", "fields": "id"}, body=marker, content_type=mime)

    def sync(self):
        if not self.lock.acquire(False):
            return {"busy": True}
        try:
            info = self.vault.read().get("memo_sync", {})
            if not info:
                return {}
            identity = self.google.identity("memo")
            if list(identity) != info["account"]:
                raise ValueError("메모에 연결한 Google 계정을 확인해 주세요.")
            key = base64.urlsafe_b64decode(info["key"] + "=")
            space = self.workspace(key)
            files = self.remote_files(identity)
            workspaces = {r.get("appProperties", {}).get("workspace") for r in files}
            if workspaces and workspaces != {space}:
                raise ValueError("다른 복구 키로 메모가 먼저 연결되었습니다. 기존 PC에서 해당 키를 확인하세요.")
            if not files:
                self.create_workspace(identity, key, space)
            for row in files:
                self.download(identity, space, key, row)
            with self.store.db() as db:
                local = db.execute("""SELECT id,payload,remote FROM personal_memo_revisions
                                       WHERE uploaded=0 ORDER BY rowid LIMIT 60""").fetchall()
            for row in local:
                self.upload(identity, space, key, row)
            self.store.set("memo_sync_status", {"at": now(), "error": ""})
            return {"at": now()}
        except ValueError as exc:
            previous = self.store.settings().get("memo_sync_status", {})
            self.store.set("memo_sync_status", {**previous, "error": str(exc)})
            raise
        finally:
            self.lock.release()

    @staticmethod
    def aad(workspace, ident):
        return ("haru-memo-v1:" + workspace + ":" + ident).encode()

    def download(self, identity, workspace, key, row):
        ident = row.get("appProperties", {}).get("revision", "")
        if not re.fullmatch(r"[a-f0-9]{32}", ident):
            return
        with self.store.db() as db:
            if db.execute("SELECT 1 FROM personal_memo_revisions WHERE id=? AND uploaded=1", (ident,)).fetchone():
                return
        remote = row["id"]
        framed = self.google.call("memo", DRIVE + "/files/" + quote(remote, safe=""), identity=identity,
                                  params={"alt": "media"}, binary=True, limit=40_000)
        data = json.loads(unseal(key, framed, self.aad(workspace, ident)))
        body, parents, at = data.get("body"), data.get("parents"), data.get("at")
        pattern = re.compile(r"[a-f0-9]{32}")
        if (data.get("id") != ident or not pattern.fullmatch(str(data.get("memo", "")))
                or not isinstance(parents, list) or len(parents) > 100
                or any(not pattern.fullmatch(str(p)) or p == ident for p in parents)
                or (body is not None and (not isinstance(body, str) or len(body) > 1000))
                or not isinstance(at, str) or len(at) > 32):
            raise ValueError("공유된 메모 기록의 형식이 올바르지 않습니다.")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self.record(db, data, remote)
            db.execute("UPDATE personal_memo_revisions SET uploaded=1,remote=? WHERE id=?", (remote, ident))
            self.project(db, data["memo"])

    def upload(self, identity, workspace, key, row):
        ident, remote = row["id"], row["remote"]
        if not remote:
            result = self.google.call("memo", DRIVE + "/files/generateIds", identity=identity,
                                      params={"count": 1, "space": "appDataFolder"})
            remote = result["ids"][0]
            with self.store.db() as db:
                db.execute("UPDATE personal_memo_revisions SET remote=? WHERE id=?", (remote, ident))
        framed = seal(key, protect(row["payload"], True), self.aad(workspace, ident))
        metadata = {"id": remote, "name": ident + ".bin", "parents": ["appDataFolder"],
                    "appProperties": {"haruType": "memo1", "workspace": workspace, "revision": ident}}
        body, mime = multipart(metadata, framed, "application/octet-stream")
        try:
            self.google.call("memo", UPLOAD + "/files", identity=identity, method="POST",
                             params={"uploadType": "multipart", "fields": "id"}, body=body, content_type=mime)
        except ServiceError as exc:
            if exc.code != 409:
                raise
            self.download(identity, workspace, key, {"id": remote, "appProperties": {"revision": ident}})
        with self.store.db() as db:
            db.execute("UPDATE personal_memo_revisions SET uploaded=1 WHERE id=?", (ident,))
