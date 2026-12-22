const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const crypto = require('node:crypto')
const source = ['features.gs', 'server.gs'].map(name =>
  fs.readFileSync(path.join(__dirname, '..', name), 'utf8')).join('\n')

const owner = 'owner@example.org'
const student = 'learner@example.org'
const peer = 'peer@example.org'
const other = 'other@example.org'
const minute = 60000
const day = 1440 * minute
const task = {title: 'Повторить SQL', description: '', attachments: []}
const taskReply = JSON.stringify([
  {action: 'Подготовьте таблицу студентов.', tip: 'Добавьте два одинаковых имени.'},
  {action: 'Выполните пример <SQL> & вывод.', tip: 'SELECT DISTINCT name FROM students'},
  {action: 'Сравните число строк.', tip: 'Ожидается одно имя.'}
])
const report = {recipient: student, pdf: Buffer.from('%PDF-1.7\nTest\n%%EOF\n').toString('base64'),
  total: 4, done: 3, hasPlan: false}
const failure = error => ({ok: false, error})
const success = value => ({ok: true, value})

function mock() {
  const props = {ALLOWED_EMAILS: ' LEARNER@example.org ;\n' + peer, GEMINI_API_KEY: 'fake-test-value'}
  const state = {mailQuota: 100, now: Date.parse('2026-12-21T10:00:00Z'), locked: false, serial: 0}
  const mails = []
  const requests = []
  const db = {
    getProperty(key) { return props[key] ?? null },
    getProperties() { return {...props} },
    setProperty(key, value) { props[key] = value },
    setProperties(data) { Object.assign(props, data) },
    deleteProperty(key) { delete props[key] }
  }
  const api = {
    Date: class extends Date {
      constructor(...args) { super(...(args.length ? args : [state.now])) }
      static now() { return state.now }
    },
    Session: {getEffectiveUser: () => ({getEmail: () => owner.toUpperCase()})},
    PropertiesService: {getScriptProperties: () => db},
    ContentService: {
      MimeType: {JSON: 'application/json'},
      createTextOutput(content) {
        return {setMimeType(type) { assert.equal(type, 'application/json'); return JSON.parse(content) }}
      }
    },
    LockService: {getScriptLock: () => ({
      tryLock() {
        if (state.busy || state.locked) return false
        state.locked = true
        return true
      },
      releaseLock() { state.locked = false }
    })},
    Utilities: {
      sleep(ms) { assert.ok(!state.locked && ((ms >= 1000 && ms < 1500) || (ms >= 2600 && ms < 3100))) },
      getUuid() { return (++state.serial).toString(16).padStart(10, '0') + 'a'.repeat(22) },
      DigestAlgorithm: {SHA_256: 'sha256'}, Charset: {UTF_8: 'utf8'},
      computeDigest(type, value, encoding) { return crypto.createHash(type).update(value, encoding).digest() },
      base64EncodeWebSafe(data) { return Buffer.from(data).toString('base64url') },
      base64Decode(data) { return new Int8Array(Buffer.from(data, 'base64')) },
      newBlob(data, type, name) { return {data, type, name} },
      formatDate(date, zone, format) {
        assert.equal(zone, 'Asia/Almaty')
        assert.equal(format, 'yyyy-MM-dd')
        return new Date(date.getTime() + 300 * minute).toISOString().slice(0, 10)
      }
    },
    MailApp: {
      getRemainingDailyQuota() { return state.mailQuota },
      sendEmail(message) {
        if (state.mailError) throw new Error('Internal mail error')
        mails.push(message)
      }
    },
    UrlFetchApp: {
      fetch(url, options) {
        requests.push(JSON.parse(options.payload))
        if (state.offline) throw new Error('Internal connection error')
        return {getResponseCode: () => state.statuses?.shift() || 200, getContentText() {
          const text = state.output || taskReply
          return JSON.stringify({candidates: [{finishReason: 'STOP', content: {parts: [{text}]}}]})
        }}
      }
    }
  }
  vm.runInNewContext(source, api)
  function post(body) {
    const contents = JSON.stringify(body)
    const result = api.doPost({postData: {contents, length: Buffer.byteLength(contents)}})
    assert.equal(state.locked, false)
    return result
  }
  const request = (email = student, purpose = 'activate') => post({action: 'request_code', email, purpose})
  function issue(email = student, purpose = 'activate') {
    const response = request(email, purpose)
    assert.equal(response.ok, true, JSON.stringify(response))
    assert.match(response.value, /^[a-f0-9]{32}$/)
    const mail = mails.at(-1)
    assert.equal(mail.to, email)
    const code = mail.body.match(/^\d{6}$/m)[0]
    return {action: 'verify_code', email, purpose, challenge: response.value, code}
  }
  function login(email, purpose) {
    const response = post(issue(email, purpose))
    assert.equal(response.ok, true, JSON.stringify(response))
    assert.match(response.value, /^[a-f0-9]{64}$/)
    return response.value
  }
  const run = (token, email = student, action = 'task', data = task) => post({action, token, email, data})
  const advance = ms => { state.now += ms }
  return {api, state, props, mails, requests, post, request, issue, login, run, advance}
}

