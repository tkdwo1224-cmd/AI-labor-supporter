"use strict";

let importRows = [];
let importErrors = [];
let importPreview;
let guidance;
let guidancePreview;
let evaluationPreview;

async function advisoryLibraryAction(action, id) {
  if (action === "library") {
    importRows = [];
    importErrors = [];
    return libraryStart();
  }
  if (action === "guidance") return openGuidance();
  if (action === "guidance-version") return openGuidanceVersion(id);
  if (action === "guidance-case") return requestGuidance(adviceCase);
  if (action === "guidance-initial") return requestGuidance();
  if (action === "guidance-base") return confirmGuidance("base");
  if (action === "guidance-results") {
    const version = guidance.versions.find(row => row.id === id);
    if (version) return confirmGuidance(id);
  }
}

function libraryStart() {
  dialog("기존 자문 일괄 등록", `<form id="adlibrary-files" class="stack">
    <p>DOCX·TXT·Markdown 파일을 한 번에 40개까지 선택할 수 있습니다. 파일 한 개는 1.1 MB 이하여야 합니다.</p>
    <label>기존 자문 파일<input type="file" name="files" accept=".docx,.txt,.md,.markdown" multiple></label>
    ${adsubmit("파일 본문 열기")}
  </form><form id="adlibrary-paste" class="stack space">
    ${adarea("텍스트로 붙여넣기", "text", 16000, "", true, 4)}
    ${adsubmit("붙여 넣은 내용 열기")}
  </form>`);
}

async function advisoryFileContent(file) {
  if (file.size > 1100000) throw Error("파일은 한 개당 1.1 MB 이하여야 합니다.");
  const bytes = new Uint8Array(await file.arrayBuffer());
  const chunks = [];
  for (let offset = 0; offset < bytes.length; offset += 12000)
    chunks.push(String.fromCharCode(...bytes.subarray(offset, offset + 12000)));
  return btoa(chunks.join(""));
}

function libraryEditor() {
  dialog("질의와 답변 확인", `<form id="adlibrary-import-preview" class="stack">
    ${importErrors.length ? `<ul class="err">${importErrors.map(row => `<li>${E(row)}</li>`).join("")}</ul>` : ""}
    ${importRows.length ? `<p>파일별로 질의와 답변을 확인하고, 평가 자료는 ‘평가 전용’으로 표시하세요.</p>
    ${importRows.map((row, index) => `<details class="card" ${index === 0 ? "open" : ""}><summary>${E(row.label)}</summary><div class="stack space" data-import-row>
      <label class="inline"><input type="checkbox" name="include" checked>이번에 등록</label>
      <div class="pair">${adselect("분야", "category", Object.entries(adviceIndex.categories), row.category)}
      ${adfield("작성일", "authored_on", 10, "", false, "date")}</div>
      ${adarea("주요 쟁점", "issues", 900, "", false, 2)}
      ${adarea("기존 질의", "question", 8000, row.question)}
      ${adarea("기존 답변", "answer", 8000, row.answer)}
      ${adcheck("evaluation", "평가 전용 · 일반 자문 검색에서 제외")}
    </div></details>`).join("")}
    ${adarea("모든 문서에서 가릴 이름 · 한 줄에 하나", "redact_terms", 1000, "", false, 2)}
    ${adsubmit("비식별 등록 미리보기")}` : adbtn("library", "파일 다시 선택")}
    </form>`);
}

function libraryReview(items) {
  dialog("비식별 등록 미리보기", `<form id="adlibrary-import-commit" class="stack">
    <p>${items.length}건을 이 PC에 암호화해 저장합니다.</p>
    ${items.map((item, i) => `<details class="card" ${i === 0 ? "open" : ""}><summary>${E(adviceIndex.categories[item.category])} · ${item.evaluation ? "평가 전용" : "작성 참고"}</summary>
      <h3>질의</h3><p class="note">${E(item.question)}</p><h3>답변</h3><p class="note">${E(item.answer)}</p>
      ${item.issues ? `<h3>주요 쟁점</h3><p>${E(item.issues)}</p>` : ""}</details>`).join("")}
    ${adcheck("confirmed", "각 질의·답변의 비식별 상태와 내부 활용 권한을 확인했습니다.", true)}
    ${adsubmit("선택한 기존 자문 저장")}</form>`);
}

