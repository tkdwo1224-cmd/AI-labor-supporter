"""Private advisory history, typed library fields, and portable encrypted archives."""

from datetime import date
import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
from uuid import uuid4

from advisory import _pack, _unpack, redact
from archive_documents import MAX_INDEX, MAX_ORIGINAL, extract, filename, format_of
from connections import protect
from portable_crypto import seal, unseal
from storage import now

HEADER = b"HARU-ADVISORY-1\0"
MAX_ARCHIVE = 32_000_000
TYPES = {"text", "date", "select", "tags"}
CHAT_ORDINALS = {"첫": 1, "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5}
CHAT_ORDINAL = re.compile(r"([1-5]|첫|한|두|세|네|다섯)\s*(?:번\s*째|번)(?:\s*(?:결과|자문|질의|답변|승인본|기록))?")
CHAT_FIND = re.compile(r"찾(?:아|기)|검색|조회|보여|열(?:어|기)|확인해|꺼내")
CHAT_ARCHIVE = re.compile(r"자문\s*(?:보관함|기록|내역|이력)|(?:기존|이전|예전|과거|최근|유사|지난|저장된)\s*자문")


def text(value, limit=180):
    return str(value or "").strip()[:limit]


def valid_date(value):
    return date.fromisoformat(value).isoformat() if value else ""


def answer(data):
    draft = data.get("draft") or data.get("pending_draft") or {}
    return data.get("answer") or "\n".join(
        [r.get("analysis", "") for r in draft.get("claims", [])]
        + list(draft.get("practical_steps", [])) + list(draft.get("follow_up", [])))


def keywords(value):
    return set(re.findall(r"[\w가-힣]{2,}", value.casefold()))


class AdvisoryArchive:
    def __init__(self, workflow):
        self.workflow = workflow
        self.store = workflow.store
        self.buffers = {}
        self.lock = threading.Lock()
        self.load_schema()

    def load_schema(self):
        with self.store.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS advisory_history(
                    id TEXT NOT NULL, revision INTEGER NOT NULL, status TEXT NOT NULL,
                    updated TEXT NOT NULL, payload BLOB NOT NULL, PRIMARY KEY(id,revision));
                CREATE TABLE IF NOT EXISTS advisory_profiles(
                    id TEXT PRIMARY KEY, payload BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS advisory_archive_config(
                    id TEXT PRIMARY KEY, payload BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS advisory_documents(
                    id TEXT PRIMARY KEY, updated TEXT NOT NULL, payload BLOB NOT NULL, original BLOB NOT NULL);
                CREATE TRIGGER IF NOT EXISTS advisory_archive_insert AFTER INSERT ON advisory_cases
                BEGIN
                    INSERT OR IGNORE INTO advisory_history VALUES(new.id,new.revision,new.status,new.updated,new.payload);
                END;
                CREATE TRIGGER IF NOT EXISTS advisory_archive_update AFTER UPDATE ON advisory_cases
                    WHEN new.revision<>old.revision
                BEGIN
                    INSERT OR IGNORE INTO advisory_history VALUES(old.id,old.revision,old.status,old.updated,old.payload);
                    INSERT OR IGNORE INTO advisory_history VALUES(new.id,new.revision,new.status,new.updated,new.payload);
                END;
                INSERT OR IGNORE INTO advisory_history SELECT * FROM advisory_cases;
            """)

    @staticmethod
    def decode_rows(db, table):
        return {row["id"]: _unpack(row["payload"]) for row in db.execute(f"SELECT * FROM {table}")}

    @staticmethod
    def config(db):
        result = AdvisoryArchive.decode_rows(db, "advisory_archive_config")
        return {"fields": list(result.get("fields", {}).values()), "views": list(result.get("views", {}).values())}

    def records(self, db):
        profiles = self.decode_rows(db, "advisory_profiles")
        records = []
        issued = {r["id"]: r["issued"][:10] for r in db.execute(
            "SELECT id,min(updated) issued FROM advisory_history GROUP BY id")}
        for row in db.execute("SELECT * FROM advisory_cases"):
            case = _unpack(row["payload"])
            ident = row["id"]
            record = self.record(ident, case, profiles.get(ident, {}), row["status"], issued.get(ident, ""),
                                 row["updated"], "case")
            records.append(record)
        for row in db.execute("SELECT * FROM advisory_examples"):
            item = _unpack(row["payload"])
            if not item.get("evaluation"):
                records.append(self.record(row["id"], item, profiles.get(row["id"], {}), "reference", "", "",
                                           "example"))
        for row in db.execute("SELECT id,updated,payload FROM advisory_documents"):
            item = _unpack(row["payload"])
            records.append(self.record(row["id"], item, profiles.get(row["id"], {}), "document",
                                       row["updated"][:10], row["updated"], "document"))
        return records

    @staticmethod
    def record(ident, data, profile, status, issued, updated, kind):
        intake = data.get("intake") or {}
        issues = intake.get("issues") or data.get("issues") or []
        if isinstance(issues, str):
            issues = [s.strip() for s in re.split(r"[,;\n]", issues) if s.strip()]
        return {"id": ident, "kind": kind, "status": status, "updated": updated,
                "question": data["question"], "answer": answer(data), "facts": data.get("facts", ""),
                "client": profile.get("client", data.get("client", "")),
                "inquiry_on": profile.get("inquiry_on") or data.get("inquiry_on") or issued,
                "event_date": data.get("event_date", "") or profile.get("event_date", ""),
                "answered_on": profile.get("answered_on") or (data.get("approved_at") or data.get("authored_on", ""))[:10],
                "issues": list(dict.fromkeys(profile.get("issues", []) + issues))[:24],
                "category": data.get("category", ""), "properties": profile.get("properties", {}),
                "links": profile.get("links", []),
                "source_titles": [s["title"] for s in data.get("sources", []) if s.get("title")],
                "notes": profile.get("notes", []),
                **{key: data[key] for key in ("filename", "extraction", "drive_id", "drive_url") if key in data}}

    def matches(self, records, d):
        query = text(d.get("query"), 500)
        status, client = text(d.get("status")), text(d.get("client")).casefold()
        field, value = text(d.get("field")), text(d.get("value")).casefold()
        since, until = valid_date(d.get("since")), valid_date(d.get("until"))
        words = keywords(query)
        matches = []
        for row in records:
            if (status and status != row["status"]) or (client and client not in row["client"].casefold()):
                continue
            date_key = {"event": "event_date", "answer": "answered_on"}.get(d.get("date_kind"), "inquiry_on")
            day = row[date_key]
            if (since and (not day or day < since)) or (until and (not day or day > until)):
                continue
            if field:
                prop = row["properties"].get(field, "")
                if value not in str(prop).casefold() or (not value and not prop):
                    continue
            topic = " ".join(row["issues"] + [row["question"], row["category"]])
            contents = " ".join([topic, row["client"], row["answer"], row["facts"],
                                 *(note["question"] + " " + note["answer"] for note in row["notes"])])
            topic, contents = topic.casefold(), contents.casefold()
            matched = [word for word in sorted(words) if word in contents]
            score = 2 * sum(word in topic for word in matched) + len(matched)
            if query and query.casefold() in contents:
                score += 5
            if not query or score:
                matches.append((score, row, matched))
        matches.sort(key=lambda x: (x[0], x[1]["updated"], x[1]["answered_on"]), reverse=True)
        return matches

    def find(self, d):
        with self.store.db() as db:
            records = self.records(db)
            config = self.config(db)
        matches = self.matches(records, d)
        return {**config, "total": len(matches), "clients": sorted({r["client"] for r in records if r["client"]}),
                "records": [{k: v for k, v in row.items() if k not in ("answer", "facts", "notes")}
                            | {"matched": matched} for _, row, matched in matches[:100]]}

    def save_document(self, name, raw, *, drive_id="", body="", title=""):
        name = filename(name)
        body = text(body, MAX_INDEX)
        extracted, message = extract(name, raw) if not body else (body, "")
        stamp = now()
        ident = "file-" + hashlib.sha256(name.encode() + b"\0" + raw).hexdigest()
        item = {"question": text(title, 240) or name, "answer": extracted, "filename": name,
                "extraction": message, "drive_id": drive_id,
                "drive_url": "https://drive.google.com/open?id=" + drive_id if drive_id else ""}
        with self.store.db() as db:
            cursor = db.execute("INSERT OR IGNORE INTO advisory_documents VALUES(?,?,?,?)",
                                (ident, stamp, _pack(item), protect(raw)))
            if not cursor.rowcount and drive_id:
                previous = _unpack(db.execute("SELECT payload FROM advisory_documents WHERE id=?", (ident,)).fetchone()[0])
                if not previous.get("drive_id"):
                    previous.update(drive_id=item["drive_id"], drive_url=item["drive_url"])
                    db.execute("UPDATE advisory_documents SET payload=? WHERE id=?", (_pack(previous), ident))
        return {"id": ident, "created": bool(cursor.rowcount), "filename": name}

    def document_import(self, d):
        if d.get("confirmed") is not True:
            raise ValueError("보관할 파일을 먼저 확인해 주세요.")
        raw = self.buffer_bytes(d.get("token"))
        if not 0 < len(raw) <= MAX_ORIGINAL:
            raise ValueError("16 MB 이하의 파일을 선택해 주세요.")
        result = self.save_document(d.get("filename"), raw, body=d.get("body"), title=d.get("title"))
        with self.lock:
            self.buffers.pop(d.get("token"), None)
        return result

    def document_text(self, d):
        body = text(d.get("body"), MAX_INDEX)
        if not body:
            raise ValueError("검색에 사용할 본문을 입력해 주세요.")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload FROM advisory_documents WHERE id=?", (d.get("id"),)).fetchone()
            if not row:
                raise ValueError("보관된 파일을 다시 선택해 주세요.")
            item = _unpack(row[0])
            item.update(answer=body, extraction="")
            db.execute("UPDATE advisory_documents SET payload=? WHERE id=?", (_pack(item), d["id"]))
        return self.get(d["id"])

    def original(self, ident):
        with self.store.db() as db:
            row = db.execute("SELECT payload,original FROM advisory_documents WHERE id=?", (ident,)).fetchone()
        if not row:
            raise ValueError("보관된 원본 파일을 찾을 수 없습니다.")
        name = _unpack(row["payload"])["filename"]
        return name, protect(row["original"], True), format_of(name)

    def markdown(self, d):
        ident = d.get("id")
        with self.store.db() as db:
            db.execute("BEGIN")
            rows = self.records(db)
            if ident:
                rows = [row for row in rows if row["id"] == ident]
            else:
                rows = [row for _, row, _ in self.matches(rows, d.get("filters") or {})]
            if not rows:
                raise ValueError("내보낼 자문 기록이 없습니다.")
            fields = {field["id"]: field["name"] for field in self.config(db)["fields"]}
            output = ["# 하루 비서 자문 보관함"]
            statuses = {"document": "등록 파일", "reference": "기존 참고 자문", "approved": "승인본"}
            for row in rows:
                output.extend(("---", "## " + row["question"].splitlines()[0][:240],
                               "상태 · " + statuses.get(row["status"], "검토 중 (" + row["status"] + ")")))
                for key, label in (("client", "자문처"), ("inquiry_on", "문의일"), ("event_date", "발생일"),
                                   ("answered_on", "답변일"), ("filename", "원본 파일 이름"), ("drive_url", "Drive 원본")):
                    if row.get(key):
                        output.append(label + " · " + row[key])
                if row["issues"]:
                    output.append("쟁점 · " + ", ".join(row["issues"]))
                for key, value in row["properties"].items():
                    if value and key in fields:
                        output.append(fields[key] + " · " + (", ".join(value) if isinstance(value, list) else str(value)))
                output.extend(("### 질의", row["question"]))
                if row["facts"]:
                    output.extend(("### 확인된 사실", row["facts"]))
                if row["answer"]:
                    output.extend(("### 답변 또는 문서 본문", row["answer"]))
                for source in row["source_titles"]:
                    output.append("근거 · " + source)
                for note in row["notes"]:
                    output.extend(("### 후속 질의와 답변 · " + note["at"], note["question"], note["answer"]))
                snapshots = db.execute("SELECT revision,status,updated,payload FROM advisory_history WHERE id=? ORDER BY revision",
                                       (row["id"],))
                previous = None
                for snapshot in snapshots:
                    saved = _unpack(snapshot["payload"])
                    content = (saved.get("question", ""), answer(saved), snapshot["status"])
                    if content != previous and any(content[:2]):
                        output.extend((f"### 이력 v{snapshot['revision']} · {snapshot['updated']}",
                                       content[0], content[1]))
                    previous = content
        raw = "\n\n".join(output).encode("utf-8")
        if len(raw) > MAX_ORIGINAL:
            raise ValueError("Markdown이 16 MB를 초과합니다. 검색 조건을 좁혀 나누어 내보내 주세요.")
        return "하루비서-자문.md", raw, "text/markdown"

    def chat_lookup(self, message, previous):
        action = (previous or {}).get("action")
        ordinal = CHAT_ORDINAL.search(message)
        if ordinal and action in ("archive_search", "archive_answer") and CHAT_FIND.search(message):
            key = ordinal[1]
            index = (int(key) if key.isdecimal() else CHAT_ORDINALS[key]) - 1
            rows = previous["records"]
            if index >= len(rows):
                return f"채팅에 표시된 자문은 {len(rows)}건입니다. 표시된 번호를 골라주세요.", previous
            ident = rows[index]["id"]
            record = self.get(ident)
            status = {"approved": "승인본", "reference": "기존 참고 답변",
                      "reviewed": "승인 대기 답변", "edited": "재검수 대기 답변",
                      "blocked": "검토 보류 답변", "running": "작성·검수 중 초안",
                      "interrupted": "처리가 중단된 초안"}.get(record["status"], "저장된 답변")
            body = record["answer"]
            if not body:
                reply = "이 사안에는 아직 저장된 답변이 없습니다. 보관함에서 질의와 이력을 확인할 수 있습니다."
            else:
                reply = f"{index + 1}번째 자문 · {status}\n{body[:3500]}"
                if len(body) > 3500:
                    reply += "\n전체 답변은 자문 기록을 열어 확인할 수 있습니다."
            return reply, {**previous, "action": "archive_answer", "id": ident}

        has_archive = CHAT_ARCHIVE.search(message)
        direct = re.search(r"자문\s*(?:(?:을|을\s*다시|다시)\s*)?(?:찾아|검색|조회|보여|확인)", message)
        if not CHAT_FIND.search(message) or not (has_archive or direct):
            return None
        if re.search(r"자문\s*(?:보관함|기록|내역|이력)", message) is None and re.search(
                r"자문\s*(?:법령|판례|법률|공식\s*근거|양식|템플릿|파일)", message):
            return None
        query = CHAT_ARCHIVE.sub(" ", message)
        query = re.sub(r"하루\s*비서(?:의|에서)?|채팅(?:으로|에서)?|보관함(?:의|에서)?|"
                       r"(?:승인된|승인본(?:만)?|최근|지난|예전|과거|이전)\s*|"
                       r"관련(?:된)?|\b자문(?:을|건)?\b|찾아\s*(?:줘|주세요|보기)?|"
                       r"(?:검색|조회|확인)\s*(?:해\s*(?:줘|주세요)?)?|"
                       r"(?:보여|열어|꺼내)\s*(?:줘|주세요)?", " ", query)
        query = re.sub(r"(?:^|\s)(?:에서|다시|좀|만|을|를|의|에\s*대한)(?=\s|$)", " ", query)
        query = " ".join(query.strip(" ?.!,").split())[:180]
        filters = {"query": query}
        if re.search(r"승인된|승인본", message):
            filters["status"] = "approved"
        result = self.find(filters)
        results = [{k: row[k] for k in ("id", "client", "inquiry_on", "answered_on", "status")}
                   | {"question": row["question"][:140]} for row in result["records"][:5]]
        count = result["total"]
        if count:
            reply = f"자문 보관함에서 {count}건을 찾았습니다."
            if count > len(results):
                reply += f" 채팅에는 상위 {len(results)}건을 표시합니다."
            reply += " 기록을 열거나 ‘첫 번째 답변 보여줘’라고 입력할 수 있습니다."
        else:
            reply = "일치하는 자문이 없습니다. 자문처나 쟁점을 다른 검색어로 입력해 보세요."
        return reply, {"action": "archive_search", "filters": filters, "records": results}

    def get(self, ident):
        with self.store.db() as db:
            rows = {r["id"]: r for r in self.records(db)}
            if ident not in rows:
                raise ValueError("보관함에서 자문을 찾을 수 없습니다.")
            current = rows[ident]
            history = []
            for row in db.execute("SELECT * FROM advisory_history WHERE id=? ORDER BY revision DESC", (ident,)):
                data = _unpack(row["payload"])
                snapshot = {"revision": row["revision"], "status": row["status"], "at": row["updated"],
                            "question": data.get("question", ""), "answer": answer(data)}
                if not history or any(snapshot[k] != history[-1][k] for k in ("status", "question", "answer")):
                    history.append(snapshot)
            related = []
            for other in rows.values():
                if other["id"] == ident:
                    continue
                edges = []
                if other["id"] in current["links"] or ident in other["links"]:
                    edges.append("연결된 자문")
                if current["client"] and current["client"].casefold() == other["client"].casefold():
                    edges.append("자문처")
                edges.extend(sorted(set(current["issues"]) & set(other["issues"])))
                if edges:
                    related.append({"id": other["id"], "question": other["question"][:120], "edges": edges})
            return {**current, "history": history, "related": related[:40], **self.config(db)}

    def save_profile(self, d):
        ident = d.get("id")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = {r["id"]: r for r in self.records(db)}
            if ident not in rows:
                raise ValueError("보관함에서 자문을 찾을 수 없습니다.")
            profiles = self.decode_rows(db, "advisory_profiles")
            profile = profiles.get(ident, {})
            profile.update(client=text(d.get("client"), 100), inquiry_on=valid_date(d.get("inquiry_on")),
                           event_date=valid_date(d.get("event_date")), answered_on=valid_date(d.get("answered_on")),
                           issues=list(dict.fromkeys(text(s, 70) for s in str(d.get("issues", "")).split(",") if s.strip()))[:20])
            links = d.get("links", [])
            if not isinstance(links, list) or len(links) > 20 or any(k not in rows or k == ident for k in links):
                raise ValueError("연결할 자문을 다시 선택해 주세요.")
            profile["links"] = list(dict.fromkeys(links))
            properties = profile.setdefault("properties", {})
            for fld in self.config(db)["fields"]:
                key, kind = fld["id"], fld["type"]
                val = text(d.get("properties", {}).get(key), 500)
                if kind == "date":
                    val = valid_date(val)
                elif kind == "select" and val and val not in fld["options"]:
                    raise ValueError("분류 값을 다시 선택해 주세요.")
                elif kind == "tags":
                    val = list(dict.fromkeys(text(s, 60) for s in val.split(",") if s.strip()))[:15]
                properties[key] = val
            db.execute("INSERT OR REPLACE INTO advisory_profiles VALUES(?,?)", (ident, _pack(profile)))
        return self.get(ident)

    def note(self, d):
        ident = d.get("id")
        removed = [s.strip() for s in str(d.get("redact_terms", "")).splitlines() if s.strip()][:30]
        pair = {key: redact(text(d.get(key), 8000), removed) for key in ("question", "answer")}
        if not all(pair.values()):
            raise ValueError("후속 질의와 답변을 모두 입력해 주세요.")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not any(r["id"] == ident for r in self.records(db)):
                raise ValueError("보관함에서 자문을 찾을 수 없습니다.")
            profile = self.decode_rows(db, "advisory_profiles").get(ident, {})
            notes = profile.setdefault("notes", [])
            if len(notes) >= 150:
                raise ValueError("사안당 후속 기록은 150건까지 저장할 수 있습니다.")
            notes.append({"id": uuid4().hex, "at": now(), **pair})
            db.execute("INSERT OR REPLACE INTO advisory_profiles VALUES(?,?)", (ident, _pack(profile)))
        return self.get(ident)

    def define(self, d):
        table = d.get("kind")
        name = text(d.get("name"), 50)
        if table not in ("fields", "views") or not name:
            raise ValueError("분류 필드 또는 보기를 입력해 주세요.")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            all_rows = self.decode_rows(db, "advisory_archive_config").get(table, {})
            ident = str(d.get("id") or uuid4().hex)
            if d.get("id") and ident not in all_rows:
                raise ValueError("현재 분류 또는 보기를 다시 선택해 주세요.")
            if table == "fields":
                old = all_rows.get(ident, {})
                kind = old.get("type") or d.get("type")
                if kind not in TYPES:
                    raise ValueError("분류 필드 유형을 선택해 주세요.")
                options = list(dict.fromkeys(text(s, 60) for s in str(d.get("options", "")).split(",") if s.strip()))
                if kind == "select" and not options:
                    raise ValueError("선택 가능한 값을 쉼표로 구분해 입력해 주세요.")
                row = {"id": ident, "name": name, "type": kind, "options": options[:30]}
            else:
                filters = d.get("filters", {})
                row = {"id": ident, "name": name, "filters": {k: text(filters.get(k)) for k in
                       ("query", "client", "status", "since", "until", "date_kind", "field", "value")}}
            if ident not in all_rows and len(all_rows) >= 30:
                raise ValueError("사용자 정의 항목은 종류별로 30개까지 저장할 수 있습니다.")
            all_rows[ident] = row
            db.execute("INSERT OR REPLACE INTO advisory_archive_config VALUES(?,?)", (table, _pack(all_rows)))
        return self.find({})

    def examples(self, case, explicit=()):
        query = keywords(" ".join([case["question"], case.get("facts", ""), *(case.get("intake") or {}).get("issues", [])]))
        with self.store.db() as db:
            rows = self.records(db)
            current = next((r for r in rows if r["id"] == case["id"]), {})
        candidates = []
        for row in rows:
            if row["id"] == case["id"] or row["status"] != "approved":
                continue
            matched = query & keywords(" ".join([row["question"], *row["issues"]]))
            if row["id"] in explicit or (matched and row["category"] == case["category"]):
                local_names = [row["client"]] if row["client"] else []
                candidates.append((len(matched) + int(bool(row["client"] and row["client"] == current.get("client"))),
                    {"id": row["id"], "question": redact(row["question"][:450], local_names),
                     "answer": redact(row["answer"][:1200], local_names),
                     "authored_on": row["answered_on"], "issues": redact(", ".join(row["issues"])[:500], local_names)}))
        return [row for _, row in sorted(candidates, key=lambda p: p[0], reverse=True)[:4]]

    @staticmethod
    def password(value):
        if not isinstance(value, str) or not 12 <= len(value) <= 200:
            raise ValueError("이동 파일 암호를 12~200자로 입력해 주세요.")
        return value.encode()

    def export(self, d):
        password = self.password(d.get("password"))
        with self.store.db() as db:
            db.execute("BEGIN")
            data = {}
            for table in ("advisory_cases", "advisory_history", "advisory_examples", "advisory_profiles",
                          "advisory_archive_config", "advisory_documents"):
                data[table] = [{**dict(row), "payload": _unpack(row["payload"])}
                               for row in db.execute(f"SELECT * FROM {table}")]
                if table == "advisory_documents":
                    for item in data[table]:
                        item["original"] = base64.b64encode(protect(item["original"], True)).decode()
        raw = json.dumps(data, ensure_ascii=False).encode()
        if len(raw) + 100 > MAX_ARCHIVE:
            raise ValueError("이동 파일의 크기 제한을 초과했습니다.")
        salt = os.urandom(16)
        key = hashlib.pbkdf2_hmac("sha256", password, salt, 600_000)
        return {"filename": "하루비서-자문보관함.haruarchive",
                "content": base64.b64encode(HEADER + salt + seal(key, raw, HEADER + salt)).decode()}

    def import_chunk(self, d):
        token = d.get("token")
        with self.lock:
            cutoff = time.monotonic()
            self.buffers = {k: v for k, v in self.buffers.items() if v[0] > cutoff}
            if token is None:
                if len(self.buffers) >= 2:
                    raise ValueError("기존 이동 파일 처리를 마친 후 다시 시도해 주세요.")
                token = secrets.token_urlsafe(24)
                self.buffers[token] = (cutoff + 600, bytearray())
            row = self.buffers.get(token)
            if not row:
                raise ValueError("이동 파일 전송이 만료되었습니다.")
            chunk = base64.b64decode(d.get("content", ""), validate=True)
            if len(row[1]) != d.get("offset") or len(row[1]) + len(chunk) > MAX_ARCHIVE:
                raise ValueError("이동 파일의 크기나 전송 순서를 확인해 주세요.")
            row[1].extend(chunk)
            return {"token": token}

    def import_data(self, d):
        if d.get("confirmed") is not True:
            raise ValueError("기존 자문과 함께 가져올지 확인해 주세요.")
        password = self.password(d.get("password"))
        packed = self.buffer_bytes(d.get("token"))
        length = len(HEADER)
        if not packed.startswith(HEADER) or len(packed) < length + 44:
            raise ValueError("지원하는 자문 이동 파일이 아닙니다.")
        salt = packed[length:length + 16]
        key = hashlib.pbkdf2_hmac("sha256", password, salt, 600_000)
        document = json.loads(unseal(key, packed[length + 16:], HEADER + salt))
        counts = {"cases": 0, "examples": 0, "documents": 0, "existing": 0}
        schema = {
            "advisory_cases": ("id", "revision", "status", "updated"),
            "advisory_history": ("id", "revision", "status", "updated"),
            "advisory_examples": ("id",),
            "advisory_documents": ("id", "updated"),
            "advisory_profiles": ("id",),
            "advisory_archive_config": ("id",),
        }
        if not isinstance(document, dict) or set(document) not in (set(schema), set(schema) - {"advisory_documents"}):
            raise ValueError("이동 파일 안의 자문 기록을 확인해 주세요.")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            included = set()
            for table, fields in schema.items():
                cols = ",".join(fields) + ",payload"
                placeholders = ",".join("?" for _ in range(len(fields) + 1))
                for item in document.get(table, []):
                    ident = item["id"]
                    if not isinstance(ident, str) or not isinstance(item.get("payload"), dict):
                        raise ValueError("이동 파일 안의 자문 기록이 올바르지 않습니다.")
                    if table in ("advisory_history", "advisory_profiles") and ident not in included:
                        continue
                    if table == "advisory_archive_config" and ident in ("fields", "views"):
                        previous = self.decode_rows(db, table).get(ident, {})
                        db.execute(f"INSERT OR REPLACE INTO {table}(id,payload) VALUES(?,?)",
                                   (ident, _pack({**item["payload"], **previous})))
                        continue
                    if table == "advisory_cases" and item["status"] in ("running", "analyzing", "researching"):
                        item["status"] = "interrupted"
                    if table == "advisory_documents":
                        raw = base64.b64decode(item["original"], validate=True)
                        name = filename(item["payload"]["filename"])
                        if not 0 < len(raw) <= MAX_ORIGINAL or not name or not isinstance(item["payload"].get("question"), str):
                            raise ValueError("이동 파일 안의 원본을 확인해 주세요.")
                        result = db.execute("INSERT OR IGNORE INTO advisory_documents VALUES(?,?,?,?)",
                                            (ident, item["updated"], _pack(item["payload"]), protect(raw)))
                        if result.rowcount:
                            included.add(ident)
                            counts["documents"] += 1
                        else:
                            counts["existing"] += 1
                        continue
                    result = db.execute(f"INSERT OR IGNORE INTO {table}({cols}) VALUES({placeholders})",
                                        (*[item[field] for field in fields], _pack(item["payload"])))
                    if table in ("advisory_cases", "advisory_examples"):
                        if result.rowcount:
                            included.add(ident)
                            counts["cases" if table == "advisory_cases" else "examples"] += 1
                        else:
                            counts["existing"] += 1
        with self.lock:
            self.buffers.pop(d.get("token"), None)
        return counts

    def buffer_bytes(self, token):
        with self.lock:
            row = self.buffers.get(token)
            if not row or row[0] < time.monotonic():
                raise ValueError("파일 전송이 만료되었습니다. 다시 선택해 주세요.")
            return bytes(row[1])

    def cancel_chunk(self, token):
        with self.lock:
            self.buffers.pop(token, None)
        return {"ok": True}
