"""Extract readable text from email HTML and clean legacy email-style preambles."""

from html.parser import HTMLParser
import re


BLOCKS = frozenset("address article blockquote div footer h1 h2 h3 h4 h5 h6 header li main ol p pre section table tr ul".split())
VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
IGNORED = frozenset("head script style title template noscript svg math iframe object button select textarea xml".split())
HIDE = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)|mso-hide\s*:\s*all)\b", re.I)
LEGACY_MARKER = re.compile(r"#outlook\s+a|\.mj-(?:outlook|column)|@(?:import\s+url\(|media\s+only\s+screen)|mso-table-[lr]space|-webkit-text-size-adjust", re.I)
STYLE_START = re.compile(
    r"(?:@import\s+url\([^;{}]+\)\s*;|"
    r"(?:@(?:media|supports)\s+[^{}]+|[.#*:\w][\w\s.#,:>+~*\[\]=%()'\x22-]{0,190})\s*\{)",
    re.I,
)
DECLARATION = re.compile(r"(?:^|[{;])\s*[-\w]+\s*:\s*[^{};]+[;}]", re.I)
CSS_TOKEN = re.compile(r"""(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|/\*[\s\S]*?\*/|[{}])""")


class VisibleMail(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        hidden = (tag in IGNORED or ":" in tag or "hidden" in attrs
                  or (attrs.get("aria-hidden") or "").strip().lower() == "true"
                  or bool(HIDE.search(attrs.get("style") or "")))
        if not self.hidden and not hidden:
            if tag in BLOCKS or tag in ("br", "hr"):
                self.parts.append("\n")
            elif tag in ("td", "th"):
                self.parts.append(" ")
        if tag not in VOID:
            self.stack.append((tag, hidden))
            self.hidden += hidden

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                self.hidden -= sum(hidden for _, hidden in self.stack[i:])
                del self.stack[i:]
                break
        if not self.hidden and tag in BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))


def visible_html(value):
    parser = VisibleMail()
    parser.feed(value)
    parser.close()
    lines = [" ".join(line.replace("\u200b", "").split()) for line in "".join(parser.parts).splitlines()]
    return "\n".join(line for line in lines if line)


def legacy_body(value):
    """Older builds stripped tags and left generated styles at the front of the text."""
    if not value or not LEGACY_MARKER.search(value[:15000]):
        return value or ""
    offset = 0
    distinctive = False
    rules = 0
    while offset < len(value):
        start = offset + len(value[offset:]) - len(value[offset:].lstrip())
        style = STYLE_START.match(value, start)
        if rules and not style:
            # Outlook's conditional Office XML left a bare 96 between style sheets.
            dpi = re.match(r"96[ \t]*\r?\n\s*(?=@|[.#])", value[start:])
            if dpi and STYLE_START.match(value, start + dpi.end()):
                start += dpi.end()
                style = STYLE_START.match(value, start)
        if not style:
            break
        end = style.end()
        if value[end - 1] == "{":
            depth = 1
            for token in CSS_TOKEN.finditer(value, end):
                depth += (token[0] == "{") - (token[0] == "}")
                if depth == 0:
                    end = token.end()
                    break
            if depth:
                break
            if not DECLARATION.search(value[start:end]):
                break
        distinctive |= bool(LEGACY_MARKER.search(value[start:end]))
        rules += 1
        offset = end
    return value[offset:].strip() if distinctive and rules >= 2 else value
