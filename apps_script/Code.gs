// Dán vào Sheet: Extensions > Apps Script. Project Settings > Script properties: thêm KEY = mã bí mật.
const LEASE_MS = 10 * 60000, COOL_MS = 30 * 60000;
function doPost(e) {
  const q = JSON.parse(e.postData.contents), P = PropertiesService.getScriptProperties();
  if (!P.getProperty('KEY') || q.key !== P.getProperty('KEY')) return out({error: 'Sai mã bí mật'});
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const get = (k, d) => JSON.parse(P.getProperty(k + q.whs) || d);
    const put = (k, v) => P.setProperty(k + q.whs, JSON.stringify(v));
    const now = Date.now();
    let lease = get('lease_', 'null');
    const recent = get('recent_', '{}');
    Object.keys(recent).forEach(k => { if (now - recent[k] > COOL_MS) delete recent[k]; });
    const conf = get('conf_', '{}');           // cài đặt dùng chung cho mọi máy trong kho
    if (q.action === 'conf') Object.assign(conf, q.patch);
    if (q.action === 'toggle') {
      const set = new Set(conf[q.field] || []);
      q.on ? set.add(q.value) : set.delete(q.value);
      conf[q.field] = [...set];
    }
    put('conf_', conf);
    if (q.action === 'lease' && (!lease || lease.until < now || lease.id === q.id)) {
      lease = {id: q.id, email: q.email, until: now + LEASE_MS};
      put('lease_', lease);
    }
    if (q.action === 'release' && lease && lease.id === q.id) { lease = null; put('lease_', lease); }
    if (q.action === 'run') put('run_', now);
    if (q.action === 'log') { log(q); recent[q.picker] = now; }
    put('recent_', recent);
    return out({leader: !!lease && lease.id === q.id && lease.until > now,
      holder: lease && lease.until > now ? lease.email : '', conf: conf,
      recent: Object.keys(recent), since_run: (now - get('run_', '0')) / 1000});
  } finally { lock.releaseLock(); }
}
function out(o) { return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON); }
function tab(name, head) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let t = ss.getSheetByName(name);
  if (!t) { t = ss.insertSheet(name); t.getRange('A:G').setNumberFormat('@'); t.appendRow(head); t.setFrozenRows(1); }
  return t;
}
function log(q) {
  const day = Utilities.formatDate(new Date(), 'Asia/Ho_Chi_Minh', 'yyyy-MM-dd');
  const time = Utilities.formatDate(new Date(), 'Asia/Ho_Chi_Minh', 'HH:mm:ss');
  const t = tab(q.whs + ' ' + day, ['Giờ', 'Picker', 'Loại đơn', 'Từ zone', 'Sang zone', 'Kết quả', 'Máy điều phối']);
  t.appendRow([time, q.picker, q.group, q.src, q.dst, q.result, q.email]);
  const ok = t.getDataRange().getDisplayValues().slice(1).filter(r => r[5] === 'OK');
  const s = tab('Summary', ['Ngày', 'Kho', 'Số picker', 'Số lượt']);
  const rows = s.getDataRange().getDisplayValues();
  let i = rows.findIndex(r => r[0] === day && r[1] === q.whs);
  if (i < 0) i = rows.length;
  s.getRange(i + 1, 1, 1, 4).setValues([[day, q.whs, String(new Set(ok.map(r => r[1])).size), String(ok.length)]]);
}
