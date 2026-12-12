"""Original advisory files and searchable text, kept within the local archive."""

import re
from io import BytesIO
from pathlib import PureWindowsPath
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from advisory_documents import W

MAX_ORIGINAL = 16_000_000
MAX_INDEX = 200_000
MIME = {
    ".txt": "text/plain", ".md": "text/markdown", ".markdown": "text/markdown",
    ".pdf": "application/pdf", ".hwp": "application/x-hwp", ".hwpx": "application/hwp+zip",
    ".ppt": "application/vnd.ms-powerpoint",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
NATIVE = {
    "application/vnd.google-apps.document": ".docx",
    "application/vnd.google-apps.presentation": ".pptx",
    "application/vnd.google-apps.spreadsheet": ".xlsx",
}


def filename(value):
    name = PureWindowsPath(str(value or "")).name.strip()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    if not name or len(name) > 220 or PureWindowsPath(name).suffix.lower() not in MIME:
        raise ValueError("DOCX, HWP, HWPX, PDF, Markdown, TXT, PPT, PPTX, XLSX 파일을 선택해 주세요.")
    return name


def format_of(name):
    return MIME[PureWindowsPath(filename(name)).suffix.lower()]


def zip_text(raw, extension):
    with ZipFile(BytesIO(raw)) as book:
        budget = 12_000_000

        def xml(path):
            nonlocal budget
            entry = book.getinfo(path)
            budget -= entry.file_size
            if budget < 0:
                raise ValueError("문서의 추출 범위를 초과했습니다.")
            value = book.read(entry).decode("utf-8-sig")
            if re.search(r"<!\s*(DOCTYPE|ENTITY)", value, re.I):
                raise ValueError("지원하지 않는 XML 형식입니다.")
            return ET.fromstring(value)

        def units(node, kind):
            return list(node.iter(f"{{*}}{kind}"))

        if extension == ".docx":
            for paragraph in xml("word/document.xml").iter(f"{{{W}}}p"):
                yield "".join(t.text or "" for t in paragraph.iter(f"{{{W}}}t"))
            return
        if extension == ".xlsx":
            shared = ["".join(t.text or "" for t in units(node, "t"))
                      for node in units(xml("xl/sharedStrings.xml"), "si")] if "xl/sharedStrings.xml" in book.namelist() else []
            for sheet in parts(book, r"xl/worksheets/sheet(\d+)\.xml"):
                for row in units(xml(sheet), "row"):
                    values = []
                    for cell in units(row, "c"):
                        val = cell.findtext("{*}v") or ""
                        if cell.get("t") == "s" and val:
                            val = shared[int(val)]
                        elif cell.get("t") == "inlineStr":
                            val = "".join(t.text or "" for t in units(cell, "t"))
                        values.append(val)
                    yield " | ".join(values)
            return
        pattern = r"ppt/slides/slide(\d+)\.xml" if extension == ".pptx" else r"Contents/section(\d+)\.xml"
        for part in parts(book, pattern):
            for paragraph in units(xml(part), "p"):
                value = "".join(t.text or "" for t in units(paragraph, "t"))
                if value:
                    yield value


def parts(book, pattern):
    entries = [(int(hit[1]), path) for path in book.namelist() if (hit := re.fullmatch(pattern, path, re.I))]
    return [path for _, path in sorted(entries)[:100]]


def pdf_text(raw):
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(raw))
    if reader.is_encrypted:
        return
    for page in reader.pages[:100]:
        yield page.extract_text() or ""


def extract(name, raw):
    if not 0 < len(raw) <= MAX_ORIGINAL:
        raise ValueError("원본 파일을 16 MB 이하로 선택해 주세요.")
    extension = PureWindowsPath(filename(name)).suffix.lower()
    if extension in (".hwp", ".ppt"):
        return "", "원본을 보관했습니다. 검색에 쓸 본문을 추가할 수 있습니다."
    limit = MAX_INDEX
    extracted = []
    try:
        if extension == ".pdf":
            paragraphs = pdf_text(raw)
        elif extension in (".txt", ".md", ".markdown"):
            if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                value = raw.decode("utf-16")
            else:
                try:
                    value = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    value = raw.decode("cp949")
            paragraphs = (value,)
        else:
            paragraphs = zip_text(raw, extension)
        for value in paragraphs:
            value = value.replace("\0", "").strip()
            if value:
                extracted.append(value[:limit])
                limit -= len(extracted[-1]) + 1
            if limit <= 0:
                break
    except Exception:
        # Original retention also supports password-protected, corrupt and unsupported variants.
        return "", "이 파일에서 본문을 읽지 못했습니다. 검색에 쓸 본문을 추가할 수 있습니다."
    content = "\n".join(extracted)
    return content, ("본문을 일부 추출했습니다." if limit <= 0 else
                     "" if content else "추출 가능한 텍스트가 없습니다. 검색에 쓸 본문을 추가해 주세요.")
