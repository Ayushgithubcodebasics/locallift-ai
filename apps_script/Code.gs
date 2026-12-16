/**
 * LocalLift AI — Google Sheet ledger ("Ledger" + "Leads" tabs) + Gmail bridge.
 * Paste into Apps Script, set SECRET and SHEET_ID in Script Properties, Save, then Deploy -> Manage deployments -> Edit (pencil)
 * -> Version: "New version" -> Deploy. (Keeps the same /exec URL.)
 */
const SECRET = PropertiesService.getScriptProperties().getProperty('SECRET');
const SHEET_ID = PropertiesService.getScriptProperties().getProperty('SHEET_ID');
const HEADERS = ['Task ID','Timestamp','Assigned By','Agent Name','Task Description','Priority','Status','Output / Result Link','Completion Time'];

function doPost(e) {
  try {
    const d = JSON.parse(e.postData.contents);
    if (!SECRET || d.secret !== SECRET) return out({ok:false, error:'bad secret'});
    if (d.action === 'ping') { getSheet('Ledger', HEADERS); return out({ok:true}); }
    if (d.action === 'upsert') return out(upsert(d.row));
    if (d.action === 'lead_upsert') return out(leadUpsert(d.headers, d.values));
    if (d.action === 'email') {
      const message = {to:d.to, subject:d.subject, htmlBody:d.html, name:d.name || 'LocalLift AI'};
      if (d.pdf) message.attachments = [Utilities.newBlob(Utilities.base64Decode(d.pdf), 'application/pdf', 'LocalLift-Proposal.pdf')];
      MailApp.sendEmail(message);
      return out({ok:true});
    }
    return out({ok:false, error:'unknown action'});
  } catch (err) { return out({ok:false, error:String(err)}); }
}

function doGet() { return out({ok:true, service:'LocalLift ledger bridge'}); }

function getSheet(name, headers) {
  const ss = SpreadsheetApp.openById(SHEET_ID);
  let sh = ss.getSheetByName(name);
  if (!sh) sh = ss.insertSheet(name);
  if (sh.getLastRow() === 0) {
    sh.appendRow(headers);
    sh.setFrozenRows(1);
    sh.getRange(1,1,1,headers.length).setFontWeight('bold').setBackground(name === 'Leads' ? '#065f46' : '#312e81').setFontColor('#ffffff');
  }
  return sh;
}

function writeRow(sh, id, vals) {
  const n = sh.getLastRow();
  const ids = n > 1 ? sh.getRange(2,1,n-1,1).getValues().map(x => String(x[0])) : [];
  const i = ids.indexOf(String(id));
  if (i >= 0) { sh.getRange(i+2,1,1,vals.length).setValues([vals]); return i+2; }
  sh.appendRow(vals); return sh.getLastRow();
}

function upsert(r) {
  const lock = LockService.getScriptLock(); lock.waitLock(20000);
  try {
    const sh = getSheet('Ledger', HEADERS);
    const vals = [r.task_id, r.timestamp, r.assigned_by, r.agent, r.description, r.priority, r.status, r.output, r.completion_time];
    const row = writeRow(sh, r.task_id, vals);
    const colors = {'Queued':'#e0e7ff','In Progress':'#fef3c7','Blocked':'#fee2e2','Completed':'#dcfce7'};
    sh.getRange(row,7).setBackground(colors[r.status] || '#ffffff');
    return {ok:true, row:row};
  } finally { lock.releaseLock(); }
}

function leadUpsert(headers, vals) {
  const lock = LockService.getScriptLock(); lock.waitLock(20000);
  try {
    const sh = getSheet('Leads', headers);
    const clean = vals.map(v => v === null || v === undefined ? '' : v);
    const row = writeRow(sh, clean[0], clean);
    const resp = String(clean[17] || '');
    sh.getRange(row,18).setBackground(resp === 'YES' ? '#dcfce7' : resp === 'NO' ? '#fee2e2' : '#ffffff');
    return {ok:true, row:row};
  } finally { lock.releaseLock(); }
}

function out(o) { return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON); }

function testSetup() {
  getSheet('Ledger', HEADERS);
  MailApp.sendEmail(Session.getActiveUser().getEmail(), 'LocalLift AI - Apps Script connected', 'Ledger + email bridge is ready.');
}