test('Закрытый список, владелец и строгая проверка запроса до отправки', () => {
  const {api, post, request, props, mails, state} = mock()
  assert.deepEqual(api.doGet(), {service: 'TimeLine', version: 1, test: 'pending'})
  for (const event of [null, {}, {postData: {contents: '{'}}, {postData: {contents: '{}', length: 18 * 1024 * 1024 + 1}}]) {
    assert.deepEqual(api.doPost(event), failure('invalid'))
  }
  assert.deepEqual(request(other), failure('forbidden'))
  props.ALLOW_PUBLIC = 'false'
  assert.deepEqual(request(other), failure('forbidden'))
  assert.deepEqual(request(student.toUpperCase()), failure('invalid'))
  assert.deepEqual(request(student, 'arbitrary'), failure('invalid'))
  assert.deepEqual(post({action: 'request_code', email: student, purpose: 'register', subject: 'x'}), failure('invalid'))
  state.busy = true
  assert.deepEqual(request(student), failure('limit'))
  state.busy = false
  assert.equal(mails.length, 0)
  assert.equal(request(owner).ok, true)
  assert.equal(request(student).ok, true)
  assert.equal(request(peer).ok, true)
  props.ALLOW_PUBLIC = 'true'
  assert.equal(request(other).ok, true)
  assert.equal(mails.length, 4)
})

test('Одноразовый код зависит от адреса, назначения и идентификатора, в хранилище только хеши', () => {
  const {issue, post, run, request, advance, props, mails, requests} = mock()
  const body = issue(student, 'register')
  const codeRow = JSON.parse(props[Object.keys(props).find(key => key.startsWith('code:'))])
  assert.ok(codeRow.hash)
  assert.equal(codeRow.code, undefined)
  assert.ok(!Object.values(codeRow).includes(body.code))
  for (const patch of [{purpose: 'reset'}, {email: peer}, {challenge: '0'.repeat(32)}]) {
    assert.deepEqual(post({...body, ...patch}), failure('expired'))
  }
  assert.deepEqual(post({...body, code: 123456}), failure('wrong'))
  const {value: token} = post(body)
  assert.match(token, /^[a-f0-9]{64}$/)
  assert.ok(!JSON.stringify(props).includes(token))
  assert.deepEqual(post(body), failure('expired'))
  assert.deepEqual(request(student, 'reset'), failure('cooldown'))
  advance(minute - 1)
  assert.deepEqual(request(), failure('cooldown'))
  assert.equal(mails.length, 1)
  advance(1)
  assert.equal(request().ok, true)
  assert.deepEqual(run(token, peer), failure('auth'))
  assert.deepEqual(run(null), failure('auth'))
  assert.deepEqual(run('f'.repeat(64)), failure('auth'))
  assert.deepEqual(run(token, student, 'unknown'), failure('invalid'))
  assert.equal(requests.length, 0)
  assert.equal(run(token).ok, true)
  props.ALLOWED_EMAILS = peer
  assert.deepEqual(run(token), failure('forbidden'))
  assert.equal(requests.length, 1)
})

