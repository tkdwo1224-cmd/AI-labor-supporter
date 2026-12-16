"use strict";

let deskData, deskUpdated = 0;
let caseCard;

function hotkeyStatus() {
  const choice = data.settings.hotkey || "Ctrl+Alt+Space", value = data.hotkey_status;
  if (choice === "off") return "단축키를 사용하지 않습니다.";
  if (value?.choice !== choice) return "Windows 단축키 등록을 확인하고 있습니다.";
  if (value.registered) return "등록됨 · " + choice;
  return value.has_active ? "다른 프로그램이 이 키를 사용 중입니다. 직전 단축키가 작동합니다."
    : "다른 프로그램이 이 키를 사용 중입니다. 다른 키를 선택해 주세요.";
}

async function refreshDesk(force = false) {
  if (!force && Date.now() - deskUpdated < 15000) return;
  deskUpdated = Date.now();
  deskData = await api("desk.view");
  if (view === "home" && $("#desk-home")) $("#desk-home").innerHTML = deskHome();
  if (view === "home" && $("#desk-followups")) $("#desk-followups").innerHTML = followupHome();
}

function deskHome() {
  const items = deskData?.items || [];
  return '<section class="card stack space desk-list"><div class="sectionhead calendar-heading"><h2>오늘의 확인함</h2>'
    + btn("desk-open", "전체 확인") + '</div>'
    + (items.slice(0, 3).map(row => wrow(row.title, deskLabel(row),
      btn("desk-candidate", "확인", "secondary", row.id))).join("")
      || '<p class="muted">' + (deskData ? "확인할 업무 제안이 없습니다." : "확인할 업무를 불러오고 있습니다.") + '</p>')
    + '</section>';
}

function followupHome() {
  const replies = deskData?.followups || [], layout = homeLayout();
  if (!replies.length && !layout.pinned.includes("followups") && !layout.folded.includes("followups")) return "";
  return '<section class="card stack space desk-list"><div class="sectionhead calendar-heading"><h2>회신 대기</h2>'
    + btn("desk-open", "전체 확인") + '</div>'
    + (replies.slice(0, 3).map(followupRow).join("") || empty("회신을 기다리는 업무가 없습니다.")) + '</section>';
}

function deskLabel(row) {
  return [row.kind === "mail" ? "메일" : "채팅", row.due && relativeDate(row.due), row.reason].filter(Boolean).join(" · ");
}

function followupRow(row) {
  const status = row.status === "replied" ? "답장 도착" : row.due < today() ? "확인 기한 지남" : "회신 대기";
  return wrow(row.title, [status, row.contact, row.due].filter(Boolean).join(" · "),
    btn("desk-followup", "열기", "secondary", row.id));
}

function deskDialog() {
  const {items, followups} = deskData;
  dialog("오늘의 확인함", '<div class="stack desk-list"><h3>업무 제안</h3>'
    + (items.map(row => wrow(row.title, deskLabel(row), btn("desk-candidate", "확인", "secondary", row.id))).join("")
      || empty("확인할 업무 제안이 없습니다."))
    + '<h3>회신 추적</h3>' + (followups.map(followupRow).join("") || empty("회신을 기다리는 업무가 없습니다.")) + '</div>');
}

function candidateDialog(row) {
  if (!row) throw Error("확인함을 다시 열어 주세요.");
  const existing = data.tasks.filter(t => t.status !== "done").map(t => [t.id, t.title]);
  const due = row.due || "";
  dialog("업무 제안 확인", '<div class="stack"><p class="note desk-review-source">' + E(row.quote) + '</p>'
    + btn(row.kind === "mail" ? "desk-mail" : "desk-chat", "원문 열기", "secondary", row.source)
    + '<form id="desk-candidate-save" class="stack"><input type="hidden" name="id" value="' + E(row.id) + '">'
    + wfield("업무 제목", "title", row.title, "text", 'required maxlength="240"')
    + wfield("기한 · 선택", "due", due, due.length > 10 ? "datetime-local" : "date")
    + (existing.length ? wselect("기존 업무에 연결 · 선택", "task", [["", "새 업무로 등록"], ...existing], "") : "")
    + '<div class="actions">' + wsubmit("확정")
    + btn("desk-hold", "내일 다시 보기", "secondary", row.id)
    + btn("desk-ignore", "무시", "secondary", row.id) + '</div></form></div>');
}

