"""Bounded local text import and approved advisory Word export."""

import base64
import binascii
from io import BytesIO
from pathlib import PurePath
import re
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile


MAX_FILE = 1_100_000  # One file per loopback request, including base64 in the transport.
MAX_TEXT = 24000
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
ET.register_namespace("w", W)
ET.register_namespace("r", R)


def file_text(name, encoded, *, structure=False):
    ext = PurePath(str(name)).suffix.lower()
    if ext not in (".docx", ".txt", ".md", ".markdown"):
        raise ValueError("DOCX·TXT·Markdown 파일을 선택해 주세요.")
    if not isinstance(encoded, str) or len(encoded) > (MAX_FILE + 2) // 3 * 4:
        raise ValueError("파일은 한 개당 1.1 MB 이하여야 합니다.")
    try:
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > MAX_FILE:
            raise ValueError("파일은 한 개당 1.1 MB 이하여야 합니다.")
        if ext == ".docx":
            with ZipFile(BytesIO(raw)) as archive:
                info = archive.getinfo("word/document.xml")
                if info.file_size > 2_000_000:
                    raise ValueError("Word 본문이 너무 큽니다. 필요한 부분을 텍스트로 등록해 주세요.")
                document = archive.read(info).decode("utf-8-sig")
            if re.search(r"<!\s*(DOCTYPE|ENTITY)", document, re.I):
                raise ValueError("지원하지 않는 Word XML 형식입니다.")
            root = ET.fromstring(document)
            body = root.find(f"{{{W}}}body")
            if body is None or root.tag != f"{{{W}}}document":
                raise ValueError("Word 본문을 찾을 수 없습니다.")
            def paragraph_text(paragraph):
                value = "".join(
                    node.text or "" if node.tag == f"{{{W}}}t" else
                    "\t" if node.tag == f"{{{W}}}tab" else
                    "\n" if node.tag == f"{{{W}}}br" else ""
                    for node in paragraph.iter()
                )
                if structure:
                    style = paragraph.find(f"{{{W}}}pPr/{{{W}}}pStyle")
                    if style is not None and style.get(f"{{{W}}}val", "").lower().startswith(("heading", "title")):
                        return "## " + value
                return value
            if structure:
                lines = []
                for node in body:
                    if node.tag == f"{{{W}}}p":
                        lines.append(paragraph_text(node))
                    elif node.tag == f"{{{W}}}tbl":
                        lines.extend(" | ".join(" ".join(paragraph_text(p) for p in cell.iter(f"{{{W}}}p"))
                                                for cell in row.findall(f"{{{W}}}tc"))
                                     for row in node.findall(f"{{{W}}}tr"))
                text = "\n".join(lines)
            else:
                text = "\n".join(paragraph_text(p) for p in body.iter(f"{{{W}}}p"))
        else:
            if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                text = raw.decode("utf-16")
            else:
                try:
                    text = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    text = raw.decode("cp949")
    except (BadZipFile, RuntimeError, KeyError, UnicodeError, binascii.Error, ET.ParseError):
        raise ValueError("파일의 본문을 읽을 수 없습니다. 잠금을 풀거나 텍스트로 등록해 주세요.") from None
    text = text.strip()
    if not text or len(text) > MAX_TEXT or "\0" in text:
        raise ValueError("읽을 수 있는 본문을 24,000자 이하로 나누어 등록해 주세요.")
    return text


def split_example(text):
    heading = r"(?im)^\s*(?:#{1,6}\s*)?(?:\*{1,2})?"
    q = re.search(heading + r"(?:질의(?:\s*내용)?|질문|문의(?:\s*내용)?)(?:\*{1,2})?[ \t]*(?:[:：][ \t]*|\n|$)", text)
    a = re.search(heading + r"(?:답변|회신|검토\s*의견)(?:\*{1,2})?[ \t]*(?:[:：][ \t]*|\n|$)", text[q.end():] if q else text)
    if a:
        offset = q.end() if q else 0
        return {
            "question": text[offset:offset + a.start()].strip() if q else "",
            "answer": text[offset + a.end():].strip(),
        }
    return {"question": "", "answer": text}


def _w(parent, tag, **attributes):
    return ET.SubElement(parent, f"{{{W}}}{tag}", {f"{{{W}}}{key}": value for key, value in attributes.items()})


def _safe_text(value):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", str(value))


def _run(parent, value):
    run = _w(parent, "r")
    if parent.tag == f"{{{W}}}hyperlink":
        style = _w(run, "rPr")
        _w(style, "color", val="214879")
        _w(style, "u", val="single")
    text = _w(run, "t")
    text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    text.text = _safe_text(value)