test('Пять неверных ответов, перевыпуск и истечение десяти минут', () => {
  const {issue, post, advance} = mock()
  const initial = issue()
  const wrong = {...initial, code: initial.code === '000000' ? '000001' : '000000'}
  for (let attempt = 1; attempt <= 5; attempt++) {
    assert.deepEqual(post(wrong), failure(attempt === 5 ? 'expired' : 'wrong'))
  }
  assert.deepEqual(post(initial), failure('expired'))
  advance(minute)
  const replaced = issue()
  advance(minute)
  const latest = issue()
  assert.deepEqual(post(replaced), failure('expired'))
  advance(10 * minute)
  assert.deepEqual(post(latest), failure('expired'))
  const valid = issue()
  advance(10 * minute - 1)
  assert.equal(post(valid).ok, true)
})

test('Вход с четырёх устройств, отзыв всех старых токенов при сбросе и срок 30 дней', () => {
  const {login, run, advance} = mock()
  const tokens = []
  for (let attempt = 0; attempt < 5; attempt++) {
    tokens.push(login())
    advance(minute)
  }
  assert.deepEqual(run(tokens.shift()), failure('auth'))
  for (const token of tokens) assert.equal(run(token).ok, true)
  const newToken = login(student, 'reset')
  for (const token of tokens) assert.deepEqual(run(token), failure('auth'))
  advance(30 * day - 1)
  assert.equal(run(newToken).ok, true)
  advance(1)
  assert.deepEqual(run(newToken), failure('auth'))
})

test('Публичная регистрация не разрешает рассылку незнакомцам и подмену отправителя', () => {
  const {login, run, props, mails} = mock()
  props.ALLOW_PUBLIC = 'true'
  const token = login(other)
  const send = data => run(token, other, 'report', data)
  assert.deepEqual(send({...report, recipient: 'stranger@example.org'}), failure('recipient'))
  assert.deepEqual(send({...report, sender: owner}), failure('invalid'))
  assert.equal(mails.length, 1)
  for (const recipient of [student, owner, other]) {
    assert.deepEqual(send({...report, recipient}), success('sent'))
    assert.equal(mails.at(-1).to, recipient)
    assert.ok(mails.at(-1).body.includes(other))
    assert.equal(mails.at(-1).attachments[0].name, 'TimeLine.pdf')
  }
})

test('Сессия и задача используют одну квоту и возвращают результат нужного формата', () => {
  const {state, login, run, requests} = mock()
  const token = login()
  const session = {date: '2026-12-21', available_minutes: 15, weights: [50, 30, 20],
    tasks: [{id: 1, title: 'Тест', subject: 'SQL', description: '', due_date: '2026-12-22',
      urgency: 5, importance: 4, difficulty: 3, contributions: [50, 24, 12], score: 86}]}
  state.output = JSON.stringify({recommended_task_id: 1, reason: 'Срок завтра.', warnings: [],
    steps: [{task_id: 1, minutes: 5, action: 'Разобрать пример', tip: 'Возьми таблицу студентов'}, {task_id: 1, minutes: 10, action: 'Повторить', tip: 'Повтори без подсказки'}]})
  assert.deepEqual(run(token, student, 'session', session), success(state.output))
  state.output = taskReply
  for (let i = 0; i < 14; i++) assert.match(run(token).value, /^1\. Подготовьте таблицу студентов/)
  assert.deepEqual(run(token), failure('limit'))
  assert.equal(requests.length, 15)
  assert.equal(requests[0].generationConfig.responseMimeType, 'application/json')
})

