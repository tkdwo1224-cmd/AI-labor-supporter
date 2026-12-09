const accountNames = ["Gmail", "네이버", "다음", "Notion"];
const authLabels = {
  ready: "로그인됨", checking: "확인 중", error: "확인 실패",
  signed_out: "로그인 필요", missing: "설치 필요",
};
const authState = () => data.dashboard?.auth || "checking";

function statusHeader() {
  const auth = authState();
  const count = accountNames.filter(s => data.connections[s]).length;
  const connectionHint = count === 4 ? "" : " · 연결 권장";
  const authAction = { signed_out: "codex-login", missing: "install-codex", error: "codex.check" }[auth];
  const codex = "Codex CLI · " + authLabels[auth];
  const html = (authAction
    ? btn(authAction, codex, "health needs")
    : `<span class="health ${auth === "ready" ? "online" : ""}">${codex}</span>`) +
    btn("account-overview", `연결 계정 ${count}/4${connectionHint}`, "health" + (count ? " online" : " needs"));
  const host = $("#health");
  if (host.dataset.signature !== html) {
    host.innerHTML = html;
    host.dataset.signature = html;
  }
  if ($("#settings-auth")) $("#settings-auth").textContent = authLabels[auth];
}

function accountOverview() {
  const hints = { Gmail: "Gmail에서 업무 메일을 가져옵니다.", 네이버: "네이버 메일에서 업무를 확인합니다.",
    다음: "다음 메일에서 업무를 확인합니다.", Notion: "공유한 페이지에서 업무 자료를 가져옵니다." };
  const rows = accountNames.map(name => {
    const sync = data.settings["sync_" + name] || {};
    const connected = data.connections[name];
    const choosePage = awaitingNotionPage(name);
    const status = sync.error ? "동기화 실패" : connected ? "연결됨" : choosePage ? "인증됨 · 페이지 선택 필요" : "미연결";
    const action = choosePage ? "notion-picker" : connected ? "sync" : "connect";
    const label = choosePage ? "페이지 선택" : connected ? "지금 동기화" : sync.error ? "연결 설정" : "연결";
    const last = sync.at ? "마지막 성공 " + relativeDate(sync.at) : "";
    return `<div class="item"><div class="grow"><strong>${E(name)} · ${E(status)}</strong><small>${E([last, sync.error || (!connected ? hints[name] : "")].filter(Boolean).join(" · "))}</small></div>${btn(action, label, "secondary", name)}</div>`;
  });
  dialog("계정 연결 상태", '<div id="account-overview">' + rows.join("") + "</div>");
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
  const status = order.length ? "AI 추천순" : "마감순으로 표시 중";
  const summary = !rows.length ? "오늘 챙길 업무가 없습니다." : order.length ? brief.summary :
    dash.analyzing ? "등록된 업무를 바탕으로 오늘의 순서를 정리하고 있습니다." :
    "현재 등록된 기한과 회신 대기 상태를 확인하세요.";
  return `<p class="eyebrow">${new Date().toLocaleDateString("ko-KR", {year:"numeric", month:"long", day:"numeric", weekday:"long"})}</p>
    ${heading("오늘", btn("new", icon("plus") + " 일정 추가", "primary"))}
    <section class="focus daily"><div><h2>하루 브리핑</h2><p>${E(summary)}</p></div><img src="/haru.png" alt="" width="104" height="104"></section>
    <section class="agenda"><div class="sectionhead"><h2>오늘의 업무</h2>${rows.length ? `<span class="muted small">${status} · ${rows.length}건</span>` : ""}</div>
    ${taskList(ranked, reasons)}
    ${upcoming.length ? `<details class="upcoming" data-detail="upcoming" ${expandedFeeds.has("upcoming") ? "open" : ""}><summary>다음 일정 · ${upcoming.length}건</summary>${taskList(upcoming)}</details>` : ""}</section>
    <div class="sectionhead"><h2>노동관계법령 소식</h2>${btn("news.refresh", "지금 새로고침")}</div>
    <div class="splitgrid">${feedSection(dash.news || [], "official", "공식 발표")}${feedSection(dash.news || [], "press", "언론 보도")}</div>`;
}

function memoControls(m) {
  return `<div class="memo"><div class="grow"><small>메모 저장됨</small><div>${E(m.body)}</div></div>${btn("memo-edit", "수정", "iconbtn", m.message_id)}${btn("memo-delete", "취소", "iconbtn", m.message_id)}</div>`;
}

function memoList() {
  dialog("업무 메모", '<div id="memo-list">' + (data.memos.length ?
    data.memos.map(memoControls).join("") : empty("저장된 업무 메모가 없습니다.")) + "</div>");
}
