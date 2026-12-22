function authorizeTimeLine() {
  if (!owner_()) throw new Error('Проверьте аккаунт проекта.');
  MailApp.getRemainingDailyQuota();
}

function owner_() {
  return Session.getEffectiveUser().getEmail().toLowerCase();
}

function props_() {
  return PropertiesService.getScriptProperties();
}

function fail(code) {
  const error = new Error('TimeLine');
  error.tlCode = code;
  throw error;
}

function locked_(fn) {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) fail('limit');
  try {
    return fn();
  } finally {
    lock.releaseLock();
  }
}

function id_() {
  return Utilities.getUuid().replace(/-/g, '');
}

function digest_(value) {
  return Utilities.base64EncodeWebSafe(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256,
    value, Utilities.Charset.UTF_8));
}

function invited_(email) {
  const list = (props_().getProperty('ALLOWED_EMAILS') || '').toLowerCase().split(/[\s,;]+/);
  return email === owner_() || list.includes(email);
}

function checkAccess_(email) {
  tlAddress_(email);
  if (email !== email.toLowerCase()) fail('invalid');
  if (props_().getProperty('ALLOW_PUBLIC') !== 'true' && !invited_(email)) fail('forbidden');
}

function spend_(email, type, retry = false) {
  const db = props_();
  const day = Utilities.formatDate(new Date(), 'Asia/Almaty', 'yyyy-MM-dd');
  const group = type === 'ai' ? 'ai' : 'mail';
  const userKey = 'count:' + digest_(email);
  const current = JSON.parse(db.getProperty(userKey) || '{}');
  const global = JSON.parse(db.getProperty('daily') || '{}');
  if (global.day !== day) {
    const rows = db.getProperties();
    for (const key of Object.keys(rows)) {
      if (!/^(count|session|code):/.test(key)) continue;
      const row = JSON.parse(rows[key]);
      if (row.day && row.day !== day || row.expiry && row.expiry <= Date.now()) db.deleteProperty(key);
    }
  }
  const user = current.day === day ? current : {day, code: 0, report: 0, ai: 0};
  const total = global.day === day ? global : {day, ai: 0, mail: 0};
  if ((!retry && user[type] >= {code: 6, report: 5, ai: 15}[type]) ||
      total[group] >= (group === 'mail' ? 80 : 60)) fail('limit');
  if (group === 'mail' && MailApp.getRemainingDailyQuota() < 1) fail('limit');
  if (!retry) user[type]++;
  total[group]++;
  db.setProperties({[userKey]: JSON.stringify(user), daily: JSON.stringify(total)});
}

function codeRequest_(body) {
  tlFields_(body, ['action', 'email', 'purpose']);
  const {email, purpose} = body;
  if (!['register', 'activate', 'reset'].includes(purpose)) fail('invalid');
  checkAccess_(email);
  const key = 'code:' + digest_(email);
  const code = String(parseInt(id_().slice(0, 10), 16) % 1000000).padStart(6, '0');
  const challenge = id_();
  locked_(() => {
    const now = Date.now();
    const prev = JSON.parse(props_().getProperty(key) || '{}');
    if (prev.sent && now - prev.sent < 60000) fail('cooldown');
    spend_(email, 'code');
    props_().setProperty(key, JSON.stringify({purpose, challenge, sent: now, expiry: now + 600000,
      tries: 0, hash: digest_(challenge + code)}));
  });
  try {
    sendCodeEmail(email, purpose, code);
  } catch (error) {
    locked_(() => {
      const row = JSON.parse(props_().getProperty(key) || '{}');
      if (row.challenge === challenge) props_().deleteProperty(key);
    });
    throw error;
  }
  return challenge;
}

function codeVerify_(body) {
  tlFields_(body, ['action', 'email', 'purpose', 'challenge', 'code']);
  const {email, purpose, challenge, code} = body;
  checkAccess_(email);
  if (typeof code !== 'string' || !/^\d{6}$/.test(code)) fail('wrong');
  return locked_(() => {
    const db = props_();
    const key = 'code:' + digest_(email);
    const row = JSON.parse(db.getProperty(key) || '{}');
    if (!row.hash || row.expiry <= Date.now() || row.purpose !== purpose ||
        row.challenge !== challenge || row.tries >= 5) fail('expired');
    if (row.hash !== digest_(challenge + code)) {
      row.tries++;
      db.setProperty(key, JSON.stringify(row));
      fail(row.tries >= 5 ? 'expired' : 'wrong');
    }
    db.setProperty(key, JSON.stringify({sent: row.sent, expiry: row.sent + 60000}));
    const token = id_() + id_();
    const sessionKey = 'session:' + digest_(email);
    const old = JSON.parse(db.getProperty(sessionKey) || '{}');
    const sessions = purpose === 'reset' ? [] : (old.sessions || []).filter(s => s.until > Date.now()).slice(-3);
    const expiry = Date.now() + 30 * 86400000;
    sessions.push({hash: digest_(token), until: expiry});
    db.setProperty(sessionKey, JSON.stringify({sessions, expiry}));
    return token;
  });
}

