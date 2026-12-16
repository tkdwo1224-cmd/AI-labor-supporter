"""Review and apply local, declarative assistant preferences."""

import hashlib
import json
import re
import uuid

from storage import now


THEMES = {
    "lounge": "하루 라운지", "cobalt": "코발트 포커스", "midnight": "미드나이트",
    "codex": "Codex 라이트", "dark": "Codex 다크", "desk": "하루 데스크",
}
HOTKEYS = ("Ctrl+Alt+Space", "Ctrl+Alt+H", "Ctrl+Shift+Space", "Ctrl+Shift+H", "off")
PANELS = {
    "brief": ("하루 브리핑", "오늘 브리핑", "브리핑"),
    "agenda": ("오늘의 업무", "오늘 업무", "오늘 일정", "업무 목록"),
    "news": ("노동관계법령 소식", "노동법 뉴스", "공식 발표", "뉴스", "소식"),
    "review": ("오늘의 확인함", "확인함", "업무 제안"),
    "followups": ("회신 추적", "회신 대기", "답장 대기"),
    "newsletter": ("내 Notion 노동뉴스레터", "Notion 뉴스레터", "노동뉴스레터", "뉴스레터"),
    "law": ("관심 법령 변경", "법령 변경 알림", "관심 법령"),
}
LABELS = {"theme": "테마", "hotkey": "비서 열기 단축키", "motion": "화면 효과",
          "home_layout": "오늘 화면", "desk_rules": "회신 확인 기한"}
DEFAULTS = {"theme": "lounge", "hotkey": HOTKEYS[0], "motion": True,
            "home_layout": {"pinned": [], "folded": []}, "desk_rules": {}}


def compact(text):
    return re.sub(r"\s+", "", text).casefold()


def panel_mentioned(phrase):
    value = compact(phrase)
    matches = [(len(compact(alias)), key) for key, aliases in PANELS.items()
               for alias in aliases if compact(alias) in value]
    return max(matches)[1] if matches else ""


def interpret(text, forced=False):
    """Recognize explicit requests without sending preferences or VOC drafts to an AI service."""
    text = text.strip()
    body = compact(text)
    if re.search(r"^(?:(?:비서|하루비서|앱)(?:에|의)?\s*)?(?:VOC|개선\s*요청|불편\s*신고|오류\s*신고)(?:을|를|에|\s|:|：)", text, re.I):
        detail = re.sub(r"^(?:(?:비서|하루비서|앱)(?:에|의)?\s*)?(?:VOC|개선\s*요청|불편\s*신고|오류\s*신고)[을를에]?[ :：]*",
                        "", text, count=1, flags=re.I)
        return "제출하기 전에 개선 요청 내용을 확인하세요.", {"action": "personal_feedback", "detail": detail[:2400]}
    changes = []
    if re.search(r"바꿔|변경해|설정해|적용해|켜줘|꺼줘|전환해|하고싶어|으로해|로해|으로설정|로설정", body):
        theme = next((key for key, title in THEMES.items() if compact(title) in body), "")
        if theme:
            changes.append({"key": "theme", "value": theme})
    if "단축키" in body and re.search(r"바꿔|변경|설정|꺼줘|끄고|사용안함", body):
        shortcut = next((item for item in HOTKEYS[:-1] if compact(item) in body), "")
        if re.search(r"꺼줘|끄고|끄기|사용안함|해제", body):
            shortcut = "off"
        if shortcut:
            changes.append({"key": "hotkey", "value": shortcut})
    if re.search(r"화면효과|탭전환효과|화면전환효과", body):
        if re.search(r"꺼줘|끄고|끄기|사용안함|해제", body):
            changes.append({"key": "motion", "value": False})
        elif re.search(r"켜줘|켜고|켜기|사용해", body):
            changes.append({"key": "motion", "value": True})
    wait = re.search(r"(?:기본)?회신(?:확인)?(?:기한|대기)[은는을를]?(?:기본)?(\d{1,2})일", body)
    if wait and ("설정" in body or "바꿔" in body or forced):
        changes.append({"key": "wait_days", "value": int(wait[1])})
    # Panel requests describe the dashboard, not similarly named mail or calendar operations.
    if forced or re.search(r"(?:오늘)?화면|맨위|맨아래|상단|아래로|접어|접고|펼쳐", body):
        for phrase in re.split(r"[,;\n]|(?<=고)\s+|그리고", text):
            panel = panel_mentioned(phrase)
            if not panel:
                continue
            value = compact(phrase)
            if re.search(r"맨위|맨앞|상단|제일위|가장먼저|위로올", value):
                changes.append({"key": "panel", "panel": panel, "value": "pin"})
            elif re.search(r"기본위치|원래위치|고정해제", value):
                changes.append({"key": "panel", "panel": panel, "value": "unpin"})
            if re.search(r"접어|접고|접기|접힌|숨겨", value):
                changes.append({"key": "panel", "panel": panel, "value": "fold"})
            elif re.search(r"펼쳐|펼치|보이게|열어둬", value):
                changes.append({"key": "panel", "panel": panel, "value": "unfold"})
    if changes:
        return "변경안의 적용 범위를 확인해 주세요.", {"action": "personal_change", "changes": changes}
    if forced or re.fullmatch(r"(?:내)?비서(?:설정)?(?:바꾸기|맞춤설정|꾸미기|바꿔줘)", body):
        return ("‘회신 대기를 맨 위로’, ‘뉴스를 접어줘’, ‘테마를 미드나이트로 바꿔줘’처럼 원하는 동작을 말씀해 주세요.",
                {"action": "personal_options", "detail": text[:2400]})
    return None