function followupDialog(row) {
  if (!row) throw Error("회신 추적을 다시 열어 주세요.");
  dialog("회신 추적", '<div class="stack"><h3>' + E(row.title) + '</h3><p>' + E(row.due)
    + (row.status === "replied" ? " · 답장 도착" : " · 회신 대기") + '</p><div class="actions">'
    + btn("desk-mail", "원래 메일", "secondary", row.source)
    + (row.reply_source ? btn("desk-mail", "답장 확인", "secondary", row.reply_source) : "")
    + btn("desk-track", "확인 기한 수정", "secondary", row.source)
    + btn("desk-done", "처리 완료", "primary", row.id) + '</div>'
    + (row.status === "waiting" ? '<form class="stack" id="desk-manual-reply"><input type="hidden" name="id" value="' + E(row.id) + '">'
    + wselect("도착한 회신 직접 연결", "source", [["", "메일 선택"], ...data.inbox.filter(mail =>
      mail.id !== row.source && mail.provider !== "Notion").slice(0, 100).map(mail => [mail.id, mail.title])], "")
    + wsubmit("회신 연결") + '</form>' : "") + '</div>');
}

function newsletterHome() {
  const news = data.newsletter || {}, issues = news.issues || [];
  return '<section class="card stack space"><div class="sectionhead calendar-heading"><h2>내 Notion 노동뉴스레터</h2><div class="actions">'
    + (news.configured ? btn("desk-news-refresh", "새로고침") : "") + btn("desk-news-settings", news.configured ? "연결 관리" : "뉴스레터 연결")
    + '</div></div>' + (news.error ? '<p class="muted">' + E(news.error) + '</p>' : "")
    + (news.updated ? '<small class="muted">마지막 조회 ' + E(relativeDate(news.updated)) + '</small>' : "")
    + (issues.length ? '<p class="note">' + E(issues[0].body.slice(0, 220)) + (issues[0].body.length > 220 ? "…" : "") + '</p>'
    + issues.map(issue => '<details><summary>' + E(issue.title) + ' · '
      + E((issue.published ? "발행 " : "수정 ") + issue.date) + '</summary><p class="note space">'
      + E(issue.body || "이 글에 표시할 텍스트가 없습니다.") + '</p>'
      + safeSource(issue.url, "Notion에서 원문 열기") + '</details>').join("")
      : '<p class="muted">' + (news.configured ? "표시할 글이 없습니다." : "내 Notion 페이지나 데이터베이스에서 읽을 뉴스레터를 선택하세요.") + '</p>')
    + '</section>';
}

function legalNoticesHome() {
  const watch = data.legal_watch || {}, rows = watch.notices || [];
  const tracked = watch.watches || [];
  const story = (data.dashboard?.news || []).filter(feed => feed.group === "official").flatMap(feed => feed.rows || [])
    .filter(row => tracked.some(item => row.title?.includes(item.title))).slice(0, 5);
  return '<section class="card stack space"><div class="sectionhead calendar-heading"><h2>관심 법령 변경</h2>'
    + btn("desk-law-settings", "관심 법령 관리") + '</div>'
    + (watch.errors || []).map(error => '<p class="muted">' + E(error) + '</p>').join("")
    + (rows.length ? rows.slice(0, 8).map(row => lawNotice(row)).join("") : '<p class="muted">'
      + (watch.authorized ? "새로 확인된 관심 법령 변경이 없습니다." : "법제처 연동 후 등록한 법령의 변경을 확인할 수 있습니다.") + '</p>')
    + (story.length ? '<h3>공식 관련 소식</h3>' + story.map(row => safeSource(row.url, row.title)).join("") : "") + '</section>';
}

function safeSource(url, label) {
  return /^https:\/\/[^/\s]+\//i.test(url || "") ?
    '<a href="' + E(url) + '" target="_blank" rel="noopener noreferrer">' + E(label) + ' ↗</a>' : '';
}

function lawNotice(row) {
  return '<details><summary>' + E([row.title, row.article, row.effective && "시행 " + row.effective].filter(Boolean).join(" · "))
    + '</summary><p class="muted">' + E(row.published ? "공포 " + row.published : "공포일은 공식 원문에서 확인") + '</p>'
    + (row.text ? '<p class="note desk-review-source">' + E(row.text) + '</p>' : "")
    + '<div class="actions">' + safeSource(row.url, "공식 원문")
    + (row.case ? btn("desk-case", "연결된 자문 재검토", "secondary", row.case) : "") + '</div></details>';
}

