"""User-selected Notion reading and official legal change notices."""

import hashlib
import json
import re
import threading
from urllib.parse import urlencode, urlparse

from connections import request_json
from legal_sources import LawGoKr
from personal_calendar import seoul_now
from storage import now


NOTION = "https://api.notion.com/v1/"
PUBLICATION_FIELDS = ("발행일", "발행 날짜", "게시일", "published", "publication date")


def compact_rich(items):
    return "".join(item.get("plain_text", "") for item in items)


class Newsletter:
    def __init__(self, store, connections):
        self.store, self.connections = store, connections
        self.lock = threading.Lock()

    def token(self):
        credentials = self.connections.vault.read()
        return credentials.get("notion_account_key") or credentials.get("notion_key", "")

    def options(self, query):
        return self.connections.notion_pages(self.token(), query)

    def view(self):
        saved = self.store.settings().get("newsletter", {})
        token = self.token()
        if saved and saved.get("account") != self.account(token):
            return {"configured": False, "available": bool(token), "error": "Notion 연결이 바뀌었습니다. 뉴스레터를 다시 지정해 주세요."}
        return {**saved, "configured": bool(saved), "available": bool(token)}

    @staticmethod
    def account(token):
        return hashlib.sha256(token.encode()).hexdigest() if token else ""

    def configure(self, d):
        with self.lock:
            if d.get("remove") is True:
                self.store.set("newsletter", {})
                return self.view()
            target = str(d.get("source", "")).strip()
            if len(target) > 600:
                raise ValueError("Notion의 페이지 링크 또는 데이터 소스 ID를 확인해 주세요.")
            parsed = urlparse(target)
            if parsed.netloc and parsed.scheme != "https":
                raise ValueError("Notion에서 복사한 페이지 링크를 사용해 주세요.")
            match = re.search(r"(?<![0-9a-f])([0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/?$",
                              parsed.path, re.I)
            kind = d.get("kind")
            if not match or kind not in ("page", "data_source"):
                raise ValueError("읽을 Notion 페이지 또는 데이터 소스를 선택해 주세요.")
            token = self.token()
            row = {"id": match[1], "kind": kind, "account": self.account(token)}
            return self.update(row, token)

    def update(self, row, token):
        headers = self.connections.notion_headers(token)
        kind, ident = row["kind"], row["id"]
        if kind == "data_source":
            source = request_json(NOTION + "data_sources/" + ident, headers)
            fields = source.get("properties", {})
            publication = next((name for name in fields if name.casefold() in PUBLICATION_FIELDS
                                and fields[name].get("type") == "date"), "")
            sort = {"property": publication, "direction": "descending"} if publication else {
                "timestamp": "last_edited_time", "direction": "descending"}
            pages = request_json(NOTION + "data_sources/" + ident + "/query", headers,
                                 {"page_size": 5, "sorts": [sort]}).get("results", [])
            title = compact_rich(source.get("title", []))
        else:
            pages = [request_json(NOTION + "pages/" + ident, headers)]
            publication, title = "", ""
        issues = []
        previous = {issue["id"]: issue for issue in row.get("issues", [])}
        for page in pages:
            if page.get("archived") or page.get("in_trash"):
                continue
            pid = page["id"]
            props = page.get("properties", {})
            name = next((compact_rich(value.get("title", [])) for value in props.values() if value.get("type") == "title"), "")
            stamp = page.get("last_edited_time", "")
            published = (props.get(publication, {}).get("date") or {}).get("start", "")
            cached = previous.get(pid, {})
            body = cached["body"] if cached.get("stamp") == stamp and "body" in cached else self.body(pid, headers)
            issues.append({"id": pid, "title": name or "Notion 글", "date": (published or stamp)[:10],
                           "published": bool(published), "stamp": stamp, "body": body,
                           "url": page.get("url", "")})
        saved = {**row, "title": title or (issues[0]["title"] if kind == "page" and issues else "내 Notion 노동뉴스레터"),
                 "issues": issues, "updated": now(), "attempt": now(), "error": ""}
        if self.token() != token:
            raise ValueError("조회 중 Notion 연결이 바뀌었습니다. 다시 시도해 주세요.")
        self.store.set("newsletter", saved)
        return self.view()

    @staticmethod
    def body(ident, headers):
        lines = []
        seen = set()
        remaining = 180
        requests = 0
        complete = True

        def visit(block, depth):
            nonlocal remaining, requests, complete
            if block in seen:
                return
            if depth > 5 or remaining <= 0 or requests >= 12:
                complete = False
                return
            seen.add(block)
            cursor = ""
            while remaining > 0 and requests < 12:
                args = {"page_size": min(remaining, 50)}
                if cursor:
                    args["start_cursor"] = cursor
                requests += 1
                payload = request_json(NOTION + "blocks/" + block + "/children?" + urlencode(args), headers)
                for child in payload.get("results", []):
                    if remaining <= 0:
                        complete = False
                        return
                    remaining -= 1
                    kind = child.get("type")
                    value = child.get(kind, {})
                    text = compact_rich(value.get("rich_text", []))
                    if text:
                        if kind in ("bulleted_list_item", "numbered_list_item", "to_do"):
                            text = "- " + text
                        lines.append(text)
                    if child.get("has_children") and re.fullmatch(r"[0-9a-fA-F-]{32,36}", child.get("id", "")):
                        visit(child["id"], depth + 1)
                cursor = payload.get("next_cursor")
                if not cursor:
                    return
            complete = False

        visit(ident, 0)
        body = "\n".join(lines)
        return body[:16000] + ("\n\n이어서 Notion 원문에서 읽을 수 있습니다." if len(body) > 16000 or not complete else "")

    def refresh(self, force=False):
        if not self.lock.acquire(False):
            return self.view()
        try:
            row = self.view()
            if not row["configured"]:
                return row
            if not force and row.get("attempt", "")[:13] == now()[:13]:
                return row
            try:
                return self.update({k: row[k] for k in ("id", "kind", "account", "issues") if k in row}, self.token())
            except ValueError as exc:
                self.store.set("newsletter", {**row, "attempt": now(), "error": str(exc)})
                return self.view()
        finally:
            self.lock.release()