function guidanceRules(rules) {
  const names = {writing:"문체와 형식", checklist:"확인할 사실", analysis:"쟁점 분석", writer:"초안 작성", reviewer:"독립 검수"};
  return Object.entries(names).map(([key,label]) => rules[key]?.length ?
    `<div><h3>${label}</h3><ul>${rules[key].map(rule => `<li>${E(rule)}</li>`).join("")}</ul></div>` : "").join("");
}

async function openGuidance() {
  guidance = await api("advisory.guidance.list");
  dialog("작성 기준 관리", `<div class="stack">
    <h3>현재 적용 기준 · ${E(guidance.active.id === "base" ? "기본" : guidance.active.id)}</h3>
    <details><summary>현재 문체와 검토 기준</summary>${guidanceRules(guidance.active.rules)}</details>
    <p class="muted">참고 자문 ${guidance.training_count}건 · 평가 전용 ${guidance.evaluation.length}건</p>
    <div class="actions">${adbtn("guidance-initial", "기존 자문에서 작성 기준 제안")}${guidance.active.id !== "base" ? adbtn("guidance-base", "기본 기준으로 복귀") : ""}</div>
    ${guidance.versions.map(v => `<div class="item"><div class="grow"><strong>${E(v.summary)}</strong><small>${E(v.id)} · ${v.status === "candidate" ? "평가 대기" : v.status === "active" ? "적용 중" : "이전 승인본"}</small></div>
    ${adbtn("guidance-version", "버전 보기", "secondary", v.id)}</div>`).join("")}</div>`);
}

async function requestGuidance(c) {
  const args = c ? {id:c.id, revision:c.revision} : {};
  const preview = await api("advisory.guidance.preview", args);
  guidancePreview = {...args, ...preview};
  dialog("작성 기준 제안 전송 확인", `<form id="adlibrary-guidance-propose" class="stack">
    <p>비식별 참고 자문이나 초안·승인본 차이를 전송해 작성 기준 개선안을 만듭니다.</p>
    <pre class="ad-preview" tabindex="0">${E(JSON.stringify(preview.payload,null,2))}</pre>
    ${adcheck("confirmed", "전송 자료의 비식별 상태와 이용 권한을 확인했습니다.", true)}
    ${adsubmit("확인하고 작성 기준 제안")}</form>`);
}

function openGuidanceVersion(id) {
  const v = guidance.versions.find(row => row.id === id);
  if (!v) throw Error("작성 기준 버전을 찾을 수 없습니다.");
  const completed = Object.values(v.evaluations).filter(row => row.score).length;
  const records = Object.values(v.evaluations).map(row => row.score).filter(Boolean);
  const percent = key => completed ? Math.floor(records.filter(score => score[key]).length * 100 / completed) : 0;
  const choices = guidance.evaluation.map(row => [row.id,
    adviceIndex.categories[row.category] + " · " + row.question.slice(0, 60) +
    (v.evaluations[row.id]?.score ? " · 채점 완료" : "")]);
  dialog("작성 기준 " + v.id, `<div class="stack"><p>${E(v.summary)}</p>
    ${guidanceRules(v.rules)}
    ${v.status === "candidate" ? `<p>채점 ${completed}건 · 평가 전용 사례 10건 이상</p>
      ${completed ? `<p class="muted">결론·인용 오류 ${records.filter(score => !score.safe).length}건 · 문체 ${percent("style")}% · 쟁점 ${percent("issues")}%</p>` : ""}
      ${choices.length ? `<form id="adlibrary-eval-preview" class="stack">
      <input type="hidden" name="version" value="${E(id)}">${adselect("평가할 사례", "example_id", choices)}
      ${adsubmit("평가 사례 미리보기")}</form>` : empty("평가 전용 사례를 등록해 주세요.")}` : ""}
    <div class="actions">${v.status !== "active" ? adbtn("guidance-results", v.status === "candidate" ? "평가 결과 확인 및 적용" : "이 버전으로 복귀", "primary", id) : ""}
    ${adbtn("guidance", "작성 기준 목록")}</div></div>`);
}

function confirmGuidance(id) {
  dialog("작성 기준 적용", `<form id="adlibrary-guidance-activate" class="stack">
    <input type="hidden" name="version" value="${E(id)}">
    <p>선택한 기준은 다음 자문 접수부터 적용됩니다.</p>
    ${adcheck("confirmed", "이 작성 기준을 적용합니다.", true)}${adsubmit("작성 기준 적용")}</form>`);
}