function newsSettings(pages = []) {
  const news = data.newsletter;
  dialog("Notion 뉴스레터 연결", '<div class="stack"><p>Notion에서 해당 페이지나 원본 데이터베이스를 기존 읽기 연결에 공유하세요.</p>'
    + (news.available ? '<form id="desk-news-search" class="stack">' + wfield("공유 자료 제목", "query", "", "search")
      + wsubmit("공유 자료 찾기") + '</form>'
      + '<form id="desk-news-save" class="stack">'
      + (pages.length ? wselect("공유 자료", "selection", [["", "직접 지정"], ...pages.map(p => [p.type + ":" + p.id, p.title])], "") : "")
      + wselect("직접 지정할 자료 종류", "kind", [["page", "Notion 페이지"], ["data_source", "데이터 소스"]], news.kind || "page")
      + wfield("직접 입력할 페이지 링크 또는 ID", "source", news.id || "")
      + '<div class="actions">' + wsubmit("연결")
      + (news.configured ? btn("desk-news-remove", "뉴스레터 연결 해제") : "") + '</div></form>'
      : btn("connect", "Notion 계정 연결", "primary", "Notion")) + '</div>');
}

function lawSettings(caseId = "") {
  const watch = data.legal_watch;
  dialog("관심 법령 관리", '<div class="stack"><form id="desk-law-save" class="stack">'
    + '<input type="hidden" name="case" value="' + E(caseId) + '">'
    + wfield("공식 법령명", "title", "", "text", 'required maxlength="120" placeholder="근로기준법"')
    + wfield("조문 · 선택", "article", "", "text", 'maxlength="24" placeholder="제23조"')
    + '<div class="actions">' + wsubmit("관심 법령 등록") + btn("desk-law-refresh", "공식 변경 확인") + '</div></form>'
    + (watch.watches || []).map((row, i) => wrow(row.title, [row.article, row.checked && "확인 " + row.checked, row.case && "자문 연결"].filter(Boolean).join(" · "),
      btn("desk-law-remove", "관심 해제", "secondary", i))).join("")
    + '</div>');
}

function deskSettings() {
  return '<section class="card stack space"><h2>개인 업무 규칙</h2><div class="actions">'
    + btn("desk-rules", "확인함·회신 규칙")
    + btn("desk-hours", "캘린더 업무 시간") + '</div></section>';
}

function rulesDialog(rules, sample) {
  dialog("개인 업무 규칙", '<form id="desk-rules" class="stack">'
    + wfield("중요 발신자 · 이름 또는 주소", "contact", rules.contact, "text", 'maxlength="240"')
    + wfield("중요 키워드", "keyword", rules.keyword, "text", 'maxlength="240"')
    + wfield("확인함 제외 키워드 · 쉼표로 구분", "exclude", rules.exclude, "text", 'maxlength="240"')
    + wfield("기본 회신 확인 기한 · 일", "wait_days", rules.wait_days, "number", 'min="1" max="30" required')
    + wfield("매일 확인함 알림 · 선택", "review", rules.review, "time")
    + (sample ? '<div class="stack"><h3>적용 예시</h3>' + (sample.map(row => wrow(row.title, row.reason || "일반")).join("") || empty("예시로 표시할 후보가 없습니다.")) + '</div>' : "")
    + '<div class="actions"><button class="secondary" type="submit" value="preview">미리보기</button>' + wsubmit("규칙 저장") + '</div></form>');
}

