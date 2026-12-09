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
  running: "작성·검수 중",
  blocked: "검토 보류",
  interrupted: "처리 중단",
  reviewed: "노무사 검토 대기",
  edited: "재검수 필요",
  approved: "승인 완료",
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
  if (view !== "advisory" || adviceCase?.status !== "running") return;
  const id = adviceCase.id;
  adviceTimer = setTimeout(async () => {
    try {
      const next = await api("advisory.get", { id });
      if (view !== "advisory" || adviceCase?.id !== id) return;
      adviceCase = next;
      if (next.status === "running") watchAdvice();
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
    `<div class="stack"><section class="card stack">
    <h2>자료 연결</h2>
    <div class="item"><div class="grow"><strong>국가법령정보센터</strong>
    <small>${adviceIndex.law_configured ? "이 PC에서 공식 검색을 설정했습니다." : "이 PC의 법제처 OC를 설정하거나 공식 원문을 직접 등록할 수 있습니다."}</small></div>
    ${adbtn("settings", "법제처 연결 설정")}</div>
    <div class="item"><div class="grow"><strong>엘박스</strong><small>전용 창에서 검색한 사건번호로 공개 공식 원문을 찾아 근거로 등록할 수 있습니다.</small></div>${adbtn("browser", "엘박스에서 검색", "secondary", "lbox")}</div>
    <p id="research-status" class="muted small" role="status"></p>
    <details><summary>엘박스 직접 열기</summary>${adlink("엘박스 ↗", officialLinks[3][2])}</details>
    <div class="item"><div class="grow"><strong>기존 자문</strong><small>비식별 사례 ${adviceIndex.example_count}건</small></div>${adbtn("example", "기존 자문 추가")}</div>
    </section>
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
      ${c.status === "running" ? "" : adbtn("change", "질의 수정")}</div>
      <p class="muted">사안 발생일 ${E(c.event_date)}</p>
      <div class="note"><strong>질의</strong><p>${E(c.question)}</p><strong>확인된 사실</strong><p>${E(c.facts)}</p>
      ${c.gaps ? `<strong>추가로 확인할 사실</strong><p>${E(c.gaps)}</p>` : ""}</div>
    </section>
    ${c.status === "running" ? '<p class="note" role="status">Codex가 자문을 작성하거나 검수하고 있습니다. 완료되면 이 화면에 표시됩니다.</p>' : adviceEvidence() + adviceDraft()}
    </div>`;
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
    <div class="actions"><h2 class="grow">법률 근거</h2>${adbtn("manual", "공식 원문 직접 등록")}${adbtn("counter", "반대 근거 확인 기록")}</div>
    <form id="advisor-search" class="stack">
      <div class="pair">${adselect("자료 유형", "target", legalTypes, adviceForm.target)}
        ${adselect("검색 목적", "purpose", adroles, adviceForm.purpose)}</div>
      ${adfield("비식별 검색어 또는 판례 사건번호", "query", 100, adviceForm.query, true)}
      <div class="actions">${adbtn("preset", "분야 검색어", "secondary", "0")}
      ${adbtn("preset", "반대 근거 검색어", "secondary", "1")}${adbtn("copy-term", "검색어 복사")}${adbtn("case-number", "사건번호로 전환")}</div>
      ${adcheck("exact_ref", "판례의 사건번호로 조회")}
      ${adcheck("public_query", "고객 식별정보를 지운 검색어입니다.", true)}
      <div class="actions">${adsubmit("공식 API 조회")}${adbtn("lbox-search", "검색어 복사하고 엘박스 열기")}${adviceIndex.law_configured ? "" : adbtn("settings", "법제처 연결 설정")}</div>
    </form>
    ${researchLinks()}
    <p id="ad-read-status" class="muted small" role="status"></p>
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
    ${c.draft?.follow_up?.length ? `<div><h3>추가 확인 사항</h3><ul>${c.draft.follow_up.map((x) => `<li>${E(x)}</li>`).join("")}</ul></div>` : ""}
    ${c.approved_at ? `<p>승인 시각 ${E(relativeDate(c.approved_at))}</p><p class="note">${E(c.advanced_notes)}</p>` : ""}
    ${c.status === "edited" || c.status === "approved" ? "" : '<label class="inline"><input id="ad-example-toggle" type="checkbox">비식별 기존 자문의 문체·검토 순서 참고</label>'}
    <div class="actions">
      ${c.status === "approved" ? "" : c.status === "edited" ? adbtn("preview", "재검수 전송 미리보기", "primary", "verify") : adbtn("preview", "초안 전송 미리보기", "primary")}
      ${c.draft ? adbtn("edit", "초안 수정") + adbtn("export", c.status === "approved" ? "승인본 다운로드" : "검토용 초안 다운로드") : ""}
      ${c.status === "reviewed" ? adbtn("approve", "노무사 승인") : ""}
      </div></section>`;
}

function caseForm(c = {}) {
  dialog(
    c.id ? "질의 수정" : "새 노무자문",
    `<form id="advisor-save" data-new="${!c.id}" class="stack">
    ${adselect("분야", "category", Object.entries(adviceIndex.categories), c.category)}
    ${adfield("사안 발생일", "event_date", 10, c.event_date, true, "date")}
    ${adarea("질의", "question", 4500, c.question, true)}
    ${adarea("확인된 사실", "facts", 4500, c.facts, true)}
    ${adarea("추가로 확인할 사실", "gaps", 4500, c.gaps)}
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
    ${adselect("자료 역할", "role", adroles, adviceForm.purpose)}
    ${adcheck("allow_ai", "이 발췌의 Codex 전달 권한과 비식별 상태를 확인했습니다.")}
    ${adsubmit("근거 등록")}</form>`,
  );
}

async function adviceAction(action, id) {
  const form = $("#advisor-search");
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
    return watchAdvice();
  }
  if (action === "new" || action === "change")
    return caseForm(action === "change" ? adviceCase : {});
  if (action === "settings")
    return dialog(
      "법제처 연결 설정",
      `<form id="advisor-configure" class="stack">
      <p>국가법령정보 공동활용센터에서 승인된 API 인증값(OC)을 입력하세요. 현재 인터넷 회선에서 실제 조회에 성공하면 이 Windows 계정에 저장합니다.</p>
      ${adlink("공동활용센터 ↗", "https://open.law.go.kr/LSO/index.html")}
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
    const row = adviceRows[Number(id)];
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
    const row = adviceRows[Number(id)];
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
        sourceForm(result);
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
    const c = adviceCase;
    const pending = await api("advisory.preview", {
      id: c.id,
      revision: c.revision,
      mode: id,
      use_examples,
    });
    if (view !== "advisory" || c.id !== adviceCase?.id) return;
    return dialog(
      "Codex 전송 미리보기",
      `<form id="advisor-run" class="stack">
      <pre class="ad-preview" tabindex="0">${E(JSON.stringify(pending.payload, null, 2))}</pre>
      <input type="hidden" name="proof" value="${E(pending.proof)}"><input type="hidden" name="mode" value="${E(pending.mode)}">
      <input type="hidden" name="use_examples" value="${use_examples ? 1 : 0}">
      ${adcheck("confirmed", "전송할 사실·발췌의 비식별 상태와 AI 이용 권한을 확인했습니다.", true)}
      ${adsubmit(pending.mode === "verify" ? "확인하고 독립 검수" : "확인하고 초안 작성")}</form>`,
    );
  }
  if (action === "edit")
    return dialog(
      "초안 수정",
      `<form id="advisor-edit" class="stack">
      ${adviceCase.draft.claims.map((x, i) => adarea("판단 " + (i + 1), "claim", 2500, x.analysis, true)).join("")}
      ${adsubmit("수정 저장")}</form>`,
    );
  if (action === "approve")
    return dialog(
      "노무사 승인",
      `<form id="advisor-approve" class="stack">
      ${adcheck("originals", "판단마다 인용 원문과 사건·문서번호가 일치합니다.", true)}
      ${adcheck("dates", "사안일의 시행일·부칙·경과규정을 확인했습니다.", true)}
      ${adcheck("counter", "반대 근거와 후속 해석을 확인했습니다.", true)}
      ${adarea("노무사 검토 기록", "notes", 1300, "", true)}
      ${adsubmit("현재 버전 승인")}</form>`,
    );
  if (action === "export") {
    const c = adviceCase;
    const result = await api("advisory.export", {
      id: c.id,
      revision: c.revision,
      approved: c.status === "approved",
    });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(
      new Blob([result.markdown], { type: "text/markdown;charset=utf-8" }),
    );
    link.download = result.filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 3000);
  }
}

async function submitAdvice(form, data) {
  const operation = form.id.slice("advisor-".length);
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
  if (operation === "run") data.use_examples = data.use_examples === "1";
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
    ["save", "attach", "counter", "remove", "run", "edit", "approve"].includes(
      operation,
    )
  ) {
    if (operation === "save") clearAdviceSearch();
    adviceCase = result;
  }
  closeDialog();
  await loadAdvice();
  watchAdvice();
}
