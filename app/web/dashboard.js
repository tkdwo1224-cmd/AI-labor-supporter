const accountNames = ["Gmail", "네이버", "다음", "Notion"];
const authLabels = {
  ready: "로그인됨", checking: "확인 중", error: "확인 실패",
  signed_out: "로그인 필요", missing: "설치 필요",
};
const authState = () => data.dashboard?.auth || "checking";

function statusHeader() {
  const auth = authState();
  const connected = accountNames.filter(s => data.connections[s]);
  const review = accountNames.some(s => data.configured?.[s] && !data.connections[s]);
  const authAction = { signed_out: "codex-login", missing: "install-codex", error: "codex.check" }[auth];
  const codex = "AI 연결 · " + authLabels[auth];
  const html = (authAction
    ? btn(authAction, codex, "health needs")
    : `<span class="health ${auth === "ready" ? "online" : ""}">${codex}</span>`) +
    btn("account-overview", review ? "계정 연결 · 확인 필요" : connected.length ? `계정 연결 · ${connected.length}개` : "계정 연결",
      "health" + (review ? " needs" : connected.length ? " online" : ""));
  const host = $("#health");
  if (host.dataset.signature !== html) {
    host.innerHTML = html;
    host.dataset.signature = html;
  }
  if ($("#settings-auth")) $("#settings-auth").textContent = authLabels[auth];
}

function accountRows() {
  const hints = { Gmail: "Gmail에서 업무 메일을 가져옵니다.", 네이버: "네이버 메일에서 업무를 확인합니다.",
    다음: "다음 메일에서 업무를 확인합니다.", Notion: "공유한 페이지에서 업무 자료를 가져옵니다." };
  return accountNames.map(name => {
    const sync = data.settings["sync_" + name] || {};
    const connected = data.connections[name];
    const choosePage = awaitingNotionPage(name);
    const configured = data.configured?.[name];
    const active = configured || choosePage;
    const auth = sync.error && /인증|토큰|로그인|권한|401|403/.test(sync.error);
    const status = sync.error ? (auth ? "인증 또는 권한 확인 필요" : "가져오기 실패") :
      connected ? "연결됨" : choosePage ? "인증됨 · 페이지 선택 필요" : configured ? "첫 가져오기 대기" : "";
    const action = choosePage ? "notion-picker" : active && !auth ? "sync" : "connect";
    const label = choosePage ? "페이지 선택" : auth ? "연결 다시 확인" :
      sync.error ? "다시 가져오기" : active ? "지금 가져오기" : "연결 방법 보기";
    const last = sync.at ? "마지막 성공 " + relativeDate(sync.at) : "";
    const title = status ? name + " · " + status : name;
    return `<div class="item account-row"><div class="grow"><strong>${E(title)}</strong><small>${E([last, sync.error || (!connected ? hints[name] : "")].filter(Boolean).join(" · "))}</small></div><div class="actions">${btn(action, label, "secondary", name)}${active ? btn("disconnect", "연결 해제", "iconbtn", name) : ""}</div></div>`;
  }).join("");
}

function accountOverview() {
  dialog("계정 연결", '<div id="account-overview"><div class="actions">'
    + btn("personal-accounts", "Google·계정 설정") + "</div>" + accountRows() + "</div>");
}

function firstSteps() {
  return `<section class="focus daily first-steps"><div><h2>하루 비서 시작하기</h2><p>첫 일정을 추가해 오늘 챙길 일을 정리해 보세요.</p>
    <div class="actions">${btn("new", "첫 일정 추가", "primary")}${btn("demo", "예시로 둘러보기")}${btn("account-overview", "계정 연결")}</div>
    <div class="actions">${btn("restore-guide", "암호화 백업에서 복원", "iconbtn")}${btn("onboarding-done", "나중에", "iconbtn")}</div>
    </div><img src="/haru.png" alt="" width="104" height="104"></section>`;
}

