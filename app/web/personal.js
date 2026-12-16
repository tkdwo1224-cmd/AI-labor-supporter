"use strict";

const workspaceFeatures = {
  calendar: "Google 캘린더",
  drive: "Google Drive 검색",
  drive_write: "Google Drive에 새 파일 저장",
  drive_pick: "Google Drive 파일 선택",
  memo: "내 PC 간 메모 동기화",
};
let memoData;
let driveResult = null;
let driveQuery = "";
let driveBrief = "";
let latestDriveDraft;
let archiveData;
let archiveFilters = {};
let archiveRecord;
let archivePickerFlow = "";
let memoPhotos = [];
let memoPhotoGeneration = 0;
let editingField = null;

const wbtn = (action, title, id = "", style = "secondary") => btn("ws-" + action, title, style, id);
const wfield = (label, name, value = "", type = "text", extra = "") =>
  '<label>' + E(label) + '<input type="' + type + '" name="' + name + '" value="' + E(value) + '" ' + extra + '></label>';
const wtext = (label, name, value = "", max = 1000, required = false) =>
  '<label>' + E(label) + '<textarea name="' + name + '" maxlength="' + max + '" rows="4" ' +
  (required ? "required" : "") + '>' + E(value) + '</textarea></label>';
const wselect = (label, name, choices, current) =>
  '<label>' + E(label) + '<select name="' + name + '">' + opts(choices, current) + '</select></label>';
const wsubmit = (label) => '<button type="submit" class="primary">' + E(label) + '</button>';
const wcheck = (label, name = "confirmed") =>
  '<label class="inline"><input type="checkbox" required name="' + name + '">' + E(label) + '</label>';
const wrow = (title, subtitle, controls = "") =>
  '<div class="item"><div class="grow"><strong>' + E(title) + '</strong><small>' + E(subtitle) +
  '</small></div><div class="actions">' + controls + '</div></div>';