test('Квоты 6 кодов, 5 отчётов и сброс счётчиков в полночь Алматы', () => {
  const {login, run, request, advance, mails, state, props} = mock()
  const token = login()
  for (let i = 1; i < 6; i++) {
    advance(minute)
    assert.equal(request().ok, true)
  }
  advance(minute)
  assert.deepEqual(request(), failure('limit'))
  for (let i = 0; i < 5; i++) assert.deepEqual(run(token, student, 'report', report), success('sent'))
  assert.deepEqual(run(token, student, 'report', report), failure('limit'))
  assert.equal(mails.length, 11)
  state.now = Date.parse('2026-12-21T18:59:59.999Z')
  assert.deepEqual(request(), failure('limit'))
  advance(1)
  assert.deepEqual(run(token, student, 'report', report), success('sent'))
  assert.ok(!Object.keys(props).some(key => key.startsWith('code:')))
  assert.equal(request().ok, true)
  assert.deepEqual(JSON.parse(props.daily), {day: '2026-12-22', ai: 0, mail: 2})
})

test('Общие лимиты 60 обращений к Gemini и 80 писем, отдельная проверка остатка MailApp', () => {
  const {props, state, login, request, run, mails, requests} = mock()
  props.ALLOW_PUBLIC = 'true'
  state.mailQuota = 0
  assert.deepEqual(request(), failure('limit'))
  assert.equal(mails.length, 0)
  state.mailQuota = 100
  for (const email of [student, peer, other, owner]) {
    const token = login(email)
    for (let i = 0; i < 15; i++) assert.equal(run(token, email).ok, true)
  }
  const fifth = 'fifth@example.org'
  assert.deepEqual(run(login(fifth), fifth), failure('limit'))
  assert.equal(requests.length, 60)
  for (let i = 5; i < 80; i++) assert.equal(request('test' + i + '@example.org').ok, true)
  assert.deepEqual(request('extra@example.org'), failure('limit'))
  assert.equal(mails.length, 80)
})

test('При сбоях почты и Gemini наружу выходят только коды ошибок', () => {
  const {state, props, request, login, run} = mock()
  state.mailError = true
  assert.deepEqual(request(), failure('mail'))
  assert.ok(!Object.keys(props).some(key => key.startsWith('code:')))
  state.mailError = false
  const token = login()
  state.offline = true
  assert.deepEqual(run(token), failure('ai_network'))
  state.mailError = true
  assert.deepEqual(run(token, student, 'report', report), failure('mail'))
})

test('Запоздалый отказ доставки первого кода не отменяет повторный запрос', () => {
  const {api, advance, issue, request, post, mails} = mock()
  const deliver = api.MailApp.sendEmail
  let second
  api.MailApp.sendEmail = () => {
    api.MailApp.sendEmail = deliver
    advance(minute)
    second = issue()
    throw new Error('Late refusal')
  }
  assert.deepEqual(request(), failure('mail'))
  assert.equal(mails.length, 1)
  assert.equal(post(second).ok, true)
})

test('Владелец запускает проверку один раз, тестовое письмо уходит только ему', () => {
  const {api, props, requests, mails, post} = mock()
  assert.deepEqual(post({action: 'checkTimeLineOnce'}), failure('invalid'))
  assert.equal(requests.length, 0)
  api.checkTimeLineOnce()
  assert.equal(requests.length, 1)
  assert.equal(mails.length, 1)
  assert.equal(mails[0].to, owner)
  assert.match(mails[0].htmlBody, /&lt;SQL&gt; &amp; вывод/)
  assert.equal(props.OWNER_CHECK, 'mail_accepted')
  assert.deepEqual(api.doGet(), {service: 'TimeLine', version: 1, test: 'mail_accepted'})
  assert.throws(() => api.checkTimeLineOnce())
  assert.equal(requests.length, 1)
  assert.equal(mails.length, 1)
})

test('Тест владельца различает отсутствие ключа, сбой ИИ и сбой письма', () => {
  const {api, state, props, requests, mails} = mock()
  delete props.GEMINI_API_KEY
  assert.throws(() => api.checkTimeLineOnce())
  assert.equal(requests.length, 0)
  assert.equal(api.doGet().test, 'pending')
  props.GEMINI_API_KEY = 'test-only'
  state.offline = true
  assert.throws(() => api.checkTimeLineOnce())
  assert.equal(api.doGet().test, 'ai_failed')
  assert.throws(() => api.checkTimeLineOnce())
  assert.equal(requests.length, 1)
  delete props.OWNER_CHECK
  state.offline = false
  state.mailError = true
  assert.throws(() => api.checkTimeLineOnce())
  assert.equal(api.doGet().test, 'ai_ok')
  assert.equal(mails.length, 0)
})

