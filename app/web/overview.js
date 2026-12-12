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
function inboxOverview() {
  const recent = [...data.inbox].sort((a, b) => (b.updated || "").localeCompare(a.updated || ""));
  const email = recent.filter(row => providers.slice(0, 3).includes(row.provider));
  const newest = providers.slice(0, 3).flatMap(provider => email.filter(r => r.provider === provider).slice(0, 2))
    .sort((a, b) => (b.updated || "").localeCompare(a.updated || ""));
  const suggestion = email.slice(0, 35).map(row => {
    const phrase = mailSentences(row).find(line =>
      /(?:\d{1,2}\s*월\s*\d{1,2}\s*일|\d{4}-\d{2}-\d{2}|(?:오전|오후)\s*\d{1,2}\s*시|까지\s*(?:회신|제출|신청|전달|확인)|회의 안건|제출 기한|회신 기한|마감일)/.test(line));
    const {title, due} = mailSuggestion(row);
    return {row, label: title ? [title, due && relativeDate(due)].filter(Boolean).join(" · ") : phrase?.slice(0, 220)};
  }).filter(item => item.label).slice(0, 5);
  return `<div class="actions space">${providers.map(x => btn(data.connections[x] ? "sync" : "connect",
    E(x) + (data.connections[x] ? " 가져오기" : awaitingNotionPage(x) ? " 페이지 설정" : " 연결"), "secondary", x)).join("")}</div>
    <div class="overview-columns">
      <section class="card stack"><h2>최근 메일 요약</h2>
      ${newest.map(r => wrow(r.title, r.provider + " · " + (r.summary ? "AI 요약 · " + r.summary.slice(0, 240) :
        "본문 발췌 · " + (mailSentences(r).slice(0, 2).join(" ").slice(0, 200) || "가져온 본문 없음")),
        btn("item", "열기", "secondary", r.id))).join("") || empty("가져온 메일이 없습니다.")}</section>
      <div class="stack">${scheduleSummary(true)}
      <section class="card stack"><h2>메일의 일정·업무 후보</h2>
      ${suggestion.map(({row, label}) => wrow(label, row.provider + " · " + row.title, btn("item", "원문 확인", "secondary", row.id))).join("") ||
        empty("일정·업무 후보가 없습니다. 메일을 열어 AI 요약을 실행할 수 있습니다.")}</section></div>
    </div>
    <div class="sectionhead"><h2>계정별 최근 수신</h2></div>
    <div class="overview-columns">${providers.map(provider => {
      const rows = recent.filter(r => r.provider === provider);
      const item = r => wrow(r.title, relativeDate(r.updated), btn("item", "열기", "secondary", r.id));
      return `<section class="card stack" data-provider="${E(provider)}"><div class="sectionhead calendar-heading"><h3>${E(provider)}</h3><span class="stat">${rows.length}</span></div>
        ${rows.slice(0, 8).map(item).join("") || empty("최근 가져온 자료가 없습니다.")}
        ${rows.length > 8 ? `<details><summary>이전 자료 ${rows.length - 8}건</summary>${rows.slice(8).map(item).join("")}</details>` : ""}</section>`;
    }).join("")}</div>`;
}
