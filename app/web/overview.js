"use strict";

let monthSelection = "";
const providers = ["Gmail", "네이버", "다음", "Notion"];
const dayNames = ["일", "월", "화", "수", "목", "금", "토"];
const isoDay = date => date.toLocaleDateString("sv-SE");
const dateAtNoon = day => new Date(day + "T12:00:00");
function nthDay(day, offset) {
  const date = dateAtNoon(day);
  date.setDate(date.getDate() + offset);
  return isoDay(date);
}
function eventDay(value) {
  if (!value || value.length === 10) return value;
  return new Date(value).toLocaleDateString("sv-SE", {timeZone: "Asia/Seoul"});
}
function eventsOn(day) {
  return (data.calendar?.events || []).filter(event => {
    const start = eventDay(event.start);
    const finish = event.end && (event.all_day ? nthDay(event.end.slice(0, 10), -1) :
      eventDay(new Date(new Date(event.end).getTime() - 1).toISOString()));
    return day >= start && day <= (finish || start);
  });
}
function tasksOn(day) {
  return data.tasks.filter(row => row.due?.slice(0, 10) === day);
}
function scheduleSummary(compact = false) {
  const day = today(), last = nthDay(day, 6);
  const pending = data.tasks.filter(t => t.status !== "done");
  const overdue = pending.filter(t => t.due && t.due.slice(0, 10) < day);
  const dueToday = pending.filter(t => t.due?.slice(0, 10) === day);
  const waiting = pending.filter(t => t.status === "waiting");
  const next = pending.filter(t => t.due?.slice(0, 10) > day && t.due.slice(0, 10) <= last);
  const meetings = eventsOn(day);
  return `<section class="card stack"><h2>일정과 업무 요약</h2>
    <div class="overview-counts">${[["기한 지남", overdue.length], ["오늘 마감", dueToday.length],
      ["오늘 Google 일정", meetings.length], ["7일 내 예정", dueToday.length + next.length],
      ["회신 대기", waiting.length]].map(([label, count]) =>
      `<div><small>${label}</small><strong>${count}</strong></div>`).join("")}</div>
    ${compact ? btn("nav", "일정과 업무 열기", "secondary", "calendar") :
      overdue.length + dueToday.length ? taskList([...overdue, ...dueToday].slice(0, 5)) :
      '<p class="muted">기한이 지났거나 오늘 마감인 업무가 없습니다.</p>'}</section>`;
}
function monthCalendar() {
  const current = today();
  const selected = monthSelection || current;
  const date = dateAtNoon(selected);
  const first = isoDay(new Date(date.getFullYear(), date.getMonth(), 1, 12));
  const last = new Date(date.getFullYear(), date.getMonth() + 1, 0, 12).getDate();
  const start = dateAtNoon(first).getDay();
  const days = Array.from({length: Math.ceil((start + last) / 7) * 7}, (_, i) => nthDay(first, i - start));
  const label = new Intl.DateTimeFormat("ko-KR", {year:"numeric", month:"long"}).format(date);
  const events = eventsOn(selected), tasks = tasksOn(selected);
  const connected = data.calendar?.configured;
  return `<section class="card stack space"><div class="sectionhead calendar-heading"><h2>${E(label)}</h2>
    <div class="actions">${wbtn("month-step", "이전 달", "-1")}${wbtn("month-today", "오늘")}${wbtn("month-step", "다음 달", "1")}</div></div>
    <div class="calendar-grid" aria-label="${E(label)} 캘린더">
    ${dayNames.map(name => `<span class="calendar-weekday">${name}</span>`).join("")}
    ${days.map(day => {
      const events = eventsOn(day);
      const tasks = tasksOn(day);
      const rows = [
        ...events.map(event => ({title: event.title, kind: "event"})),
        ...tasks.map(task => ({title: task.title, kind: task.status !== "done" && day < current ? "overdue" : "task"})),
      ];
      return `<button type="button" class="calendar-day ${day === current ? "is-today" : ""} ${day.slice(0,7) !== first.slice(0,7) ? "outside" : ""}" data-act="ws-month-date" data-id="${day}" aria-label="${day}, 일정과 업무 ${rows.length}건" aria-pressed="${day === selected}">
        <span>${+day.slice(-2)}${rows.length ? ` <small>${rows.length}건</small>` : ""}</span>
        ${rows.slice(0, 2).map(r => `<span class="calendar-chip" data-kind="${r.kind}">${E(r.title)}</span>`).join("")}</button>`;
    }).join("")}</div>
    <div class="sectionhead calendar-heading"><h3>${E(date.toLocaleDateString("ko-KR", {month:"long", day:"numeric", weekday:"long"}))}</h3>
    <div class="actions">${wbtn("month-task", "이 날짜에 업무 추가", selected)}
    ${connected ? wbtn("month-meeting", "Google 일정 추가", selected) : ""}</div></div>
    ${events.map(event => wrow(event.title, event.all_day ? "Google 캘린더 · 종일" :
      "Google 캘린더 · " + new Date(event.start).toLocaleTimeString("ko-KR", {hour:"2-digit", minute:"2-digit", timeZone:"Asia/Seoul"}),
    event.editable ? wbtn("event-edit", "수정", event.id) + wbtn("event-delete", "삭제", event.id) : "")).join("")}
    ${tasks.length ? taskList(tasks) : events.length ? "" : empty("선택한 날짜의 일정과 업무가 없습니다.")}</section>${googleCalendarSection(false)}`;
}
function changeMonth(action, id) {
  if (action === "month-today") monthSelection = today();
  if (action === "month-date") monthSelection = id;
  if (action === "month-step") {
    const selected = dateAtNoon(monthSelection || today());
    monthSelection = isoDay(new Date(selected.getFullYear(), selected.getMonth() + Number(id), 1, 12));
  }
  render();
  const target = action === "month-date" ? monthSelection : id;
  document.querySelector(`[data-act="ws-${action}"][data-id="${target}"]`)?.focus({preventScroll:true});
}
function mailSentences(row) {
  return (row.preview || "").split(/\r?\n|(?<=[.!?。])\s+/u).map(value => value.trim())
    .filter(value => value.length >= 6 && !/^(?:https?:\/\/|수신거부|unsubscribe|view in browser|[-_=]{3,})/i.test(value));
}
function mailSuggestion(row) {
  try {
    const suggestion = JSON.parse(row.suggestion || "{}");
    return {title:typeof suggestion?.title === "string" ? suggestion.title : "",
      due:typeof suggestion?.due === "string" ? suggestion.due : ""};
  } catch {
    return {title:"", due:""};
  }
}
let inboxFilters = {provider:"전체", query:"", page:1};
let inboxDraft = "";
let inboxBriefPending = false;
let inboxRetryAt = 0;