function requireUser_(token, email) {
  checkAccess_(email);
  const hash = digest_(email);
  if (typeof token !== 'string' || !/^[a-f0-9]{64}$/.test(token)) fail('auth');
  const row = JSON.parse(props_().getProperty('session:' + hash) || '{}');
  const secret = digest_(token);
  if (!(row.sessions || []).some(s => s.until > Date.now() && s.hash === secret)) fail('auth');
  return email;
}

function run_(body) {
  if (!body || typeof body !== 'object') fail('invalid');
  if (body.action === 'request_code') return codeRequest_(body);
  if (body.action === 'verify_code') return codeVerify_(body);
  const once = body.action === 'session' && body.retry === false;
  const fields = ['action', 'token', 'email', 'data'];
  if (once) fields.push('retry');
  tlFields_(body, fields);
  const {action, data} = body;
  const sender = requireUser_(body.token, body.email);
  if (action === 'report') {
    tlFields_(data, ['recipient', 'pdf', 'total', 'done', 'hasPlan']);
    const {recipient, pdf, total, done, hasPlan} = data;
    tlAddress_(recipient);
    if (recipient !== sender && !invited_(recipient)) fail('recipient');
    locked_(() => spend_(sender, 'report'));
    sendReportEmail(recipient, {pdf, total, done, hasPlan}, sender);
    return 'sent';
  }
  if (action !== 'task' && action !== 'session') fail('invalid');
  const generate = action === 'task' ? geminiTask : geminiSession;
  locked_(() => spend_(sender, 'ai'));
  try {
    return generate(data);
  } catch (error) {
    if (once || !['ai_busy', 'ai_timeout', 'ai_network', 'ai_repeat', 'ai_topic'].includes(error.tlCode)) throw error;
    const delay = error.tlCode === 'ai_busy' ? 2600 : 1000;
    Utilities.sleep(delay + Math.floor(Math.random() * 500));
    locked_(() => spend_(sender, 'ai', true));
    return generate(data, ['ai_repeat', 'ai_topic'].includes(error.tlCode));
  }
}

function json_(result) {
  return ContentService.createTextOutput(JSON.stringify(result)).setMimeType(ContentService.MimeType.JSON);
}

function doPost(e) {
  try {
    if (!e || !e.postData || e.postData.length > 18 * 1024 * 1024 ||
        typeof e.postData.contents !== 'string' || e.postData.contents.length > 18 * 1024 * 1024) fail('invalid');
    let data;
    try {
      data = JSON.parse(e.postData.contents);
    } catch (error) {
      fail('invalid');
    }
    return json_({ok: true, value: run_(data)});
  } catch (error) {
    return json_({ok: false, error: error.tlCode || 'unavailable'});
  }
}

function doGet() {
  return json_({service: 'TimeLine', version: 1, test: props_().getProperty('OWNER_CHECK') || 'pending'});
}

function checkTimeLineOnce() {
  authorizeTimeLine();
  const db = props_();
  if (!db.getProperty('GEMINI_API_KEY')) throw new Error('Добавьте ключ Gemini в свойства скрипта.');
  locked_(() => {
    if (db.getProperty('OWNER_CHECK')) throw new Error('Проверка уже запускалась.');
    db.setProperty('OWNER_CHECK', 'started');
  });
  let result;
  try {
    result = geminiTask({title: 'Подготовить доклад о базах данных', description: 'Пять слайдов о ключах и связях.', attachments: []});
    db.setProperty('OWNER_CHECK', 'ai_ok');
  } catch (error) {
    db.setProperty('OWNER_CHECK', 'ai_failed');
    throw new Error('Проверьте бесплатный ключ, квоту и доступность модели. Письмо не отправлено.');
  }
  tlDeliver_({to: owner_(), name: 'TimeLine', subject: 'TimeLine · Проверка учебного плана',
    body: 'Gemini составил план для тестового задания.\n\n' + result,
    htmlBody: tlLetter_('Учебный план готов',
      tlEscape_(result).replace(/\n/g, '<br>'), 'Тестовое письмо отправлено на адрес владельца проекта.')});
  db.setProperty('OWNER_CHECK', 'mail_accepted');
}
