"use strict";
const $ = (q) => document.querySelector(q);
const E = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const paths = {
  home: "M3 10.5 12 3l9 7.5V21h-6v-7H9v7H3z",
  calendar: "M4 5h16v16H4z M8 3v4m8-4v4M4 10h16m-11 5 2 2 4-5",
  advisory: "M5 4h10l4 4v12H5z M14 4v5h5 M8 12h8m-8 4h6",
  archive: "M4 7h16v13H4z M3 4h18v3H3z M9 12h6",
  memos: "M5 4h14v12l-4 4H5z M15 20v-5h4 M8 8h8m-8 4h5",
  drive: "M5 7h6l2 2h7v11H4V7z M4 7V5h7l2 2",
  inbox: "m3 6 18 0v13H3z M3 7l9 7 9-7",
  chat: "M4 4h16v13H9l-5 4z",
  feedback: "M4 4h16v13H9l-5 4z M8 8h8m-8 4h5",
  search: "M16 16l5 5 M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0",
  tools: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  settings: "M4 7h16M4 17h16M9 4v6m6 4v6",
  plus: "M12 5v14M5 12h14",
  edit: "m5 16 10-10 3 3L8 19l-4 1z",
  x: "m6 6 12 12M18 6 6 18",
  chev: "m9 6 6 6-6 6",
  tool: "m8 5-6 7 6 7m8-14 6 7-6 7",
};
const icon = (k) =>
  `<svg class="ico" aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[k] || ""}"/></svg>`;
const pages = {
  home: "오늘",
  calendar: "일정·업무",
  advisory: "노무자문",
  archive: "자문 보관함",
  inbox: "수신함",
  chat: "비서와 대화",
  memos: "메모",
  drive: "Google Drive",
  search: "PC 자료 검색",
  tools: "내 도구",
  settings: "내 비서 설정",
  rules: "업무 규칙",
  changes: "변경 내역",
  accounts: "계정·데이터",
};
const navGroups = {
  advisory: {name:"노무자문", tabs:{advisory:"새 자문",archive:"자문 보관함"}},
  search: {name:"자료 찾기", tabs:{search:"내 PC",drive:"Google Drive"}},
  settings: {name:"내 비서 설정", tabs:{settings:"화면·단축키",rules:"업무 규칙",tools:"내 도구",changes:"변경 내역",accounts:"계정·데이터"}},
};
const railPages = ["home","chat","calendar","advisory","inbox","memos","search","settings"];
const railShort = {home:"오늘",chat:"대화",calendar:"일정",advisory:"자문",inbox:"수신함",
  memos:"메모",search:"자료",settings:"설정"};
const activeSection = () => Object.keys(navGroups).find(k => Object.hasOwn(navGroups[k].tabs, view)) || view;
let key =
  new URLSearchParams(location.hash.slice(1)).get("key") ||
  sessionStorage.getItem("key") ||
  "";
if (key) {
  sessionStorage.setItem("key", key);
  history.replaceState(null, "", location.pathname + location.search);
}
let data,
  view = "home",
  tab = "전체",
  searchResults = null,
  lastAction = null,
  selectedTool = "",
  working = false,
  chatPending = "",
  staged = null;
let previousState = "",
  formDirty = false,
  toastTimer = 0,
  lastTheme = "";
let feedbackPrepared;
let chatThread = "";
let customizeChat = false;
let chatDraft = "";
const requestedPage = new URLSearchParams(location.search).get("page");
if (Object.hasOwn(pages, requestedPage)) view = requestedPage;
selectedTool = new URLSearchParams(location.search).get("tool") || "";
let lastNavigation = null;
let refreshSequence = 0, appliedSequence = 0;
const regionPositions = new Map();
function scrollSnapshot() {
  const page = $("#page");
  page.querySelectorAll("[data-scroll-key]").forEach(node => {
    if (!node.getClientRects().length) return;
    const top = node.getBoundingClientRect().top;
    const anchor = [...node.querySelectorAll(".headline")].find(row => row.getBoundingClientRect().bottom > top + 1);
    regionPositions.set(node.dataset.scrollKey, {top: node.scrollTop, href: anchor?.getAttribute("href"),
      offset: anchor ? anchor.getBoundingClientRect().top - top : 0});
  });
  const active = document.activeElement;
  const focus = active?.id ? "#" + CSS.escape(active.id) :
    active?.dataset.act ? '[data-act="' + CSS.escape(active.dataset.act) + '"][data-id="' + CSS.escape(active.dataset.id || "") + '"]' :
    active?.matches(".headline") ? '.headline[href="' + CSS.escape(active.getAttribute("href")) + '"]' :
    active?.matches("summary") && active.parentElement.dataset.detail ?
      '[data-detail="' + CSS.escape(active.parentElement.dataset.detail) + '"] > summary' : null;
  return {view:page.dataset.view, top:page.scrollTop, focus, start:active?.selectionStart, end:active?.selectionEnd};
}
function restoreScroll(snapshot) {
  if (snapshot.view !== view) return;
  $("#page").querySelectorAll("[data-scroll-key]").forEach(node => {
    const saved = regionPositions.get(node.dataset.scrollKey);
    if (!saved) return;
    node.scrollTop = saved.top;
    const anchor = [...node.querySelectorAll(".headline")].find(row => row.getAttribute("href") === saved.href);
    if (anchor) node.scrollTop += anchor.getBoundingClientRect().top - node.getBoundingClientRect().top - saved.offset;
  });
  $("#page").scrollTop = snapshot.top;
  if (snapshot.focus) {
    const active = $(snapshot.focus);
    active?.focus({preventScroll:true});
    if (typeof snapshot.start === "number" && active?.setSelectionRange)
      active.setSelectionRange(snapshot.start, snapshot.end);
  }
}
function latestMessages() {
  $("#page").scrollTo({top:$("#page").scrollHeight});
  syncChatScroll();
}
function syncChatScroll() {
  const button = $("#latest-messages"), page = $("#page");
  if (button) button.disabled = page.scrollHeight - page.scrollTop - page.clientHeight < 80;
}
$("#page").addEventListener("scroll", syncChatScroll, {passive:true});
const today = () => new Date().toLocaleDateString("sv-SE");
const relativeDate = (d) =>
  d?.length === 10
    ? d + " · 시간 미정"
    : d
      ? new Date(d).toLocaleString("ko-KR", {
          month: "short",
          day: "numeric",
          hour: "numeric",
          minute: "2-digit",
        })
      : "기한 미정";
const btn = (action, text, cls = "secondary", id = "") =>
  `<button type="button" class="${cls}" data-act="${action}" data-id="${E(id)}">${text}</button>`;
