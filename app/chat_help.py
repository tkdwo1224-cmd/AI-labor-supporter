"""User-facing help grounded in the commands and settings exposed by the app."""

import re


FEATURES = {
    "today": (
        "오늘 브리핑", "home", ("오늘 브리핑", "하루 브리핑", "추천 업무"),
        "오늘 화면에서 업무와 마감 순서를 볼 수 있습니다. Codex가 연결되면 업무의 우선순위와 이유를 정리합니다. 개별 업무의 기한이나 상태는 일정과 업무에서 바꿀 수 있습니다.",
    ),
    "work_desk": (
        "오늘의 확인함과 회신 추적", "home", ("오늘의 확인함", "회신 추적", "회신 대기", "개인 업무 규칙"),
        "오늘의 확인함에서 메일과 채팅의 업무 후보를 원문과 함께 확인하고, 새 업무로 등록하거나 기존 업무에 연결할 수 있습니다. "
        "받은 메일을 열어 ‘회신 추적’을 누르면 확인 기한을 지정할 수 있습니다. Gmail OAuth에서는 같은 대화의 새 답장을 알려줍니다. "
        "중요 발신자와 키워드, 제외 조건은 ‘설정 → 개인 업무 규칙’에서 지정합니다.",
    ),
    "shortcuts": (
        "단축키와 입력", "settings", ("단축키", "줄바꿈", "쉬프트엔터", "shift+enter", "enter"),
        "기본 Ctrl+Alt+Space로 비서 창을 열 수 있습니다. 키는 ‘설정 → 비서 화면’에서 바꿉니다. "
        "채팅과 빠른 메모에서는 Enter로 보내거나 저장하고 Shift+Enter로 줄을 바꿉니다.",
    ),
    "personalize": (
        "내 비서 맞춤 설정", "settings", ("내 비서 바꾸기", "맞춤 설정", "변경 내역"),
        "‘비서와 대화 → 내 비서 바꾸기’에서 오늘 화면 항목을 위에 올리거나 접고, 테마나 단축키를 바꿀 수 있습니다. "
        "미리보기에서 확인한 뒤 적용하며, ‘내 비서 설정 → 변경 내역’에서 되돌릴 수 있습니다. "
        "앱 공통 기능에 대한 제안은 메뉴 하단의 ‘개선 요청 보내기’에서 작성합니다.",
    ),
    "newsletter": (
        "Notion 노동뉴스레터", "home", ("노션 노동뉴스레터", "notion 노동뉴스레터", "뉴스레터"),
        "Notion에서 기존 비서 연결에 뉴스레터 페이지 또는 데이터베이스를 공유하세요. "
        "‘오늘 → 내 Notion 노동뉴스레터’에서 해당 자료를 지정하면 본문과 날짜를 확인할 수 있습니다.",
    ),
    "legal_watch": (
        "관심 법령 변경", "home", ("관심 법령", "법령 변경 알림", "조문 변경"),
        "‘오늘 → 관심 법령 관리’에서 법령명과 필요한 경우 조문 번호를 입력합니다. 법제처 연결이 승인된 PC는 공식 원문에서 확인한 변경과 시행일을 보여줍니다. "
        "자문 업무 카드에서 관심 법령을 등록하면 관련 자문도 함께 열 수 있습니다.",
    ),
    "calendar": (
        "일정과 Google 캘린더", "calendar", ("구글 캘린더", "google calendar", "캘린더", "일정 등록", "일정 관리", "일정", "마감 업무"),
        "채팅에 ‘금요일 오후 2시 회의 추가해줘’라고 입력하면 일정을 제안합니다. 날짜와 시간, 제목을 확인한 다음 등록합니다. "
        "회의는 연결한 Google 캘린더에 등록할 수 있습니다. ‘일정과 업무’에서 기존 업무를 열고 ‘검토 시간 추천’을 누르면 마감 전 빈 시간을 확인합니다. "
        "시범판의 Google 연결은 데스크톱 OAuth 앱 등록 정보와 최초 권한 승인이 필요합니다. 이후 실행 중에 자동으로 동기화합니다.",
    ),
    "reminder": (
        "마감 알림과 Gmail 일일 요약", "calendar", ("gmail 일일 요약", "마감 알림", "일일 요약", "리마인드", "리마인더", "알림"),
        "비서가 실행 중이면 Windows에서 기한 알림과 오늘 업무 요약을 표시합니다. PC가 꺼져 있어도 요약을 받으려면 ‘일정과 업무 → Gmail 일일 요약’에서 본인 계정의 Apps Script를 한 번 설정하세요. "
        "메일에는 연결한 캘린더 일정과 휴대전화 알림용으로 동기화한 마감이 들어갑니다.",
    ),
    "google": (
        "Google 계정 연결", "settings", ("구글 계정", "google 계정", "구글 로그인", "google 로그인", "구글 인증", "google oauth", "클라이언트 id"),
        "‘설정 → 개인 업무 연결’에서 Google 기능을 연결합니다. 시범판은 본인 데스크톱 OAuth 앱 등록 정보를 사용합니다. 이 PC에서 기능별 최초 권한 승인을 마치면 인증을 자동 갱신합니다. "
        "새 PC에서는 같은 앱 등록 정보를 사용해 같은 Google 계정을 연결합니다.",
    ),
    "drive": (
        "Google Drive 문서 검색과 생성", "drive", ("구글 드라이브", "google drive", "드라이브", "유사 문서", "유사 파일", "docx 생성"),
        "‘자료 찾기 → Google Drive’에서 접근 가능한 문서를 검색한 뒤 참고 자료를 고릅니다. Google 문서·DOCX·TXT·Markdown을 지원합니다. "
        "보낼 발췌와 작성 지시를 확인하면 Codex가 새 DOCX 초안을 만듭니다. 파일은 내려받거나 새 파일로 Drive에 저장할 수 있습니다.",
    ),
    "mail": (
        "메일 가져오기와 요약", "inbox", ("메일 요약", "받은편지함", "지메일", "gmail", "네이버 메일", "다음 메일", "메일", "수신함", "claude"),
        "‘수신함’에서 Gmail·네이버·다음 중 사용할 계정을 연결합니다. Gmail은 앱 비밀번호나 데스크톱 Google OAuth를 사용할 수 있습니다. "
        "네이버·다음은 IMAP과 앱 비밀번호 설정이 필요합니다. 수신함 상단의 AI 중요 메일 요약은 연결된 메일함별 최근 20건에서 긴급 확인, 회신·처리와 중요 공지를 정리합니다. 자동 요약을 끄거나 다시 요약할 수 있습니다. 아래 목록에서 메일함 선택, 제목·본문 검색, 페이지 이동이 가능하며 메일을 누르면 가져온 원문과 메일 서비스 원문 링크를 확인할 수 있습니다. 개별 메일도 선택한 엔진으로 AI 요약할 수 있습니다.",
    ),
    "notion": (
        "Notion 자료 가져오기", "inbox", ("노션", "notion"),
        "‘수신함 → Notion’에서 토큰으로 계정을 연결합니다. Notion의 대상 페이지에서 ‘••• → 연결 → 연결 추가’로 접근을 허용한 뒤, 비서에서 페이지를 선택하거나 링크를 입력해 가져옵니다.",
    ),
    "memo": (
        "메모 작성과 동기화", "memos", ("내 메모 관리", "메모 동기화", "메모"),
        "채팅의 업무 결정이나 기억 요청을 메모로 정리합니다. ‘내 메모’에서 사진을 붙여넣거나 파일로 첨부할 수 있습니다. "
        "사진은 이 Windows 계정에 보관합니다. 텍스트를 다른 PC와 동기화하려면 같은 Google 계정과 복구 키를 사용합니다.",
    ),
    "archive": (
        "자문 보관함", "archive",
        ("자문 보관함", "자문 업무 카드", "자문 기록", "자문 검색", "자문 조회", "자문 이력", "자문 내역", "기존 자문", "이전 자문", "과거 자문", "유사 자문", "승인 답변", "관계도"),
        "노무자문 화면에서 저장한 질의와 생성·수정·승인한 답변의 이력이 자문 보관함에 저장됩니다. 후속 질의와 답변은 해당 사안에 추가할 수 있습니다. "
        "‘자문 업무 카드’에서 메일·메모·일정·보관 문서를 연결합니다. ‘Google Drive에서 가져오기’로 선택한 파일을 저장하고, 기록에서 Drive에 저장하거나 Markdown으로 내보낼 수 있습니다. "
        "채팅에서 ‘임금 자문 찾아줘’라고 요청하면 결과를 바로 볼 수 있습니다.",
    ),
    "advisory": (
        "노무자문 작성", "advisory", ("노무자문", "노무 자문", "자문 작성", "새 자문", "자문 초안", "자문 검수", "자문 승인", "자문"),
        "‘노무자문’ 화면 위쪽에 짧거나 긴 질의를 입력할 수 있습니다. 접수 뒤 관련 법령·행정해석·판례와 보관함·Google Drive의 기존 자문을 찾아 보고 전송할 발췌를 확인합니다. "
        "Codex가 초안을 쓰고 별도 검수를 진행하면, 노무사 승인 후 승인본을 Word 또는 Markdown으로 내보낼 수 있습니다.",
    ),
    "research": (
        "엘박스와 공식 법률 자료", "advisory", ("엘박스", "lbox", "법제처", "대법원", "공식 근거", "판례 검색", "법률 근거"),
        "노무자문에서 엘박스 전용 창을 열고 판례를 찾을 수 있습니다. ‘엘박스 사건번호로 근거 등록’에서 번호로 공식 판례를 조회합니다. "
        "법제처 API를 사용하려면 승인된 OC가 필요합니다. 공식 원문 직접 등록도 지원합니다. 엘박스 자동 조회는 제공 권한 확인 단계입니다.",
    ),
    "news": (
        "노동관계법령 소식", "home", ("노동관계법령 소식", "노동법 뉴스", "법령 소식", "노동관계뉴스", "뉴스"),
        "오늘 화면에서 노동관계법령 관련 공식 발표와 언론 보도를 열 수 있습니다. ‘지금 새로고침’을 누르거나 출처별 마지막 조회 시각을 확인할 수 있습니다.",
    ),
    "search": (
        "PC 자료 검색", "search", ("pc 자료 검색", "pc 검색", "로컬 파일", "자료 검색", "폴더 검색", "파일 검색", "내 pc"),
        "‘설정 → PC 자료 검색 폴더’에서 폴더를 선택한 다음 ‘PC 자료 검색’이나 채팅에서 찾을 파일명을 요청하세요. "
        "본문 검색을 켜면 지원되는 텍스트 파일도 검색합니다. 결과에서 파일을 열 수 있습니다.",
    ),
    "tools": (
        "도구함", "tools", ("도구 인벤토리", "도구함", "스킬", "skill", "agent", "에이전트"),
        "도구함에 지침 파일, 폴더 또는 ZIP을 올리거나 지원하는 링크를 등록합니다. AI 분석을 확인하고 적용하면 채팅에서 도구를 선택할 수 있습니다. "
        "사용 범위에서 펫 바로가기와 일정 준비 자료 사용을 설정할 수 있습니다.",
    ),
    "chat": (
        "Codex 채팅", "chat", ("codex cli", "코덱스", "codex", "ai 채팅", "채팅", "새 대화", "대화 기록", "대화 저장"),
        "채팅에서 질문하고 일정 제안이나 자료 검색을 요청할 수 있습니다. 일반 AI 답변은 Codex CLI를 사용하며 ‘설정’에서 로그인 상태를 확인할 수 있습니다. "
        "‘새 대화 시작’을 누르면 이전 대화와 분리됩니다. ‘대화 기록’에서 이전 대화를 다시 열고, ‘대화 저장’에서 현재 대화를 Markdown으로 내려받을 수 있습니다. "
        "기록에서 지울 대화를 연 뒤 ‘대화 삭제’를 누르고 확인하세요. 따로 저장한 파일이나 메모는 해당 위치에서 관리합니다. "
        "이 비서의 기능 안내와 자문 보관함 검색은 PC에서 처리합니다.",
    ),
    "appearance": (
        "펫과 화면 설정", "settings", ("펫", "팻", "브라우저", "엣지", "크롬", "edge", "chrome", "테마", "팝업", "화면 설정"),
        "Windows의 곰 비서를 눌러 팝업을 열 수 있습니다. ‘설정’에서 Edge·Chrome과 테마를 고릅니다. 펫은 드래그로 옮기고 오른쪽 클릭으로 설정과 도구함을 열 수 있습니다.",
    ),
    "backup": (
        "백업과 업데이트", "settings", ("백업", "복원", "업데이트", "새 pc", "버전 관리", "데이터 관리"),
        "‘설정 → 버전·데이터 관리’에서 데이터를 암호화해 백업합니다. 자문 보관함의 암호화 이동은 별도로 제공됩니다. "
        "정식판은 GitHub에서 서명된 업데이트를 받아 적용하고, 시범판은 새 시범판 설치 파일로 갱신합니다.",
    ),
    "feedback": (
        "VOC와 수정 요청", "settings", ("voc", "수정 요청", "개선 제안", "오류 신고", "오류 제보", "버그 신고", "피드백"),
        "채팅 또는 설정의 ‘VOC 입력’에서 오류, 사용성 개선, 기능 제안을 작성합니다. 관리자 접수처가 연결되면 비서에서 제출하고 접수번호를 확인할 수 있습니다. 임시 저장한 내용은 이 PC에 보관합니다.",
    ),
}