function evaluationResults(result) {
  const {version, example_id, payload} = evaluationPreview;
  const score = (label,name) => `<label>${label}<select name="${name}" required><option value="">판정 선택</option><option value="yes">충족</option><option value="no">미충족</option></select></label>`;
  dialog("별도 사례 출력 비교", `<form id="adlibrary-eval-score" class="stack">
    <input type="hidden" name="version" value="${E(version)}"><input type="hidden" name="example_id" value="${E(example_id)}">
    <details><summary>평가 사례의 기준 답변</summary><p class="note">${E(payload.reference_answer)}</p></details>
    <div class="pair"><section class="card"><h3>현행 기준</h3><p class="note">${E(result.baseline)}</p></section>
    <section class="card"><h3>제안 기준</h3><p class="note">${E(result.candidate)}</p></section></div>
    ${score("기존 결론·조건·인용이 보존됨","safe")}${score("요청한 문체와 형식에 맞음","style")}${score("검토 쟁점과 필요한 조건이 유지됨","issues")}
    ${adsubmit("노무사 평가 기록 저장")}</form>`);
}

async function submitAdvisoryLibrary(form, data) {
  switch (form.id) {
    case "adlibrary-files": {
      const files = [...form.elements.files.files];
      if (!files.length || files.length > 40) throw Error("한 번에 파일 1~40개를 선택해 주세요.");
      importRows = [];
      importErrors = [];
      for (const file of files) {
        try {
          const decoded = await api("advisory.example.read", {name:file.name, content:await advisoryFileContent(file)});
          if (!form.isConnected || !$("#dialog").open) return;
          importRows.push({label:file.name, ...decoded});
        } catch (e) {
          importErrors.push(file.name + " · " + e.message);
        }
      }
      if (form.isConnected && $("#dialog").open) libraryEditor();
      return;
    }
    case "adlibrary-paste": {
      const encoded = await advisoryFileContent(new Blob([data.text]));
      const decoded = await api("advisory.example.read", {name:"붙여넣은 자문.txt",content:encoded});
      importRows = [{label:"붙여넣은 자문", ...decoded}];
      importErrors = [];
      return libraryEditor();
    }
    case "adlibrary-import-preview": {
      const items = [...form.querySelectorAll("[data-import-row]")].map(row =>
        Object.fromEntries([...row.querySelectorAll("[name]")].map(field =>
          [field.name, field.type === "checkbox" ? field.checked : field.value])))
        .filter(row => row.include).map(row => ({...row, redact_terms:data.redact_terms}));
      importPreview = await api("advisory.examples.preview", {items});
      return libraryReview(importPreview.items);
    }
    case "adlibrary-import-commit": {
      const result = await api("advisory.examples.commit", {...importPreview, confirmed:form.elements.confirmed.checked});
      importRows = [];
      importPreview = null;
      closeDialog();
      await loadAdvice();
      return toast(`${result.count}건을 저장했습니다.`);
    }
    case "adlibrary-guidance-propose": {
      const {id, revision, proof} = guidancePreview;
      await api("advisory.guidance.propose", {id, revision, proof, confirmed:form.elements.confirmed.checked});
      guidancePreview = null;
      return openGuidance();
    }
    case "adlibrary-eval-preview": {
      const result = await api("advisory.guidance.eval_preview", data);
      evaluationPreview = {...data, ...result};
      const saved = guidance.versions.find(v => v.id === data.version)?.evaluations[data.example_id];
      if (saved) return evaluationResults(saved);
      return dialog("평가 자료 전송 확인", `<form id="adlibrary-eval-run" class="stack">
        <p>별도 사례의 같은 기준 답변에 현행 기준과 제안 기준을 적용해 비교합니다.</p>
        <pre class="ad-preview" tabindex="0">${E(JSON.stringify(result.payload,null,2))}</pre>
        ${adcheck("confirmed", "이 평가 자료의 Codex 전송 범위를 확인했습니다.", true)}
        ${adsubmit("비교 결과 생성")}</form>`);
    }
    case "adlibrary-eval-run": {
      const {version, example_id, proof} = evaluationPreview;
      const result = await api("advisory.guidance.evaluate", {version, example_id, proof, confirmed:form.elements.confirmed.checked});
      return evaluationResults(result);
    }
    case "adlibrary-eval-score":
      for (const key of ["safe","style","issues"]) data[key] = data[key] === "yes";
      await api("advisory.guidance.score", data);
      evaluationPreview = null;
      await openGuidance();
      return openGuidanceVersion(data.version);
    case "adlibrary-guidance-activate":
      await api("advisory.guidance.activate", {...data, confirmed:form.elements.confirmed.checked});
      return openGuidance();
  }
}
