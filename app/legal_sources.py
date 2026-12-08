"""Read-only adapters for official Korean legal sources."""

from datetime import date, datetime
from html.parser import HTMLParser
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, build_opener


BASE = "https://www.law.go.kr"
RESEARCH_SITES = {
    "law": BASE + "/",
    "moel": "https://labor.moel.go.kr/",
    "court": "https://glaw.scourt.go.kr/",
    "lbox": "https://lbox.kr/v2",
}
LOOKUP_TIMEOUT = 9
SOURCES = {
    "law": (
        "법령",
        ("법령일련번호", "법령키"),
        ("법령명한글", "법령명_한글", "법령명"),
        "MST",
    ),
    "lsHistory": (
        "법령",
        ("법령일련번호", "법령키"),
        ("법령명한글", "법령명_한글", "법령명"),
        "MST",
    ),
    "prec": ("판례", ("판례일련번호", "판례정보일련번호"), ("사건명",), "ID"),
    "moelCgmExpc": (
        "행정해석",
        ("법령해석일련번호", "해석례일련번호"),
        ("법령해석명", "안건명", "제목"),
        "ID",
    ),
    "nlrc": (
        "결정례",
        ("결정문일련번호", "결정례일련번호", "일련번호"),
        ("제목", "사건명"),
        "ID",
    ),
    "admrul": ("행정규칙", ("행정규칙일련번호", "일련번호"), ("행정규칙명",), "ID"),
}
OFFICIAL = {
    "law.go.kr": "국가법령정보센터",
    "scourt.go.kr": "법원",
    "moel.go.kr": "고용노동부",
    "nlrc.go.kr": "노동위원회",
}
BODY_FIELDS = {
    "law": ("조문내용", "항내용", "호내용", "목내용", "부칙내용"),
    "lsHistory": ("조문내용", "항내용", "호내용", "목내용", "부칙내용"),
    "prec": ("판시사항", "판결요지", "참조조문", "판례내용", "전문"),
    "moelCgmExpc": ("질의요지", "질의내용", "회답", "회시", "답변내용", "이유", "본문"),
    "nlrc": (
        "내용",
        "판정사항",
        "판정요지",
        "판정결과",
        "결정문내용",
        "판정내용",
        "본문",
    ),
    "admrul": ("행정규칙본문", "조문내용", "부칙내용", "본문"),
}


def legal_date(value):
    raw = str(value or "").strip()
    raw = re.sub(r"년\s*|월\s*|\.\s*|/\s*", "-", raw).rstrip("일-")
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            pass
    return ""


def official_link(value):
    try:
        raw = str(value).strip()
        if any(ord(c) < 32 for c in raw):
            raise ValueError
        parts = urlsplit(raw)
        host = parts.hostname or ""
        agency = next(
            (
                name
                for domain, name in OFFICIAL.items()
                if host == domain or host.endswith("." + domain)
            ),
            None,
        )
        if (
            parts.scheme != "https"
            or not agency
            or parts.username
            or parts.password
            or parts.port not in (None, 443)
        ):
            raise ValueError
    except ValueError:
        raise ValueError(
            "법제처·법원·고용노동부·노동위원회의 HTTPS 원문 링크를 입력해 주세요."
        ) from None
    if parts.path.rstrip("/") in ("", "/LSW", "/LSW/main.html", "/LSW/main.do"):
        raise ValueError("기관 홈페이지에서 해당 문서의 원문 주소를 복사해 주세요.")
    query = urlencode(
        [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k.lower() not in {"oc", "servicekey", "apikey", "token"}
        ]
    )
    return (
        urlunsplit(("https", host, quote(parts.path, safe="/%:,+;=@"), query, "")),
        agency,
    )


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request(action, params):
    try:
        with build_opener(_NoRedirect()).open(
            BASE + "/DRF/" + action + ".do?" + urlencode(params), timeout=LOOKUP_TIMEOUT
        ) as response:
            raw = response.read(5_000_001)
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise ValueError(
                "법제처 인증값과 현재 인터넷 회선의 등록 상태를 확인해 주세요."
            ) from None
        raise ValueError(
            "법제처 조회가 일시적으로 중단됐습니다. 공식 원문 등록을 이용해 주세요."
        ) from None
    except (URLError, TimeoutError, OSError):
        raise ValueError(
            "법제처에 연결할 수 없습니다. 공식 원문 등록을 이용해 주세요."
        ) from None
    if len(raw) > 5_000_000:
        raise ValueError("법제처 응답이 너무 큽니다. 검색 범위를 좁혀 주세요.")
    try:
        obj = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ValueError("법제처에서 읽을 수 있는 응답을 받지 못했습니다.") from None
    if not isinstance(obj, dict):
        raise ValueError("법제처 응답 형식을 확인하지 못했습니다.")
    status = str(obj.get("result", "")) + " " + str(obj.get("msg", ""))
    if any(token in status for token in ("인증", "사용자", "허용", "IP주소")):
        raise ValueError(
            "법제처 사용자 검증에 실패했습니다. PC에서 쓰는 인증값과 승인된 회선을 확인해 주세요."
        )
    if "result" in obj or "msg" in obj:
        raise ValueError("법제처가 정상적인 자료 응답을 반환하지 않았습니다.")
    return obj


def _field(mapping, names):
    for name in names:
        if isinstance(mapping.get(name), (str, int)) and str(mapping[name]).strip():
            return str(mapping[name]).strip()
    return ""


def _maps(obj):
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from _maps(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _maps(value)


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "p", "div", "li"):
            self.parts.append("\n")


