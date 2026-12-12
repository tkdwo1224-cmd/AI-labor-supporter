"use strict";

const legalTypes = [
  ["law", "현행 법령"],
  ["lsHistory", "사안일 기준 연혁"],
  ["prec", "판례"],
  ["moelCgmExpc", "고용노동부 법령해석"],
  ["nlrc", "노동위원회 결정문"],
  ["admrul", "행정규칙"],
];
const advisoryStatuses = {
  collecting: "근거 수집",
  analyzing: "쟁점 분석 중",
  researching: "공식 자료 검색 중",
  running: "작성·검수 중",
  blocked: "검토 보류",
  interrupted: "처리 중단",
  reviewed: "노무사 검토 대기",
  edited: "재검수 필요",
  approved: "승인 완료",
};
const advisoryActive = (status) => ["analyzing", "researching", "running"].includes(status);
const advisorySteps = {
  intake: "질문 접수", analysis: "쟁점 분석", research: "공식 자료 검색",
  evidence: "근거 확인", writing: "초안 작성", revision: "초안 수정",
  review: "독립 검수", hold: "검토 보류", approval: "노무사 검토 대기", approved: "승인 완료",
};
const officialLinks = [
  ["국가법령정보센터", "law", "https://www.law.go.kr/"],
  ["고용노동부 노동포털", "moel", "https://labor.moel.go.kr/"],
  ["대법원 종합법률정보", "court", "https://glaw.scourt.go.kr/"],
  ["엘박스", "lbox", "https://lbox.kr/v2"],
];
const researchTimeout = 10000;
let adviceIndex,
  adviceError,
  adviceCase,
  adviceRows = [],
  adviceSearchError = "",
  adviceForm = {};
let adviceTimer = 0;
let selectedRead;
let relatedAdvice;
let quickQuestion = "";
const adbtn = (act, text, cls = "secondary", id = "") =>
  btn("adv-" + act, text, cls, id);
const adlink = (text, url) =>
  `<a href="${E(url)}" target="_blank" rel="noreferrer">${E(text)}</a>`;
const adcheck = (name, text, required = false) =>
  `<label class="inline"><input type="checkbox" name="${name}" ${required ? "required" : ""}>${E(text)}</label>`;
const adfield = (
  label,
  name,
  max,
  value = "",
  required = false,
  type = "text",
) =>
  `<label>${E(label)}<input type="${type}" name="${name}" value="${E(value)}" maxlength="${max}" ${required ? "required" : ""} autocomplete="off"></label>`;
const adarea = (
  label,
  name,
  max,
  value = "",
  required = false,
  rows = 4,
  readonly = false,
) =>
  `<label>${E(label)}<textarea aria-label="${E(label)}" name="${name}" maxlength="${max}" rows="${rows}" ${required ? "required" : ""} ${readonly ? "readonly" : ""}>${E(value)}</textarea></label>`;
const adselect = (label, name, choices, value) =>
  `<label>${E(label)}<select aria-label="${E(label)}" name="${name}">${opts(choices, value)}</select></label>`;
const adsubmit = (label) =>
  `<button type="submit" class="primary">${E(label)}</button>`;
const adroles = [
  ["primary", "검토 근거"],
  ["counter", "반대 근거·후속 해석"],
];
const adtypes = ["법령", "판례", "행정해석", "결정례", "행정규칙"].map((x) => [
  x,
  x,
]);

