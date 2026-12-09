"""Public source headlines for the local dashboard."""
from datetime import datetime
from email.utils import parsedate_to_datetime
from html import unescape
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

SOURCES = {
    "notices": ("고용노동부 입법·행정예고", "official", "https://www.moel.go.kr/rss/lawinfo.do"),
    "policy": ("고용노동부 정책자료", "official", "https://www.moel.go.kr/rss/policy.do"),
    "announce": ("고용노동부 알림", "official", "https://www.moel.go.kr/rss/notice.do"),
    "promulgated": ("국가법령정보센터 최근공포", "official", ""),
    "effective": ("국가법령정보센터 최근시행", "official", ""),
    "society": ("뉴시스 사회", "press", "https://www.newsis.com/RSS/society.xml"),
    "economy": ("뉴시스 경제", "press", "https://www.newsis.com/RSS/economy.xml"),
}
LABOR = re.compile(
    r"근로|노동|최저임금|체불|연차|해고|단체협약|단체교섭|노사관계|노조|산업안전|"
    r"중대재해|산재|산업재해|고용보험|퇴직금|퇴직급여|육아휴직|임금|취업규칙|직장\s*내\s*괴롭힘"
)


def plain(text):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", text)).split())


def parse_date(raw):
    raw = raw.strip()
    try:
        return datetime.fromisoformat(raw).isoformat()
    except ValueError:
        try:
            return parsedate_to_datetime(raw).isoformat()
        except (ValueError, TypeError, OverflowError):
            return ""


def rss_items(key, raw):
    root = ElementTree.fromstring(raw)
    if root.find("channel") is None:
        raise ValueError("RSS 형식 변경")
    press = SOURCES[key][1] == "press"
    domain = "newsis.com" if press else "moel.go.kr"
    rows = []
    for node in root.findall("./channel/item"):
        title = plain(node.findtext("title", ""))
        url = node.findtext("link", "").strip()
        link = urlsplit(url)
        if link.scheme not in ("http", "https") or link.hostname not in (domain, "www." + domain) or not title:
            continue
        summary = plain(node.findtext("description", ""))[:300]
        if key != "notices" and not LABOR.search(title + " " + summary):
            continue
        if key == "notices":
            stage = "행정예고" if "행정예고" in title else "입법예고" if "입법예고" in title else "입법·행정예고"
        else:
            stage = "언론 보도" if press else "정책자료" if key == "policy" else "알림"
        date = parse_date(node.findtext("pubDate") or node.findtext("{*}date", ""))
        rows.append(dict(title=title[:300], url=url, date=date, stage=stage))
    return rows


def law_url(key):
    # Use the parameters submitted by the site's public search form.
    promulgated = key == "promulgated"
    params = dict(menuId=1, subMenuId=23, cptOfis="1492000", efCheck="Y", outmax=30, pg=1,
                  tabMenuId=121 if promulgated else 123, tabMenuIdx=1 if promulgated else 2,
                  lsType=7 if promulgated else 8, selSort="20desc" if promulgated else "40desc")
    return "https://www.law.go.kr/LSW/lsSc.do?" + urlencode(params)


def law_items(key, raw):
    page = raw.decode("utf-8")
    rows = []
    recognized = False
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", page, re.I | re.S):
        cells = re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.I | re.S)
        if len(cells) != 8:
            continue
        hit = re.search(r"lawInfoPop\(\s*'(\d+)'\s*,\s*'(\d{8})'\s*,\s*'\d+'\s*,\s*'(\d{8})'", cells[1])
        if not hit:
            continue
        seq, announced, effective = hit.groups()
        recognized = True
        title = plain(cells[1])
        if "고용노동부" not in plain(cells[-1]) or not title or "소속기관 직제" in title:
            continue
        ann, eff = (datetime.strptime(v, "%Y%m%d").date().isoformat() for v in (announced, effective))
        is_ann = key == "promulgated"
        rows.append(dict(title=title, stage="공포" if is_ann else "시행", date=ann if is_ann else eff,
                         announced=ann, effective=eff, url=f"https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq={seq}&efYd={effective}"))
    if not recognized:
        raise ValueError("법령 목록을 확인할 수 없습니다.")
    return rows


def fetch(key):
    url = SOURCES[key][2] or law_url(key)
    req = Request(url, headers={"User-Agent": "Haru-Assistant/0.1 (local feed reader)"})
    with urlopen(req, timeout=8) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("응답 크기 초과")
    return law_items(key, raw) if key in ("promulgated", "effective") else rss_items(key, raw)