async function caseDialog(id) {
  const [row, links] = await Promise.all([api("archive.get", {id}), api("desk.links", {case:id})]);
  caseCard = row;
  const decision = row.history?.find(entry => entry.status === "approved");
  const types = [["mail", "메일"], ["task", "일정·업무"], ["memo", "메모"], ["calendar", "Google 일정"], ["document", "보관·Drive 문서"]];
  const newest = [...links].sort((a,b) => b.linked.localeCompare(a.linked))[0];
  dialog("자문 업무 카드", '<div class="stack"><h3>' + E(row.question) + '</h3>'
    + (newest ? '<p class="muted">최근 자료 연결 ' + E(relativeDate(newest.linked)) + '</p>' : "")
    + '<div class="actions">' + wbtn("archive-read", "보관 기록과 답변", id)
    + (row.kind === "case" ? wbtn("archive-case", "자문 및 공식 근거", id) : "")
    + btn("desk-law-case", "이 자문의 법령 추적", "secondary", id) + '</div>'
    + (decision ? '<details><summary>최근 승인본 · ' + E(relativeDate(decision.at)) + '</summary><p class="note desk-review-source">'
      + E(decision.answer) + '</p></details>' : "")
    + (row.source_titles?.length ? '<details><summary>등록된 공식 근거</summary><ul>'
      + row.source_titles.map(title => '<li>' + E(title) + '</li>').join("") + '</ul></details>' : "")
    + '<h3>다음에 할 일</h3>' + (links.filter(link => link.kind === "task").map(link => {
      const task = data.tasks.find(t => t.id === link.ref && t.status !== "done");
      return task ? wrow(task.title, relativeDate(task.due), btn("edit", "업무 열기", "secondary", task.id)) : "";
    }).join("") || empty("연결된 미완료 업무가 없습니다."))
    + '<h3>연결된 자료</h3>' + (links.map(link => {
      const label = types.find(type => type[0] === link.kind)?.[1] || "자료";
      const title = link.mail_title || link.task_title || link.memo_body || link.doc_title || link.event_title || label;
      return wrow(title, label + " · " + relativeDate(link.linked),
        (link.kind === "mail" ? btn("desk-mail", "자료 열기", "secondary", link.ref) :
         link.kind === "task" && link.task_title ? btn("edit", "업무 열기", "secondary", link.ref) :
         link.kind === "memo" && link.memo_body !== null ? btn("memo-edit", "메모 열기", "secondary", link.ref) :
         link.kind === "document" ? wbtn("archive-read", "문서 열기", link.ref) :
         link.kind === "calendar" ? safeSource(link.event_url, "Google 캘린더 원문") : "")
        + '<button type="button" class="iconbtn" data-act="desk-unlink" data-id="' + E(link.ref) + '" data-kind="' + E(link.kind) + '">연결 해제</button>');
    }).join("") || empty("사안과 관련된 자료를 연결하세요."))
    + '<form id="desk-case-type" class="stack">' + wselect("연결할 자료 종류", "kind", types, "mail")
    + wsubmit("자료 선택") + '</form>'
    + (data.legal_watch.notices || []).filter(notice => notice.case === id).slice(0, 5).map(lawNotice).join("") + '</div>');
}

async function linkOptions(kind) {
  const id = caseCard.id;
  let options = [];
  if (kind === "mail") options = data.inbox.filter(row => row.provider !== "Notion").slice(0, 100).map(row => [row.id,row.title]);
  if (kind === "memo") options = (await api("memo.list")).notes.map(row => [row.message_id,row.body || "사진 메모"]);
  if (kind === "task") options = data.tasks.map(row => [row.id,row.title]);
  if (kind === "calendar") options = (data.calendar?.events || []).map(row => [row.id,row.title]);
  if (kind === "document") options = (await api("archive.find", {limit:100})).records.filter(row =>
    row.kind === "document" && row.id !== id).map(row => [row.id,row.question]);
  dialog("자문 카드에 자료 연결", options.length ? '<form id="desk-case-link" class="stack">'
    + '<input type="hidden" name="case" value="' + E(id) + '"><input type="hidden" name="kind" value="' + E(kind) + '">'
    + wselect("관련 자료", "ref", options, options[0][0]) + wsubmit("연결") + '</form>' :
    empty("연결할 자료가 없습니다.") + btn("desk-case", "자문 카드로 돌아가기", "secondary", id));
}

function focusDialog(task, minutes = 60, slots) {
  if (!task) throw Error("진행 중인 업무를 선택해 주세요.");
  dialog("캘린더 검토 시간 추천", '<div class="stack"><h3>' + E(task.title) + '</h3><form id="desk-focus-slots" class="stack">'
    + '<input type="hidden" name="task" value="' + E(task.id) + '">'
    + wfield("예상 소요 시간 · 분", "minutes", minutes, "number", 'min="15" max="480" required') + wsubmit("빈 시간 찾기") + '</form>'
    + (slots ? (slots.length ? slots.map(slot => '<form id="desk-focus-book-' + E(slot.start) + '" class="stack">'
      + Object.entries({task:task.id,minutes,start:slot.start,request_id:crypto.randomUUID()}).map(([k,v]) =>
        '<input type="hidden" name="' + k + '" value="' + E(v) + '">').join("")
      + '<div class="sectionhead calendar-heading">' + E(relativeDate(slot.start) + " ~ " + slot.end.slice(11))
      + wsubmit("이 시간 등록") + '</div></form>').join("") : empty("마감 전 선택한 소요 시간만큼 연속으로 비는 시간이 없습니다.")) : "") + '</div>');
}