async function loadAdvice() {
  try {
    adviceIndex = await api("advisory.list");
    adviceError = "";
  } catch (err) {
    adviceError = err.message;
  }
  if (view === "advisory") render();
}
function clearAdviceSearch() {
  adviceRows = [];
  adviceSearchError = "";
  adviceForm = {};
  selectedRead = null;
}
async function adviceFromChat() {
  const question = $("#ask").value.trim();
  navigate("advisory");
  await loadAdvice();
  if (view === "advisory" && adviceIndex) caseForm({question});
}
async function openResearchBrowser(site, url) {
  const signal = AbortSignal.timeout(researchTimeout);
  const status =
    $("#dialog[open] #ad-modal-research-status") || $("#research-status");
  if (status) status.textContent = "전용 창을 열고 있습니다…";
  try {
    const request = await api("advisory.browser", { site, url }, signal);
    while (!signal.aborted) {
      const { status: result } = await api(
        "advisory.browser_status",
        { id: request.id },
        signal,
      );
      if (result === "opened") {
        if (status?.isConnected) status.textContent = "전용 창을 열었습니다.";
        return;
      }
      if (result === "failed" || result === "expired") break;
      await new Promise((resolve) => setTimeout(resolve, 300));
    }
  } catch (err) {
    if (!signal.aborted && status?.isConnected) {
      status.textContent = err.message;
      return;
    }
  }
  if (status?.isConnected)
    status.textContent =
      "전용 창 열기를 확인하지 못했습니다. 아래 직접 열기 링크를 이용할 수 있습니다.";
}
function researchLinks() {
  return `<div class="actions">${officialLinks.map(([label, site]) => adbtn("browser", label + " 열기", "secondary", site)).join("")}</div>
    <p id="research-status" class="muted small" role="status"></p>
    <details><summary>공식 사이트 직접 열기</summary><div class="actions">
    ${officialLinks.map(([label, , url]) => adlink(label + " ↗", url)).join("")}</div></details>`;
}
function watchAdvice() {
  clearTimeout(adviceTimer);
  if (view !== "advisory" || !advisoryActive(adviceCase?.status)) return;
  const id = adviceCase.id;
  adviceTimer = setTimeout(async () => {
    try {
      const next = await api("advisory.get", { id });
      if (view !== "advisory" || adviceCase?.id !== id) return;
      adviceCase = next;
      if (advisoryActive(next.status)) {
        render();
        watchAdvice();
      }
      else await loadAdvice();
    } catch (err) {
      if (view === "advisory" && adviceCase?.id === id) {
        toast(err.message);
        watchAdvice();
      }
    }
  }, 1800);
}
function advicePage() {
  const title = heading(
    "노무자문",
    adviceIndex ? adbtn("new", "새 자문", "primary") : "",
  );
  if (!adviceIndex)
    return (
      title +
      (adviceError
        ? `<p role="alert" class="err">${E(adviceError)}</p>${adbtn("reload", "다시 열기")}`
        : '<p role="status" class="muted">자문 기록을 불러오는 중입니다.</p>')
    );
  if (adviceCase) return title + adviceDetail();
  return (
    title +
    `<div class="stack"><form id="advisor-quick" data-new="true" class="card stack">
    <input type="hidden" name="workflow" value="1">
    <h2>무엇을 자문받고 싶으세요?</h2>
    ${adarea("질의 · 한 줄 질문부터 긴 사실관계까지", "question", 4500, quickQuestion, true, 6)}
    <div class="pair">${adselect("분야", "category", Object.entries(adviceIndex.categories), "")}
    ${adfield("사안 발생일 · 선택", "event_date", 10, "", false, "date")}</div>
    <details><summary>자문처와 가릴 이름 추가</summary><div class="stack space">
    ${adfield("자문처 · 이 PC에만 저장", "client", 100)}
    ${adarea("저장 전에 가릴 이름 · 한 줄에 하나", "redact_terms", 1000, "", false, 2)}</div></details>
    <div class="actions">${adsubmit("질의 접수")}</div></form>
    <details class="card stack"><summary>자료 연결과 작성 기준</summary>
    <div class="item"><div class="grow"><strong>국가법령정보센터</strong>
    <small>${adviceIndex.law_configured ? "이 PC에서 공식 검색을 설정했습니다." : "이 PC의 법제처 OC를 설정하거나 공식 원문을 직접 등록할 수 있습니다."}</small></div>
    ${adbtn("settings", "법제처 연결 설정")}</div>
    <div class="item"><div class="grow"><strong>엘박스</strong><small>전용 창에서 검색한 사건번호로 공개 공식 원문을 찾아 근거로 등록할 수 있습니다.</small></div>${adbtn("browser", "엘박스에서 검색", "secondary", "lbox")}</div>
    <p id="research-status" class="muted small" role="status"></p>
    <details><summary>엘박스 직접 열기</summary>${adlink("엘박스 ↗", officialLinks[3][2])}</details>
    <div class="item"><div class="grow"><strong>기존 자문</strong><small>비식별 사례 ${adviceIndex.example_count}건</small></div><div class="actions">${btn("nav", "자문 보관함", "secondary", "archive")}${adbtn("example", "기존 자문 추가")}${adbtn("library", "일괄 등록")}${adbtn("guidance", "작성 기준 관리")}</div></div>
    </details>
    <section class="card stack"><h2>자문 기록</h2>${
      adviceIndex.cases.length
        ? adviceIndex.cases
            .map(
              (
                x,
              ) => `<div class="item"><div class="grow"><strong>${E(adviceIndex.categories[x.category])}</strong>
      <small>${E(advisoryStatuses[x.status])} · ${E(relativeDate(x.updated))}</small></div>${adbtn("open", "열기", "secondary", x.id)}</div>`,
            )
            .join("")
        : empty("저장된 자문이 없습니다.")
    }</section></div>`
  );
}
function adviceDetail() {
  const c = adviceCase;
  return `<div class="stack">
    <div class="actions">${adbtn("back", "자문 목록")}<span class="pill">${E(advisoryStatuses[c.status])}</span></div>
    <section class="card stack">
      <div class="actions"><h2 class="grow">${E(adviceIndex.categories[c.category])}</h2>
      ${advisoryActive(c.status) ? "" : adbtn("change", "질의 수정")}</div>
      <p class="muted">사안 발생일 ${E(c.event_date || "미확인")}</p>
      <div class="note"><strong>질의</strong><p>${E(c.question)}</p><strong>확인된 사실</strong><p>${E(c.facts)}</p>
      ${c.gaps ? `<strong>추가로 확인할 사실</strong><p>${E(c.gaps)}</p>` : ""}</div>
    </section>
    ${c.workflow ? intakeSection(c) : ""}
    ${advisoryActive(c.status) ? `<p class="note" role="status">${E(advisorySteps[c.stage] || "자문 처리")} 중입니다.</p>` : adviceEvidence() + relatedAdvicePanel(c) + adviceDraft()}
    </div>`;
}
function intakeSection(c) {
  const list = (title, values) => values?.length ? `<div><h3>${title}</h3><ul>${values.map(x => `<li>${E(x)}</li>`).join("")}</ul></div>` : "";
  const analysis = c.intake;
  return `<section class="card stack"><h2>접수와 쟁점 분석</h2>
    <p class="muted" role="status">현재 단계 · ${E(c.status === "interrupted" ? "처리 중단" : advisorySteps[c.stage] || "질문 접수")}</p>
    ${list("도출한 쟁점", analysis?.issues)}
    ${list("판단 전 꼭 확인할 사실", analysis?.blocking)}
    ${list("그 밖의 확인 사항", analysis?.follow_up)}
    ${!advisoryActive(c.status) && c.status !== "approved" && (!analysis || c.status === "interrupted") ? adbtn("intake", "1차 전송 미리보기", "primary") : ""}
    </section>`;
}
function relatedAdvicePanel(c) {
  const state = relatedAdvice?.id === c.id ? relatedAdvice : {};
  return `<section class="card stack"><h2>연관 기존 자문</h2>
    <div><h3>이 PC의 자문 보관함</h3>
    ${state.records ? state.records.map(row => wrow(row.question.slice(0, 150),
      [row.client, row.answered_on, archiveStatus(row.status)].filter(Boolean).join(" · "),
      wbtn("archive-read", "열기", row.id))).join("") || empty("일치하는 기존 자문을 찾지 못했습니다.") : ""}
    ${state.error ? `<p class="err" role="alert">${E(state.error)}</p>` : ""}
    ${adbtn("related-local", "보관함에서 찾기")}</div>
    <div><h3>Google Drive</h3>
    <p class="muted">질의의 고객 정보는 보내지 않고 정해진 법률 용어로 검색합니다.</p>
    ${data.google?.drive ? adbtn("related-drive", "Drive에서 연관 문서 찾기") : wbtn("connect", "Drive 연결", "drive")}
    ${state.drive ? archiveDriveRows(state.drive, true) : ""}</div></section>`;
}
async function loadRelatedAdvice(drive = false) {
  const id = adviceCase.id;
  const revision = adviceCase.revision;
  const state = relatedAdvice?.id === id ? relatedAdvice : {id};
  try {
    const result = await api("advisory.related", {id, drive});
    if (drive) state.drive = result;
    else state.records = result.records;
    delete state.error;
  } catch (err) {
    state.error = err.message;
  }
  if (view === "advisory" && adviceCase?.id === id && adviceCase.revision === revision) {
    relatedAdvice = state;
    render();
  }
}
function transferPreview(payload) {
  const fields = payload.fields || {};
  const entries = [["질의", fields.question], ["확인된 사실", fields.facts],
    ["추가 확인 사항", fields.gaps], ["사안 발생일", fields.event_date]];
  const cards = entries.filter(([,value]) => value).map(([label,value]) =>
    `<div><h3>${label}</h3><p class="note">${E(value)}</p></div>`).join("");
  const sources = (payload.evidence || []).map(row =>
    `<div><strong>${E(row.title)}</strong><p class="note">${E(row.excerpt)}</p></div>`).join("");
  const examples = (payload.reference_examples || []).map(row =>
    `<div><strong>${E(row.question)}</strong><p class="note">${E(row.answer)}</p></div>`).join("");
  return cards + (sources ? `<details><summary>전송할 공식 발췌 ${payload.evidence.length}건</summary>${sources}</details>` : "") +
    (examples ? `<details><summary>전송할 참고 자문 ${payload.reference_examples.length}건</summary>${examples}</details>` : "") +
    `<details><summary>전송 전문 보기</summary><pre class="ad-preview" tabindex="0">${E(JSON.stringify(payload, null, 2))}</pre></details>`;
}
function adviceEvidence() {
  const c = adviceCase;
  const history = c.searches
    .slice(-5)
    .reverse()
    .map(
      (entry) =>
        `<li>${E(entry.notes || entry.query)} · ${entry.purpose === "counter" ? "반대 근거·후속 해석" : "검토 근거"} · ${entry.source_url ? adlink("공식 원문 ↗", entry.source_url) : E(entry.error || entry.result_count + "건")}</li>`,
    )
    .join("");
  return `<section class="card stack">
    <div class="actions"><h2 class="grow">관련 법령·행정해석·판례</h2>${adbtn("manual", "공식 원문 직접 등록")}${adbtn("counter", "반대 근거 확인 기록")}</div>
    <form id="advisor-search" class="stack">
      <div class="pair">${adselect("자료 유형", "target", legalTypes, adviceForm.target)}
        ${adselect("검색 목적", "purpose", adroles, adviceForm.purpose)}</div>
      ${adfield("비식별 검색어 또는 판례 사건번호", "query", 100, adviceForm.query, true)}
      <div class="actions">${adbtn("preset", "분야 검색어", "secondary", "0")}
      ${adbtn("preset", "반대 근거 검색어", "secondary", "1")}${adbtn("copy-term", "검색어 복사")}${adbtn("case-number", "사건번호로 전환")}</div>
      ${adcheck("exact_ref", "판례의 사건번호로 조회")}
      ${adcheck("public_query", "고객 식별정보를 지운 검색어입니다.", true)}
      <div class="actions">${adsubmit("공식 API 조회")}${adbtn("lbox-search", "검색어 복사하고 엘박스 열기")}${adbtn("lbox-bridge", "엘박스 사건번호로 근거 등록")}${adviceIndex.law_configured ? "" : adbtn("settings", "법제처 연결 설정")}</div>
    </form>
    ${researchLinks()}
    <p id="ad-read-status" class="muted small" role="status"></p>
    ${c.research_message ? `<p class="note">${E(c.research_message)}</p>` : ""}
    ${c.candidates?.length ? legalTypes.map(([target, title]) => {
      const candidates = c.candidates.map((row, i) => ({...row, i})).filter(row => row.target === target);
      return candidates.length ? `<details open><summary>${E(title)} ${candidates.length}건</summary>${candidates.map(x =>
        wrow(x.title, [x.reference_number, x.effective_date || x.issued_date,
          x.purposes?.includes("counter") ? "반대 근거 후보" : ""].filter(Boolean).join(" · "),
          adbtn("fetch", "본문 조회", "secondary", "auto:" + x.i) +
          adbtn("manual-result", "전용 창에서 확인", "secondary", "auto:" + x.i))).join("")}</details>` : "";
    }).join("") : ""}
    ${c.workflow && c.status !== "approved" && c.searches.some(r => r.purpose === "counter" && r.result_count > 0 && !r.confirmed) ? adbtn("research-confirm", "반대 근거 조회 결과 확인") : ""}
    ${adviceSearchError ? `<p role="alert" class="err">${E(adviceSearchError)}</p>` : ""}
    ${adviceRows
      .map(
        (
          x,
          i,
        ) => `<div class="item"><div class="grow"><strong>${E(x.title)}</strong>
    <small>${E([x.reference_number, x.issued_date, x.effective_date && "시행 " + x.effective_date].filter(Boolean).join(" · "))}</small></div>
    ${adbtn("fetch", "본문 조회", "secondary", String(i))}${adbtn("manual-result", "전용 창에서 확인", "secondary", String(i))}</div>`,
      )
      .join("")}
    ${history ? `<details><summary>최근 근거 확인 기록</summary><ul>${history}</ul></details>` : ""}
    <h3>등록한 근거 ${c.sources.length}건</h3>
    ${
      c.sources.length
        ? c.sources
            .map(
              (
                x,
              ) => `<div class="item"><div class="grow"><strong>${E(x.title)}</strong>
    <small>${E(
      [
        x.document_type,
        x.reference_number,
        x.effective_date && "시행 " + x.effective_date,
        x.role === "counter" ? "반대 근거" : "",
        x.permission.ai ? "AI 이용 확인" : "로컬 참고",
      ]
        .filter(Boolean)
        .join(" · "),
    )}</small>
    <details><summary>검증한 발췌 보기</summary><p class="note">${E(x.excerpt)}</p></details></div>
    ${adlink("원문 ↗", x.source_url)}${adbtn("remove", "근거 제거", "secondary", x.evidence_id)}</div>`,
            )
            .join("")
        : empty("공식 원문의 관련 발췌를 등록하세요.")
    }
    </section>`;
}
function adviceDraft() {
  const c = adviceCase;
  const notes = c.report.length
    ? `<ul>${c.report.map((note) => `<li>${E(note)}</li>`).join("")}</ul>`
    : c.status === "interrupted"
      ? "<p>이전 처리가 중단됐습니다. 등록한 근거에서 다시 시작할 수 있습니다.</p>"
      : "";
  const claims =
    c.draft?.claims
      .map(
        (claim) => `<div class="note"><p>${E(claim.analysis)}</p><ul>
    ${claim.citations.map((cite) => `<li>${E(c.sources.find((x) => x.evidence_id === cite.evidence_id)?.title)} · ${E(cite.quote)}</li>`).join("")}
    </ul></div>`,
      )
      .join("") || "";
  return `<section class="card stack"><h2>${c.status === "approved" ? "노무사 승인본" : "자문 초안과 검수"}</h2>
    ${notes}${claims}
    ${c.workflow && c.draft ? `<p class="muted small">작성 기준 ${E(c.guidance_version === "base" ? "기본" : c.guidance_version)}</p>` : ""}
    ${c.reference_examples_used?.length && c.draft ? `<details><summary>작성에 참고한 기존 자문</summary><ul>${c.reference_examples_used.map(row => `<li>${E([row.question,row.authored_on].filter(Boolean).join(" · "))}</li>`).join("")}</ul></details>` : ""}
    ${c.review_log?.length && c.draft ? `<details><summary>독립 검수 기록</summary><ul>${c.review_log.map(row => `<li>${E(row.at)} · ${row.attempt}차 · ${E(row.issues.join(" · ") || "확인 항목 통과")}</li>`).join("")}</ul></details>` : ""}
    ${c.draft?.follow_up?.length ? `<div><h3>추가 확인 사항</h3><ul>${c.draft.follow_up.map((x) => `<li>${E(x)}</li>`).join("")}</ul></div>` : ""}
    ${c.approved_at ? `<p>승인 시각 ${E(relativeDate(c.approved_at))}</p><p class="note">${E(c.advanced_notes)}</p>` : ""}
    ${!c.workflow && c.status !== "edited" && c.status !== "approved" ? '<label class="inline"><input id="ad-example-toggle" type="checkbox">비식별 기존 자문의 문체·검토 순서 참고</label>' : ""}
    ${c.draft?.practical_steps?.length ? `<div><h3>실무 조치</h3><ul>${c.draft.practical_steps.map(x => `<li>${E(x)}</li>`).join("")}</ul></div>` : ""}
    <div class="actions">
      ${c.status === "approved" ? "" : c.status === "edited" ? adbtn("preview", "재검수 전송 미리보기", "primary", "verify") : !c.workflow ? adbtn("preview", "초안 전송 미리보기", "primary") :
        c.intake && !c.intake.blocking.length && c.event_date ? adbtn("select-examples", "2차 작성 자료 확인", "primary") : ""}
      ${c.draft ? adbtn("edit", "초안 수정") + adbtn("export", c.status === "approved" ? "승인본 다운로드" : "검토용 초안 다운로드") : ""}
      ${c.status === "reviewed" ? adbtn("approve", "노무사 승인") : ""}
      ${c.status === "approved" ? adbtn("export", "회신 본문 복사", "secondary", "copy") + adbtn("export", "승인본 Word 다운로드", "secondary", "docx") + (c.initial_draft ? adbtn("guidance-case", "수정 내역으로 작성 기준 제안") : "") : ""}
      </div></section>`;
}

