import os
from pathlib import Path

TEXT = {".txt", ".md", ".csv", ".tsv", ".log"}
OPEN = TEXT | {
    ".pdf",
    ".docx",
    ".xlsx",
    ".pptx",
    ".hwp",
    ".hwpx",
    ".jpg",
    ".png",
    ".jpeg",
}
SKIP = {
    ".git",
    "node_modules",
    "__pycache__",
    "appdata",
    "$recycle.bin",
    "system volume information",
}


def configure(path):
    if not path:
        return ""
    p = Path(path).expanduser()
    if not p.is_absolute() or not p.is_dir():
        raise ValueError("존재하는 폴더의 절대 경로를 지정해 주세요.")
    return str(p.resolve())


def allowed(root, file):
    if not root:
        raise ValueError("설정에서 검색 폴더를 지정해 주세요.")
    p = Path(file).resolve()
    if (
        not p.is_relative_to(Path(root).resolve())
        or p.suffix.lower() not in OPEN
        or not p.is_file()
    ):
        raise ValueError("허용된 폴더의 문서만 열 수 있습니다.")
    return p


def search(root, term, contents=False):
    root = configure(root)
    if not root:
        raise ValueError("설정에서 검색 폴더를 지정해 주세요.")
    term = term.strip().casefold()
    if not term:
        raise ValueError("검색할 단어를 입력해 주세요.")
    found = []
    scanned = 0
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [
            d
            for d in dirs
            if d.casefold() not in SKIP
            and not d.startswith(".")
            and not os.path.isjunction(os.path.join(base, d))
            and not os.path.islink(os.path.join(base, d))
        ]
        for name in files:
            scanned += 1
            if scanned > 15000 or len(found) >= 50:
                return {"files": found, "limited": True}
            path = Path(base) / name
            if path.suffix.lower() not in OPEN or path.is_symlink():
                continue
            if not path.resolve().is_relative_to(Path(root)):
                continue
            snippet = ""
            if term not in name.casefold():
                if not contents or path.suffix.lower() not in TEXT:
                    continue
                try:
                    with path.open("rb") as f:
                        raw = f.read(160000)
                    try:
                        s = raw.decode("utf-8-sig")
                    except UnicodeDecodeError:
                        s = raw.decode("cp949", "replace")
                    i = s.casefold().find(term)
                    if i < 0:
                        continue
                    snippet = " ".join(s[max(0, i - 35) : i + 100].split())
                except OSError:
                    continue
            found.append({"name": name, "path": str(path), "snippet": snippet})
    return {"files": found, "limited": False}
