"use strict";

const homePanelNames = {
  brief:"하루 브리핑", agenda:"오늘의 업무", news:"노동관계법령 소식", review:"오늘의 확인함",
  followups:"회신 대기", newsletter:"내 Notion 노동뉴스레터", law:"관심 법령 변경",
};
let personalPreview = null, personalHistory;

function homeLayout() {
  const layout = data.settings.home_layout || {};
  return {
    pinned: (layout.pinned || []).filter(id => Object.hasOwn(homePanelNames, id)),
    folded: (layout.folded || []).filter(id => Object.hasOwn(homePanelNames, id)),
  };
}

function personalChatLinks(message, action) {
  let controls = "";
  if (action.action === "personal_change") controls = btn("personal-preview", "변경 미리보기", "primary", message.id);
  if (action.action === "personal_feedback") controls = btn("personal-feedback", "개선 요청 작성", "primary", message.id);
  if (action.action === "personal_options") controls = btn("personal-home-controls", "오늘 화면 설정")
    + btn("nav", "내 도구", "secondary", "tools") + btn("personal-feedback", "개선 요청 보내기", "secondary", message.id);
  return '<div class="actions chat-links">' + controls + '</div>';
}

function homeControls() {
  const layout = homeLayout();
  return '<section class="card stack space"><h2>오늘 화면 구성</h2>'
    + '<form id="personal-layout" class="stack"><div class="pair">'
    + wselect("바꿀 항목", "panel", Object.entries(homePanelNames), "followups")
    + wselect("표시 동작", "value", [["pin","맨 위로 이동"],["unpin","기본 위치로 이동"],
      ["fold","접어 두기"],["unfold","펼쳐 두기"]], "pin")
    + '</div>' + wsubmit("변경 미리보기") + '</form>'
    + (layout.pinned.length ? '<small class="muted">상단 고정 · ' + E(layout.pinned.map(id=>homePanelNames[id]).join(" → ")) + '</small>' : "")
    + (layout.folded.length ? '<small class="muted">접힌 항목 · ' + E(layout.folded.map(id=>homePanelNames[id]).join(", ")) + '</small>' : "")
    + '</section>';
}

function personalRows(rows) {
  return rows.map(row => '<div class="item"><div class="grow"><strong>' + E(row.label) + '</strong><small>'
    + E(row.before) + '</small></div><div class="personal-after"><span aria-hidden="true">→</span> <strong>'
    + E(row.after) + '</strong></div></div>').join("");
}

async function personalChangePreview(changes) {
  const preview = await api("personal.preview", {changes});
  personalPreview = {...preview, changes};
  dialog("내 비서 변경 미리보기", '<div class="stack">' + (preview.rows.length
    ? '<div class="list">' + personalRows(preview.rows) + '</div><div class="actions">'
      + btn("personal-apply", "내 비서에 적용", "primary") + btn("close", "취소") + '</div>'
    : empty("이미 적용된 설정입니다.")) + '</div>');
}

async function loadPersonalHistory() {
  personalHistory = (await api("personal.history")).history;
  if (view === "changes") render();
}

function personalHistoryPage() {
  return heading("내 비서 설정") + '<section class="card stack"><h2>변경 내역</h2>'
    + (personalHistory ? (personalHistory.length ? personalHistory.map(row => '<article class="stack personal-history-entry">'
      + '<small class="muted">' + E(relativeDate(row.at) + (row.undone ? " · 되돌림" : "")) + '</small>'
      + personalRows(row.rows)
      + (row.can_undo ? '<div class="actions">' + btn("personal-undo", "되돌리기", "secondary", row.id) + '</div>' : "")
      + '</article>').join("") : empty("내 비서에 적용한 변경이 여기에 표시됩니다."))
      : '<p role="status" class="muted">변경 내역을 불러오는 중입니다.</p>') + '</section>';
}

function personalChatStart() {
  if (chatPending) return toast("답변을 받은 뒤 맞춤 설정을 시작해 주세요.");
  closeDialog();
  customizeChat = true;
  navigate("chat");
  $("#ask")?.focus({preventScroll:true});
}

async function personalAction(action, id) {
  switch (action) {
    case "start": return personalChatStart();
    case "cancel":
      customizeChat = false;
      render();
      return $("#ask")?.focus({preventScroll:true});
    case "home-controls": return dialog("오늘 화면 설정", homeControls());
    case "accounts": closeDialog(); return navigate("accounts");
    case "feedback": {
      const draft = await api("feedback.draft");
      const detail = data.messages.find(row => String(row.id) === id)?.action?.detail || "";
      return feedbackDialog(detail ? {...draft, kind:"사용성 개선", title:detail.split("\n")[0].slice(0,120),
        details:detail, expected:""} : draft);
    }
    case "preview": {
      const changes = data.messages.find(row => String(row.id) === id)?.action?.changes;
      if (!changes) throw Error("변경할 대화의 제안을 다시 확인해 주세요.");
      return personalChangePreview(changes);
    }
    case "apply": {
      const preview = personalPreview;
      if (!preview) throw Error("변경안을 다시 확인해 주세요.");
      const result = await api("personal.apply", {changes:preview.changes, baseline:preview.baseline, confirmed:true});
      if (result.changed) {
        for (const change of preview.changes) if (change.key === "panel") expandedFeeds.delete("panel-" + change.panel);
      }
      personalPreview = null;
      closeDialog();
      await refresh();
      if (view === "changes") await loadPersonalHistory();
      return toast(result.changed ? "내 비서에 적용했습니다." : "이미 적용된 설정입니다.");
    }
    case "undo": {
      const row = personalHistory?.find(entry => entry.id === id);
      if (!row) throw Error("변경 내역을 다시 열어 주세요.");
      return dialog("설정을 되돌릴까요?", '<div class="stack">'
        + personalRows(row.rows.map(change => ({...change,before:change.after,after:change.before})))
        + '<div class="actions">' + btn("personal-undo-confirm", "이전 설정으로 되돌리기", "primary", id)
        + btn("close", "취소") + '</div></div>');
    }
    case "undo-confirm":
      await api("personal.undo", {id});
      for (const panel of Object.keys(homePanelNames)) expandedFeeds.delete("panel-" + panel);
      closeDialog();
      await refresh();
      await loadPersonalHistory();
      return toast("이전 설정으로 되돌렸습니다.");
  }
}

async function personalSubmit(id, d) {
  if (id === "personal-layout") return personalChangePreview([{key:"panel",panel:d.panel,value:d.value}]);
}