function inboxEngineReady() {
  return (data.settings.engine || "Codex") === "Claude" ? Boolean(data.connections.Claude) : authState() === "ready";
}

async function requestInboxBrief(force = false) {
  if (inboxBriefPending) return;
  inboxBriefPending = true;
  if (view === "inbox" && !$("#dialog").open) render();
  try {
    await api("inbox.brief", {force});
  } catch (error) {
    inboxRetryAt = Date.now() + 60000;
    if (force && view === "inbox") toast(error.message);
  } finally {
    inboxBriefPending = false;
    if (view === "inbox") await refresh(true);
  }
}

function maybeInboxBrief() {
  const brief = data.inbox_workspace?.brief;
  if (view === "inbox" && !$("#dialog").open && !working &&
      brief?.automatic && brief.needs_refresh && !brief.running &&
      inboxEngineReady() && !inboxBriefPending && Date.now() >= inboxRetryAt) {
    requestInboxBrief().catch(errorMsg);
  }
}

async function changeInboxFilter(changes) {
  inboxFilters = {...inboxFilters, ...changes};
  await refresh(true);
  $("#inbox-list")?.scrollTo(0, 0);
}

function mailPriority(priority) {
  return {urgent:"긴급 확인", action:"회신·처리", info:"중요 공지"}[priority] || "확인";
}