class Personalize:
    def __init__(self, store):
        self.store = store
        self.load_schema()

    def load_schema(self):
        with self.store.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS personal_changes(
                id TEXT PRIMARY KEY, before TEXT NOT NULL, after TEXT NOT NULL,
                at TEXT NOT NULL, undone TEXT NOT NULL DEFAULT '')""")

    @staticmethod
    def settings(db):
        return {name: json.loads(value) for name, value in db.execute(
            "SELECT k,v FROM settings WHERE k IN ('theme','hotkey','motion','home_layout','desk_rules')")}

    @staticmethod
    def snapshot(current, names):
        return {key: current.get(key, DEFAULTS[key]) for key in names}

    @staticmethod
    def desired(current, changes):
        if not isinstance(changes, list) or not 1 <= len(changes) <= 8:
            raise ValueError("한 번에 1~8개의 설정을 변경할 수 있습니다.")
        updated = {}
        for item in changes:
            if not isinstance(item, dict):
                raise ValueError("설정 변경을 다시 확인해 주세요.")
            key, value = item.get("key"), item.get("value")
            if key == "panel":
                panel = item.get("panel")
                if not isinstance(panel, str) or panel not in PANELS or value not in ("pin", "unpin", "fold", "unfold"):
                    raise ValueError("오늘 화면의 항목과 바꿀 동작을 선택해 주세요.")
                base = updated.get("home_layout", current.get("home_layout", DEFAULTS["home_layout"]))
                layout = {k: list(base.get(k, [])) for k in ("pinned", "folded")}
                field = "pinned" if value in ("pin", "unpin") else "folded"
                layout[field] = [entry for entry in layout[field] if entry != panel]
                if value in ("pin", "fold"):
                    layout[field].insert(0, panel)
                updated["home_layout"] = layout
            elif key == "theme" and isinstance(value, str) and value in THEMES:
                updated[key] = value
            elif key == "hotkey" and value in HOTKEYS:
                updated[key] = value
            elif key == "motion" and isinstance(value, bool):
                updated[key] = value
            elif key == "wait_days" and type(value) is int and 1 <= value <= 30:
                updated["desk_rules"] = {**current.get("desk_rules", {}), "wait_days": value}
            else:
                raise ValueError("지원하는 화면 설정 또는 회신 확인 기한을 선택해 주세요.")
        return updated

    @staticmethod
    def fingerprint(before, after):
        return hashlib.sha256(json.dumps([before, after], sort_keys=True).encode()).hexdigest()

    @staticmethod
    def display(key, value):
        if key == "theme":
            return THEMES.get(value, value)
        if key == "hotkey":
            return "사용 안 함" if value == "off" else value
        if key == "motion":
            return "켜짐" if value else "꺼짐"
        if key == "desk_rules":
            return f"{value.get('wait_days', 2)}일"
        pinned = [PANELS[k][0] for k in value.get("pinned", []) if k in PANELS]
        folded = [PANELS[k][0] for k in value.get("folded", []) if k in PANELS]
        return "상단: " + (" → ".join(pinned) or "기본 순서") + " · 접힘: " + (", ".join(folded) or "없음")

    @classmethod
    def rows(cls, before, after):
        return [{"label": LABELS[k], "before": cls.display(k, before[k]), "after": cls.display(k, value)}
                for k, value in after.items() if value != before[k]]

    def preview(self, changes):
        with self.store.db() as db:
            current = self.settings(db)
        after = self.desired(current, changes)
        before = self.snapshot(current, after)
        return {"rows": self.rows(before, after), "baseline": self.fingerprint(before, after)}

    @staticmethod
    def write(db, settings):
        db.executemany("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)",
                       [(key, json.dumps(value, ensure_ascii=False)) for key, value in settings.items()])

    def apply(self, d):
        if d.get("confirmed") is not True:
            raise ValueError("미리보기에서 변경안을 먼저 확인해 주세요.")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self.settings(db)
            after = self.desired(current, d.get("changes"))
            before = self.snapshot(current, after)
            if d.get("baseline") != self.fingerprint(before, after):
                raise ValueError("미리보기 이후 설정이 달라졌습니다. 변경안을 다시 확인해 주세요.")
            changed = {k: value for k, value in after.items() if value != before[k]}
            if not changed:
                return {"changed": False}
            self.write(db, changed)
            db.execute("INSERT INTO personal_changes(id,before,after,at) VALUES(?,?,?,?)",
                       (uuid.uuid4().hex, json.dumps(self.snapshot(current, changed), ensure_ascii=False),
                        json.dumps(changed, ensure_ascii=False), now()))
            return {"changed": True}

    def history(self):
        with self.store.db() as db:
            current = self.settings(db)
            results = []
            touched = set()
            for item in db.execute("SELECT * FROM personal_changes ORDER BY rowid DESC LIMIT 50"):
                before, after = (json.loads(item[key]) for key in ("before", "after"))
                results.append({"id": item["id"], "at": item["at"], "undone": item["undone"],
                                "can_undo": not item["undone"] and not touched.intersection(after)
                                and self.snapshot(current, after) == after,
                                "rows": self.rows(before, after)})
                if not item["undone"]:
                    touched.update(after)
            return {"history": results}

    def undo(self, ident):
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            item = db.execute("SELECT rowid,* FROM personal_changes WHERE id=?", (ident,)).fetchone()
            if not item or item["undone"]:
                raise ValueError("되돌릴 변경을 다시 선택해 주세요.")
            after, before = (json.loads(item[key]) for key in ("after", "before"))
            newer = db.execute("SELECT after FROM personal_changes WHERE rowid>? AND undone=''", (item["rowid"],))
            if self.snapshot(self.settings(db), after) != after or any(
                set(after).intersection(json.loads(row["after"])) for row in newer
            ):
                raise ValueError("이 설정에 더 최근 변경이 있습니다. 최근 변경을 먼저 확인해 주세요.")
            self.write(db, before)
            db.execute("UPDATE personal_changes SET undone=? WHERE id=?", (now(), ident))
        return {}