class LegalWatch:
    def __init__(self, store, vault):
        self.store, self.vault = store, vault
        self.lock = threading.Lock()

    def view(self):
        saved = self.store.settings().get("legal_watch", {})
        return {"watches": [], "notices": [], **saved, "authorized": bool(self.vault.read().get("law_oc"))}

    def alerts(self):
        acknowledged = set(self.store.settings().get("legal_watch_ack", []))
        return [{"id": self.notice_id(row), "title": " ".join(filter(None, (row["title"], row["article"])))}
                for row in self.view()["notices"] if self.notice_id(row) not in acknowledged][:3]

    @staticmethod
    def notice_id(row):
        return hashlib.sha256("\n".join(row[k] for k in ("title", "article", "case", "version")).encode()).hexdigest()

    def ack(self, ids):
        if not ids:
            return
        relevant = {self.notice_id(row) for row in self.view()["notices"]}
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT v FROM settings WHERE k='legal_watch_ack'").fetchone()
            previous = set(json.loads(row[0])) if row else set()
            db.execute("INSERT OR REPLACE INTO settings VALUES('legal_watch_ack',?)",
                       (json.dumps(sorted((previous | set(ids)) & relevant)),))

    def configure(self, d):
        title = " ".join(str(d.get("title", "")).split())[:120]
        article = str(d.get("article", "")).strip()
        case = str(d.get("case", ""))[:64]
        if not title:
            raise ValueError("관심 법령의 공식 이름을 입력해 주세요.")
        if article and not re.fullmatch(r"제?\s*\d+\s*조(?:의\s*\d+)?", article):
            raise ValueError("조문 번호는 ‘제23조’ 또는 ‘제23조의2’처럼 입력해 주세요.")
        article = ("제" + re.sub(r"\s+|^제", "", article)) if article else ""
        with self.lock:
            state = self.view()
            watches = state["watches"]
            match = next((r for r in watches if (r["title"], r["article"], r["case"]) == (title, article, case)), None)
            if d.get("remove") is True:
                if match:
                    watches.remove(match)
            elif not match:
                if len(watches) >= 30:
                    raise ValueError("관심 법령은 30개까지 등록할 수 있습니다.")
                watches.append({"title": title, "article": article, "case": case})
            state.pop("authorized")
            self.store.set("legal_watch", state)
        return self.view()

    @staticmethod
    def article_text(text, article):
        pattern = r"(?m)^제\s*\d+\s*조(?:의\s*\d+)?(?=[\s(（①②③]|$)"
        positions = list(re.finditer(pattern, text))
        selected = []
        for i, match in enumerate(positions):
            if re.sub(r"\s+", "", match[0]) == article:
                end = positions[i + 1].start() if i + 1 < len(positions) else len(text)
                selected.append(text[match.start():end])
        return " ".join(" ".join(selected).split())

    def refresh(self, force=False):
        if not self.lock.acquire(False):
            return self.view()
        try:
            state = self.view()
            if not state["watches"] or not state.pop("authorized"):
                return self.view()
            day = seoul_now().date().isoformat()
            if not force and state.get("attempt") == day:
                return self.view()
            api = LawGoKr(self.vault.read().get("law_oc"))
            notices = state["notices"]
            errors = []
            versions = {}
            for watch in state["watches"]:
                try:
                    title = watch["title"]
                    if title not in versions:
                        rows = [row for row in api.search("lsHistory", title)
                                if re.sub(r"\s+", "", row.get("title", "")) == re.sub(r"\s+", "", title)]
                        if not rows:
                            raise ValueError("공식 목록에서 법령의 정확한 이름을 확인해 주세요.")
                        latest = max(rows, key=lambda r: (r.get("issued_date", ""), r.get("effective_date", ""), int(r["document_id"])))
                        versions[title] = api.fetch("lsHistory", latest["document_id"])
                    latest = versions[title]
                    text = latest["original_text"]
                    if watch["article"]:
                        text = self.article_text(text, watch["article"])
                    if not text and not watch.get("version"):
                        raise ValueError("공식 본문에서 지정한 조문 번호를 확인해 주세요.")
                    digest = hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
                    if watch.get("version") and watch["version"] != latest["document_id"] and watch.get("digest") != digest:
                        notice = {"title": title, "article": watch["article"], "case": watch["case"],
                                  "version": latest["document_id"], "url": latest.get("source_url", ""),
                                  "published": latest.get("issued_date", ""), "effective": latest.get("effective_date", ""),
                                  "text": text[:2400], "at": now()}
                        key = ("title", "article", "case", "version")
                        if not any(all(row.get(k) == notice[k] for k in key) for row in notices):
                            notices.insert(0, notice)
                    watch.update(version=latest["document_id"], digest=digest, checked=now())
                except (ValueError, KeyError) as exc:
                    errors.append(f"{watch['title']} · {exc}")
            state.update(attempt=day, notices=notices[:60], errors=errors[:10])
            self.store.set("legal_watch", state)
            return self.view()
        finally:
            self.lock.release()