const empty = (s) => `<div class="empty">${E(s)}</div>`;
async function api(op, body = {}, signal) {
  const r = await fetch("/api", {
    method: "POST",
    signal,
    headers: {
      Authorization: "Bearer " + key,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ...body, op }),
  });
  if (r.status === 403) throw Error("시작 메뉴 또는 시스템 트레이에서 비서 창을 다시 열어 주세요.");
  let j;
  try {
    j = await r.json();
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
    throw Error("하루 비서 응답을 읽지 못했습니다. 시작 메뉴 또는 시스템 트레이에서 다시 열어 주세요.");
  }
  if (!r.ok) throw Error(j.error || "요청을 완료하지 못했습니다.");
  return j;
}
function toast(s) {
  $("#toast").textContent = s;
  $("#toast").classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("#toast").classList.remove("visible"), 3900);
}
function errorMsg(e) {
  const target = $("#dialog[open] .feedback");
  if (target) target.textContent = e.message;
  else toast(e.message);
}
function dialog(title, html) {
  const d = $("#dialog");
  d.classList.remove("mail-reader");
  $("#dialog-content").innerHTML =
    `<div class="dlghead"><h2>${E(title)}</h2><button class="iconbtn" data-act="close" aria-label="닫기">${icon("x")}</button></div>${html}<p class="err feedback space" role="status"></p>`;
  if (!d.open) d.showModal();
}
function closeDialog() {
  $("#dialog").close();
}
async function refresh(force = true) {
  const sequence = ++refreshSequence;
  const latest = await api("state", {thread:chatThread, inbox:view === "inbox" ? inboxFilters : undefined});
  if (sequence < appliedSequence) {
    if (force) render();
    return;
  }
  appliedSequence = sequence;
  const chatThreadChanged = Boolean(chatThread && chatThread !== latest.chat_thread);
  chatThread = latest.chat_thread;
  if (chatThreadChanged) lastAction = null;
  const serial = JSON.stringify(latest);
  data = latest;
  if (data.update.state === "pilot") document.title = "하루 비서 시범판 · AI Labor Supporter";
  statusHeader();
  const jump = latest.navigation || {};
  if (lastNavigation !== null && jump.nonce && jump.nonce !== lastNavigation) {
    const dest = new URLSearchParams("page=" + jump.page);
    if (Object.hasOwn(pages, dest.get("page"))) {
      selectedTool = dest.get("tool") || "";
      navigate(dest.get("page"));
    }
  }
  lastNavigation = jump.nonce || "";
  if (!force && view === "settings" && !formDirty && !$("#dialog").open) {
    const folder = document.querySelector('[name="search_folder"]');
    if (folder) folder.value = latest.settings.search_folder || "";
    if ($("#hotkey-status")) $("#hotkey-status").textContent = hotkeyStatus();
  }
  if (force || previousState !== serial) {
    previousState = serial;
    if (
      force || (view === "chat" && chatThreadChanged) ||
      (!working &&
        !formDirty &&
        !$("#dialog").open &&
        !["search", "settings", "chat", "advisory", "archive", "drive"].includes(view))
    )
      render();
  }
  if (!force && view === "home" && !$("#dialog").open && !working) refreshDesk().catch(() => {});
  if (!force && view === "memos" && !working && !$("#dialog").open) await loadMemos();
  if (view === "inbox") maybeInboxBrief();
}
function navigate(id) {
  const changed = id !== view;
  view = id;
  if (changed && id !== "chat") customizeChat = false;
  formDirty = false;
  tab = "전체";
  render();
  $("#page").scrollTo(0, 0);
  if (changed) $("#page").focus({preventScroll:true});
  if (changed && data.settings.motion !== false && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    $("#page").getAnimations().forEach(animation => animation.cancel());
    $("#page").animate([{ opacity: 0.65 }, { opacity: 1 }], { duration: 150, easing: "ease-out" });
  }
  if (id === "advisory") {
    loadAdvice();
    watchAdvice();
  }
  if (id === "memos") loadMemos().catch(errorMsg);
  if (id === "archive") loadArchive().catch(errorMsg);
  if (id === "home") refreshDesk().catch(errorMsg);
  if (id === "changes") loadPersonalHistory().catch(errorMsg);
  if (id === "inbox") refresh(true).catch(errorMsg);
}
function heading(title, actions = "") {
  return `<div class="heading"><div><h1>${E(title)}</h1></div>${actions}</div>`;
}
function taskList(rows, reasons = new Map()) {
  if (!rows.length) return empty("표시할 업무가 없습니다.");
  const day = today();
  return `<div class="list">${rows.map(t => {
    const done = t.status === "done";
    const overdue = !done && t.due && t.due.slice(0, 10) < day;
    const label = [relativeDate(t.due), overdue && "기한 지남", t.status === "waiting" && "회신 대기"];
    const state = overdue ? "overdue" : t.status;
    return `<div class="item task-row" data-task-state="${E(state)}">
      <button class="check ${done ? "done" : ""}" data-act="complete" data-id="${E(t.id)}" aria-label="${done ? "다시 열기" : "완료"}"></button>
      <div class="grow">
        <strong class="${done ? "done-title" : ""}">${E(t.title)}</strong>
        <small class="task-date">${E(label.filter(Boolean).join(" · "))}</small>
        ${reasons.has(t.id) ? `<small class="reason">${E(reasons.get(t.id))}</small>` : ""}
      </div>
      <button class="iconbtn" data-act="edit" data-id="${E(t.id)}" aria-label="일정 수정">${icon("edit")}</button>
    </div>`;
  }).join("")}</div>`;
}
function awaitingNotionPage(s) {
  return s === "Notion" && data.notion?.account && !data.notion.has_saved && !data.connections.Notion;
}
function calendar() {
  const day = today(),
    end = new Date();
  end.setDate(end.getDate() + 6);
  const vals = {
    전체: () => true,
    오늘: (t) => t.due.slice(0, 10) === day,
    "7일": (t) =>
      t.due.slice(0, 10) >= day &&
      t.due.slice(0, 10) <= end.toLocaleDateString("sv-SE"),
    "회신 대기": (t) => t.status === "waiting",
    완료: (t) => t.status === "done",
  };
  return (
    heading("일정·업무", btn("new", icon("plus") + " 일정 추가", "primary")) +
    scheduleSummary() + monthCalendar() +
    '<details class="card space"' + (tab !== "전체" ? " open" : "") + '><summary>업무 목록</summary>' +
    `<div class="tabs">${Object.keys(vals)
      .map((k) => btn("tab", k, k === tab ? "selected" : "", k))
      .join("")}</div>` +
    taskList(data.tasks.filter(vals[tab] || vals["전체"])) + '</details>'
  );
}
function inbox() {
  return (
    heading("수신함", mailConnectionControls()) +
    inboxOverview()
  );
}
function chatLinks(message) {
  const action = message.action;
  if (!action) return "";
  if (action.action === "feature_help") {
    return '<div class="actions chat-links">' + action.links.map(row =>
      row.page === "feedback" ? btn("feedback", "개선 요청 보내기") :
      Object.hasOwn(pages, row.page) ? btn("nav", E(pages[row.page]) + " 열기", "secondary", row.page) : ""
    ).join("") + "</div>";
  }
  if (action.action === "archive_answer") {
    return '<div class="actions chat-links">' + wbtn("archive-read", "자문 기록 열기", action.id) + "</div>";
  }
  if (action.action === "archive_search") {
    return '<div class="chat-links">' + action.records.map((row, i) =>
      wrow((i + 1) + ". " + row.question, [row.client, row.answered_on || row.inquiry_on, archiveStatus(row.status)]
        .filter(Boolean).join(" · "), wbtn("archive-read", "기록 열기", row.id))).join("") +
      '<div class="actions">' + btn("chat-archive", "보관함에서 검색 결과 보기", "secondary", message.id) + "</div></div>";
  }
  if (action.action.startsWith("personal_")) return personalChatLinks(message, action);
  return "";
}
function chat() {
  const memos = new Map(data.memos.map(m => [m.message_id, m]));
  const list = data.messages
    .map(
      (m) =>
        `<div class="msg ${m.role === "user" ? "user" : "assistant"}" aria-label="${m.role === "user" ? "내 메시지" : "하루 비서 답변"}">${E(m.body)}</div>${chatLinks(m)}${memos.has(m.id) ? memoControls(memos.get(m.id)) : ""}`,
    )
    .join("");
  return (
    (list || (chatPending ? "" : '<section class="chat-start">'
      + '<h2>무엇을 도와드릴까요?</h2><div class="actions">'
      + btn("nav", "오늘 할 일 보기", "secondary", "home")
      + btn("personal-start", "내 비서 바꾸기") + '</div></section>')) +
    (chatPending
      ? `<div class="msg user">${E(chatPending)}</div><p class="muted">답변을 작성하고 있습니다…</p>`
      : "") +
    (lastAction
      ? btn(
          "chat-action",
          lastAction.action === "search"
            ? "PC에서 검색 결과 보기"
            : lastAction.action === "drive" ? "Google Drive에서 검색" : "일정 변경 검토",
          "primary",
        )
      : "")
  );
}
function chatHistory() {
  dialog("대화 기록", '<div class="stack"><div class="actions">' + btn("chat-new", "새 대화", "primary")
    + (data.messages.length ? btn("chat-save", "현재 대화 저장") + btn("chat-delete", "현재 대화 삭제", "danger", chatThread) : "")
    + '</div>' + data.chat_threads.map(row => wrow(row.id === "legacy" ? "기존 대화" : row.title || "대화",
      [row.id === chatThread ? "현재 대화" : "", row.updated && relativeDate(row.updated)].filter(Boolean).join(" · "),
      row.id !== chatThread ? btn("chat-open", "열기", "secondary", row.id) : "")).join("") + '</div>');
}
async function switchChat(thread = "") {
  if (chatPending) {
    toast("답변을 받은 뒤 대화를 전환해 주세요.");
    return;
  }
  const result = await api(thread ? "chat.open" : "chat.new", {thread});
  await activateChat(result.thread);
}
async function activateChat(thread) {
  chatThread = thread;
  customizeChat = false;
  if ($("#ask")) $("#ask").value = "";
  chatDraft = "";
  lastAction = null;
  await refresh();
  $("#page").scrollTo(0, 0);
  $("#ask")?.focus({preventScroll:true});
}
function search() {
  return (
    heading("자료 찾기") +
    `<form id="searchform" class="row"><input name="term" required placeholder="파일명 또는 검색어" aria-label="검색어"><button class="primary">검색</button></form><p class="muted small space">${E(data.settings.search_folder || "설정에서 검색 폴더를 지정해 주세요.")}</p>` +
    (searchResults
      ? `<div class="sectionhead"><h2>검색 결과</h2><span class="stat">${searchResults.files.length}</span></div>` +
        (searchResults.files
          .map(
            (f) =>
              `<div class="item"><div class="grow"><strong>${E(f.name)}</strong><small>${E(f.path)}</small>${f.snippet ? `<small>${E(f.snippet)}</small>` : ""}</div>${btn("open-file", "열기", "secondary", f.path)}</div>`,
          )
          .join("") || empty("일치하는 자료가 없습니다.")) +
        (searchResults.limited
          ? empty(
              "검색 범위 제한에 도달했습니다. 더 구체적인 폴더를 선택해 주세요.",
            )
          : "")
      : "")
  );
}
function toolsPage() {
  return (
    heading("내 비서 설정") +
    `<div id="drop" class="drop">${icon("tools")}<h3>Agent 또는 Skill 끌어다 놓기</h3><p class="muted">SKILL.md 폴더, Agent TOML, ZIP 또는 GitHub 링크</p><div class="actions">${btn("pick", "파일 선택")}${btn("pick-folder", "폴더 선택")}${btn("tool-url", "GitHub 링크")}</div><input type="file" id="toolfile" multiple hidden><input type="file" id="toolfolder" webkitdirectory multiple hidden></div><div class="sectionhead"><h2>내 도구</h2><span class="stat">${data.tools.length}</span></div>` +
    (data.tools.length
      ? data.tools
          .map(
            (t) =>
              `<article class="card space"><div class="sectionhead"><h2>${E(t.name)}</h2><span class="pill">${E(t.kind)}</span></div><p class="note">${E(t.analysis)}</p><div class="actions space">${t.enabled ? btn("use-tool", "채팅에서 사용", "primary", t.id) : ""}${btn("tool-options", "사용 범위", "secondary", t.id) + btn("toggle", t.enabled ? "끄기" : "켜기", "secondary", t.id)}${btn("rollback", "이전 버전", "secondary", t.id)}</div></article>`,
          )
          .join("")
      : empty("적용한 도구가 없습니다."))
  );
}
function settings() {
  const s = data.settings;
  const themes = [
    ["codex", "Codex 라이트 · 기본"],
    ["lounge", "하루 라운지"],
    ["cobalt", "코발트 포커스"],
    ["midnight", "미드나이트"],
    ["dark", "Codex 다크"],
    ["desk", "하루 데스크"],
  ];
  const previousTheme = themes.find(([id]) => id === s.workspace_previous_theme)?.[1];
  return (
    heading("내 비서 설정", btn("personal-start", "채팅으로 바꾸기")) +
    `<div class="settings"><section class="card"><h2>비서 화면</h2><form class="stack" id="prefs"><div class="pair"><label>팝업 브라우저<select name="browser">${opts(
      [
        ["edge", "Microsoft Edge"],
        ["chrome", "Google Chrome"],
      ],
      s.browser || "edge",
    )}</select></label><label>테마<select name="theme">${opts(
      themes,
      s.theme || "codex",
    )}</select>${previousTheme && s.workspace_previous_theme !== "codex" ? `<small class="muted">업데이트 전 테마: ${E(previousTheme)}</small>` : ""}</label></div><label>비서 열기 단축키<select name="hotkey">${opts(["Ctrl+Alt+Space", "Ctrl+Alt+H", "Ctrl+Shift+Space", "Ctrl+Shift+H", "off"].map(key => [key, key === "off" ? "사용 안 함" : key]), s.hotkey || "Ctrl+Alt+Space")}</select></label><small class="muted" id="hotkey-status" role="status">${E(hotkeyStatus())}</small><label class="inline"><input type="checkbox" name="motion" ${s.motion !== false ? "checked" : ""}>탭 전환과 화면 효과 사용</label><label class="inline"><input type="checkbox" name="pet_visible" ${s.pet_visible !== false ? "checked" : ""}>바탕화면 곰 비서 표시</label><small class="muted">꺼도 시스템 트레이·시작 메뉴·단축키로 비서를 열 수 있습니다.</small><label>PC 자료 검색 폴더<input name="search_folder" value="${E(s.search_folder || "")}" placeholder="C:\\Documents"></label><label class="inline"><input type="checkbox" name="file_contents" ${s.file_contents ? "checked" : ""}>텍스트 파일 본문도 로컬에서 검색</label><label>메일 요약 엔진<select name="engine">${opts(
      [
        ["Codex", "Codex CLI"],
        ["Claude", "Claude API"],
      ],
      s.engine || "Codex",
    )}</select></label><div class="actions"><button class="primary">저장</button>${btn("choose-folder", "폴더 찾아보기")}${btn("popup", "전용 창 열기")}</div></form></section></div>` + homeControls()
  );
}
function accountSettings() {
  return heading("내 비서 설정") + `<div class="settings">
<section class="card"><h2>계정과 연동</h2>${accountRows()}<div class="item"><div class="grow"><strong>Codex CLI</strong><small id="settings-auth">${authLabels[authState()]}</small></div>${btn(data.codex ? "codex-login" : "install-codex", data.codex ? "Codex 로그인" : "Codex 설치")}</div><details class="space"><summary>고급 연동</summary><div class="item"><div class="grow"><strong>Claude 메일 요약</strong><small>${data.connections.Claude ? "키 저장됨" : "선택 사항"}</small></div>${btn("connect", "연결 설정", "secondary", "Claude")}</div></details></section>
<section class="card stack"><h2>버전·데이터 관리</h2><p>${E(data.display_version)} · ${data.update.state === "pilot" ? "시범판" : "정식판"}</p><p class="muted">업데이트 빌드 ${E(data.version)}</p><p class="muted">${E(data.update.message || "GitHub에서 서명을 확인한 정식 업데이트를 자동으로 적용합니다.")}</p><div class="actions">${data.update.state !== "pilot" ? btn("update", "업데이트 확인") : ""}${btn("backup", "암호화 백업")}${btn("restore-guide", "백업에서 복원")}</div><details><summary>다시 여는 방법과 데이터 보관</summary><p>Windows 시작 메뉴에서 ‘하루 비서${data.update.state === "pilot" ? " 시범판" : ""}’를 검색하거나, 시스템 트레이의 하루 비서 아이콘 또는 설정된 단축키를 사용하세요.</p><p class="muted">일정과 메모는 이 Windows 계정의 PC에 저장됩니다. 여러 사람이 한 PC를 쓸 때는 각자의 Windows 계정에서 이용하세요.</p></details></section></div>`
  ;
}
function feedbackDialog(draft) {
  const kinds = ["오류", "사용성 개선", "기능 제안"].map(value => [value, value]);
  dialog("VOC 입력", `<form id="feedback-form" class="stack">
    ${wselect("유형", "kind", kinds, draft.kind || "오류")}
    ${wfield("제목", "title", draft.title, "text", 'required maxlength="120"')}
    ${wtext("발생한 상황이나 개선할 점", "details", draft.details, 2400, true)}
    ${wtext("기대하는 동작 · 선택", "expected", draft.expected, 600)}
    <div class="actions"><button type="submit" class="primary" value="preview">접수 내용 확인</button>
    <button type="submit" class="secondary" value="draft" formnovalidate>PC에 임시 저장</button></div></form>`);
}
function feedbackPreview({form: draft, request_id, configured}) {
  const version = data.display_version + " · 빌드 " + data.version + (data.update.state === "pilot" ? " 시범판" : "");
  feedbackPrepared = `하루 비서 ${version}\n유형: ${draft.kind}\n제목: ${draft.title}\n\n발생한 상황이나 개선할 점\n${draft.details}`
    + (draft.expected ? "\n\n기대하는 동작\n" + draft.expected : "");
  dialog("VOC 접수 내용 확인", `<div class="stack"><p>${configured
    ? "제출하면 아래 내용과 앱 버전·브라우저 종류가 관리자 접수함으로 전달됩니다. 고객사명, 로그인 정보, 자문 원문은 가려 주세요."
    : "관리자 접수처 연결을 기다리고 있습니다. 작성 내용은 이 PC에 임시 저장했습니다."}</p>
    <pre class="ad-preview" tabindex="0">${E(feedbackPrepared)}</pre>
    <div class="actions">${configured ? btn("feedback-submit", "제출", "primary", request_id) : ""}
    ${btn("feedback-copy", "작성 내용 복사")}${btn("feedback", "돌아가 수정")}</div></div>`);
}
function opts(pairs, v) {
  return pairs
    .map(
      ([k, s]) =>
        `<option value="${E(k)}" ${k === v ? "selected" : ""}>${E(s)}</option>`,
    )
    .join("");
}
function render() {
  if (!data) return;
  const snapshot = scrollSnapshot();
  document.documentElement.dataset.theme = data.settings.theme || "codex";
  document.documentElement.dataset.motion = String(data.settings.motion !== false);
  const section = activeSection();
  const railButton = k => {
      const name = navGroups[k]?.name || pages[k];
      return `<button title="${E(name)}" aria-label="${E(name)}" aria-current="${k === section ? "page" : "false"}" class="${k === section ? "active" : ""}" data-act="nav" data-id="${k}">${icon(k)}<span class="nav-label">${E(name)}</span><span class="nav-short" aria-hidden="true">${railShort[k]}</span></button>`;
  };
  const rail = '<div class="rail-brand"><img src="/icon.svg" width="26" height="26" alt=""><strong>하루 비서</strong></div>'
    + '<div class="rail-links">' + railPages.filter(k => k !== "settings").map(railButton).join("") + '</div>'
    + '<div class="rail-footer">' + railButton("settings")
    + '<button title="개선 요청 보내기" aria-label="개선 요청 보내기" data-act="feedback" data-id="">'
    + icon("feedback") + '<span class="nav-label">개선 요청</span><span class="nav-short" aria-hidden="true">개선 요청</span></button></div>';
  if ($("#rail").innerHTML !== rail) $("#rail").innerHTML = rail;
  $("#local").textContent = "내 PC  ·  " + data.display_version;
  const chatHeader = $("#chat-header");
  chatHeader.hidden = view !== "chat";
  chatHeader.innerHTML = view === "chat" ? heading("비서와 대화", '<div class="actions">' +
    btn("chat-history", "대화 기록") + btn("chat-new", icon("plus") + " 새 대화", "primary") + "</div>") : "";
  $("#page").dataset.view = view;
  const content = {
    home: dashboardHome,
    calendar,
    advisory: advicePage,
    inbox,
    chat,
    search,
    tools: toolsPage,
    settings,
    rules: () => heading("내 비서 설정") + deskSettings(),
    changes: personalHistoryPage,
    accounts: () => accountSettings() + workspaceSettings(),
    archive: archivePage,
    memos: memoPage,
    drive: drivePage,
  }[view]();
  const group = navGroups[section];
  const tabs = group ? '<nav class="section-tabs" aria-label="' + E(group.name) + ' 메뉴">'
    + Object.entries(group.tabs).map(([id, label]) => `<button type="button" data-act="section" data-id="${id}" aria-current="${id === view ? "page" : "false"}">${E(label)}</button>`).join("")
    + '</nav>' : "";
  $("#page").innerHTML = '<div class="page-content">' + content + '</div>';
  if (tabs) {
    const title = $("#page .heading");
    if (title) title.insertAdjacentHTML("afterend", tabs);
    else $("#page .page-content").insertAdjacentHTML("afterbegin", tabs);
  }
  const input = $("#ask");
  if (input) chatDraft = input.value;
  const composer = ["home", "chat"].includes(view) ? chatComposer(chatDraft) : "";
  $("#composer").innerHTML = composer;
  $("#composer").hidden = !composer;
  bindDrop();
  restoreScroll(snapshot);
  syncChatScroll();
}
function chatComposer(draft) {
  const tools = data.tools.filter(row => row.enabled);
  return `<form id="askform" class="chat-composer"><div class="composer"><span>${icon("chat")}</span>
    <textarea id="ask" rows="1" aria-label="메시지" placeholder="${customizeChat ? "어떤 설정을 바꿀까요?" : "비서에게 물어보세요"}" data-enter-submit>${E(draft)}</textarea>
    <button class="send" aria-label="보내기" type="submit" ${chatPending ? "disabled" : ""}>↑</button></div>
    ${view === "chat" && (tools.length || customizeChat || data.messages.length || chatPending) ? `<div class="chat-composer-options">
      <button id="latest-messages" class="iconbtn jump-latest" type="button" data-act="latest-messages" data-id="">↓ 최신 메시지</button>
      ${customizeChat ? btn("personal-cancel", "맞춤 설정 모드 끄기", "iconbtn") : data.messages.length ? btn("personal-start", "내 비서 바꾸기", "iconbtn") : ""}
      ${tools.length && !customizeChat ? `<label class="inline">도구<select id="chat-tool">${opts([["","기본 비서"], ...tools.map(row=>[row.id,row.name])], selectedTool)}</select></label>` : ""}
      </div>` : ""}</form>`;
}
function taskDialog(t = {}) {
  dialog(
    t.id ? "업무 수정" : "일정 추가",
    `<form id="taskform" class="stack"><input type="hidden" name="id" value="${E(t.id || "")}"><input type="hidden" name="source" value="${E(t.source || "")}"><label>업무 제목<input name="title" maxlength="240" required autofocus value="${E(t.title || "")}"></label><div class="pair"><label>기한<input type="${(t.due || "").length === 10 ? "date" : "datetime-local"}" name="due" value="${E((t.due || "").slice(0, 16))}"></label><label>다음 알림<input type="datetime-local" name="remind" value="${E((t.remind || "").slice(0, 16))}"></label></div><label class="inline"><input type="checkbox" id="dayonly" ${(t.due || "").length === 10 ? "checked" : ""}>기한의 시간 미정</label><label>상태<select name="status">${opts(
      [
        ["open", "진행 중"],
        ["waiting", "회신 대기"],
        ["done", "완료"],
      ],
      t.status || "open",
    )}</select></label><label>메모<textarea rows="3" name="note">${E(t.note || "")}</textarea></label><div class="actions"><button class="primary">저장</button>${t.id ? btn("snooze", "1시간 미루기", "secondary", t.id) + btn("ask-delete", "삭제", "danger", t.id) : ""}</div></form>`,
  );
  mobileTaskLabel(t);
}
function mobileTaskLabel(t) {
  if (t.id && t.status !== "done") $("#taskform .actions").insertAdjacentHTML("beforeend",
    btn("desk-focus", "검토 시간 추천", "secondary", t.id));
  if (data.calendar?.settings?.deadlines || data.mobile_labels?.[t.id]) {
    $("#taskform .actions").insertAdjacentHTML("beforebegin", wfield(
      "휴대전화 마감 알림 표시 제목 · 선택", "mobile_label",
      data.mobile_labels?.[t.id], "text", 'maxlength="160"'));
  }
}
const providerHelp = {
  Gmail: [
    "Google 앱 비밀번호 발급",
    "https://myaccount.google.com/apppasswords",
    ["Google 계정에서 2단계 인증을 켭니다.", "‘하루 비서’용 16자리 앱 비밀번호를 만듭니다."],
  ],
  네이버: [
    "네이버 IMAP 및 앱 비밀번호 안내",
    "https://help.naver.com/service/30029/contents/21344?lang=ko",
    ["네이버 메일 → 환경설정 → POP3/IMAP 설정에서 IMAP을 켭니다.", "네이버ID → 보안설정 → 2단계 인증에서 애플리케이션 비밀번호를 만듭니다."],
  ],
  다음: [
    "다음 앱 비밀번호 발급 안내",
    "https://cs.daum.net/notice/636",
    ["다음 메일 → 환경설정에서 IMAP을 켭니다.", "다음 회원 → 마이페이지의 계정 보안에서 앱 비밀번호를 만듭니다."],
  ],
};
const credFields = {
  Gmail: [
    ["gmail_user", "Gmail 전체 주소"],
    ["gmail_password", "Google 앱 비밀번호 (16자리)"],
  ],
  네이버: [
    ["naver_user", "네이버 메일 주소 또는 아이디"],
    ["naver_password", "네이버 애플리케이션 비밀번호"],
  ],
  다음: [
    ["daum_user", "다음 메일 주소 또는 아이디"],
    ["daum_password", "다음 앱 비밀번호"],
  ],
  Claude: [
    ["claude_key", "Anthropic API 키"],
    ["claude_model", "사용 가능한 모델 ID"],
  ],
};
function notionManualFields() {
  return `<label>Notion 페이지 링크 또는 데이터 소스 ID<input required name="notion_id" autocomplete="off" spellcheck="false" placeholder="업무 페이지의 ••• → 링크 복사"></label>
    <label>대상 종류<select name="notion_type"><option value="page">페이지</option><option value="data_source">데이터 소스 ID</option></select></label>
    <div class="actions"><button type="submit" class="primary">링크 확인하고 가져오기</button></div>`;
}
function notionDialog(account = data.notion?.account, replace = false) {
  if (!account || replace) {
    const reuse = !replace && data.notion?.has_saved;
    dialog(
      "Notion 계정 연결",
      `<form id="notion-auth" class="stack">
      <ol class="connection-steps"><li>Notion 연결 관리에서 콘텐츠 읽기 권한이 있는 내부 연결을 만들고 API 토큰을 복사합니다.</li><li>아래에 토큰을 입력해 계정을 인증합니다.</li><li>가져올 업무 페이지에서 이 연결에 접근을 허용합니다.</li></ol>
      <label>Notion API 토큰<input type="password" name="token" autocomplete="off" spellcheck="false" ${reuse ? 'placeholder="저장된 토큰 사용"' : "required"}></label>
      <div class="actions"><button type="submit" class="primary">토큰 확인하고 연결</button>
      <a href="https://www.notion.so/my-integrations" target="_blank" rel="noreferrer">Notion 연결 관리 ↗</a></div></form>`,
    );
    return;
  }
  dialog(
    "Notion 페이지 연결",
    `<form id="notion-source" class="stack"><input type="hidden" name="notion_ref" value="${E(account.ref)}">
    <div><strong>계정 인증됨 · ${E(account.name)}</strong><p class="muted small">${account.workspace ? "워크스페이스 · " + E(account.workspace) : "Notion이 워크스페이스 이름을 제공하지 않았습니다."}</p></div>
    <div id="notion-target" class="stack"><div id="notion-filter" hidden><label>페이지 제목으로 검색<input type="search" id="notion-query" autocomplete="off" maxlength="180"></label></div>
    <div class="actions">${btn("notion-discover", "공유 페이지 다시 조회")}</div>
    <div id="notion-results" class="stack" aria-live="polite"></div></div>
    <div class="actions">${btn("notion-change-account", "토큰 변경")}${btn("close", "닫기")}</div></form>`,
  );
  document.querySelector('[data-act="notion-discover"]').click();
}
async function findNotionPages() {
  const form = $("#notion-source"),
    result = $("#notion-results");
  const query = $("#notion-query").value.trim();
  $("#dialog .feedback").textContent = "";
  result.textContent = "공유된 페이지를 찾고 있습니다…";
  let response;
  try {
    response = await api("notion.pages", {
      ref: form.elements.notion_ref.value,
      query,
    });
  } catch (err) {
    if (result.isConnected)
      result.innerHTML = `<p class="err">${E(err.message)}</p>${btn("notion-manual", "페이지 링크로 확인")}`;
    return;
  }
  if (!result.isConnected) return;
  const { pages, more } = response;
  $("#notion-filter").hidden = !(more || query);
  if (!pages.length && !query) {
    result.innerHTML = `<p><strong>인증 완료 · 공유된 페이지 0개</strong></p>
      <details><summary>페이지 공유 방법 보기</summary><p>Notion에서 가져올 업무 페이지를 열고 우측 위 <strong>••• → 연결 → 연결 추가</strong>에서 위에 표시된 연결을 선택하세요. 그다음 공유 페이지를 다시 조회하세요.</p></details>
      <p>이미 공유했다면 업무 페이지 링크로 바로 확인할 수 있습니다.</p>${notionManualFields()}`;
    return;
  }
  const list = pages.length
    ? `<label>공유된 페이지<select required name="notion_id" id="notion-select"><option value="">가져올 페이지를 선택하세요</option>${pages.map((p) => `<option value="${E(p.id)}" data-kind="${E(p.type)}">${E(p.title)} · ${p.type === "page" ? "페이지" : "데이터 소스"}</option>`).join("")}</select></label><div class="actions"><button type="submit" class="primary">선택한 자료 가져오기</button></div>`
    : "<p>제목과 일치하는 페이지가 없습니다. 다른 제목으로 다시 조회해 주세요.</p>";
  result.innerHTML = list + btn("notion-manual", "페이지 링크로 확인");
}
function connect(service, oauth = false) {
  if (service === "Notion") return notionDialog();
  const help = providerHelp[service];
  const fields = oauth
    ? [
        ["client_id", "데스크톱 클라이언트 ID"],
        ["client_secret", "클라이언트 보안 비밀"],
      ]
    : credFields[service];
  const guide =
    help && !oauth
      ? `<ol class="connection-steps">${[...help[2], "메일 주소와 발급한 비밀번호를 입력해 테스트로 가져옵니다."].map(s => `<li>${E(s)}</li>`).join("")}</ol><a href="${E(help[1])}" rel="noreferrer" target="_blank">${E(help[0])} ↗</a>`
      : "";
  const inputs = fields
    .map(
      ([key, label]) =>
        `<label>${E(label)}<input name="${key}" type="${/key|password|secret/.test(key) ? "password" : key === "gmail_user" ? "email" : "text"}" autocomplete="off" spellcheck="false" ${key === "client_secret" ? "" : "required"}></label>`,
    )
    .join("");
  const alternatives =
    service === "Gmail"
      ? btn(
          oauth ? "gmail-imap" : "gmail-oauth",
          oauth ? "앱 비밀번호로 연결" : "고급 · 등록된 OAuth 앱 사용",
          "secondary",
        )
      : "";
  dialog(
    service + " 연결",
    `${!oauth && service === "Gmail" && data.gmail_managed ? `<div class="space">${btn("gmail-managed", "Google 계정으로 연결", "primary")}</div><details class="space"><summary>앱 비밀번호 등 다른 방법</summary>` : ""}
    <form id="credform" class="stack space"><input type="hidden" name="service" value="${E(service)}"><input type="hidden" name="method" value="${oauth ? "oauth" : "direct"}">${oauth ? '<p>관리자가 발급한 데스크톱 앱 등록 정보를 입력합니다.</p>' : guide}${inputs}<p class="muted small">이 PC에 인증 정보를 암호화해 저장합니다.</p><div class="actions"><button class="primary">${oauth ? "Google 로그인 준비" : service === "Claude" ? "저장" : "테스트로 가져오기"}</button>${alternatives}</div></form>
    ${!oauth && service === "Gmail" && data.gmail_managed ? "</details>" : ""}`,
  );
}
function gmailApproval({url, flow}) {
  dialog("Google에서 Gmail 읽기 승인", `<div id="gmail-approval" class="stack"><p>Google에서 계정을 선택하고 메일 읽기를 승인하세요. 첫 가져오기가 끝나면 이 화면에서 결과를 확인할 수 있습니다.</p><a class="primary" href="${E(url)}" target="_blank" rel="noreferrer">Google 계정으로 연결 ↗</a>${btn("gmail-refresh", "연결 상태 다시 확인", "secondary", flow)}</div>`);
}
function toolAnalysis(item) {
  staged = item;
  dialog(
    "도구 분석",
    `<p class="pill">${E(item.kind)}</p><h3 class="space">${E(item.name)}</h3><p class="note">${E(item.analysis)}</p><p class="muted small space">${item.ai_reviewed ? "Codex 분석 완료" : "파일 구조 분석 완료"} · ${E(item.origin)}</p>${item.blocked.length ? `<p class="err">외부 실행 구성 요소: ${E(item.blocked.join(", "))}</p>` : `<p class="small space">채팅에서 사용합니다. 외부 프로그램을 실행하지 않습니다.</p><div class="actions space">${btn("tool-apply", "비서에 적용", "primary")}${btn("tool-preview", "예시로 체험")}</div>`}<p id="preview" class="note space"></p>`,
  );
}
async function analyze(files, url = "") {
  dialog(
    "도구 가져오기",
    '<p class="muted">정의 파일을 확인하고 있습니다…</p>',
  );
  const item = await api("tool.analyze", { files, url, ai: false });
  if (!data.codex) {
    toolAnalysis(item);
    return;
  }
  dialog(
    "도구 AI 분석",
    '<p class="muted">Codex가 용도와 필요한 자료를 분석하고 있습니다…</p>',
  );
  try {
    const reviewed = await api("tool.review", { token: item.token });
    if ($("#dialog").open) toolAnalysis(reviewed);
  } catch (e) {
    if ($("#dialog").open) {
      toolAnalysis(item);
      errorMsg(e);
    }
  }
}
async function importFiles(files) {
  if (files.length > 120 || files.reduce((n, f) => n + f.size, 0) > 750000)
    throw Error("750KB 이하의 도구 하나를 선택해 주세요.");
  const entries = await Promise.all(
    files.map(async (f) => {
      const bytes = new Uint8Array(await f.arrayBuffer());
      let raw = "";
      for (const byte of bytes) raw += String.fromCharCode(byte);
      return {
        name: f.packagePath || f.webkitRelativePath || f.name,
        data: btoa(raw),
      };
    }),
  );
  await analyze(entries);
}
async function folderFiles(entry) {
  if (entry.isFile) {
    const f = await new Promise((ok, no) => entry.file(ok, no));
    f.packagePath = entry.fullPath.replace(/^\/+/, "");
    return [f];
  }
  const read = entry.createReader();
  let all = [];
  while (true) {
    const chunk = await new Promise((ok, no) => read.readEntries(ok, no));
    if (!chunk.length) break;
    all.push(...chunk);
    if (all.length > 120) throw Error("하나의 도구 폴더를 지정하세요.");
  }
  return (await Promise.all(all.map(folderFiles))).flat();
}
function bindDrop() {
  const z = $("#drop");
  if (!z) return;
  z.ondragover = (e) => {
    e.preventDefault();
    z.classList.add("over");
  };
  z.ondragleave = () => z.classList.remove("over");
  z.ondrop = async (e) => {
    e.preventDefault();
    z.classList.remove("over");
    try {
      const url =
        e.dataTransfer.getData("text/uri-list") ||
        e.dataTransfer.getData("text/plain");
      if (url.startsWith("https://github.com/"))
        return await analyze([], url.trim());
      const entries = [...e.dataTransfer.items]
        .map((i) => i.webkitGetAsEntry?.())
        .filter(Boolean);
      const files = entries.length
        ? (await Promise.all(entries.map(folderFiles))).flat()
        : [...e.dataTransfer.files];
      await importFiles(files);
    } catch (err) {
      errorMsg(err);
    }
  };
}
async function showItem(id) {
  const r = await api("item.get", { id });
  const briefItem = data.inbox_workspace?.brief.groups.flatMap(group => group.items).find(item => item.id === id);
  const summaryText = r.summary || briefItem?.summary;
  const originLabel = r.provider === "Notion" ? "Notion 원문 열기" :
    r.provider === "Gmail" && (r.origin || "").includes("#all/") ? "Gmail 원문 열기" : r.provider + " 메일함 열기";
  const origin =
    /^https:\/\/(mail\.google\.com|mail\.naver\.com|mail\.daum\.net|(?:www\.)?notion\.so)\//.test(
      r.origin || "",
    )
      ? `<a class="secondary mail-original-link" href="${E(r.origin)}" target="_blank" rel="noopener noreferrer">${E(originLabel)} ↗</a>`
      : "";
  const {title, due} = mailSuggestion(r);
  const body = `<section class="mail-reader-original"><h3>가져온 원문 본문</h3><div class="mail-body" tabindex="0" aria-label="메일 원문 본문">${E(r.body || "가져온 본문이 없습니다.")}</div></section>`;
  dialog(
    r.title || "자료",
    `<div class="mail-reader-meta"><span class="mailbox-tag" data-provider="${E(r.provider)}">${E(r.provider)}</span><small>${E(relativeDate(r.updated))}</small></div>
    <div class="actions mail-reader-actions">${origin}${btn("summarize", r.summary ? "AI 다시 요약" : "AI 요약", "secondary", id)}${btn("item-task", "업무로 등록", "secondary", id)}${r.provider !== "Notion" ? btn("desk-track", "회신 추적", "secondary", id) : ""}</div>
    ${summaryText ? `<section class="mail-reader-summary"><h3>AI 요약</h3><p class="note">${E(summaryText)}</p>${!r.summary && briefItem?.action ? `<p class="muted small">할 일 · ${E(briefItem.action)}</p>` : ""}${!r.summary && briefItem?.quote ? `<p class="muted small">근거 · ${E(briefItem.quote)}</p>` : ""}</section>` : ""}
    ${title ? `<p class="note muted">일정·업무 제안 · ${E([title, due && relativeDate(due)].filter(Boolean).join(" · "))}</p>` : ""}
    ${body}`,
  );
  $("#dialog").classList.add("mail-reader");
}
function localISO(d) {
  return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}