HELP_WORDS = re.compile(
    r"설명|사용법|이용법|기능|어떻게|어케|어디서|어디에|어디야|뭐야|뭔가|뭔지|무엇|어떤|"
    r"되[나요는지]|돼[요나]?|될까|가능|불가|안되|안돼|할수있|할수없|지원|방법|가이드|안내|왜|필요|해야|"
    r"보관되|저장되|저장돼|자동저장|확인할수|연결돼|연결되|설정돼|설정되"
)
APP_NAME = re.compile(r"하루비서|이비서|비서기능|비서로|비서가|비서의|이앱|이프로그램")
APP_OVERVIEW = re.compile(r"(?:무슨|어떤|뭘|뭐|무엇|모든|전체|가능한).{0,14}(?:기능|할수)|"
                          r"기능(?:이|을|좀|설명|알려|목록|뭐|뭔)|할수있는(?:일|기능|게|것|업무)")
GENERIC_HELP = re.compile(r"^(?:그럼|그러면|그건|그거)?(?:어떻게|어디서|방법|사용법|설정방법).{0,15}$")


def normalized(value):
    return re.sub(r"\s+", "", value).casefold()


def selected_features(message):
    matches = []
    for key, (_, _, aliases, _) in FEATURES.items():
        for part in aliases:
            part = normalized(part)
            matches.extend((hit.start(), hit.end(), key) for hit in re.finditer(re.escape(part), message))
    selected = []
    occupied = []
    for start, end, key in sorted(matches, key=lambda r: (-(r[1] - r[0]), r[0])):
        if not any(start < right and end > left for left, right in occupied):
            occupied.append((start, end))
            if not any(k == key for _, k in selected):
                selected.append((start, key))
    return [key for _, key in sorted(selected)]