function exampleDemo() {
  dialog("하루 비서 예시", `<div class="stack demo"><p class="muted">이 화면의 일정과 메모는 연습용입니다.</p>
    <section class="card"><h3>하루 브리핑</h3><p>오전 11시에 마감하는 수정안부터 확인하고, 오후 회의 전에 회신을 챙기세요.</p></section>
    <section class="card"><h3>오늘의 업무 · AI 추천순</h3>
      <label class="inline"><input type="checkbox">오전 11시 · 근로계약서 수정안 검토</label>
      <label class="inline"><input type="checkbox">오후 3시 · 교육 일정 회신</label></section>
    <section class="card"><h3>채팅 자동 메모</h3><p>채팅 예시 · “금요일까지 점검표를 검토하기로 했어.”</p>
      <details><summary>저장된 예시 메모 보기</summary><p>금요일까지 점검표 검토</p></details></section>
    ${btn("demo-new", "내 첫 일정 추가", "primary")}</div>`);
}

function restoreGuide() {
  dialog("암호화 백업에서 복원", `<div class="stack"><p>다른 PC에서 저장한 <strong>.albackup</strong> 파일과 백업 암호를 준비하세요.</p>
    <p>파일을 확인하면 일정·대화·메모·도구의 실제 복원 건수를 보여줍니다. 복원을 승인하면 이 PC의 데이터가 백업 시점으로 바뀝니다.</p>
    <p class="muted">메일·Notion·Codex 인증 정보와 엘박스 로그인은 새 PC에서 따로 연결합니다. Windows 계정에 묶인 자문은 복원 가능 여부를 확인 화면에 표시합니다.</p>
    <div class="actions">${btn("restore", "백업 파일 선택", "primary")}${btn("close", "닫기")}</div></div>`);
}

