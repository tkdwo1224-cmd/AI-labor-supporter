// Set CALENDAR_ID and optionally DEADLINE_ID under Project Settings → Script properties.
// Run sendHaruTest first, then installHaruDigest once. Mail goes to the script owner.
const HARU_ZONE = "Asia/Seoul";
const HARU_DONE = "[하루비서 완료]";

function haruSettings() {
  const settings = PropertiesService.getScriptProperties();
  const primary = CalendarApp.getCalendarById(settings.getProperty("CALENDAR_ID") || "");
  const deadlineId = settings.getProperty("DEADLINE_ID");
  const deadlines = deadlineId ? CalendarApp.getCalendarById(deadlineId) : null;
  const email = Session.getEffectiveUser().getEmail();
  if (!primary || (deadlineId && !deadlines) || !email || (deadlines && primary.getId() === deadlines.getId())) {
    throw Error("본인 계정과 일정·마감 캘린더 ID를 확인해 주세요.");
  }
  return {settings, primary, deadlines, email};
}

function installHaruDigest() {
  haruSettings();
  for (const trigger of ScriptApp.getProjectTriggers()) {
    if (trigger.getHandlerFunction() === "sendHaruDigest") ScriptApp.deleteTrigger(trigger);
  }
  ScriptApp.newTrigger("sendHaruDigest").timeBased().everyDays(1)
    .inTimezone(HARU_ZONE).atHour(8).nearMinute(30).create();
}

function stopHaruDigest() {
  for (const trigger of ScriptApp.getProjectTriggers()) {
    if (trigger.getHandlerFunction() === "sendHaruDigest") ScriptApp.deleteTrigger(trigger);
  }
}

function sendHaruTest() {
  const config = haruSettings();
  const calendars = [config.primary.getName(), config.deadlines && config.deadlines.getName()].filter(Boolean);
  MailApp.sendEmail(config.email, "하루 비서 일일 요약 테스트", "읽을 캘린더\n" + calendars.join("\n"));
}

function sendHaruDigest() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(3000)) return;
  try {
    const config = haruSettings();
    const day = Utilities.formatDate(new Date(), HARU_ZONE, "yyyy-MM-dd");
    if (config.settings.getProperty("LAST_HARU_DAY") === day) return;
    const midnight = new Date(day + "T00:00:00+09:00");
    const offset = days => new Date(midnight.getTime() + days * 86400000);
    const list = (events, dated) => events
      .filter(event => !event.getTitle().startsWith(HARU_DONE))
      .sort((a, b) => a.getStartTime() - b.getStartTime())
      .slice(0, 30)
      .map(event => (event.isAllDayEvent() ? (dated ? Utilities.formatDate(event.getStartTime(), HARU_ZONE, "MM/dd") : "종일")
        : Utilities.formatDate(event.getStartTime(), HARU_ZONE, dated ? "MM/dd HH:mm" : "HH:mm"))
        + "  " + event.getTitle().replace(/[\r\n]+/g, " ").slice(0, 130));
    const rows = (calendar, first, last, dated) => calendar ? list(calendar.getEvents(offset(first), offset(last)), dated) : [];
    const sections = [
      ["오늘 일정", rows(config.primary, 0, 1, false)],
      ["오늘 마감", rows(config.deadlines, 0, 1, false)],
      ["기한 지난 업무 · 최근 90일", rows(config.deadlines, -90, 0, true)],
      ["다가오는 마감 · 다음 7일", rows(config.deadlines, 1, 8, true)]
    ];
    const message = sections.map(([name, values]) => name + "\n" + (values.join("\n") || "없음")).join("\n\n");
    MailApp.sendEmail(config.email, "하루 비서 · " + day + " 업무 요약", message);
    config.settings.setProperty("LAST_HARU_DAY", day);
  } finally {
    lock.releaseLock();
  }
}