async function deskAction(action, id, button) {
  switch (action) {
    case "open": await refreshDesk(true); return deskDialog();
    case "candidate": return candidateDialog(deskData?.items.find(row => row.id === id));
    case "mail": return showItem(id);
    case "chat": {
      const source = await api("desk.chat_source", {id});
      closeDialog(); navigate("chat"); return switchChat(source.thread);
    }
    case "hold":
    case "ignore":
      await api("desk.decide", {id, choice:action}); await refreshDesk(true); return deskDialog();
    case "track": {
      const mail = await api("item.get", {id});
      await refreshDesk(true);
      const tracked = deskData.followups.find(row => row.source === id);
      return dialog("회신 대기 등록", '<form id="desk-track" class="stack"><p>' + E(mail.title)
        + '</p><input type="hidden" name="source" value="' + E(id) + '">'
        + wfield("상대방 · 선택", "contact", tracked?.contact || "", "text", 'maxlength="180"')
        + wfield("회신 확인 기한", "due", tracked?.due || deskData.next_due, "date", "required")
        + wsubmit("회신 추적 저장") + '</form>');
    }
    case "followup": return followupDialog(deskData?.followups.find(row => row.id === id));
    case "done": await api("desk.followup", {id,choice:"done"}); await refresh(); await refreshDesk(true); return deskDialog();
    case "news-settings": return newsSettings();
    case "news-refresh": await api("newsletter.refresh"); return refresh();
    case "news-remove": await api("newsletter.save", {remove:true}); closeDialog(); return refresh();
    case "law-settings": return lawSettings();
    case "law-case": return lawSettings(id);
    case "law-refresh": {
      const result = await api("legal.watch.refresh");
      await refresh(); lawSettings();
      return toast(result.authorized ? "관심 법령 조회를 마쳤습니다." : "노무자문에서 법제처 연동을 설정해 주세요.");
    }
    case "law-remove":
      await api("legal.watch", {...data.legal_watch.watches[Number(id)], remove:true});
      await refresh(); return lawSettings();
    case "rules": await refreshDesk(true); return rulesDialog(deskData.rules);
    case "case": return caseDialog(id);
    case "unlink":
      await api("desk.link", {case:caseCard.id,kind:button.dataset.kind,ref:id,remove:true}); return caseDialog(caseCard.id);
    case "focus": return focusDialog(data.tasks.find(t => t.id === id));
    case "hours": return dialog("캘린더 업무 시간", '<form id="desk-hours" class="stack"><p>평일에 검토 시간을 찾을 범위를 지정합니다.</p>'
      + wfield("시작", "start", data.focus_hours.start, "time", "required")
      + wfield("종료", "end", data.focus_hours.end, "time", "required") + wsubmit("저장") + '</form>');
  }
}

async function deskSubmit(form, d, button) {
  const id = form.getAttribute("id");
  if (id.startsWith("desk-focus-book-")) {
    await api("calendar.focus.book", {...d,confirmed:true});
    const calendar = await api("calendar.sync");
    closeDialog(); await refresh();
    return toast(calendar.changes?.length ? "검토 시간을 등록 대기열에 넣었습니다." : "Google 캘린더에 검토 시간을 등록했습니다.");
  }
  switch (id) {
    case "desk-candidate-save":
      await api("desk.decide", {...d,choice:d.task ? "link" : "save"}); await refresh(); await refreshDesk(true); return deskDialog();
    case "desk-track":
      await api("desk.track", d); await refresh(); await refreshDesk(true); return deskDialog();
    case "desk-manual-reply":
      await api("desk.followup", {...d,choice:"reply"}); await refreshDesk(true); return deskDialog();
    case "desk-news-search": return newsSettings((await api("newsletter.pages", d)).pages);
    case "desk-news-save": {
      const [kind, source] = d.selection ? d.selection.split(":") : [d.kind, d.source];
      await api("newsletter.save", {kind,source}); closeDialog(); return refresh();
    }
    case "desk-law-save":
      await api("legal.watch", d); await api("legal.watch.refresh"); await refresh(); return lawSettings(d.case);
    case "desk-rules": {
      const result = await api("desk.rules", {...d,preview:button?.value === "preview"});
      if (result.sample) return rulesDialog(result.rules, result.sample);
      closeDialog(); await refreshDesk(true); return toast("개인 업무 규칙을 저장했습니다.");
    }
    case "desk-case-type": return linkOptions(d.kind);
    case "desk-case-link": await api("desk.link", d); return caseDialog(d.case);
    case "desk-focus-slots": return focusDialog(data.tasks.find(t => t.id === d.task), d.minutes, (await api("calendar.focus.slots", d)).slots);
    case "desk-hours": await api("calendar.focus.hours", d); closeDialog(); return refresh();
  }
}