function caseForm(c = {}) {
  const workflow = !c.id || c.workflow;
  dialog(
    c.id ? "질의 수정" : "새 노무자문",
    `<form id="advisor-save" data-new="${!c.id}" class="stack"><input type="hidden" name="workflow" value="${workflow ? 1 : 0}">
    ${adselect("분야", "category", Object.entries(adviceIndex.categories), c.category)}
    ${adfield("사안 발생일", "event_date", 10, c.event_date, !workflow, "date")}
    ${workflow ? '<p class="muted small">날짜를 모르면 비워 두세요. 적용 시점을 판단하기 전에 확인합니다.</p>' : ""}
    ${adarea("질의", "question", 4500, c.question, true)}
    ${adarea("확인된 사실", "facts", 4500, c.facts, !workflow)}
    ${adarea("추가로 확인할 사실", "gaps", 4500, c.gaps)}
    <div class="pair">${adfield("자문처 · 이 PC의 보관함 분류", "client", 100, c.client)}
    ${adfield("문의일", "inquiry_on", 10, c.inquiry_on, false, "date")}</div>
    ${adarea("저장 전에 가릴 고객사·개인 이름 · 한 줄에 하나", "redact_terms", 1000, "", false, 2)}
    ${c.id ? "<p>질의 수정 내용을 저장하면 초안과 검수는 다시 진행합니다.</p>" : ""}
    ${adsubmit("질의 저장")}</form>`,
  );
}
function sourceForm(row, { manual = !row, message = "" } = {}) {
  const fields = !manual
    ? `<input type="hidden" name="target" value="${E(row.target)}">
    <input type="hidden" name="document_id" value="${E(row.document_id)}">
    <input type="hidden" name="source_token" value="${E(row.source_token)}">
    <div><strong>${E(row.title)}</strong><p>${adlink("공식 원문 ↗", row.source_url)}</p></div>`
    : `${message ? `<p class="err" role="status">${E(message)}</p>` : ""}
    <div class="actions">${adbtn("browser", "전용 창에서 원문 열기", "secondary", "form-document")}${row ? adlink("원문 직접 열기 ↗", row.source_url) : ""}</div>
    <p id="ad-modal-research-status" class="muted small" role="status"></p>
    ${adselect("자료 유형", "document_type", adtypes, row?.document_type)}
    ${adfield("공식 문서 제목", "title", 260, row?.title, true)}
    ${adfield("사건·문서번호 또는 법령 공포번호", "reference_number", 100, row?.reference_number, true)}
    ${adfield("공식 원문 링크", "source_url", 1500, row?.source_url, true, "url")}
    <div class="pair">${adfield("선고·발행일", "issued_date", 10, row?.issued_date, false, "date")}
    ${adfield("법령·행정규칙 시행일", "effective_date", 10, row?.effective_date, false, "date")}</div>
    <p class="muted small">브라우저에서 확인한 원문을 복사해 붙여 넣으세요. 인용할 문구만 복사했다면 붙여 넣은 문구를 발췌에도 사용할 수 있습니다.</p>
    ${adcheck("checked", "공식 원문과 로컬 보관 권한을 대조했습니다.", true)}`;
  dialog(
    manual ? "공식 원문 직접 등록" : "공식 원문 확인",
    `<form id="advisor-attach" class="stack">
    ${fields}
    ${adarea("공식 원문", "original_text", 80000, row?.original_text, true, 7, !manual)}
    ${adarea("인용할 부분 · 원문에서 그대로 복사", "excerpt", 2500, "", true)}
    ${manual ? adbtn("use-pasted", "붙여 넣은 문구를 발췌에도 사용") : ""}
    ${adselect("자료 역할", "role", adroles, row?.role || adviceForm.purpose)}
    ${adcheck("allow_ai", "이 발췌의 Codex 전달 권한과 비식별 상태를 확인했습니다.")}
    ${adsubmit("근거 등록")}</form>`,
  );
}