document.addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-act]");
  if (!b) return;
  const a = b.dataset.act,
    id = b.dataset.id,
    t = data?.tasks.find((x) => x.id === id);
  b.disabled = true;
  try {
    if (a.startsWith("personal-")) await personalAction(a.slice(9), id);
    else if (a.startsWith("desk-")) await deskAction(a.slice(5), id, b);
    else if (a.startsWith("ws-")) await workspaceAction(a.slice(3), id);
    else if (a === "chat-new" || a === "chat-open") {
      if (chatPending) return toast("답변을 받은 뒤 대화를 전환해 주세요.");
      closeDialog();
      await switchChat(a === "chat-open" ? id : "");
    }
    else if (a === "chat-history") chatHistory();
    else if (a === "chat-save") {
      dialog("대화 저장", `<p>현재 대화의 질문과 답변 전체를 이 PC에 Markdown 파일로 저장합니다.</p>
        <div class="actions space">${btn("chat-download", "Markdown 다운로드", "primary", chatThread)}</div>`);
    } else if (a === "chat-download") {
      const file = await api("chat.export", {thread:id});
      blobDownload(file.filename, file.content, file.mime);
      closeDialog();
      toast("대화를 Markdown으로 저장했습니다.");
    } else if (a === "chat-delete") {
      if (chatPending) return toast("답변을 받은 뒤 대화를 삭제해 주세요.");
      dialog("이 대화를 삭제할까요?", `<p>선택한 대화의 질문과 답변을 이 PC의 대화 기록에서 삭제합니다.</p>
        <p class="muted">따로 저장한 메모, Markdown 파일, 기존 백업에는 해당 내용이 남을 수 있습니다.</p>
        <div class="actions space">${btn("close", "취소")}${btn("chat-delete-confirm", "대화 삭제", "danger", id)}</div>`);
    } else if (a === "chat-delete-confirm") {
      const result = await api("chat.delete", {thread:id, confirmed:true});
      sessionStorage.removeItem("chat-retry");
      closeDialog();
      await activateChat(result.thread);
      toast("선택한 대화를 삭제했습니다.");
    }
    else if (a === "chat-advice") await adviceFromChat();
    else if (a.startsWith("adv-")) await adviceAction(a.slice(4), id);
    else if (a === "nav" || a === "section") {
      if (a === "section" && id === "advisory" && !working) adviceCase = null;
      navigate(id);
      if (ev.detail === 0) $((a === "nav" ? "#rail" : ".section-tabs") + ' [aria-current="page"]')?.focus();
    }
    else if (a === "close") closeDialog();
    else if (a === "account-overview") accountOverview();
    else if (a === "feedback") feedbackDialog(await api("feedback.draft"));
    else if (a === "feedback-submit") {
      const r = await api("feedback.submit", {request_id: id, confirmed: true});
      dialog("VOC 접수 완료", `<p>관리자 접수함에 전달했습니다.</p><p>접수번호 <code>${E(r.receipt)}</code></p>
        <div class="actions">${btn("close", "확인", "primary")}</div>`);
    }
    else if (a === "feedback-copy") {
      await navigator.clipboard.writeText(feedbackPrepared);
      toast("VOC 작성 내용을 복사했습니다.");
    }
    else if (a === "demo") exampleDemo();
    else if (a === "demo-new") taskDialog();
    else if (a === "restore-guide") restoreGuide();
    else if (a === "onboarding-done") {
      await api("onboarding.done");
      await refresh();
    } else if (a === "disconnect") {
      dialog("계정 연결 해제", `<p>${E(id)}에서 새 자료를 가져오지 않고 이 PC에 저장된 인증 정보를 지웁니다. 이미 가져온 자료는 계속 볼 수 있습니다.</p><div class="actions space">${btn("disconnect-confirm", "연결 해제", "danger", id)}${btn("account-overview", "돌아가기")}</div>`);
    } else if (a === "disconnect-confirm") {
      await api("connection.disconnect", {service:id});
      await refresh();
      accountOverview();
      toast(id + " 연결을 해제했습니다.");
    } else if (a === "gmail-managed") {
      const r = await api("connection.save", {service:"Gmail", method:"managed"});
      gmailApproval(r);
    } else if (a === "gmail-refresh") {
      const result = await api("connection.gmail_progress", {flow:id});
      if (result.status === "connected") {
        await refresh();
        accountOverview();
        toast("Gmail 연결 완료 · 메일 " + result.count + "건을 가져왔습니다.");
      } else if (result.status === "failed") {
        $("#dialog .feedback").textContent = result.message;
        if (!$("#gmail-approval [data-act=connect]"))
          $("#gmail-approval").insertAdjacentHTML("beforeend", btn("connect", "Gmail 연결 다시 시작", "secondary", "Gmail"));
      } else {
        $("#dialog .feedback").textContent = "Google 창에서 권한 승인을 마친 뒤 다시 확인해 주세요.";
      }
    }
    else if (a === "latest-messages") latestMessages();
    else if (a === "news-tab") {
      if (!["official", "press"].includes(id)) return;
      activeNewsTab = id;
      render();
    }
    else if (a === "codex.check" || a === "news.refresh") {
      await api(a);
      await refresh();
    } else if (a === "memo-list") {
      await refresh(false);
      memoList();
    }
    else if (a === "memo-edit") {
      await workspaceAction("memo-edit", id);
    } else if (a === "memo-delete") {
      const inList = Boolean($("#dialog[open] #memo-list"));
      await api("memo.delete", { id });
      await refresh();
      if (inList) memoList();
      toast("메모를 취소했습니다.");
    }
    else if (["settings", "calendar"].includes(a)) navigate(a);
    else if (a === "new") taskDialog();
    else if (a === "edit") taskDialog(t);
    else if (a === "tab") {
      tab = id;
      render();
      document.querySelector('[data-act="tab"].selected')?.closest("details")?.setAttribute("open", "");
    } else if (a === "complete") {
      await api("task.save", {
        ...t,
        status: t.status === "done" ? "open" : "done",
      });
      await refresh();
    } else if (a === "snooze") {
      await api("task.save", {
        ...t,
        remind: localISO(new Date(Date.now() + 3600000)),
      });
      closeDialog();
      await refresh();
      toast("1시간 뒤 다시 알려드립니다.");
    } else if (a === "ask-delete")
      dialog(
        "업무 삭제",
        `<p>‘${E(t.title)}’ 일정을 삭제할까요?</p><div class="actions space">${btn("delete", "삭제", "danger", id)}${btn("close", "취소")}</div>`,
      );
    else if (a === "delete") {
      await api("task.delete", { id });
      closeDialog();
      await refresh();
    } else if (a === "connect") connect(id);
    else if (a === "gmail-oauth" || a === "gmail-imap")
      connect("Gmail", a === "gmail-oauth");
    else if (a === "notion-discover") await findNotionPages();
    else if (a === "notion-change-account") notionDialog(null, true);
    else if (a === "notion-picker") notionDialog();
    else if (a === "notion-manual") {
      $("#notion-target").innerHTML =
        notionManualFields() + btn("notion-picker", "공유 페이지 목록으로");
      $("#dialog .feedback").textContent = "";
    } else if (a === "sync") {
      toast("자료를 가져오고 있습니다.");
      let x;
      try {
        x = await api("connection.sync", { service: id });
      } finally {
        await refresh();
        if ($("#dialog[open] #account-overview")) accountOverview();
      }
      toast(x.count + "건을 확인했습니다.");
    } else if (a === "inbox-provider") {
      await changeInboxFilter({provider:id, page:1});
    } else if (a === "inbox-page") {
      await changeInboxFilter({page:Number(id)});
    } else if (a === "inbox-clear") {
      inboxDraft = "";
      await changeInboxFilter({query:"", page:1});
    } else if (a === "inbox-brief") {
      await requestInboxBrief(true);
    } else if (a === "inbox-auto") {
      await api("settings", {inbox_auto_brief:id === "on"});
      await refresh(true);
    } else if (a === "item") await showItem(id);
    else if (a === "summarize") {
      b.textContent = "요약 중…";
      await api("item.summary", { id });
      await refresh();
      await showItem(id);
    } else if (a === "item-task") {
      const x = await api("item.get", { id });
      const s = mailSuggestion(x);
      const old = data.tasks.find((t) => t.source === id) || {};
      taskDialog({
        ...old,
        title: s.title || old.title || x.title,
        due: s.due || old.due,
        source: id,
        note: x.summary || old.note || "",
      });
    } else if (a === "open-file") await api("file.open", { path: id });
    else if (a === "pick") $("#toolfile").click();
    else if (a === "pick-folder") $("#toolfolder").click();
    else if (a === "tool-url")
      dialog(
        "GitHub에서 가져오기",
        '<form class="stack" id="urlform"><label>공개 파일 또는 도구 폴더 URL<input type="url" required name="url" autofocus></label><button class="primary">분석</button></form>',
      );
    else if (a === "tool-preview") {
      const r = await api("tool.preview", { token: staged.token });
      $("#preview").textContent = r.answer;
    } else if (a === "tool-apply") {
      await api("tool.apply", { token: staged.token });
      closeDialog();
      await refresh();
      toast("도구를 적용했습니다.");
    } else if (a === "tool-options") {
      const tool = data.tools.find((v) => v.id === id);
      dialog(
        "도구 사용 범위",
        `<form id="toolopts" class="stack"><input type="hidden" name="id" value="${E(id)}"><strong>${E(tool.name)}</strong><label class="inline"><input type="checkbox" name="pet" ${tool.pet ? "checked" : ""}>펫 메뉴에 바로가기 추가</label><label class="inline"><input type="checkbox" name="scheduled" ${tool.scheduled ? "checked" : ""}>일정 시작 15분 전 준비 자료 작성</label><label class="inline"><input type="checkbox" name="inbox" ${tool.inbox ? "checked" : ""}>최근 메일·Notion 요약 8건까지 AI에 전달</label><button class="primary">저장</button></form>`,
      );
    } else if (a === "use-tool") {
      selectedTool = id;
      navigate("chat");
      $("#ask").focus();
    } else if (a === "toggle") {
      await api("tool.toggle", {
        id,
        enabled: !data.tools.find((t) => t.id === id).enabled,
      });
      await refresh();
    } else if (a === "rollback") {
      await api("tool.rollback", { id });
      await refresh();
    } else if (a === "chat-archive") {
      const action = data.messages.find(message => String(message.id) === id)?.action;
      if (action?.action !== "archive_search") return;
      archiveFilters = action.filters;
      navigate("archive");
    } else if (a === "chat-action") {
      const v = lastAction;
      if (!v) return;
      if (v.action === "calendar") return calendarProposal(v.items, v.request_id);
      if (v.action === "drive") {
        driveQuery = v.query;
        driveBrief = v.brief;
        driveResult = data.google.drive ? await api("drive.search", {query:v.query}) : null;
        navigate("drive");
        return;
      }
      lastAction = null;
      if (v.action === "search") {
        searchResults = await api("search", { q: v.query });
        navigate("search");
        $("#searchform input").value = v.query;
        return;
      }
      const orig = data.tasks.find((t) => t.id === v.id);
      if (v.action === "delete" && orig) {
        dialog(
          "일정 삭제 검토",
          `<p>${E(orig.title)}</p>${btn("delete", "삭제", "danger", v.id)}`,
        );
      } else if (v.action === "update" && !orig) {
        toast("변경할 일정을 찾지 못했습니다.");
      } else
        taskDialog({
          ...orig,
          title: v.title || orig?.title || "",
          due: v.due || orig?.due || "",
        });
    } else if (a === "update") {
      const x = await api("update.check");
      await refresh();
      toast(x.message || "확인 완료");
    } else if (a === "popup") {
      const browser = $("#prefs [name=browser]").value;
      await api("settings", {browser});
      await api("desktop", {action: "popup", page: "settings"});
      toast(browser === "chrome" ? "Chrome에서 비서 창을 열고 있습니다." : "Edge에서 비서 창을 열고 있습니다.");
    } else if (
      [
        "choose-folder",
        "backup",
        "restore",
        "codex-login",
        "install-codex",
      ].includes(a)
    ) {
      await api("desktop", { action: a });
      if (a === "restore") closeDialog();
      toast("데스크톱 비서에 요청했습니다.");
    }
  } catch (e) {
    errorMsg(e);
  } finally {
    b.disabled = false;
  }
});
document.addEventListener("change", async (e) => {
  if (e.target.id === "dayonly") {
    const field = document.querySelector("#taskform [name=due]"),
      old = field.value;
    field.type = e.target.checked ? "date" : "datetime-local";
    field.value = e.target.checked ? old.slice(0, 10) : "";
  }
  if (e.target.id === "chat-tool") selectedTool = e.target.value;
  if (["toolfile", "toolfolder"].includes(e.target.id)) {
    try {
      await importFiles([...e.target.files]);
    } catch (err) {
      errorMsg(err);
    }
  }
});
document.addEventListener("input", (e) => {
  if (e.target.id === "inbox-query") inboxDraft = e.target.value;
  if (e.target.closest("#prefs,#searchform,#askform,#advisor-quick")) formDirty = true;
  if (e.target.matches("#advisor-quick textarea[name=question]")) quickQuestion = e.target.value;
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.isComposing || e.keyCode === 229 || e.shiftKey || e.ctrlKey || e.altKey || e.metaKey) return;
  if (e.target.matches?.("[data-enter-submit]")) {
    e.preventDefault();
    const form = e.target.form, submit = form?.querySelector("button[type=submit],button:not([type])");
    if (!e.repeat && submit && !submit.disabled) form.requestSubmit(submit);
  } else if (e.target.id === "notion-query") {
    e.preventDefault();
    e.target.form.querySelector('[data-act="notion-discover"]').click();
  }
});
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target,
    formId = f.getAttribute("id") || "",
    d = Object.fromEntries(new FormData(f)),
    b = e.submitter || f.querySelector("button[type=submit],button:not([type])");
  if (b) b.disabled = true;
  working = true;
  try {
    if (formId === "inbox-search") {
      inboxDraft = String(d.query || "").trim();
      await changeInboxFilter({query:inboxDraft, page:1});
      return;
    }
    if (formId === "feedback-form") {
      const preview = b?.value !== "draft";
      const draft = await api(preview ? "feedback.prepare" : "feedback.save", d);
      if (preview) feedbackPreview(draft);
      else toast("이 PC에 임시 저장했습니다.");
      return;
    }
    if (formId.startsWith("ws-")) {
      await workspaceSubmit(f, d);
      return;
    }
    if (formId.startsWith("desk-")) {
      await deskSubmit(f, d, b);
      return;
    }
    if (formId.startsWith("personal-")) {
      await personalSubmit(formId, d);
      return;
    }
    if (formId.startsWith("adlibrary-")) {
      await submitAdvisoryLibrary(f, d);
      return;
    }
    if (formId.startsWith("advisor-")) {
      await submitAdvice(f, d);
      return;
    }
    if (formId === "taskform") {
      if (!d.id) delete d.id;
      await api("task.save", d);
      if (data.onboarding) await api("onboarding.done");
      closeDialog();
      await refresh();
      toast("저장했습니다.");
    }
    if (formId === "toolopts") {
      await api("tool.options", {
        id: d.id,
        pet: f.pet.checked,
        scheduled: f.scheduled.checked,
        inbox: f.inbox.checked,
      });
      closeDialog();
      await refresh();
    }
    if (formId === "prefs") {
      const browserChanged = d.browser !== (data.settings.browser || "edge");
      await api("settings", { ...d, file_contents: f.file_contents.checked, motion: f.motion.checked, pet_visible: f.pet_visible.checked });
      formDirty = false;
      if (browserChanged) await api("desktop", {action: "popup", page: "settings"});
      await refresh();
      toast(browserChanged ? (d.browser === "chrome" ? "팝업 브라우저를 Chrome으로 저장했습니다." : "팝업 브라우저를 Edge로 저장했습니다.")
        : "설정을 저장했습니다.");
    }
    if (formId === "notion-auth") {
      const account = await api("notion.authenticate", { token: d.token });
      await refresh();
      if (f.isConnected && $("#dialog").open) notionDialog(account);
    }
    if (formId === "notion-source") {
      const choice = f.querySelector("#notion-select")?.selectedOptions[0];
      if (!d.notion_id) return;
      const r = await api("connection.save", {
        service: "Notion",
        ...d,
        notion_type: choice?.dataset.kind || d.notion_type,
      });
      await refresh();
      if (f.isConnected && $("#dialog").open) closeDialog();
      toast("Notion 페이지 접근 확인 · " + r.count + "건을 가져왔습니다.");
    }
    if (formId === "credform") {
      if (b) b.textContent = "연결 확인 중…";
      const r = await api("connection.save", d);
      await refresh();
      if (r.url) gmailApproval(r);
      else {
        closeDialog();
        toast(
          d.service === "Claude"
            ? "연결 정보를 저장했습니다."
            : d.service + " 연결 완료 · 메일 " + r.count + "건을 가져왔습니다.",
        );
      }
    }
    if (formId === "urlform") await analyze([], d.url.trim());
    if (formId === "searchform") {
      searchResults = await api("search", { q: d.term });
      render();
      $("#searchform input").value = d.term;
    }
    if (formId === "askform") {
      const input = $("#ask"),
        text = input.value.trim();
      if (!text || chatPending) return;
      const customize = customizeChat;
      input.value = "";
      chatDraft = "";
      chatPending = text;
      lastAction = null;
      navigate("chat");
      latestMessages();
      let proposedChange;
      try {
        const old = JSON.parse(sessionStorage.getItem("chat-retry") || "null");
        const tool = customize ? "" : selectedTool;
        const request = old?.text === text && old?.tool === tool && old?.thread === chatThread && Boolean(old.customize) === customize ? old :
          {text, tool, thread:chatThread, customize, request_id: crypto.randomUUID()};
        sessionStorage.setItem("chat-retry", JSON.stringify(request));
        const result = await api("chat", request);
        sessionStorage.removeItem("chat-retry");
        customizeChat = false;
        if (result.action?.action === "personal_change") proposedChange = result.action.changes;
        lastAction = ["feature_help", "archive_search", "archive_answer"].includes(result.action?.action)
          || result.action?.action?.startsWith("personal_")
          ? null : result.action || null;
      } catch (err) {
        if ($("#ask") && !$("#ask").value) $("#ask").value = text;
        else if (!$("#ask")) chatDraft = text;
        throw err;
      } finally {
        const followReply = view === "chat" && $("#page").scrollHeight - $("#page").scrollTop - $("#page").clientHeight < 100;
        chatPending = "";
        await refresh();
        if (followReply && view === "chat") latestMessages();
      }
      if (proposedChange && view === "chat" && !$("#dialog").open) await personalChangePreview(proposedChange);
    }
  } catch (err) {
    errorMsg(err);
  } finally {
    working = false;
    if (b) {
      b.disabled = false;
      if (
        formId === "credform" &&
        b.textContent === "연결 확인 중…"
      )
        b.textContent = "다시 시도";
    }
  }
});
refresh()
  .then(() => {
    if (view === "advisory") loadAdvice();
    if (view === "home") refreshDesk().catch(errorMsg);
    if (view === "memos") loadMemos();
    if (view === "archive") loadArchive();
    if (view === "changes") loadPersonalHistory();
  })
  .catch((e) => {
    $("#page").textContent = e.message;
  });
setInterval(() => refresh(false).catch(() => {}), 5000);