function feedSection(news, group, name) {
  const sources = news.filter(s => s.group === group);
  const items = sources.flatMap(s => (s.rows || []).map(row => ({...row, source: s.name})))
    .sort((a,b) => b.date.localeCompare(a.date));
  const seen = new Set();
  const rows = items.filter(row => {
    const key = row.stage + "|" + row.url;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  const item = row => {
    const dates = row.announced ? `공포 ${row.announced} · 시행 ${row.effective}` :
      row.date ? (row.date.length === 10 ? row.date : relativeDate(row.date)) : "게시 시각 미제공";
    return `<a class="headline" href="${E(row.url)}" target="_blank" rel="noopener noreferrer"><small>${E(row.stage)} · ${E(row.source)}</small><strong>${E(row.title)}</strong><small>${E(dates)}</small></a>`;
  };
  const status = sources.map(s => {
    const last = s.at ? "마지막 성공 " + relativeDate(s.at) : "";
    return `<li>${E(s.name)} · ${E([s.loading ? "조회 중" : s.error || "", last || (!s.loading && !s.error ? "조회 대기" : ""), s.error && s.checked ? "확인 " + relativeDate(s.checked) : ""].filter(Boolean).join(" · "))}</li>`;
  }).join("");
  const failed = sources.filter(s => s.error).length;
  const detailKey = group + "-sources";
  const moreKey = group + "-items";
  return `<section class="card feeds"><h3>${icon(group === "official" ? "advisory" : "inbox")}${name}</h3>
    ${rows.length ? rows.slice(0, 4).map(item).join("") : `<p class="muted">${sources.some(s => s.loading) ? "최신 소식을 확인하고 있습니다." : failed ? "표시할 소식이 없습니다. 출처 상태를 확인해 주세요." : "아직 수신된 관련 소식이 없습니다."}</p>`}
    ${rows.length > 4 ? `<details data-detail="${moreKey}" ${expandedFeeds.has(moreKey) ? "open" : ""}><summary>소식 더 보기 (${rows.length - 4})</summary>${rows.slice(4).map(item).join("")}</details>` : ""}
    <details data-detail="${detailKey}" ${expandedFeeds.has(detailKey) ? "open" : ""}><summary>출처별 확인 시각${failed ? " · " + failed + "곳 조회 실패" : ""}</summary><ul>${status}</ul></details></section>`;
}

const expandedFeeds = new Set();
document.addEventListener("toggle", e => {
  const k = e.target.dataset?.detail;
  if (k && e.target.isConnected) {
    if (e.target.open) expandedFeeds.add(k);
    else expandedFeeds.delete(k);
  }
}, true);

function dashboardHome() {
  const dash = data.dashboard || {}, day = dash.day || today();
  const open = data.tasks.filter(t => t.status !== "done");
  const rows = open.filter(t => t.due.slice(0, 10) <= day || t.status === "waiting");
  const eligible = new Map(rows.map(t => [t.id,t]));
  const brief = dash.briefing || {};
  const order = (brief.order || []).filter(r => eligible.has(r.id));
  const reasons = new Map(order.map(r => [r.id, r.reason]));
  const ranked = [...order.map(r => eligible.get(r.id)), ...rows.filter(t => !reasons.has(t.id))];
  const upcoming = open.filter(t => !eligible.has(t.id));
  const meetings = (data.calendar?.events || []).filter(r => r.start.slice(0, 10) === day);
  const status = order.length ? "AI 추천순" : "마감순으로 표시 중";
  const summary = !rows.length ? "오늘 챙길 업무가 없습니다." : order.length ? brief.summary :
    dash.analyzing ? "등록된 업무를 바탕으로 오늘의 순서를 정리하고 있습니다." :
    "현재 등록된 기한과 회신 대기 상태를 확인하세요.";
  const blocks = {
    brief: data.onboarding ? "" : `<section class="focus daily briefing"><div><h2>하루 브리핑</h2><p>${E(summary)}</p></div><img src="/haru.png" alt="" width="104" height="104"></section>`,
    agenda: data.onboarding ? "" : `<section class="agenda"><div class="sectionhead"><h2>오늘의 업무</h2>${rows.length ? `<span class="muted small">${status} · ${rows.length}건</span>` : ""}</div>
    ${taskList(ranked, reasons)}
    ${meetings.length ? '<section class="card stack space"><h3>오늘 Google 일정</h3>' +
      meetings.map(r => wrow(r.title, r.all_day ? "종일" : r.start.slice(11) + " ~ " + r.end.slice(11))).join("") +
      '</section>' : ""}
    ${upcoming.length ? `<details class="upcoming" data-detail="upcoming" ${expandedFeeds.has("upcoming") ? "open" : ""}><summary>다음 일정 · ${upcoming.length}건</summary>${taskList(upcoming)}</details>` : ""}</section>`,
    news: `<section class="dashboard-news">
    <div class="sectionhead"><h2>노동관계법령 소식</h2>${btn("news.refresh", "지금 새로고침")}</div>
    <div class="splitgrid">${feedSection(dash.news || [], "official", "공식 발표")}${feedSection(dash.news || [], "press", "언론 보도")}</div>
    </section>`,
    review: '<div id="desk-home">' + deskHome() + '</div>',
    followups: '<div id="desk-followups">' + followupHome() + '</div>',
    newsletter: newsletterHome(),
    law: legalNoticesHome(),
  };
  const layout = homeLayout();
  const panel = id => {
    const content = blocks[id];
    if (!content) return "";
    if (!layout.folded.includes(id)) return content;
    const detail = "panel-" + id;
    return `<details class="card home-folded" data-detail="${detail}" ${expandedFeeds.has(detail) ? "open" : ""}><summary>${homePanelNames[id]}</summary>${content}</details>`;
  };
  const inGrid = ["brief", "agenda", "news"].filter(id => !layout.pinned.includes(id));
  const gridClass = !data.onboarding && inGrid.length === 3 && !inGrid.some(id => layout.folded.includes(id)) ? "" : " dashboard-reordered";
  return `<p class="eyebrow">${new Date().toLocaleDateString("ko-KR", {year:"numeric", month:"long", day:"numeric", weekday:"long"})}</p>
    ${heading("오늘", data.onboarding ? "" : `<div class="actions">${btn("personal-home-controls", "오늘 화면 설정")}${btn("new", icon("plus") + " 일정 추가", "primary")}</div>`)}
    ${data.onboarding ? firstSteps() : ""}
    ${layout.pinned.length ? `<div class="stack home-pinned">${layout.pinned.map(panel).join("")}</div>` : ""}
    <div class="dashboard-grid${gridClass}">${inGrid.map(panel).join("")}</div>
    ${["review","followups","newsletter","law"].filter(id => !layout.pinned.includes(id)).map(panel).join("")}`;
}

function memoControls(m) {
  return `<div class="memo"><div class="grow"><small>메모 저장됨</small><div>${E(m.body)}</div></div>${btn("memo-edit", "수정", "iconbtn", m.message_id)}${btn("memo-delete", "취소", "iconbtn", m.message_id)}</div>`;
}

function memoList() {
  dialog("업무 메모", '<div id="memo-list">' + (data.memos.length ?
    data.memos.map(memoControls).join("") : empty("저장된 업무 메모가 없습니다.")) + "</div>");
}