async function adviceAction(action, id) {
  if (action === "related-local" || action === "related-drive") return loadRelatedAdvice(action === "related-drive");
  const form = $("#advisor-search");
  if (action === "lbox-bridge")
    return dialog("엘박스에서 찾은 판례 등록", `<form id="advisor-lbox_case" class="stack">
      <p>전용 창의 엘박스에서 찾은 사건번호를 붙여넣으세요. 일치하는 공식 판례를 찾습니다.</p>
      ${adfield("사건번호", "number", 30, "", true)}
      <div class="actions">${adbtn("browser", "엘박스 열기", "secondary", "lbox")}${adsubmit("공식 판례 조회")}</div>
      <p id="ad-modal-research-status" class="muted small" role="status"></p>
    </form>`);
  if (action === "reload") return loadAdvice();
  if (action === "back") {
    clearAdviceSearch();
    adviceCase = null;
    return loadAdvice();
  }
  if (action === "open") {
    const next = await api("advisory.get", { id });
    if (view !== "advisory") return;
    clearAdviceSearch();
    adviceCase = next;
    render();
    watchAdvice();
    if (!advisoryActive(next.status)) return loadRelatedAdvice();
  }
  if (action === "new" || action === "change")
    return caseForm(action === "change" ? adviceCase : {});
  if (["library", "guidance", "guidance-case", "guidance-base", "guidance-version",
       "guidance-initial", "guidance-results"].includes(action))
    return advisoryLibraryAction(action, id);
  if (action === "intake") {
    const c = adviceCase;
    const result = await api("advisory.intake.preview", {id:c.id, revision:c.revision});
    return dialog("1차 Codex 전송 확인", `<form id="advisor-intake.run" class="stack">
      <p>가린 질문과 사실을 보내 쟁점을 찾습니다. 법제처에는 고정된 검색어와 적용일을 사용합니다.</p>
      ${transferPreview(result.payload)}
      <input type="hidden" name="proof" value="${E(result.proof)}">
      ${adcheck("confirmed", "접수 내용과 비식별 상태를 확인했습니다.", true)}
      ${adsubmit("확인하고 쟁점 분석")}</form>`);
  }
  if (action === "research-confirm")
    return dialog("반대 근거 조회 확인", `<form id="advisor-research.confirm" class="stack"><p>공식 검색 후보와 원문을 대조한 결과를 남깁니다. 반대 근거를 확보했다면 원문 발췌를 별도로 등록하세요.</p>${adcheck("checked", "조회 결과와 관련 공식 원문을 확인했습니다.", true)}${adsubmit("확인 기록 저장")}</form>`);
  if (action === "select-examples") {
    const c = adviceCase;
    const result = await api("advisory.examples.case", {id:c.id});
    const choices = result.items.map(item => `<details class="card"><summary>${E(item.question)} · ${E(item.authored_on || "작성일 미등록")}</summary><p class="note">${E(item.issues || item.answer)}</p><label class="inline"><input type="checkbox" name="example_id" value="${E(item.id)}">이 사례를 작성 방식에 참고</label></details>`).join("");
    return dialog("참고 자문 선택", `<form id="advisor-select-examples" class="stack"><p>선택한 비식별 사례의 발췌와 등록 근거가 2차 미리보기에 표시됩니다.</p>${choices || empty("이 질의와 관련된 참고 자문이 없습니다.")}${adsubmit("2차 전송 미리보기")}</form>`);
  }
  if (action === "settings")
    return dialog(
      "법제처 연결 설정",
      `<form id="advisor-configure" class="stack">
      <p>국가법령정보 공동활용센터에서 승인된 API 인증값(OC)을 입력하세요. 현재 인터넷 회선에서 실제 조회에 성공하면 이 Windows 계정에 저장합니다.</p>
      <details ${adviceIndex.law_configured ? "" : "open"}><summary>법제처 연결 안내</summary>
      <ol class="connection-steps">
      <li>${adlink("국가법령정보 공동활용센터 ↗", "https://open.law.go.kr/LSO/index.html")}에 로그인하고 <strong>OPEN API → OPEN API 신청</strong>에서 필요한 자료 유형을 신청합니다.</li>
      <li>사용 승인을 받은 뒤 ${adlink("마이페이지 → API인증키관리 ↗", "https://open.law.go.kr/LSO/usr/usrOcInfoMod.do")}에서 현재 OC를 확인합니다. 실제 사용할 PC와 인터넷 회선으로 진행하세요.</li>
      <li>아래에 OC를 넣고 <strong>조회 확인하고 저장</strong>을 누릅니다. 사용자 검증 오류가 나면 ${adlink("IP 접속이력 안내 ↗", "https://open.law.go.kr/LSO/support/noticeView.do?seq=6")}에서 등록 상태를 확인하세요.</li></ol>
      <p class="muted small">승인 대기 중에도 자문 화면에서 <strong>공식 원문 직접 등록</strong>을 사용할 수 있습니다.</p>
      </details>
      ${adfield("법제처 API 인증값", "oc", 160, "", true, "password")}${adsubmit("조회 확인하고 저장")}</form>`,
    );
  if (action === "example")
    return dialog(
      "기존 자문 추가",
      `<form id="advisor-example" class="stack">
      ${adselect("분야", "category", Object.entries(adviceIndex.categories))}
      ${adarea("비식별 기존 질의", "question", 8000, "", true)}
      ${adarea("비식별 기존 답변", "answer", 8000, "", true)}
      ${adarea("저장 전에 가릴 고객사·개인 이름 · 한 줄에 하나", "redact_terms", 1000, "", false, 2)}
      ${adcheck("confirmed", "비식별 처리와 내부 활용 권한을 확인했습니다.", true)}
      ${adsubmit("기존 자문 저장")}</form>`,
    );
  if (action === "manual") return sourceForm();
  if (action === "browser") {
    if (id === "form-document")
      return openResearchBrowser(
        "document",
        $("#advisor-attach").elements.source_url.value,
      );
    return openResearchBrowser(id);
  }
  if (action === "manual-result") {
    const row = lookupAdviceRow(id);
    selectedRead = null;
    $("#ad-read-status").textContent = "";
    sourceForm(row, { manual: true });
    return openResearchBrowser("document", row.source_url);
  }
  if (action === "use-pasted") {
    const fields = $("#advisor-attach").elements;
    const text = fields.original_text.value.trim();
    if (!text || text.length > 2500)
      throw Error("발췌로 사용할 문구를 2,500자 이내로 붙여 넣으세요.");
    if (fields.excerpt.value && fields.excerpt.value !== text)
      throw Error("기존 발췌를 바꾸려면 발췌 칸에 직접 붙여 넣으세요.");
    fields.excerpt.value = text;
    return fields.excerpt.focus();
  }
  if (action === "counter")
    return dialog(
      "반대 근거·후속 해석 확인",
      `<form id="advisor-counter" class="stack">
      ${adfield("확인한 공식 원문 링크", "source_url", 1500, "", true, "url")}
      ${adarea("확인한 쟁점과 결과 · 비식별", "notes", 700, "", true)}
      ${adarea("저장 전에 가릴 고객사·개인 이름 · 한 줄에 하나", "redact_terms", 1000, "", false, 2)}
      ${adcheck("checked", "공식 원문을 대조했으며 식별정보를 제거했습니다.", true)}
      ${adsubmit("확인 기록 저장")}</form>`,
    );
  if (action === "fetch") {
    const row = lookupAdviceRow(id);
    const caseID = adviceCase.id;
    const signal = AbortSignal.timeout(researchTimeout);
    selectedRead = signal;
    const status = $("#ad-read-status");
    if (status) status.textContent = "선택한 문서의 본문을 조회하고 있습니다…";
    try {
      const result = await api(
        "advisory.fetch",
        {
          id: caseID,
          target: row.target,
          document_id: row.document_id,
        },
        signal,
      );
      if (
        view === "advisory" &&
        adviceCase?.id === caseID &&
        selectedRead === signal &&
        !$("#dialog").open
      )
        sourceForm({...result, role:row.role});
    } catch (err) {
      if (
        view === "advisory" &&
        adviceCase?.id === caseID &&
        selectedRead === signal &&
        !$("#dialog").open
      )
        sourceForm(row, {
          manual: true,
          message: signal.aborted
            ? "본문 조회 대기 시간이 지났습니다."
            : err.message,
        });
    } finally {
      if (selectedRead === signal && status?.isConnected)
        status.textContent = "";
    }
    return;
  }
  if (action === "case-number") {
    form.elements.target.value = "prec";
    form.elements.exact_ref.checked = true;
    form.elements.public_query.checked = false;
    form.elements.query.select();
    return;
  }
  if (action === "preset") {
    const counter = id === "1";
    form.elements.target.value = "prec";
    form.elements.purpose.value = counter ? "counter" : "primary";
    form.elements.query.value =
      adviceIndex.terms[adviceCase.category][counter ? 2 : 1];
    form.elements.exact_ref.checked = false;
    form.elements.public_query.checked = false;
    return form.elements.query.focus();
  }
  if (action === "copy-term" || action === "lbox-search") {
    const query = form.elements.query.value.trim();
    if (!query) throw Error("비식별 검색어를 입력해 주세요.");
    if (!form.elements.public_query.checked)
      throw Error("고객 식별정보를 지운 검색어인지 확인해 주세요.");
    await navigator.clipboard.writeText(query);
    if (action === "lbox-search") return openResearchBrowser("lbox");
    return toast("검색어를 복사했습니다.");
  }
  if (action === "remove")
    return dialog(
      "근거 제거",
      `<form id="advisor-remove" class="stack"><p>이 기록에서 근거를 제거하면 초안과 검수를 다시 진행합니다.</p><input type="hidden" name="evidence_id" value="${E(id)}">${adsubmit("근거 제거")}</form>`,
    );
  if (action === "preview") {
    const use_examples = $("#ad-example-toggle")?.checked || false;
    return showAdvicePreview(id, [], use_examples);
  }
  if (action === "edit")
    return openAdviceEdit();
  if (action === "approve")
    return openAdviceApproval();
  if (action === "export")
    return exportAdvice(id);
}