function mailBriefPanel(brief) {
  const engine = (brief?.engine || data.settings.engine || "Codex") === "Claude" ? "Claude" : "Codex CLI";
  const enabled = brief?.automatic ?? (data.settings.inbox_auto_brief !== false);
  const calculating = inboxBriefPending || brief?.running;
  const groups = brief?.groups || [];
  const canAnalyze = inboxEngineReady() && groups.some(g => g.sample_count && g.status !== "disconnected");
  const status = {
    disconnected:"연결된 계정이 없습니다.", empty:"가져온 메일이 없습니다.",
    pending:enabled ? "새 분석을 기다리고 있습니다." : "AI 요약을 실행해 주세요.",
    working:"중요 내용 분석 중…", error:"AI 요약 실패 · 다시 요약을 눌러 재시도하세요.",
    ready:"중요하게 확인할 메일이 없습니다.",
  };
  const active = groups.filter(g => g.status !== "disconnected");
  // Give every connected mailbox a first visible item before additional results.
  const ordered = [0, 1, 2].flatMap(i => active.flatMap(group =>
    group.items[i] ? [{group, item:group.items[i]}] : []));
  const emptyGroups = active.filter(group => !group.items.length);
  return `<section class="card mail-brief-card" aria-labelledby="mail-brief-title">
    <div class="sectionhead calendar-heading"><div><h2 id="mail-brief-title">AI 중요 메일 요약</h2>
    <small>${E(engine)} · 계정별 최근 ${brief?.limit || 20}건 분석</small></div>
    <div class="actions">
      <button type="button" class="secondary" id="mail-brief-refresh" data-act="inbox-brief" ${!canAnalyze || calculating ? "disabled" : ""}>${calculating ? "AI 분석 중…" : "다시 요약"}</button>
      ${btn("inbox-auto", enabled ? "자동 요약 끄기" : "자동 요약 켜기", "secondary", enabled ? "off" : "on")}
    </div></div>
    ${!inboxEngineReady() || calculating ? `<div class="mail-brief-status muted small" role="status">
      ${!inboxEngineReady() ? "선택한 AI 엔진 연결을 확인해 주세요. " + btn("nav","계정 설정","iconbtn","accounts") :
        "최근 메일에서 중요한 내용을 찾고 있습니다. 목록은 계속 사용할 수 있습니다."}
    </div>` : ""}
    ${active.length ? `<div class="mail-brief-coverage">${active.map(g => `<small title="${E(g.at ? relativeDate(g.at) : "분석 대기")}"><strong>${E(g.provider)}</strong> ${g.sample_count}건${g.stale ? " · 이전 요약" : ""}${g.status === "error" ? " · 갱신 실패" : ""}</small>`).join("")}</div>` : ""}
    <div class="mail-brief-list" id="mail-brief-list" data-scroll-key="mail-brief-list" tabindex="0" aria-label="메일함별 AI 요약">
      ${ordered.map(({group,item}) => `<button type="button" class="mail-brief-row" data-act="item" data-id="${E(item.id)}" title="${E(item.title)}" aria-label="${E(item.title)} 원문 읽기">
          <span class="mailbox-tag" data-provider="${E(group.provider)}">${E(group.provider)}</span>
          <span class="mail-priority" data-priority="${E(item.priority)}">${mailPriority(item.priority)}</span><span class="mail-brief-text"><strong>${E(item.summary)}</strong>${item.action ? `<small>할 일 · ${E(item.action)}</small>` : ""}</span><span class="mail-open-label">원문 보기 ${icon("chev")}</span></button>`).join("")}
      ${emptyGroups.map(g => `<p class="muted mail-brief-empty"><strong>${E(g.provider)}</strong> · ${E(status[g.status] || "요약을 준비하고 있습니다.")}</p>`).join("")}
      ${!active.length ? empty(brief ? "메일 계정을 연결해 가져온 메일을 AI로 정리하세요." : "최근 수신 메일을 불러오는 중입니다.") : ""}
    </div>
    <div class="mail-brief-footer"><small class="muted">${enabled ? "신규 메일은 수신함을 열 때 자동 분석합니다." : "수동 요약 모드입니다."} 제목과 본문 일부를 AI에 전달합니다.</small></div>
  </section>`;
}

function mailConnectionControls() {
  return `<div class="mail-connections"><div class="actions">${providers.map(x => btn(data.connections[x] ? "sync" : "connect",
    E(x) + (data.connections[x] ? " 가져오기" : awaitingNotionPage(x) ? " 페이지 설정" : " 연결"), "secondary", x)).join("")}</div>
    ${btn("nav","일정·업무","iconbtn","calendar")}</div>`;
}