def help_reply(message, previous=None):
    query = normalized(message)
    prior = previous or {}
    named = APP_NAME.search(query)
    selected = selected_features(query)
    asks_help = HELP_WORDS.search(query) or re.search(r"voc(?:입력|접수|작성|열)", query) or (
        "알려" in query and (named or "자문보관함" in query or "voc" in query)
        and not re.search(r"\d|오전|오후|매일|오늘일정|내일일정|마감일", query))
    if not asks_help:
        return None
    if not selected and GENERIC_HELP.fullmatch(query):
        if prior.get("action") == "feature_help":
            selected = prior.get("topics", [])
        elif prior.get("action") in ("archive_search", "archive_answer"):
            selected = ["archive"]
    if not selected and not (named or query in ("기능설명해줘", "기능알려줘", "기능목록")):
        return None
    if not selected:
        if APP_OVERVIEW.search(query) or query in ("기능설명해줘", "기능알려줘", "기능목록"):
            names = " · ".join(title for title, _, _, _ in FEATURES.values())
            return ("하루 비서에서 사용할 수 있는 기능입니다.\n" + names
                    + "\n‘자문 보관함 설명해줘’처럼 기능 이름으로 사용법을 물어보세요.",
                    {"action": "feature_help", "topics": [], "links": []})
        return ("현재 버전의 기능 목록에서 해당 기능을 찾기 어렵습니다. ‘하루 비서 기능 알려줘’라고 하면 사용 가능한 기능을 확인할 수 있습니다.",
                {"action": "feature_help", "topics": [], "links": []})
    selected = [key for key in selected if key in FEATURES][:4]
    entries = [FEATURES[key] for key in selected]
    answer = "\n\n".join(title + "\n" + description for title, _, _, description in entries)
    links = list({page: {"page": page, "title": title} for title, page, _, _ in entries}.values())
    if "feedback" in selected:
        links.append({"page": "feedback", "title": "VOC 입력"})
    return answer, {"action": "feature_help", "topics": selected, "links": links}
