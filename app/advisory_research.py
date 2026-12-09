"""Public research queries derived from a closed vocabulary of labor topics."""

from concurrent.futures import ThreadPoolExecutor
from time import monotonic

from legal_sources import LOOKUP_TIMEOUT, LawGoKr
from storage import now


TOPICS = {
    "wages": {
        "overtime": ("근로기준법", "연장근로 수당", "연장근로 제외"),
        "ordinary": ("근로기준법", "통상임금", "통상임금 제외"),
        "hours": ("근로기준법", "근로시간 대기시간", "근로시간 휴게시간"),
        "pay": ("근로기준법", "임금 지급", "임금 지급 예외"),
    },
    "leave": {
        "accrual": ("근로기준법", "연차유급휴가 발생", "연차유급휴가 발생 제외"),
        "use": ("근로기준법", "연차유급휴가 사용", "연차유급휴가 시기변경"),
        "compensation": ("근로기준법", "연차 미사용수당", "연차휴가 사용촉진"),
    },
    "termination": {
        "discipline": ("근로기준법", "징계해고 정당성", "징계해고 양정 예외"),
        "procedure": ("근로기준법", "해고 서면통지", "해고 서면통지 예외"),
        "remedy": ("근로기준법", "부당해고 구제", "부당해고 구제 제외"),
    },
}


def shortlist(category, codes, date, credential, adapter=LawGoKr):
    if not date:
        return [], [], "사안 발생일을 확인하면 적용 시점의 공식 자료를 자동 검색합니다."
    if not credential:
        return [], [], "법제처 인증이 필요합니다. 연결을 설정하거나 공식 원문을 직접 등록하세요."
    allowed = TOPICS[category]
    selected = list(dict.fromkeys(c for c in codes if isinstance(c, str) and c in allowed))[:2]
    if not selected:
        selected = [next(iter(allowed))]
    plans = []
    for code in selected:
        law, primary, counter = allowed[code]
        plans.extend((
            ("lsHistory", law, "primary"),
            ("law", law, "primary"),
            ("prec", primary, "primary"),
            ("prec", counter, "counter"),
            ("moelCgmExpc", primary, "primary"),
            ("nlrc", counter if category == "termination" else primary, "counter"),
        ))
    requests = list(dict.fromkeys(plans))

    def lookup(task):
        target, query, role = task
        start = monotonic()
        try:
            rows = adapter(credential).search(target, query, as_of=date)
            error = ""
        except (ValueError, OSError, TimeoutError) as exc:
            rows, error = [], str(exc)
        if monotonic() - start >= LOOKUP_TIMEOUT:
            rows, error = [], "공식 조회 시간이 지났습니다."
        return {"target": target, "query": query, "purpose": role, "at": now(),
                "result_count": len(rows), "error": error, "automatic": True}, rows[:3]

    history, candidates = [], {}
    with ThreadPoolExecutor(max_workers=4) as workers:
        for entry, rows in workers.map(lookup, requests):
            history.append(entry)
            for row in rows:
                key = (entry["target"], row["document_id"])
                if key not in candidates:
                    candidates[key] = {**row, "role": entry["purpose"], "purposes": [entry["purpose"]]}
                elif entry["purpose"] not in candidates[key]["purposes"]:
                    candidates[key]["purposes"].append(entry["purpose"])
    if any(row["error"] for row in history):
        message = "일부 공식 검색에 실패했습니다. 조회 기록을 확인하거나 원문을 직접 등록하세요." if candidates else (
            "공식 검색에 실패했습니다. 법제처 설정을 확인하거나 원문을 직접 등록하세요."
        )
    else:
        message = "" if candidates else "자동 검색에서 후보를 찾지 못했습니다. 검색어를 바꾸거나 원문을 직접 등록하세요."
    return list(candidates.values()), history, message