test('Краткий сбой Gemini не расходует второй личный запрос и не дублирует письмо', () => {
  const {state, run, login, props, requests, mails} = mock()
  const token = login()
  state.statuses = [503, 200]
  assert.equal(run(token).ok, true)
  assert.equal(requests.length, 2)
  assert.equal(JSON.parse(props.daily).ai, 2)
  assert.equal(JSON.parse(props[Object.keys(props).find(k => k.startsWith('count:'))]).ai, 1)
  assert.equal(mails.length, 1)
  state.statuses = [504, 504, 200]
  assert.deepEqual(run(token), failure('ai_timeout'))
  assert.equal(requests.length, 4)
  state.statuses = [429, 403]
  assert.deepEqual(run(token), failure('ai_limit'))
  assert.deepEqual(run(token), failure('ai_config'))
  assert.equal(requests.length, 6)
  props.daily = JSON.stringify({...JSON.parse(props.daily), ai: 59})
  state.statuses = [502, 200]
  assert.deepEqual(run(token), failure('limit'))
  assert.equal(JSON.parse(props.daily).ai, 60)
  assert.equal(requests.length, 7)
})

test('Если Gemini повторил шаги, одна повторная генерация даёт исправленный план', () => {
  const {api, state, login, run, requests} = mock()
  const token = login()
  const data = {date: '2026-12-21', available_minutes: 30, weights: [50, 30, 20],
    tasks: [{id: 1, title: 'Доклад', subject: 'SQL', description: 'Первичные ключи', due_date: '2026-12-22',
      urgency: 5, importance: 4, difficulty: 3, contributions: [50, 24, 12], score: 86}]}
  const one = {task_id: 1, minutes: 10, action: 'Приведите пример', tip: 'Два студента с одинаковым именем'}
  const two = {task_id: 1, minutes: 10, action: 'Объясните выбор ключа', tip: 'Сравните имя и номер билета'}
  const output = steps => JSON.stringify({recommended_task_id: 1, reason: 'Срок завтра', warnings: [], steps})
  state.output = output([one, one])
  api.Utilities.sleep = () => {state.output = output([one, two])}
  assert.deepEqual(run(token, student, 'session', data), success(output([one, two])))
  assert.equal(requests.length, 2)
  assert.match(requests[1].systemInstruction.parts[0].text, /убери повторы/)
})

test('Повтор шага в карточке вызывает не более одной корректировки, без второй личной квоты', () => {
  const {api, state, login, run, requests, props} = mock()
  const token = login()
  const bad = JSON.parse(taskReply)
  bad[2].action = bad[0].action
  state.output = JSON.stringify(bad)
  assert.deepEqual(run(token), failure('ai_repeat'))
  assert.equal(requests.length, 2)
  assert.equal(JSON.parse(props[Object.keys(props).find(k => k.startsWith('count:'))]).ai, 1)
  api.Utilities.sleep = () => { state.output = taskReply }
  assert.match(run(token).value, /^1\. Подготовьте таблицу студентов/)
  assert.equal(requests.length, 4)
  assert.match(requests[3].systemInstruction.parts[0].text, /убери повторы/)
})

test('Проверка занятия с retry=false не повторяет запрос при перегрузке Gemini', () => {
  const {state, login, post, requests} = mock()
  const token = login()
  const data = {date: '2026-12-21', available_minutes: 30, weights: [50, 30, 20],
    tasks: [{id: 1, title: 'Доклад', subject: 'SQL', description: 'Первичные ключи', due_date: '2026-12-22',
      urgency: 5, importance: 4, difficulty: 3, contributions: [50, 24, 12], score: 86}]}
  state.statuses = [503, 200]
  const body = {action: 'session', token, email: student, data, retry: false}
  assert.deepEqual(post(body), failure('ai_busy'))
  assert.equal(requests.length, 1)
  assert.deepEqual(post({...body, retry: true}), failure('invalid'))
  assert.equal(requests.length, 1)
})