function mailboxList(listing) {
  const choices = ["전체", ...providers];
  const matching = listing && listing.provider === inboxFilters.provider && listing.query === inboxFilters.query;
  const rows = matching ? listing.rows : [];
  const counts = listing?.counts || {};
  const count = choices.slice(1).reduce((n, provider) => n + (counts[provider] || 0), 0);
  const pages = matching ? listing.pages : 1, page = matching ? listing.page : 1;
  return `<section class="card mailbox-card" aria-labelledby="mailbox-list-title">
    <div class="sectionhead calendar-heading"><h2 id="mailbox-list-title">메일 및 자료</h2><span class="muted small">${matching ? listing.total + "건" : "불러오는 중"}</span></div>
    <div class="mailbox-tabs" role="group" aria-label="메일함 선택">${choices.map(provider =>
      `<button type="button" data-act="inbox-provider" data-id="${E(provider)}" aria-pressed="${inboxFilters.provider === provider}">${E(provider)} <span>${provider === "전체" ? count : counts[provider] || 0}</span></button>`).join("")}</div>
    <form id="inbox-search" class="mailbox-search" role="search"><input id="inbox-query" name="query" maxlength="120" aria-label="메일 검색" placeholder="메일 제목 또는 본문 검색" value="${E(inboxDraft)}"><button type="submit" class="secondary">검색</button>${inboxFilters.query ? btn("inbox-clear", "검색 해제", "iconbtn") : ""}</form>
    <div id="inbox-list" class="mailbox-list" data-scroll-key="mailbox-list" tabindex="0" aria-label="수신 메일 목록">
      ${matching ? rows.length ? rows.map(r => `<button class="mailbox-row" type="button" data-act="item" data-id="${E(r.id)}" aria-label="${E(r.title)} 원문 읽기">
        <span class="mailbox-tag" data-provider="${E(r.provider)}">${E(r.provider)}</span><span class="mailbox-content"><strong>${E(r.title || "제목 없음")}</strong>
        <small>${E(r.summary ? "AI 요약 · " + r.summary : (r.preview || "가져온 본문 없음").replace(/\s+/g," "))}</small></span>
        <span class="mailbox-date">${E(relativeDate(r.updated))}</span><span class="mailbox-open" aria-hidden="true">${icon("chev")}</span>
      </button>`).join("") : empty(inboxFilters.query ? "검색어와 일치하는 자료가 없습니다." : "이 메일함에 가져온 자료가 없습니다.") : empty("메일 목록을 불러오는 중입니다.")}</div>
    <div class="mailbox-pagination"><small class="muted">${matching && listing.total ? ((page-1)*20+1) + "–" + Math.min(page*20,listing.total) + " / " + listing.total : "0건"}</small><div class="actions">
      <button type="button" class="secondary" data-act="inbox-page" data-id="${page - 1}" ${page <= 1 ? "disabled" : ""}>이전</button>
      <span class="small">${page} / ${pages}</span><button type="button" class="secondary" data-act="inbox-page" data-id="${page + 1}" ${page >= pages ? "disabled" : ""}>다음</button></div></div>
  </section>`;
}

function inboxWorkSuggestions() {
  const email = [...data.inbox].filter(row => providers.slice(0,3).includes(row.provider))
    .sort((a,b) => (b.updated || "").localeCompare(a.updated || ""));
  const suggestions = email.slice(0,35).map(row => {
    const phrase = mailSentences(row).find(line =>
      !/(?:첨부.?파일|다운로드|수신거부|unsubscribe)/i.test(line) &&
      /(?:\d{1,2}\s*월\s*\d{1,2}\s*일|\d{4}-\d{2}-\d{2}|(?:오전|오후)\s*\d{1,2}\s*시|까지\s*(?:회신|제출|신청|전달|확인)|회의 안건|제출 기한|회신 기한|마감일)/.test(line));
    const {title,due} = mailSuggestion(row);
    return {row,label:title ? [title,due && relativeDate(due)].filter(Boolean).join(" · ") : phrase?.slice(0,180)};
  }).filter(item => item.label).slice(0,5);
  return `<details class="card inbox-suggestions" data-detail="inbox-work" ${expandedFeeds.has("inbox-work") ? "open" : ""}><summary>일정·업무 요약 및 메일 후보</summary>
    <div class="stack space">${scheduleSummary(true)}<h3>메일의 일정·업무 후보</h3>
    ${suggestions.map(({row,label}) => wrow(label, row.provider+" · "+row.title, btn("item","원문 확인","secondary",row.id))).join("") ||
      empty("일정·업무 후보가 없습니다.")}</div></details>`;
}

function inboxOverview() {
  const workspace = data.inbox_workspace;
  return '<div class="inbox-workspace">' + mailBriefPanel(workspace?.brief) +
    mailboxList(workspace?.listing) + inboxWorkSuggestions() + '</div>';
}