function lookupAdviceRow(id) {
  return id.startsWith("auto:") ? adviceCase.candidates[Number(id.slice(5))] : adviceRows[Number(id)];
}

async function showAdvicePreview(mode, exampleIds, use_examples = false) {
    const c = adviceCase;
    const pending = await api("advisory.preview", {
      id: c.id,
      revision: c.revision,
      mode,
      use_examples,
      example_ids: exampleIds,
    });
    if (view !== "advisory" || c.id !== adviceCase?.id) return;
    return dialog(
      c.workflow && pending.mode !== "verify" ? "2차 작성 자료 전송 확인" : "Codex 전송 미리보기",
      `<form id="advisor-run" class="stack">
      ${transferPreview(pending.payload)}
      <input type="hidden" name="proof" value="${E(pending.proof)}"><input type="hidden" name="mode" value="${E(pending.mode)}">
      <input type="hidden" name="use_examples" value="${use_examples ? 1 : 0}">
      <input type="hidden" name="example_ids" value="${E(JSON.stringify(exampleIds))}">
      ${adcheck("confirmed", "전송할 사실·발췌의 비식별 상태와 AI 이용 권한을 확인했습니다.", true)}
      ${adsubmit(pending.mode === "verify" ? "확인하고 독립 검수" : "확인하고 초안 작성")}</form>`,
    );
}
function openAdviceEdit() {
    return dialog(
      "초안 수정",
      `<form id="advisor-edit" class="stack">
      ${adviceCase.draft.claims.map((x, i) => adarea("판단 " + (i + 1), "claim", 2500, x.analysis, true)).join("")}
      ${adviceCase.workflow ? adarea("실무 조치 · 한 줄에 하나", "practical_steps", 4800, (adviceCase.draft.practical_steps || []).join("\n")) : ""}
      ${adsubmit("수정 저장")}</form>`,
    );
}
function openAdviceApproval() {
    return dialog(
      "노무사 승인",
      `<form id="advisor-approve" class="stack">
      ${adcheck("originals", "판단마다 인용 원문과 사건·문서번호가 일치합니다.", true)}
      ${adcheck("dates", "사안일의 시행일·부칙·경과규정을 확인했습니다.", true)}
      ${adcheck("counter", "반대 근거와 후속 해석을 확인했습니다.", true)}
      ${adarea("노무사 검토 기록", "notes", 1300, "", true)}
      ${adsubmit("현재 버전 승인")}</form>`,
    );
}
async function exportAdvice(format) {
    const c = adviceCase;
    const result = await api("advisory.export", {
      id: c.id,
      revision: c.revision,
      approved: c.status === "approved",
      format,
    });
    if (format === "copy") {
      await navigator.clipboard.writeText(result.text);
      return toast("승인된 회신 본문을 복사했습니다.");
    }
    const blob = format === "docx"
      ? new Blob([Uint8Array.from(atob(result.content), ch => ch.charCodeAt(0))],
          {type:"application/vnd.openxmlformats-officedocument.wordprocessingml.document"})
      : new Blob([result.markdown], {type:"text/markdown;charset=utf-8"});
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = result.filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 3000);
}

