const VOC_SHEET = "VOC 접수함";
const VOC_KEYS = ["kind", "title", "details", "expected", "version", "channel", "browser"];
const VOC_LIMITS = {kind: 20, title: 120, details: 2400, expected: 600, version: 24, channel: 8, browser: 8};

function setupHaruVoc() {
  const book = SpreadsheetApp.getActiveSpreadsheet();
  if (!book) throw Error("관리자 접수용 스프레드시트에서 이 프로젝트를 열고 실행하세요.");
  const sheet = book.getSheetByName(VOC_SHEET) || book.insertSheet(VOC_SHEET);
  if (!sheet.getLastRow()) {
    sheet.appendRow(["접수번호", "접수 시각", "유형", "제목", "상황·개선 요청",
                     "기대 동작", "앱 버전", "배포 종류", "브라우저", "내용 확인값"]);
    sheet.setFrozenRows(1);
    sheet.hideColumns(10);
  }
  PropertiesService.getScriptProperties().setProperty("HARU_VOC_SHEET_ID", book.getId());
}

function doGet() {
  return vocResponse({ok: Boolean(PropertiesService.getScriptProperties().getProperty("HARU_VOC_SHEET_ID"))});
}

function doPost(e) {
  let entry;
  try {
    const body = e?.postData?.contents;
    if (!body || body.length > 16000) return vocResponse({ok: false, code: "invalid"});
    entry = parseVoc(JSON.parse(body));
    if (!entry) return vocResponse({ok: false, code: "invalid"});
  } catch (_) {
    return vocResponse({ok: false, code: "invalid"});
  }

  const lock = LockService.getScriptLock();
  if (!lock.tryLock(4000)) return vocResponse({ok: false, code: "busy"});
  try {
    const properties = PropertiesService.getScriptProperties();
    const sheetId = properties.getProperty("HARU_VOC_SHEET_ID");
    if (!sheetId) return vocResponse({ok: false, code: "unconfigured"});
    const sheet = SpreadsheetApp.openById(sheetId).getSheetByName(VOC_SHEET);
    if (!sheet) return vocResponse({ok: false, code: "unconfigured"});

    const id = entry.request_id;
    const digest = Utilities.base64EncodeWebSafe(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256,
      JSON.stringify(VOC_KEYS.map(key => entry[key])), Utilities.Charset.UTF_8));
    const size = sheet.getLastRow();
    const match = size > 1 ? sheet.getRange(2, 1, size - 1, 1).createTextFinder(id)
      .matchEntireCell(true).matchCase(true).findNext() : null;
    if (match) {
      const hash = sheet.getRange(match.getRow(), 10).getValue();
      return hash === digest ? vocResponse({ok: true, receipt: id}) : vocResponse({ok: false, code: "conflict"});
    }
    const time = new Date();
    if (!vocAllow(properties, time)) return vocResponse({ok: false, code: "capacity"});
    sheet.appendRow([id, time, ...VOC_KEYS.map(key => vocText(entry[key])), digest]);
    SpreadsheetApp.flush();
    return vocResponse({ok: true, receipt: id});
  } catch (_) {
    return vocResponse({ok: false, code: "unavailable"});
  } finally {
    lock.releaseLock();
  }
}

function parseVoc(entry) {
  if (!entry || !/^[a-f0-9]{32}$/.test(entry.request_id || "")) return null;
  if (VOC_KEYS.some(key => typeof entry[key] !== "string" || Array.from(entry[key]).length > VOC_LIMITS[key])) return null;
  if (!["오류", "사용성 개선", "기능 제안"].includes(entry.kind) ||
      !entry.title.trim() || !entry.details.trim() ||
      !/^\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(entry.version) ||
      !["edge", "chrome"].includes(entry.browser) ||
      !["release", "pilot"].includes(entry.channel)) return null;
  return entry;
}

function vocText(value) {
  // Prefix a Sheets text marker so report text cannot become a spreadsheet formula.
  return value ? "'" + value : "";
}

function vocAllow(properties, time) {
  const [date, minute] = time.toISOString().match(/^(.{10})T(.{5})/).slice(1);
  const counter = JSON.parse(properties.getProperty("HARU_VOC_RATE") || "{}");
  const dayCount = counter.date === date ? counter.dayCount : 0;
  const minuteCount = counter.date === date && counter.minute === minute ? counter.minuteCount : 0;
  if (dayCount >= 200 || minuteCount >= 12) return false;
  properties.setProperty("HARU_VOC_RATE", JSON.stringify({date, minute, dayCount: dayCount + 1, minuteCount: minuteCount + 1}));
  return true;
}

function vocResponse(value) {
  return ContentService.createTextOutput(JSON.stringify({service: "haru-voc", ...value}))
    .setMimeType(ContentService.MimeType.JSON);
}