function blobDownload(filename, content, mime) {
  const raw = atob(content);
  const pieces = [];
  for (let i = 0; i < raw.length; i += 8192) {
    pieces.push(Uint8Array.from(raw.slice(i, i + 8192), s => s.charCodeAt(0)));
  }
  const url = URL.createObjectURL(new Blob(pieces, {type: mime}));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function workspaceSettings() {
  return '<section class="card stack space"><h2>개인 업무 연결</h2>' +
    Object.entries(workspaceFeatures).map(([k, title]) =>
      wrow(title, data.google?.[k]?.email || "연결 필요", data.google?.[k]
        ? wbtn("google-check", "연결 확인", k) + wbtn("disconnect", "연결 해제", k)
        : wbtn("connect", "연결", k))).join("") +
    '<div class="actions">' + wbtn("calendar-settings", "일정·마감 캘린더 설정") +
    wbtn("digest", "Gmail 일일 요약 설정") + '</div></section>';
}

function workspaceConnect(feature, manual = false) {
  if (feature === "drive_pick" && !manual && ["drive_pick", "drive_write", "drive", "calendar"].some(key => data.google?.[key]))
    return startWorkspaceApproval({feature,use_saved:true});
  if (data.google_managed && !manual) return startWorkspaceApproval({feature, managed:true});
  const same = data.google?.[feature]?.project || Object.values(data.google || {})[0]?.project || "";
  dialog(workspaceFeatures[feature] + " 연결", '<form id="ws-google" class="stack">' +
    '<p>본인 Google Cloud 프로젝트에서 기능에 맞는 API를 사용 설정하고 데스크톱 앱 OAuth 클라이언트를 만드세요. 같은 Google 계정과 앱 정보를 다른 PC에서도 사용하세요.</p>' +
    '<p><a href="https://support.google.com/cloud/answer/15549945" target="_blank" rel="noreferrer">Google 개인 모드 설정 가이드 ↗</a></p>' +
    (feature === "drive" ? '<p>Drive 전체 읽기 권한을 사용합니다. 검색 결과에서 고른 문서의 발췌를 확인한 뒤 AI로 보낼 수 있습니다.</p>' : "") +
    '<input name="feature" type="hidden" value="' + E(feature) + '">' +
    wfield("데스크톱 앱 클라이언트 ID", "client_id", same, "text", "required") +
    wfield("클라이언트 보안 비밀", "client_secret", "", "password", 'autocomplete="off"') + wsubmit("Google 권한 연결 시작") + '</form>');
}

async function startWorkspaceApproval(args) {
  const flow = await api("google.start", args);
  if (args.feature === "drive_pick") archivePickerFlow = flow.flow;
  dialog("Google 연결 확인", '<div class="stack"><p>Google 계정에서 필요한 권한을 승인한 뒤 연결을 확인하세요.</p>'
    + (args.feature === "drive_pick" ? '<p class="muted">Google이 앱 접근을 직접 차단하면 해당 화면의 오류 코드를 확인하세요. Drive에서 내려받은 자료는 여기에서 로컬 파일로 가져올 수 있습니다.</p>' : "") +
    '<div class="actions"><a class="button primary" target="_blank" rel="noopener noreferrer" href="' +
    E(flow.url) + '">Google 권한 승인 열기 ↗</a>' + wbtn("oauth-check", "연결 확인", flow.flow) +
    wbtn("google-manual", "앱 정보 변경", args.feature)
    + (args.feature === "drive_pick" ? wbtn("archive-add-files", "로컬 파일·Markdown 가져오기") : "") + '</div></div>');
}

async function checkWorkspace(feature) {
  const result = await api("google.check", {feature});
  if (result.state === "connect") return workspaceConnect(feature);
  if (result.state === "ready") {
    if (feature === "calendar") return calendarSettings(result.calendars);
    closeDialog();
    return toast(workspaceFeatures[feature] + " 조회에 성공했습니다.");
  }
  const action = result.state === "reauthorize" ? wbtn("google-reauthorize", "저장된 앱으로 다시 연결", feature, "primary") :
    result.state === "client_setup" ? wbtn("google-manual", "앱 정보 변경", feature, "primary") :
    wbtn("google-check", "다시 확인", feature, "primary");
  const help = result.setup_url
    ? '<a href="' + E(result.setup_url) + '" target="_blank" rel="noopener noreferrer">Google Cloud 설정 열기 ↗</a>' : "";
  dialog(workspaceFeatures[feature] + " 연결 확인", '<p>' + E(result.message) +
    '</p><div class="actions space">' + action + help +
    (result.state === "reauthorize" ? wbtn("google-manual", "앱 정보 변경", feature) : "") + '</div>');
}

function googleCalendarSection(showEvents = true) {
  const info = data.calendar || {};
  const connected = data.google?.calendar;
  const events = (info.events || []).filter(r => r.start.slice(0, 10) >= today()).slice(0, 40);
  return '<section class="card stack space"><h2>Google 캘린더</h2>' +
    (info.configured ? '<small class="muted">' + E(info.sync.at ? "최근 동기화 " + info.sync.at : "동기화 대기") + '</small>' : "") +
    (info.sync?.error ? '<p class="err">' + E(info.sync.error) + '</p>' : "") +
    '<div class="actions">' + (connected ? wbtn("calendar-settings", "캘린더 선택") : wbtn("connect", "Google 캘린더 연결", "calendar")) +
    (info.configured ? wbtn("new-meeting", "회의 등록", "", "primary") + wbtn("calendar-sync", "새로고침") + wbtn("digest", "Gmail 일일 요약") : "") + '</div>' +
    ((info.changes || []).length ? '<details open><summary>등록 대기 또는 실패 ' + info.changes.length + '건</summary><ul>' +
      info.changes.map(r => '<li>' + E(r.problem || "등록 대기 중") + '</li>').join("") + '</ul></details>' : "") +
    (showEvents ? events : []).map(r => wrow(r.title, r.start.replace("T", " ") + (r.all_day ? " · 종일" : " ~ " + r.end.replace("T", " ")),
      r.editable ? wbtn("event-edit", "수정", r.id) + wbtn("event-delete", "삭제", r.id) : "")).join("") +
    (showEvents && info.configured && !events.length ? empty("표시할 Google 일정이 없습니다.") : "") + '</section>';
}

function calendarProposal(items, requestId = crypto.randomUUID()) {
  dialog("일정과 마감 업무 확인", '<form id="ws-calendar-submit" class="stack"><input type="hidden" name="request_id" value="' + E(requestId) + '">' +
    items.map(item => '<fieldset class="card stack" data-cal-item><legend>' + (item.kind === "deadline" ? "마감 업무" : "Google 캘린더 회의") + '</legend>' +
      '<input type="hidden" name="id" value="' + E(item.id || "") + '"><input type="hidden" name="action" value="' + E(item.action || "create") + '">' +
      '<input type="hidden" name="kind" value="' + E(item.kind || "meeting") + '">' +
      wfield("제목", "title", item.title, "text", 'maxlength="240" required') +
      (item.action === "delete" ? "" : '<div class="pair">' +
        wfield(item.kind === "deadline" ? "마감 · 한국시간" : "시작 · 한국시간", "start", item.start, "text", 'placeholder="2026-12-21T14:00 또는 2026-12-21" required') +
        (item.kind !== "deadline" ? wfield("종료 · 종일 일정은 다음 날짜", "end", item.end, "text", 'placeholder="시작 30분 후가 기본값"') : "") + '</div>') +
      (item.kind === "deadline" && data.calendar?.settings?.deadlines
        ? wfield("휴대전화 알림에 사용할 제목 · 선택", "mobile_label", "", "text", 'maxlength="160" placeholder="예시. 검토 업무 마감"') : "") +
      '</fieldset>').join("") +
    wcheck("날짜·시간과 대상 캘린더를 확인했습니다.") + wsubmit("확인 후 반영") + '</form>');
}

function calendarSettings(calendars) {
  if (!calendars.length) {
    return dialog("일정·마감 캘린더 선택", '<p>이 계정에서 직접 소유한 캘린더가 없습니다. Google 캘린더에서 사용할 캘린더를 만든 뒤 다시 확인하세요.</p>' +
      wbtn("google-check", "다시 확인", "calendar"));
  }
  const defaults = data.calendar.settings || {};
  const options = calendars.map(r => [r.id, r.title]);
  const target = calendars.find(r => r.id === defaults.calendar)?.id || calendars.find(r => r.primary)?.id || options[0][0];
  dialog("일정·마감 캘린더 선택", '<form id="ws-calendar-settings" class="stack">' +
    wselect("회의를 등록할 캘린더", "calendar", options, target) +
    wselect("휴대전화 업무 마감용 비공개 캘린더", "deadlines", [["", "사용 안 함"], ...options], defaults.deadlines || "") +
    '<p>마감용 캘린더는 Google 캘린더에서 공유 없이 별도로 만든 뒤 선택하세요.</p>' +
    wsubmit("캘린더 설정 저장") + '</form>');
}

function digestDialog() {
  const prefs = data.calendar?.settings || {};
  dialog("Gmail 일일 요약 설정", '<div class="stack"><p>본인 Google 계정이 한국시간 오전 8시 15분~8시 45분 전후에 오늘 일정과 마감을 읽어 본인에게 메일을 보냅니다.</p>' +
    '<ol><li><a href="https://script.google.com/home" target="_blank" rel="noreferrer">Google Apps Script ↗</a>에서 새 프로젝트를 만듭니다.</li>' +
    '<li><a href="/haru-digest.gs" download>요약 스크립트</a>를 Code.gs에, <a href="/haru-digest-manifest.json" download>권한 설정 파일</a>을 appsscript.json에 붙여 넣습니다. 프로젝트 설정에서 매니페스트 표시를 켤 수 있습니다.</li>' +
    '<li>같은 프로젝트의 스크립트 속성에 CALENDAR_ID' + (prefs.deadlines ? '와 DEADLINE_ID' : "") + '를 입력합니다.</li>' +
    '<li>sendHaruTest를 실행해 테스트 메일을 받은 뒤 installHaruDigest를 한 번 실행합니다. 중지하려면 stopHaruDigest를 실행하세요.</li></ol>' +
    (prefs.calendar ? '<pre class="ad-preview">' + E("CALENDAR_ID=" + prefs.calendar + (prefs.deadlines ? "\nDEADLINE_ID=" + prefs.deadlines : "")) + '</pre>' :
      wbtn("calendar-settings", "먼저 캘린더 선택")) + '</div>');
}

async function loadMemos() {
  memoData = await api("memo.list");
  if (view === "memos") render();
}
function memoPage() {
  const sync = memoData || {notes: data.memos};
  return heading("내 메모 관리", wbtn("memo-add", "메모 남기기", "", "primary")) +
    '<section class="card stack"><div class="actions">' + wbtn("memo-setup", sync.paired ? "복구 키 확인" : "내 PC 간 연결") +
    (sync.enabled ? wbtn("memo-sync", "지금 동기화") : "") + '</div>' +
    (sync.enabled ? '<small class="muted">' + E((sync.sync?.at || "첫 동기화 대기") + " · 전송 대기 " + sync.pending + "건") + '</small>' : "") +
    (sync.sync?.error ? '<p class="err">' + E(sync.sync.error) + '</p>' : "") +
    sync.notes.map(m => wrow(m.body || "사진 메모", m.at, m.conflicts?.length
      ? wbtn("memo-conflict", "수정본 비교", m.message_id)
      : wbtn("memo-edit", "수정", m.message_id) + wbtn("memo-delete", "삭제", m.message_id))
      + (m.photos?.length ? '<div class="actions">' + m.photos.map((photo, index) => wbtn("memo-photo", "사진 " + (index + 1), photo)).join("") + '</div>' : "")).join("") +
    (!sync.notes.length ? empty("채팅에서 저장한 메모와 직접 남긴 메모가 여기에 표시됩니다.") : "") + '</section>';
}
async function memoEditor(m = {}) {
  memoPhotos = (m.photos || []).map(id => ({id}));
  memoPhotoGeneration += 1;
  dialog(m.message_id === undefined ? "메모 남기기" : "메모 수정", '<form id="ws-memo-edit" class="stack">' +
    (m.message_id !== undefined ? '<input type="hidden" name="id" value="' + E(m.message_id) + '">' : "") +
    wtext("메모", "body", m.body, 1000).replace("<textarea", "<textarea data-enter-submit") +
    '<label>사진 첨부<input type="file" id="memo-photo-input" accept="image/png,image/jpeg,image/webp" multiple></label>' +
    '<small class="muted">사진을 붙여넣거나 끌어다 놓을 수 있습니다. 최대 3장 · Enter 저장 · Shift+Enter 줄바꿈</small>' +
    '<div id="memo-photo-preview" class="desk-photo-grid"></div><p id="memo-photo-status" class="muted" role="status"></p>' +
    wsubmit("저장") + '</form>');
  renderMemoPhotos();
  const generation = memoPhotoGeneration;
  for (const photo of memoPhotos) {
    try {
      const file = await api("memo.photo", {id:photo.id});
      if (memoPhotoGeneration !== generation) return;
      photo.preview = memoPhotoUrl(file);
      renderMemoPhotos();
    } catch (err) {
      if (memoPhotoGeneration === generation && $("#memo-photo-status")) $("#memo-photo-status").textContent = err.message;
    }
  }
}

function memoPhotoUrl(file) {
  if (!/^image\/(png|jpeg|webp)$/.test(file.mime)) throw Error("지원하지 않는 사진입니다.");
  return "data:" + file.mime + ";base64," + file.content;
}
function renderMemoPhotos() {
  const preview = $("#memo-photo-preview");
  if (!preview) return;
  preview.innerHTML = memoPhotos.map((photo, i) => '<figure>'
    + (photo.preview ? '<img src="' + E(photo.preview) + '" alt="첨부 사진 ' + (i + 1) + '">' : "")
    + wbtn("memo-remove-photo", "사진 " + (i + 1) + " 제거", i) + '</figure>').join("");
}
async function prepareMemoPhoto(file) {
  if (!/^image\/(png|jpeg|webp)$/.test(file.type) || file.size > 20_000_000)
    throw Error("20 MB 이하의 PNG, JPEG 또는 WebP 사진을 선택해 주세요.");
  const bitmap = await createImageBitmap(file);
  try {
    const canvas = document.createElement("canvas");
    const start = Math.min(1, 1800 / Math.max(bitmap.width, bitmap.height));
    let preview;
    for (const step of [1, 0.75, 0.5, 0.33]) {
      canvas.width = Math.max(1, Math.round(bitmap.width * start * step));
      canvas.height = Math.max(1, Math.round(bitmap.height * start * step));
      canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      preview = canvas.toDataURL(step === 1 ? file.type : "image/jpeg", 0.85);
      if (preview.length < 500000) return {preview, content:preview.split(",")[1]};
    }
    throw Error("사진 크기가 큽니다. 크기를 줄여 다시 선택해 주세요.");
  } finally {
    bitmap.close();
  }
}
async function addMemoPhotos(files) {
  const form = $("#ws-memo-edit"), status = $("#memo-photo-status");
  if (!form || !status || !files.length) return;
  const generation = memoPhotoGeneration, submit = form.querySelector("[type=submit]");
  if (submit.disabled) return;
  if (files.length + memoPhotos.length > 3) {
    status.textContent = "사진은 최대 3장까지 첨부할 수 있습니다.";
    return;
  }
  submit.disabled = true;
  status.textContent = "사진을 준비하고 있습니다.";
  try {
    const items = await Promise.all([...files].map(prepareMemoPhoto));
    if (form.isConnected && generation === memoPhotoGeneration) {
      memoPhotos.push(...items);
      renderMemoPhotos();
      status.textContent = "";
    }
  } catch (err) {
    if (form.isConnected) status.textContent = err.message || "사진을 열 수 없습니다.";
  } finally {
    submit.disabled = false;
  }
}
document.addEventListener("change", e => {
  if (e.target.id !== "memo-photo-input") return;
  const files = [...e.target.files];
  e.target.value = "";
  void addMemoPhotos(files);
});
document.addEventListener("paste", e => {
  if (!$("#ws-memo-edit")) return;
  const files = [...e.clipboardData.files].filter(file => file.type.startsWith("image/"));
  if (files.length) { e.preventDefault(); void addMemoPhotos(files); }
});
for (const event of ["dragover", "drop"]) document.addEventListener(event, e => {
  if (!e.target.closest("#ws-memo-edit") || !e.dataTransfer.types.includes("Files")) return;
  e.preventDefault();
  if (event === "drop") void addMemoPhotos(e.dataTransfer.files);
});

function drivePage() {
  return heading("Google Drive", '<div class="actions">' + wbtn("drive-local", "로컬 파일로 작성") +
    (latestDriveDraft ? wbtn("drive-last", "최근 초안 보기") : "") + '</div>') +
    '<form id="ws-drive-search" class="stack card">' +
    wfield("문서 이름 또는 본문 검색어", "query", driveQuery, "search", 'required maxlength="140"') +
    wtext("만들 문서의 조건 · 선택", "brief", driveBrief, 3000) +
    (data.google.drive ? wsubmit("Drive 전체에서 검색") : wbtn("connect", "Google Drive 연결", "drive")) + '</form>' +
    (driveResult ? '<section class="card stack space"><h2>참고 파일 선택</h2>' +
      (driveResult.incomplete ? '<p>일부 드라이브의 결과가 생략됐습니다. 파일명이나 키워드를 좁혀 다시 검색할 수 있습니다.</p>' : "") +
      driveResult.files.map(r => wrow(r.name, r.location + " · " + (r.modifiedTime || "").slice(0, 10),
        wbtn("drive-read", "참고 파일로 열기", r.id))).join("") +
      (driveResult.files.length ? "" : empty("일치하는 문서가 없습니다.")) + '</section>' : "");
}
function driveExcerpt(row) {
  dialog("Codex에 보낼 발췌 확인", '<form id="ws-drive-draft" class="stack"><p>' + E(row.title) + (row.truncated ? " · 발췌 일부 표시" : "") +
    '</p><input type="hidden" name="token" value="' + E(row.token) + '">' +
    wtext("참고 발췌 · 고객사명과 개인정보를 확인하세요", "excerpt", row.excerpt, 10000, true) +
    wtext("새 문서 작성 요청", "brief", driveBrief, 3000, true) +
    wcheck("이용 권한과 위 입력의 비식별 상태를 확인했으며, Codex에 전송합니다.") +
    wsubmit("새 문서 초안 만들기") + '</form>');
}

function showDriveDraft(row) {
  latestDriveDraft = row;
  dialog("새 DOCX 초안", '<div class="stack"><h3>' + E(row.filename) + '</h3><pre class="ad-preview">' + E(row.preview) + '</pre>' +
    '<div class="actions">' + wbtn("drive-download", "DOCX 다운로드", row.token, "primary") +
    wbtn("drive-upload", "Drive에 새 파일 저장", row.token) + '</div></div>');
}

const archiveStatuses = [["", "전체 상태"], ["approved", "승인본"], ["collecting", "접수"],
  ["reviewed", "승인 대기"], ["edited", "재검수 필요"], ["blocked", "보류"], ["reference", "기존 참고 자문"], ["document", "등록 파일"]];
const archiveExtensions = ".docx,.hwp,.hwpx,.pdf,.md,.markdown,.txt,.ppt,.pptx,.xlsx";
let archiveDriveResult;
let archiveDriveQuery = "";
function archiveStatus(key) {
  return archiveStatuses.find(row => row[0] === key)?.[1] || advisoryStatuses[key] || key;
}
async function loadArchive(filters = archiveFilters) {
  archiveFilters = filters;
  archiveData = await api("archive.find", filters);
  if (view === "archive") render();
}
function archivePage() {
  const v = archiveData || {records: [], fields: [], views: [], clients: []};
  const f = archiveFilters;
  return heading("자문 보관함", '<div class="actions">' + wbtn("archive-fields", "내 분류 설정") +
    wbtn("archive-transfer", "암호화 이동") + '</div>') +
    '<div class="actions space">' + wbtn("archive-add-files", "파일·Markdown 가져오기") +
    wbtn("archive-drive", "Google Drive에서 가져오기") +
    (v.total ? wbtn("archive-markdown", "검색 결과 Markdown 내보내기") : "") + '</div>' +
    '<form id="ws-archive-find" class="stack card">' +
    wfield("키워드 또는 문장으로 검색", "query", f.query, "search",
      'maxlength="500" placeholder="질의, 답변, 등록 파일 본문"') +
    '<div class="pair">' + wselect("자문처", "client", [["", "전체 자문처"], ...v.clients.map(c => [c, c])], f.client || "") +
    wselect("상태", "status", archiveStatuses, f.status || "") + '</div><div class="pair">' +
    wselect("기간 기준", "date_kind", [["inquiry", "문의일"], ["event", "발생일"], ["answer", "답변일"]], f.date_kind || "inquiry") +
    wfield("시작일", "since", f.since, "date") + wfield("종료일", "until", f.until, "date") + '</div><div class="pair">' +
    wselect("내 분류 필드", "field", [["", "전체"], ...v.fields.map(r => [r.id, r.name])], f.field || "") +
    wfield("분류 값", "value", f.value) + '</div><div class="actions">' +
    wsubmit("검색") + wbtn("archive-save-view", "이 검색을 보기로 저장") + '</div></form>' +
    (v.views.length ? '<div class="actions space">' + v.views.map(r => wbtn("archive-view", E(r.name), r.id)).join("") + '</div>' : "") +
    '<div class="sectionhead"><h2>자문 기록</h2><span class="stat">' + (v.total || 0) + '</span></div>' +
    v.records.map(r => wrow(r.question.slice(0, 150), [r.client, r.inquiry_on, r.answered_on, archiveStatus(r.status),
      r.matched.join(", ")].filter(Boolean).join(" · "), wbtn("archive-read", "열기", r.id))).join("") +
    (v.total > v.records.length ? '<p class="muted">상위 ' + v.records.length + '건을 표시합니다. Markdown에는 검색 조건에 맞는 모든 기록을 담습니다.</p>' : "") +
    (!v.records.length ? empty("해당 조건에 맞는 자문이 없습니다.") : "");
}
function relationGraph(row) {
  const relations = row.related.slice(0, 8);
  if (!relations.length) return empty("분류를 저장하거나 관련 자문을 연결하면 이곳에 표시됩니다.");
  const cx = 300, cy = 140;
  const nodes = relations.map((r, i) => {
    const angle = i * 2 * Math.PI / relations.length - Math.PI / 2;
    return {r, x: cx + Math.cos(angle) * 217, y: cy + Math.sin(angle) * 95};
  });
  return '<svg class="relation-graph" viewBox="0 0 600 280" role="img" aria-label="연결된 자문 관계도">' +
    nodes.map(n => '<line x1="' + cx + '" y1="' + cy + '" x2="' + n.x + '" y2="' + n.y + '"/>').join("") +
    '<circle class="relation-center" cx="300" cy="140" r="24"/><text x="300" y="145" text-anchor="middle">현재</text>' +
    nodes.map((n, i) => '<circle cx="' + n.x + '" cy="' + n.y + '" r="14"/><text x="' + n.x + '" y="' + (n.y + 5) +
      '" text-anchor="middle">' + (i + 1) + '</text>').join("") + '</svg>' +
    relations.map((r, i) => wrow((i + 1) + ". " + r.question, r.edges.join(" · "), wbtn("archive-read", "연결 열기", r.id))).join("");
}
function archiveDetail(row) {
  archiveRecord = row;
  dialog("자문 보관함", '<div class="stack"><h3>' + E(row.question) + '</h3><p>' +
    E([row.client, archiveStatus(row.status), row.inquiry_on && "문의 " + row.inquiry_on,
      row.event_date && "사안 " + row.event_date, row.answered_on && "답변 " + row.answered_on].filter(Boolean).join(" · ")) +
    '</p><div class="actions">' + wbtn("archive-profile", "자문처·날짜·분류 수정", row.id) +
    wbtn("archive-note", "후속 질의·답변 추가", row.id) +
    (row.kind === "case" ? wbtn("archive-case", "노무자문에서 열기", row.id) : "") + '</div>' +
    '<div class="actions">' + wbtn("archive-markdown", "Markdown 내보내기", row.id) +
    (row.filename?.toLowerCase().endsWith(".pdf") ? wbtn("archive-original", "PDF 다운로드", row.id) :
      row.answer ? wbtn("archive-print", "PDF로 인쇄", row.id) : "") +
    (row.filename && !row.filename.toLowerCase().endsWith(".pdf") ? wbtn("archive-original", "원본 다운로드", row.id) : "") +
    wbtn("archive-upload", "Drive에 저장", row.id) + '</div>' +
    (row.filename ? '<p class="muted">' + E(row.extraction || row.filename) + '</p>' : "") +
    (row.filename ? wbtn("archive-body", row.answer ? "검색용 본문 수정" : "검색용 본문 추가", row.id) : "") +
    (row.drive_id && /^[\w-]{1,180}$/.test(row.drive_id) ?
      '<a href="https://drive.google.com/open?id=' + E(row.drive_id) + '" target="_blank" rel="noreferrer">Drive 원본 열기 ↗</a>' : "") +
    (row.answer ? '<p class="note">' + E(row.answer) + '</p>' : "") +
    (row.properties ? '<p>' + E(row.fields.filter(f => row.properties[f.id]?.length).map(f =>
      f.name + " " + row.properties[f.id]).join(" · ")) + '</p>' : "") +
    '<details><summary>질의와 답변 버전 ' + row.history.length + '건</summary>' +
    row.history.map(r => '<details class="card space"><summary>' + E("v" + r.revision + " · " + archiveStatus(r.status) + " · " + r.at) +
      '</summary><p class="note">' + E(r.question) + '</p><p class="note">' + E(r.answer) + '</p></details>').join("") + '</details>' +
    (row.notes.length ? '<details><summary>후속 질의·답변 ' + row.notes.length + '건</summary>' +
      row.notes.map(n => '<p class="note">' + E(n.at + "\n" + n.question + "\n" + n.answer) + '</p>').join("") + '</details>' : "") +
    '<details open><summary>연결된 자문</summary>' + relationGraph(row) + '</details>'
    + '<div class="actions">' + btn("desk-case", "자문 업무 카드", "secondary", row.id) + '</div></div>');
}
function archiveDriveRows(result, related = false) {
  return (related && result.query ? '<p class="muted">검색어 · ' + E(result.query) + '</p>' : "") +
    (result.incomplete ? '<p class="muted">Drive 검색 일부만 완료됐습니다. 필요한 문서는 검색어를 좁혀 다시 찾으세요.</p>' : "") +
    (result.files.length ? result.files.map(file => {
      if (!/^[\w-]{1,180}$/.test(file.id)) return "";
      const link = '<a href="https://drive.google.com/open?id=' + E(file.id) + '" target="_blank" rel="noreferrer">원본 열기 ↗</a>';
      const enabled = file.capabilities?.canDownload !== false;
      return wrow(file.name, [file.location, relativeDate(file.modifiedTime)].filter(Boolean).join(" · "),
        link + (enabled ? wbtn("archive-drive-copy", "가져오기", file.id) +
        (file.native ? wbtn("archive-drive-pdf", "PDF로 가져오기", file.id) : "") : '<small>다운로드 권한 필요</small>'));
    }).join("") : empty("검색 조건에 맞는 Drive 문서가 없습니다."));
}
function archiveDriveDialog() {
  return dialog("자문 자료 가져오기", '<div class="stack"><div class="actions">'
    + wbtn("archive-drive-pick", "Google Drive에서 파일 선택", "", "primary")
    + wbtn("archive-add-files", "로컬 파일·Markdown 가져오기")
    + (!data.google?.drive ? wbtn("connect", "Drive 전체 검색 연결", "drive") : "") + '</div>'
    + (data.google?.drive ? '<details ' + (archiveDriveResult ? "open" : "") + '><summary>Drive 전체 검색</summary><form id="ws-archive-drive-search" class="stack space">' +
    wfield("파일 이름 또는 키워드 · 비우면 최근 파일", "query", archiveDriveQuery, "search", 'maxlength="140"') +
    '<div class="actions">' + wsubmit("Drive에서 검색") + '</div></form>' +
    '<div class="stack space">' + (archiveDriveResult ? archiveDriveRows(archiveDriveResult) : "") + '</div></details>' : "") + '</div>');
}

function pickedArchiveDialog(rows) {
  return dialog("Drive에서 선택한 자문 자료", '<div class="stack">' + rows.map(file => wrow(file.name,
    file.available ? "선택한 파일" : "파일 형식 또는 다운로드 권한 확인 필요",
    file.available ? wbtn("archive-picked-copy", "보관함에 가져오기", file.id)
      + (file.native ? wbtn("archive-picked-pdf", "PDF로 가져오기", file.id) : "") : ""
  )).join("") + wbtn("archive-add-files", "로컬 파일·Markdown 가져오기") + '</div>');
}
async function archiveImportFiles(files) {
  const created = [];
  for (const file of files) {
    let token;
    try {
      for (let offset = 0; offset < file.size; offset += 950000) {
        const content = await advisoryFileContent(file.slice(offset, offset + 950000));
        token = (await api("archive.chunk", {token, offset, content})).token;
      }
      created.push(await api("archive.document.import", {token, filename:file.name, confirmed:true}));
    } catch (err) {
      if (token) await api("archive.chunk.cancel", {token}).catch(() => {});
      if (created.length) await loadArchive(archiveFilters);
      throw Error(file.name + " · " + err.message + (created.length ? " · 앞서 처리한 " + created.length + "개 파일은 보관함에서 확인할 수 있습니다." : ""));
    }
  }
  closeDialog();
  await loadArchive({});
  toast("파일 " + created.filter(row => row.created).length + "건 등록 · 기존 파일 " +
    created.filter(row => !row.created).length + "건 확인");
  if (created.length === 1) archiveDetail(await api("archive.get", {id:created[0].id}));
}
function printArchiveRecord(row) {
  const article = document.createElement("article");
  article.id = "haru-archive-print";
  article.innerHTML = '<h1>' + E(row.question) + '</h1><p>' +
    E([row.client, row.answered_on, archiveStatus(row.status)].filter(Boolean).join(" · ")) +
    '</p><div>' + E(row.answer) + '</div>';
  document.body.append(article);
  window.addEventListener("afterprint", () => article.remove(), {once:true});
  window.print();
}
function archiveProfile(row, available) {
  dialog("자문 분류 수정", '<form id="ws-archive-profile" class="stack"><input type="hidden" name="id" value="' + E(row.id) + '">' +
    wfield("자문처", "client", row.client, "text", 'maxlength="100"') +
    '<div class="pair">' + wfield("문의일", "inquiry_on", row.inquiry_on, "date") +
    wfield("사안 발생일", "event_date", row.event_date, "date") + wfield("답변일", "answered_on", row.answered_on, "date") + '</div>' +
    wfield("쟁점 · 쉼표로 구분", "issues", row.issues.join(", ")) +
    row.fields.map(f => f.type === "select" ? wselect(f.name, "property_" + f.id,
      [["", "선택"], ...Array.from(new Set([...f.options, row.properties[f.id]].filter(Boolean))).map(v => [v, v])], row.properties[f.id] || "")
      : wfield(f.name + (f.type === "tags" ? " · 쉼표로 구분" : ""), "property_" + f.id,
        Array.isArray(row.properties[f.id]) ? row.properties[f.id].join(", ") : row.properties[f.id], f.type === "date" ? "date" : "text")).join("") +
    '<label>연결할 자문<select name="links" multiple size="6">' +
    available.filter(r => r.id !== row.id).map(r => '<option value="' + E(r.id) + '" ' +
      (row.links.includes(r.id) ? "selected" : "") + '>' + E(r.question.slice(0, 110)) + '</option>').join("") +
    '</select></label>' + wsubmit("분류 저장") + '</form>');
}
function archiveFieldEditor(field = null) {
  editingField = field;
  dialog("내 분류 필드", '<form id="ws-archive-field" class="stack">' +
    wfield("분류 이름", "name", field?.name, "text", "required maxlength=50") +
    (field ? '<input type="hidden" name="type" value="' + E(field.type) + '">' :
      wselect("유형", "type", [["text", "텍스트"], ["date", "날짜"], ["select", "하나 선택"], ["tags", "태그"]], "text")) +
    wfield("선택 유형의 값 · 쉼표로 구분", "options", field?.options?.join(", ")) + wsubmit("분류 필드 저장") + '</form>');
}

async function workspaceAction(action, id) {
  switch (action) {
    case "month-step":
    case "month-date":
    case "month-today": return changeMonth(action, id);
    case "month-task": return taskDialog({due: id});
    case "month-meeting": return calendarProposal([{kind:"meeting", start:id}]);
    case "connect": return workspaceConnect(id);
    case "google-manual": return workspaceConnect(id, true);
    case "google-check": return checkWorkspace(id);
    case "google-reauthorize": return startWorkspaceApproval({feature:id, use_saved:true});
    case "disconnect":
      return dialog("연결 해제 확인", '<p>' + E(workspaceFeatures[id]) +
        '을 이 PC에서 해제합니다. Google의 기존 일정과 파일은 계정에 보관됩니다.</p>' +
        wbtn("disconnect-confirm", "연결 해제", id, "danger"));
    case "disconnect-confirm":
      await api("google.disconnect", {feature: id});
      if (id === "drive") driveResult = null;
      closeDialog();
      return refresh();
    case "oauth-check": {
      const result = await api("google.progress", {flow:id});
      if (result.status === "connected") {
        await refresh();
        if (result.feature === "drive_pick") {
          archivePickerFlow = id;
          return pickedArchiveDialog((await api("archive.drive.picked", {flow:id})).files);
        }
        return checkWorkspace(result.feature);
      } else if (["failed", "expired"].includes(result.status)) {
        if (id === archivePickerFlow) return dialog("Google Drive 연결 확인", '<div class="stack"><p>' + E(result.message || "파일 선택 요청이 만료되었습니다.") + '</p>'
          + wbtn("google-manual", "Google 앱 설정 확인", "drive_pick") + wbtn("archive-add-files", "로컬 파일·Markdown 가져오기") + '</div>');
        throw Error(result.message || "연결 요청을 다시 시작해 주세요.");
      } else toast("Google 계정에서 동의를 마친 뒤 다시 확인해 주세요.");
      return;
    }
    case "calendar-settings": return checkWorkspace("calendar");
    case "calendar-sync":
      await api("calendar.sync");
      await refresh();
      return toast("Google 캘린더 상태를 갱신했습니다.");
    case "new-meeting": return calendarProposal([{kind:"meeting"}]);
    case "event-edit":
    case "event-delete": {
      const row = data.calendar.events.find(r => r.id === id);
      if (!row?.editable) throw Error("수정할 일정을 다시 선택해 주세요.");
      return calendarProposal([{...row, kind:"meeting", action:action === "event-edit" ? "update" : "delete"}]);
    }
    case "digest": return digestDialog();
    case "memo-add": return memoEditor();
    case "memo-edit": {
      const current = await api("memo.list");
      memoData = current;
      const row = current.notes.find(r => String(r.message_id) === id);
      if (!row) throw Error("메모를 찾을 수 없습니다.");
      return memoEditor(row);
    }
    case "memo-remove-photo": memoPhotos.splice(Number(id), 1); return renderMemoPhotos();
    case "memo-photo": {
      const src = memoPhotoUrl(await api("memo.photo", {id}));
      return dialog("메모 사진", '<img class="desk-photo-full" src="' + E(src) + '" alt="메모 첨부 사진">');
    }
    case "memo-delete":
      return dialog("메모 삭제", '<p>삭제한 메모는 연결한 내 PC에도 반영됩니다.</p>' +
        wbtn("memo-delete-confirm", "삭제", id, "danger"));
    case "memo-delete-confirm":
      await api("memo.delete", {id});
      closeDialog();
      return loadMemos();
    case "memo-conflict": {
      const memo = memoData.notes.find(r => String(r.message_id) === id);
      return dialog("동시에 변경한 메모", '<form id="ws-memo-conflict" class="stack"><input name="id" type="hidden" value="' + E(id) +
        '"><p>다른 PC에서 만든 수정본을 확인하고, 사용할 내용을 저장하거나 삭제하세요.</p>' +
        memo.conflicts.map(r => '<p class="note">' + E(r.at + "\n" + (r.body ?? "삭제 요청")) + '</p>').join("") +
        wtext("사용할 메모", "body", memo.body, 1000) +
        '<label class="inline"><input name="remove" type="checkbox">모든 PC에서 이 메모 삭제</label>' +
        wsubmit("충돌 해결 적용") + '</form>');
    }
    case "memo-setup":
      if (!data.google.memo) return workspaceConnect("memo");
      return dialog("개인 메모 동기화", '<form id="ws-memo-setup" class="stack"><p>첫 PC에서는 복구 키를 만들고, 다른 PC에서는 같은 Google 계정으로 연결한 뒤 기존 키를 입력하세요.</p>' +
        wfield("기존 복구 키 · 다른 PC에서 연결할 때만", "key", "", "password", 'autocomplete="off"') +
        wcheck("이 PC의 개인 메모를 내 Google 계정에 암호화해 동기화하는 데 동의합니다.", "confirm") +
        wsubmit(memoData?.paired ? "복구 키 보기" : "내 PC 연결") + '</form>');
    case "memo-sync":
      await api("memo.sync");
      await loadMemos();
      return toast("동기화 상태를 갱신했습니다.");
    case "drive-local":
      return dialog("로컬 참고 파일", '<form id="ws-drive-local" class="stack"><label>DOCX·TXT·Markdown<input type="file" name="file" required accept=".docx,.txt,.md,.markdown"></label>' +
        wsubmit("열기") + '</form>');
    case "drive-read": return driveExcerpt(await api("drive.read", {id}));
    case "drive-last": return showDriveDraft(latestDriveDraft);
    case "drive-download": {
      const file = await api("drive.save", {token:id});
      return blobDownload(file.filename, file.content, "application/vnd.openxmlformats-officedocument.wordprocessingml.document");
    }
    case "drive-upload":
      if (!data.google.drive_write) return workspaceConnect("drive_write");
      return dialog("새 파일을 Drive에 저장", '<p>연결한 계정의 ‘하루 비서 생성 파일’ 폴더에 새 DOCX를 저장합니다.</p>' +
        wbtn("drive-upload-confirm", "새 파일 저장", id, "primary"));
    case "drive-upload-confirm": {
      const file = await api("drive.save", {token:id, upload:true});
      return dialog("Drive 저장 완료", '<a href="https://drive.google.com/open?id=' +
        encodeURIComponent(file.id) + '" target="_blank" rel="noreferrer">생성한 파일 열기 ↗</a>');
    }
    case "archive-read": return archiveDetail(await api("archive.get", {id}));
    case "archive-add-files":
      return dialog("자문 파일 가져오기", '<form id="ws-archive-add-files" class="stack">' +
        '<label>보관할 파일<input type="file" name="files" multiple required accept="' + archiveExtensions + '"></label>' +
        '<p class="muted">파일당 16 MB · 최대 20개. 원본과 추출된 본문은 이 PC의 자문 보관함에 저장됩니다.</p>' +
        wsubmit("선택한 파일 가져오기") + '</form>');
    case "archive-drive":
      archiveDriveResult = undefined;
      archiveDriveQuery = "";
      return archiveDriveDialog();
    case "archive-drive-pick": return workspaceConnect("drive_pick");
    case "archive-drive-copy":
    case "archive-drive-pdf":
    case "archive-picked-copy":
    case "archive-picked-pdf":
      return dialog("Drive 파일 가져오기", '<form id="ws-archive-drive-import" class="stack">' +
        (action.startsWith("archive-picked-") ? '<input type="hidden" name="picker" value="' + E(archivePickerFlow) + '">' : "") +
        '<input type="hidden" name="id" value="' + E(id) + '"><input type="hidden" name="pdf" value="' +
        (action.endsWith("-pdf") ? "1" : "0") + '"><p>선택한 ' +
        (action.endsWith("-pdf") ? "Google 문서를 PDF로 변환해" : "Drive 파일을") +
        ' 이 PC의 보관함에 저장합니다.</p>' + wsubmit("보관함에 가져오기") + '</form>');
    case "archive-markdown": {
      return dialog("Markdown 내보내기", '<form id="ws-archive-markdown" class="stack">' +
        '<input type="hidden" name="id" value="' + E(id) + '"><p>' +
        (id ? "이 기록을" : "현재 검색 조건과 일치하는 모든 기록을") +
        ' 평문 Markdown 파일로 저장합니다. 다른 AI에 전달할 내용은 파일에서 확인할 수 있습니다.</p>' +
        wsubmit("Markdown 다운로드") + '</form>');
    }
    case "archive-original": {
      const file = await api("archive.document.original", {id});
      return blobDownload(file.filename, file.content, file.mime);
    }
    case "archive-print": return printArchiveRecord(archiveRecord);
    case "archive-body":
      return dialog("검색용 본문", '<form id="ws-archive-document-text" class="stack"><input type="hidden" name="id" value="' +
        E(id) + '">' + wtext("본문", "body", archiveRecord.answer, 200000, true) + wsubmit("본문 저장") + '</form>');
    case "archive-upload": {
      if (!data.google?.drive_write) return workspaceConnect("drive_write");
      const row = await api("archive.get", {id});
      const choices = row.filename ? [["original", "보관된 원본"], ["markdown", "Markdown"]] : [["markdown", "Markdown"]];
      return dialog("Google Drive에 자문 저장", '<form id="ws-archive-upload" class="stack">' +
        '<input type="hidden" name="id" value="' + E(id) + '">' +
        '<p>' + E(data.google.drive_write.email + " 계정의 ‘하루 비서 자문’ 폴더에 저장합니다.") + '</p>' +
        wselect("저장 형식", "format", choices, choices[0][0]) + wsubmit("이 Drive에 저장") + '</form>');
    }
    case "archive-profile": return archiveProfile(archiveRecord, (await api("archive.find")).records);
    case "archive-note":
      return dialog("후속 질의와 답변", '<form id="ws-archive-note" class="stack"><input type="hidden" name="id" value="' + E(id) + '">' +
        wtext("후속 질의", "question", "", 8000, true) + wtext("답변", "answer", "", 8000, true) +
        wtext("가릴 이름 · 한 줄에 하나", "redact_terms") + wsubmit("후속 기록 남기기") + '</form>');
    case "archive-case":
      closeDialog();
      if (view !== "advisory") navigate("advisory");
      return adviceAction("open", id);
    case "archive-view":
      return loadArchive(archiveData.views.find(v => v.id === id).filters);
    case "archive-save-view":
      return dialog("검색 조건 저장", '<form id="ws-archive-view" class="stack">' +
        wfield("보기 이름", "name", "", "text", "required maxlength=50") + wsubmit("현재 검색을 저장") + '</form>');
    case "archive-fields":
      return dialog("내 분류 필드", '<div class="stack">' + wbtn("archive-new-field", "분류 추가", "", "primary") +
        archiveData.fields.map(f => wrow(f.name, {text:"텍스트", date:"날짜", select:"하나 선택", tags:"태그"}[f.type],
          wbtn("archive-edit-field", "수정", f.id))).join("") + '</div>');
    case "archive-new-field": return archiveFieldEditor();
    case "archive-edit-field": return archiveFieldEditor(archiveData.fields.find(f => f.id === id));
    case "archive-transfer":
      return dialog("암호화 자문 이동", '<div class="stack"><form id="ws-archive-export" class="stack"><h3>이 PC에서 내보내기</h3>' +
        wfield("새 이동 파일 암호", "password", "", "password", 'required minlength="12" autocomplete="new-password"') +
        wsubmit("암호화 파일 다운로드") + '</form><form id="ws-archive-import" class="stack"><h3>다른 PC에서 가져오기</h3>' +
        '<label>이동 파일<input name="file" type="file" required accept=".haruarchive"></label>' +
        wfield("이동 파일 암호", "password", "", "password", 'required minlength="12" autocomplete="off"') +
        wcheck("같은 ID가 있는 기록은 보존하며 새 기록을 가져옵니다.") + wsubmit("자문 가져오기") + '</form></div>');
  }
}

async function workspaceSubmit(form, d) {
  const formId = form.getAttribute("id");
  switch (formId) {
    case "ws-google": return startWorkspaceApproval(d);
    case "ws-calendar-settings":
      await api("calendar.configure", d);
      await refresh();
      closeDialog();
      return toast("캘린더 설정을 저장했습니다.");
    case "ws-calendar-submit": {
      const items = [...form.querySelectorAll("[data-cal-item]")].map(group =>
        Object.fromEntries([...group.querySelectorAll("input")].map(input => [input.name, input.value])));
      const result = await api("calendar.submit", {items, request_id:d.request_id, confirmed:form.confirmed.checked});
      closeDialog();
      lastAction = null;
      if (result.queued) toast("확인한 요청을 등록 대기열에 저장했습니다.");
      else toast("마감 업무를 로컬에 저장했습니다.");
      await refresh();
      return;
    }
    case "ws-memo-edit":
    case "ws-memo-conflict": {
      const row = memoData?.notes.find(m => String(m.message_id) === d.id);
      const heads = row?.conflicts?.map(r => r.id) || [];
      const attachments = formId === "ws-memo-edit" ? {
        photos:memoPhotos.filter(photo => photo.content).map(photo => photo.content),
        keep_photos:memoPhotos.filter(photo => photo.id).map(photo => photo.id),
      } : {};
      await api(d.remove ? "memo.delete" : "memo.update", {...d, ...attachments, heads, expected_heads:row?.heads});
      closeDialog();
      return loadMemos();
    }
    case "ws-memo-setup": {
      const result = await api("memo.setup", {key:d.key, confirm:form.confirm.checked});
      await loadMemos();
      dialog("메모 복구 키", '<div class="stack"><p>다른 PC를 연결할 때 같은 복구 키를 사용하세요. 키는 안전한 곳에 따로 보관하세요.</p>' +
        '<pre class="ad-preview" tabindex="0">' + E(result.key) + '</pre>' + wbtn("memo-sync", "지금 동기화") + '</div>');
      return;
    }
    case "ws-drive-search":
      driveQuery = d.query;
      driveBrief = d.brief;
      driveResult = await api("drive.search", {query:driveQuery});
      render();
      return;
    case "ws-drive-local": {
      const file = form.elements.file.files[0];
      if (!file) throw Error("참고 파일을 선택해 주세요.");
      return driveExcerpt(await api("drive.local", {name:file.name, content:await advisoryFileContent(file)}));
    }
    case "ws-drive-draft": {
      const row = await api("drive.draft", {...d, confirmed:form.confirmed.checked});
      return showDriveDraft(row);
    }
    case "ws-archive-find": return loadArchive(d);
    case "ws-archive-add-files": {
      const files = [...form.elements.files.files];
      if (!files.length || files.length > 20 || files.some(file => !file.size || file.size > 16000000))
        throw Error("비어 있지 않은 16 MB 이하의 파일을 최대 20개 선택해 주세요.");
      return archiveImportFiles(files);
    }
    case "ws-archive-drive-search":
      archiveDriveQuery = d.query;
      archiveDriveResult = await api("archive.drive.search", {query:d.query});
      return archiveDriveDialog();
    case "ws-archive-drive-import": {
      const result = await api("archive.drive.import", {id:d.id, pdf:d.pdf === "1", picker:d.picker, confirmed:true});
      if (view === "archive") await loadArchive({});
      toast(result.created ? "Drive 파일을 가져왔습니다." : "이미 보관한 파일입니다.");
      return archiveDetail(await api("archive.get", {id:result.id}));
    }
    case "ws-archive-document-text": {
      const row = await api("archive.document.text", d);
      if (view === "archive") await loadArchive();
      return archiveDetail(row);
    }
    case "ws-archive-markdown": {
      const file = await api("archive.markdown", {id:d.id, filters:archiveFilters});
      blobDownload(file.filename, file.content, file.mime);
      if (d.id) return archiveDetail(await api("archive.get", {id:d.id}));
      return closeDialog();
    }
    case "ws-archive-upload": {
      const file = await api("archive.drive.upload", {...d, confirmed:true});
      const row = await api("archive.get", {id:d.id});
      archiveDetail(row);
      toast("Drive에 " + file.filename + " 파일을 저장했습니다.");
      return;
    }
    case "ws-archive-profile": {
      const properties = Object.fromEntries(Object.entries(d).filter(([k]) => k.startsWith("property_")).map(([k,v]) => [k.slice(9),v]));
      const row = await api("archive.profile", {...d, properties, links:[...form.elements.links.selectedOptions].map(o => o.value)});
      await loadArchive();
      return archiveDetail(row);
    }
    case "ws-archive-note":
      return archiveDetail(await api("archive.note", d));
    case "ws-archive-field":
      await api("archive.define", {...d, id:editingField?.id, kind:"fields"});
      await loadArchive();
      return workspaceAction("archive-fields");
    case "ws-archive-view":
      await api("archive.define", {...d, kind:"views", filters:archiveFilters});
      closeDialog();
      return loadArchive();
    case "ws-archive-export": {
      const result = await api("archive.export", d);
      return blobDownload(result.filename, result.content, "application/octet-stream");
    }
    case "ws-archive-import": {
      const file = form.elements.file.files[0];
      if (!file || file.size > 32000000) throw Error("32 MB 이하인 자문 이동 파일을 선택해 주세요.");
      let token;
      for (let offset = 0; offset < file.size; offset += 950000) {
        const chunk = await advisoryFileContent(file.slice(offset, offset + 950000));
        token = (await api("archive.chunk", {token, offset, content:chunk})).token;
      }
      const result = await api("archive.import", {token, password:d.password, confirmed:form.confirmed.checked});
      closeDialog();
      await loadArchive();
      return toast("자문 " + result.cases + "건 · 기존 참고 " + result.examples + "건 · 파일 " + result.documents + "건을 가져왔습니다.");
    }
  }
}