def _source_text(raw):
    parser = _Text()
    parser.feed(raw)
    return "\n".join(
        line.strip() for line in "".join(parser.parts).splitlines() if line.strip()
    )


def _passages(data, fields, effective):
    if isinstance(data, list):
        for item in data:
            yield from _passages(item, fields, effective)
    elif isinstance(data, dict):
        effective = (
            legal_date(_field(data, ("조문시행일자", "조문별시행일자"))) or effective
        )
        for key, value in data.items():
            if key in fields:
                entries = value if isinstance(value, list) else [value]
                for entry in entries:
                    if isinstance(entry, str) and (text := _source_text(entry)):
                        yield text, effective
            yield from _passages(value, fields, effective)


class LawGoKr:
    def __init__(self, credential, request=_request):
        self.credential = credential
        self.request = request

    def _call(self, action, target, **params):
        if target not in SOURCES:
            raise ValueError("지원하는 법률자료 유형을 선택해 주세요.")
        if not self.credential:
            raise ValueError(
                "법제처 인증값을 먼저 확인하거나 공식 원문을 직접 등록해 주세요."
            )
        return self.request(
            action, dict(OC=self.credential, target=target, type="JSON", **params)
        )

    def search(self, target, query, *, as_of="", exact_ref=False):
        params = {"display": 15, "page": 1, "query": query}
        if target == "prec" and exact_ref:
            params = {"display": 15, "page": 1, "nb": query.replace(" ", "")}
        if target == "lsHistory" and as_of:
            params.update(
                sort="efdes",
                efYd="19000101~" + date.fromisoformat(as_of).strftime("%Y%m%d"),
            )
        data = self._call("lawSearch", target, **params)
        _, ids, titles, _ = SOURCES[target]
        rows = {}
        for obj in _maps(data):
            ident, title = _field(obj, ids), _field(obj, titles)
            if ident.isdecimal() and title:
                rows[ident] = self._metadata(target, ident, obj, title)
        if not rows and not any(str(obj.get("totalCnt")) == "0" for obj in _maps(data)):
            raise ValueError(
                "법제처 목록 응답에서 자료를 확인하지 못했습니다. 공식 원문을 직접 확인해 주세요."
            )
        return list(rows.values())

    def _metadata(self, target, ident, obj, title):
        kind = SOURCES[target][0]
        reference = _field(
            obj,
            (
                "사건번호",
                "문서번호",
                "회시번호",
                "회신번호",
                "발령번호",
                "공포번호",
                "안건번호",
            ),
        )
        issued = legal_date(
            _field(
                obj,
                (
                    "선고일자",
                    "의결일자",
                    "결정일자",
                    "해석일자",
                    "회시일자",
                    "회신일자",
                    "발령일자",
                    "공포일자",
                    "등록일",
                ),
            )
        )
        raw_link = _field(
            obj,
            (
                "법령상세링크",
                "판례상세링크",
                "본문상세링크",
                "행정규칙상세링크",
                "법령해석상세링크",
                "결정례상세링크",
                "결정문상세링크",
                "상세링크",
            ),
        )
        link = ""
        if raw_link and "/DRF/" not in raw_link.upper():
            try:
                link, _ = official_link(
                    urljoin(BASE, raw_link).replace("http://", "https://", 1)
                )
            except ValueError:
                pass
        if not link:
            if target in ("law", "lsHistory"):
                link = BASE + "/LSW/lsInfoP.do?lsiSeq=" + ident
            elif target == "prec":
                link = BASE + "/LSW/precInfoP.do?precSeq=" + ident
            else:
                section = {
                    "moelCgmExpc": "중앙부처1차해석",
                    "nlrc": "노동위원회",
                    "admrul": "행정규칙",
                }[target]
                link = BASE + "/" + quote(section) + "/" + quote(title, safe="")
                if reference:
                    suffix = reference
                    if issued and target != "nlrc":
                        suffix += "," + issued.replace("-", "")
                    link += "/" + quote("(" + suffix + ")", safe="(),")
        return {
            "source": "국가법령정보센터",
            "document_id": ident,
            "target": target,
            "document_type": kind,
            "title": title,
            "reference_number": reference,
            "issued_date": issued,
            "effective_date": legal_date(_field(obj, ("시행일자", "시행일"))),
            "source_url": link,
        }

    def fetch(self, target, ident):
        if target not in SOURCES or not re.fullmatch(r"[0-9]{1,24}", ident):
            raise ValueError("공식 목록의 자료를 선택해 주세요.")
        _, ids, titles, id_parameter = SOURCES[target]
        data = self._call("lawService", target, **{id_parameter: ident})
        merged = {}
        for obj in _maps(data):
            for key, value in obj.items():
                if isinstance(value, (str, int)) and str(value).strip():
                    merged.setdefault(key, value)
        title = _field(merged, titles)
        reported_id = _field(merged, ids)
        row = self._metadata(target, ident, merged, title)
        parts = list(
            dict.fromkeys(_passages(data, BODY_FIELDS[target], row["effective_date"]))
        )
        if (
            not title
            or not parts
            or (reported_id and reported_id.lstrip("0") != ident.lstrip("0"))
        ):
            raise ValueError("공식 API에서 선택한 자료의 원문을 확인하지 못했습니다.")
        offsets, offset = [], 0
        for passage, effective in parts:
            end = offset + len(passage)
            offsets.append([offset, end, effective])
            offset = end + 1
        return {
            **row,
            "original_text": "\n".join(text for text, _ in parts),
            "effective_parts": offsets,
        }