async function submitAdvice(form, data) {
  if (form.id === "advisor-lbox_case") {
    const result = await api("advisory.lbox_case", {id:adviceCase.id, revision:adviceCase.revision, number:data.number});
    adviceCase = result.case;
    closeDialog();
    if (!result.rows.length) {
      render();
      sourceForm({document_type:"판례", reference_number:result.number}, {manual:true,
        message:result.error || "이 사건번호와 일치하는 공식 판례가 없습니다. 대법원에서 확인 후 등록할 수 있습니다."});
      return openResearchBrowser("court");
    }
    adviceRows = result.rows;
    adviceSearchError = "";
    render();
    toast("공식 판례를 찾았습니다. 본문을 열어 발췌를 등록하세요.");
    return;
  }
  const quick = form.id === "advisor-quick";
  const operation = quick ? "save" : form.id.slice("advisor-".length);
  const c = adviceCase;
  for (const name of [
    "allow_ai",
    "checked",
    "confirmed",
    "exact_ref",
    "public_query",
    "originals",
    "dates",
    "counter",
  ]) {
    if (form.elements[name]) data[name] = form.elements[name].checked;
  }
  if (operation === "select-examples")
    return showAdvicePreview("", new FormData(form).getAll("example_id"));
  if (operation === "run") {
    data.use_examples = data.use_examples === "1";
    data.example_ids = JSON.parse(data.example_ids || "[]");
  }
  if (operation === "save") data.workflow = data.workflow === "1";
  if (operation === "edit") data.claims = new FormData(form).getAll("claim");
  if (operation === "attach" && data.target) delete data.original_text;
  if (operation === "search") adviceForm = data;
  const includeCase = c && !["example", "configure"].includes(operation);
  const binding = includeCase ? { id: c.id, revision: c.revision } : {};
  const isNew = operation === "save" && form.dataset.new === "true";
  const args = { ...(isNew ? {} : binding), ...data };
  let result;
  if (operation === "search") {
    const status = $("#ad-read-status");
    const signal = AbortSignal.timeout(researchTimeout);
    if (status) status.textContent = "공식 검색 결과를 기다리고 있습니다…";
    try {
      result = await api("advisory.search", args, signal);
    } catch (err) {
      if (!signal.aborted) throw err;
      if (view !== "advisory" || adviceCase?.id !== c?.id) return;
      adviceRows = [];
      adviceSearchError =
        "공식 검색 대기 시간이 지났습니다. 전용 창에서 원문을 확인할 수 있습니다.";
      return render();
    } finally {
      if (status?.isConnected) status.textContent = "";
    }
  } else {
    result = await api("advisory." + operation, args);
  }
  if (view !== "advisory") return;
  if (operation === "search") {
    if (adviceCase?.id !== c?.id) return;
    adviceRows = result.rows;
    adviceSearchError =
      result.error ||
      (result.rows.length
        ? ""
        : "공식 검색 결과가 없습니다. 검색어를 바꾸거나 원문을 등록하세요.");
    adviceCase = result.case;
    return render();
  }
  if (
    ["save", "attach", "counter", "remove", "run", "edit", "approve", "intake.run", "research.confirm"].includes(
      operation,
    )
  ) {
    if (operation === "save") {
      clearAdviceSearch();
      relatedAdvice = undefined;
    }
    if (quick) quickQuestion = "";
    adviceCase = result;
  }
  closeDialog();
  await loadAdvice();
  watchAdvice();
  if (operation === "save" && view === "advisory" && adviceCase?.id === result.id) await loadRelatedAdvice();
}