def _paragraph(body, value, style=""):
    for line in str(value).splitlines() or [""]:
        paragraph = _w(body, "p")
        if style:
            _w(_w(paragraph, "pPr"), "pStyle", val=style)
        _run(paragraph, line)


def _styles():
    styles = ET.Element(f"{{{W}}}styles")
    for ident, title, size in (("Normal", "Normal", "22"), ("Title", "Title", "40"), ("Heading1", "heading 1", "27")):
        style = _w(styles, "style", type="paragraph", styleId=ident)
        if ident == "Normal":
            style.set(f"{{{W}}}default", "1")
        _w(style, "name", val=title)
        if ident != "Normal":
            _w(style, "basedOn", val="Normal")
            _w(style, "next", val="Normal")
        p_pr = _w(style, "pPr")
        if ident == "Title":
            _w(p_pr, "keepNext")
            _w(p_pr, "spacing", after="330")
        elif ident == "Heading1":
            _w(p_pr, "keepNext")
            _w(p_pr, "spacing", before="255", after="100")
            _w(p_pr, "outlineLvl", val="0")
        else:
            _w(p_pr, "spacing", after="135", line="318", lineRule="auto")
        fonts = _w(style, "rPr")
        _w(fonts, "rFonts", ascii="Malgun Gothic", hAnsi="Malgun Gothic", eastAsia="맑은 고딕")
        if ident != "Normal":
            _w(fonts, "b")
        _w(fonts, "color", val="000000")
        _w(fonts, "sz", val=size)
    return styles


def word_document(sections, *, title="노무자문 승인본"):
    """Build an OOXML package from the same approved sections used for clipboard copy."""
    body_doc = ET.Element(f"{{{W}}}document")
    body = _w(body_doc, "body")
    rels = ET.Element("Relationships", xmlns=PACKAGE)
    ET.SubElement(rels, "Relationship", Id="style", Type=R + "/styles", Target="styles.xml")
    _paragraph(body, title, "Title")
    for heading, entries, *tables in sections:
        if heading:
            _paragraph(body, heading, "Heading1")
        for label, url in entries:
            if not url:
                _paragraph(body, label)
                continue
            paragraph = _w(body, "p")
            ident = f"link{len(rels)}"
            ET.SubElement(rels, "Relationship", Id=ident, Type=R + "/hyperlink", Target=url, TargetMode="External")
            link = _w(paragraph, "hyperlink")
            link.set(f"{{{R}}}id", ident)
            _run(link, label)
        for matrix in tables[0] if tables else ():
            table = _w(body, "tbl")
            properties = _w(table, "tblPr")
            borders = _w(properties, "tblBorders")
            for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
                _w(borders, edge, val="single", sz="4", color="D5D9DF")
            columns = max(map(len, matrix))
            grid = _w(table, "tblGrid")
            for _ in range(columns):
                _w(grid, "gridCol", w=str(9000 // columns))
            for row in matrix:
                tr = _w(table, "tr")
                for value in row + [""] * (columns - len(row)):
                    _paragraph(_w(tr, "tc"), value)
    props = _w(body, "sectPr")
    _w(props, "pgSz", w="11906", h="16838")
    _w(props, "pgMar", top="1220", right="1330", bottom="1220", left="1330",
       header="540", footer="540", gutter="0")
    content = ET.Element("Types", xmlns=TYPES)
    ET.SubElement(content, "Default", Extension="rels", ContentType="application/vnd.openxmlformats-package.relationships+xml")
    ET.SubElement(content, "Default", Extension="xml", ContentType="application/xml")
    for path, kind in (("document", "document.main"), ("styles", "styles")):
        ET.SubElement(content, "Override", PartName=f"/word/{path}.xml",
                      ContentType=f"application/vnd.openxmlformats-officedocument.wordprocessingml.{kind}+xml")
    root_rels = ET.Element("Relationships", xmlns=PACKAGE)
    ET.SubElement(root_rels, "Relationship", Id="document", Type=R + "/officeDocument", Target="word/document.xml")
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path, tree in (
            ("[Content_Types].xml", content), ("_rels/.rels", root_rels),
            ("word/document.xml", body_doc), ("word/_rels/document.xml.rels", rels),
            ("word/styles.xml", _styles()),
        ):
            archive.writestr(path, ET.tostring(tree, encoding="utf-8", xml_declaration=True))
    return output.getvalue()
