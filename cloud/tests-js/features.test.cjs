const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const source = fs.readFileSync(path.join(__dirname, '..', 'features.gs'), 'utf8')
const taskSteps = [
  {action: 'Запишите схему таблицы студентов.', tip: 'Поля: id, имя, группа.'},
  {action: 'Выберите имена студентов одной группы.', tip: "WHERE group_id = 2"},
  {action: 'Проверьте результат на двух группах.', tip: 'При отсутствии группы запрос вернёт 0 строк.'}
]

function harness(options = {}) {
  const mails = []
  const calls = []
  const api = {
    fail(code) { throw new Error(code) },
    MailApp: {sendEmail(mail) {
      if (options.mailError) throw new Error('Internal provider details')
      mails.push(mail)
    }},
    Utilities: {
      base64Decode(value) { return new Int8Array(Buffer.from(value, 'base64')) },
      newBlob(bytes, type, name) { return {bytes: Buffer.from(bytes), type, name} }
    },
    PropertiesService: {getScriptProperties() {
      return {getProperty(name) {
        assert.equal(name, 'GEMINI_API_KEY')
        return options.missingKey ? null : 'test-value'
      }}
    }},
    UrlFetchApp: {fetch(url, config) {
      calls.push({url, config})
      if (options.offline) throw new Error('Internal provider details')
      return {
        getResponseCode() { return options.status || 200 },
        getContentText() {
          if (options.raw) return options.raw
          return JSON.stringify({candidates: [{
            finishReason: options.finish || 'STOP',
            content: {parts: [{thought: true, text: 'Private'}, {text: options.text ?? JSON.stringify(taskSteps)}]}
          }]})
        }
      }
    }}
  }
  vm.runInNewContext(source, api)
  return {api, mails, calls}
}

const b64 = data => Buffer.from(data, 'latin1').toString('base64')
const email = 'learner@example.org'
const pdf = b64('%PDF-1.7\nTest\n%%EOF\n')
const jpg = b64('\xff\xd8\xffTest\xff\xd9')
const png = b64('\x89PNG\r\n\x1a\nTestIEND\xaeB\x60\x82')
const report = {pdf, total: 3, done: 2, hasPlan: true}
const task = {title: 'Изучить SQL', description: 'Приоритеты', attachments: []}
const session = {
  date: '2026-12-20', available_minutes: 45, weights: [50, 30, 20],
  tasks: [{id: 7, title: 'Примеры', subject: 'Python', description: '', due_date: '2026-12-21',
    urgency: 5, importance: 4, difficulty: 3, score: 86, contributions: [50, 24, 12]}]
}
const plan = {
  recommended_task_id: 7, reason: 'Срок завтра. Рейтинг 86.', warnings: [],
  steps: [{task_id: 7, minutes: 15, action: 'Повторить теорию', tip: 'Как связать таблицы?'}, {task_id: 7, minutes: 30, action: 'Решить примеры', tip: 'Сверить ID'}]
}
const raises = (action, code = 'invalid') => assert.throws(action, {message: code})

test('Три разных письма с шестизначным кодом и сроком действия', () => {
  const {api, mails} = harness()
  for (const purpose of ['register', 'activate', 'reset']) api.sendCodeEmail(email, purpose, '006123')
  assert.equal(mails.length, 3)
  assert.equal(new Set(mails.map(mail => mail.subject)).size, 3)
  for (const mail of mails) {
    assert.equal(mail.to, email)
    assert.equal(mail.name, 'TimeLine')
    assert.doesNotMatch(mail.subject, /006123/)
    for (const text of [mail.body, mail.htmlBody]) {
      assert.match(text, /006123/)
      assert.match(text, /10 минут/)
      assert.match(text, /Никому не сообщайте/)
    }
  }
})

test('Понятные темы, видимое содержимое, без ссылок и удалённых изображений', () => {
  const {api, mails} = harness()
  for (const purpose of ['register', 'activate', 'reset']) api.sendCodeEmail(email, purpose, '002017')
  assert.deepEqual(mails.map(mail => mail.subject), [
    'Код регистрации в TimeLine', 'Код подтверждения почты TimeLine', 'Код для сброса пароля TimeLine'
  ])
  for (const mail of mails) {
    assert.equal(mail.body.split('002017').length, 2)
    assert.equal(mail.htmlBody.split('002017').length, 2)
    assert.equal(mail.attachments, undefined)
  }
  api.sendReportEmail(email, report, email)
  for (const mail of mails) {
    assert.doesNotMatch(mail.htmlBody, /display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0|max-height\s*:\s*0|<img\b|<a\b/i)
    assert.match(mail.htmlBody, /<h1\b/)
  }
})

test('Одно PDF-вложение, экранированный адрес и прогресс в обеих версиях', () => {
  const {api, mails} = harness()
  api.sendReportEmail(email, report, "a&b'c@example.org")
  const [mail] = mails
  assert.equal(mail.to, email)
  assert.equal(mail.attachments.length, 1)
  assert.deepEqual(mail.attachments[0], {bytes: Buffer.from(pdf, 'base64'), type: 'application/pdf', name: 'TimeLine.pdf'})
  assert.match(mail.body, /a&b'c@example.org/)
  assert.match(mail.htmlBody, /a&amp;b&#39;c@example.org/)
  for (const text of [mail.body, mail.htmlBody]) {
    assert.match(text, /Выполнено 2 из 3 · 67%/)
    assert.match(text, /план учебной сессии/)
  }
  api.sendReportEmail(email, {...report, total: 0, done: 0, hasPlan: false}, email)
  assert.match(mails[1].body, /Задач пока нет/)
  assert.doesNotMatch(mails[1].htmlBody, /NaN|Infinity|план учебной сессии/)
})

test('Нельзя изменить тему, добавить адресатов или подставить HTML', () => {
  const {api, mails} = harness()
  for (const value of ['a@example.org,b@example.org', email + '\r\nBcc: a@example.org', 'a<>@example.org', null]) {
    raises(() => api.sendCodeEmail(value, 'register', '012345'))
    raises(() => api.sendReportEmail(email, report, value))
  }
  for (const value of ['__proto__', 'constructor', 'welcome', ['reset']]) {
    raises(() => api.sendCodeEmail(email, value, '012345'))
  }
  for (const value of ['12345', '<html>', 123456, '1234567']) {
    raises(() => api.sendCodeEmail(email, 'register', value))
  }
  for (const fields of [{subject: 'test'}, {html: '<a>'}, {total: -1}, {done: 4}, {hasPlan: 1},
    {done: 0.5}, {pdf: jpg}, {pdf: b64('%PDF-truncated')}, {pdf: pdf.slice(0, 8) + '----' + pdf.slice(12)}]) {
    raises(() => api.sendReportEmail(email, {...report, ...fields}, email))
  }
  assert.equal(mails.length, 0)
  raises(() => harness({mailError: true}).api.sendCodeEmail(email, 'activate', '123456'), 'mail')
})

test('План одной задачи использует фиксированный адрес и системный промпт, ключ только в заголовке', () => {
  const {api, calls} = harness()
  const attachments = [
    {name: 'Условие.docx', mime: 'text/plain', text: 'Задание'},
    {name: 'Фото.JPEG', mime: 'image/jpeg', base64: jpg},
    {name: 'Пример.pdf', mime: 'application/pdf', base64: pdf}
  ]
  const result = api.geminiTask({...task, attachments})
  assert.match(result, /^1\. Запишите схему таблицы студентов\./)
  assert.match(result, /Подсказка: WHERE group_id = 2/)
  assert.match(result, /3\. Проверьте результат на двух группах/)
  const [{url, config}] = calls
  assert.equal(url, 'https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent')
  assert.equal(config.headers['x-goog-api-key'], 'test-value')
  assert.equal(config.followRedirects, false)
  assert.equal(config.muteHttpExceptions, true)
  assert.equal(config.method, 'post')
  assert.doesNotMatch(config.payload, /test-value/)
  const out = JSON.parse(config.payload)
  assert.equal(out.generationConfig.maxOutputTokens, 1500)
  assert.equal(out.generationConfig.responseJsonSchema.minItems, 3)
  assert.equal(out.generationConfig.responseJsonSchema.maxItems, 5)
  assert.deepEqual(out.generationConfig.responseJsonSchema.items.required, ['action', 'tip'])
  assert.doesNotMatch(out.systemInstruction.parts[0].text, /Изучить SQL/)
  const parts = out.contents[0].parts
  assert.match(parts[0].text, /Изучить SQL/)
  assert.match(parts[1].text, /Условие.docx\nЗадание/)
  assert.deepEqual(parts[3].inlineData, {mimeType: 'image/jpeg', data: jpg})
  assert.deepEqual(parts[5].inlineData, {mimeType: 'application/pdf', data: pdf})
  assert.equal(api.geminiTask({...task, attachments: [{name: 'Рисунок.png', mime: 'image/png', base64: png}]}), result)
})

test('Ограничены поля, количество, размер, расширения и сигнатуры вложений', () => {
  const {api, calls} = harness()
  const plain = {name: 'Файл.txt', mime: 'text/plain', text: 'Текст'}
  for (const fields of [{title: ''}, {description: 'a'.repeat(5001)}, {title: 'b'.repeat(201)}, {url: 'test'},
    {attachments: null}, {attachments: Array(4).fill(plain)}]) {
    raises(() => api.geminiTask({...task, ...fields}))
  }
  for (const file of [null, {...plain, text: 'a'.repeat(60001)}, {...plain, name: '../f.txt'}, {...plain, text: ''},
    {...plain, base64: jpg}, {name: 'a.gif', mime: 'image/gif', base64: jpg},
    {name: 'a.png', mime: 'image/png', base64: jpg}, {name: 'a.jpg', mime: 'image/jpeg', base64: png},
    {name: 'a.png', mime: 'image/jpeg', base64: jpg}, {name: 'a.png', mime: 'image/png', base64: b64('\x89PNG\r\n\x1a\n')},
    {name: 'a.jpg', mime: 'image/jpeg', base64: b64('\xff\xd8\xff' + 'a'.repeat(4194300) + '\xff\xd9')}]) {
    raises(() => api.geminiTask({...task, attachments: [file]}))
  }
  assert.equal(calls.length, 0)
  api.geminiTask({...task, title: '🙂'.repeat(200), attachments: [{...plain, text: 'x'.repeat(60000)}]})
  assert.equal(calls.length, 1)
})

test('План сессии использует формат recommendation_payload и схему JSON', () => {
  const {api, calls} = harness({text: JSON.stringify(plan)})
  assert.deepEqual(JSON.parse(api.geminiSession(session)), plan)
  const payload = JSON.parse(calls[0].config.payload)
  assert.deepEqual(JSON.parse(payload.contents[0].parts[0].text), session)
  assert.equal(payload.generationConfig.maxOutputTokens, 4096)
  assert.equal(payload.generationConfig.responseMimeType, 'application/json')
  const schema = payload.generationConfig.responseJsonSchema
  assert.deepEqual(schema.required, ['recommended_task_id', 'reason', 'steps', 'warnings'])
  assert.equal(schema.properties.steps.maxItems, 6)
})

test('Некорректные веса, баллы, даты и дубликаты задач не уходят в Gemini', () => {
  const {api, calls} = harness()
  for (const fields of [{available_minutes: 481}, {available_minutes: 14}, {weights: [50, 30, 19]}, {tasks: []},
    {tasks: Array(2).fill(session.tasks[0])}, {date: '2026-02-29'}, {systemInstruction: 'test'}]) {
    raises(() => api.geminiSession({...session, ...fields}))
  }
  for (const fields of [{id: '7'}, {score: 90}, {importance: -1}, {contributions: [50, 20, 16]}, {subject: ' '}]) {
    raises(() => api.geminiSession({...session, tasks: [{...session.tasks[0], ...fields}]}))
  }
  assert.equal(calls.length, 0)
})

test('Нет утечек сырых ошибок и неполных ответов Gemini', () => {
  for (const [options, code] of [[{offline: true}, 'ai_network'], [{missingKey: true}, 'ai_config'],
    [{status: 503}, 'ai_busy'], [{status: 504}, 'ai_timeout'], [{status: 429}, 'ai_limit'], [{status: 403}, 'ai_config'], [{raw: 'invalid'}, 'ai'],
    [{raw: '{}'}, 'ai'], [{finish: 'MAX_TOKENS'}, 'ai'], [{text: ''}, 'ai'], [{text: 'a'.repeat(12001)}, 'ai']]) {
    raises(() => harness(options).api.geminiTask(task), code)
  }
  for (const result of [null, {}, {...plan, recommended_task_id: 8}, {...plan, warnings: [7]},
    {...plan, steps: [plan.steps[0], {...plan.steps[1], minutes: 31}]},
    {...plan, steps: [plan.steps[0], {...plan.steps[1], task_id: 99}]}]) {
    raises(() => harness({text: JSON.stringify(result)}).api.geminiSession(session), 'ai')
  }
})

test('Для 60 и 90 минут запрашиваются короткие этапы с проверяемым результатом', () => {
  for (const minutes of [60, 90]) {
    const data = {...session, available_minutes: minutes}
    const steps = ['Записать правила', 'Решить примеры', 'Найти ошибки', 'Решить ещё раз'].map(
      (action, i) => ({task_id: 7, action, minutes: 15, tip: "Пример для проверки " + i}))
    const {api, calls} = harness({text: JSON.stringify({...plan, steps})})
    assert.equal(JSON.parse(api.geminiSession(data)).steps.length, 4)
    const request = JSON.parse(calls[0].config.payload)
    const schema = request.generationConfig.responseJsonSchema.properties.steps
    assert.equal(schema.minItems, 4)
    assert.equal(schema.items.properties.minutes.maximum, minutes / 3)
    assert.match(request.systemInstruction.parts[0].text, /проверяемый результат/)
    assert.equal(calls[0].config.timeoutSeconds, 22)
    raises(() => harness({text: JSON.stringify(plan)}).api.geminiSession(data), 'ai')
    steps[0].minutes = 45
    raises(() => harness({text: JSON.stringify({...plan, steps})}).api.geminiSession(data), 'ai')
  }
})

test('Повтор действия с другой нумерацией и пустая подсказка отклоняются', () => {
  const duplicate = {...plan, steps: [plan.steps[0], {...plan.steps[1], action: '2. ПОВТОРИТЬ   теорию!'}]}
  raises(() => harness({text: JSON.stringify(duplicate)}).api.geminiSession(session), 'ai_repeat')
  const empty = {...plan, steps: [plan.steps[0], {...plan.steps[1], tip: '   '}]}
  raises(() => harness({text: JSON.stringify(empty)}).api.geminiSession(session), 'ai')
})

test('Одинаковые подсказки, пустые шаги и пересказ одного совета в обеих функциях', () => {
  const first = 'Составьте список из трёх ключевых понятий, которые нужно объяснить аудитории.'
  const next = '2) Составьте список из трех основных понятий, которые нужно объяснить аудитории!'
  const pair = [{...taskSteps[0], action: first}, {...taskSteps[1], action: next}]
  const generate = steps => harness({text: JSON.stringify(steps)}).api.geminiTask(task)
  raises(() => generate([...pair, taskSteps[2]]), 'ai_repeat')
  raises(() => generate([taskSteps[0], taskSteps[1], {...taskSteps[2], tip: taskSteps[1].tip}]), 'ai_repeat')
  raises(() => generate([taskSteps[0], null, taskSteps[2]]), 'ai')
  raises(() => generate(taskSteps.slice(0, 2)), 'ai')
  const data = {...session, tasks: [session.tasks[0], {...session.tasks[0], id: 8}]}
  const steps = pair.map((item, i) => ({...item, task_id: 7 + i, minutes: 15}))
  raises(() => harness({text: JSON.stringify({...plan, steps})}).api.geminiSession(data), 'ai_repeat')
})

test('Действия с разными операторами SQL и номерами сохраняются', () => {
  const steps = ['LEFT JOIN', 'INNER JOIN', 'LEFT JOIN для группы 5', 'x > 2', 'x < 2'].map((op, i) => ({
    tip: 'Пример ' + i,
    ...taskSteps[i], action: 'Проверьте результат запроса на примере таблицы студентов с оператором ' + op
  }))
  const {api} = harness({text: JSON.stringify(steps)})
  assert.match(api.geminiTask(task), /INNER JOIN/)
})

test('Подсказка с запросом для несвязанной задачи по сетям отклоняется', () => {
  const related = {...session.tasks[0], subject: 'Базы данных', title: 'Выбрать адреса подсетей из таблицы'}
  const unrelated = {...session.tasks[0], subject: 'Компьютерные сети', title: 'Нарисовать схему подсетей'}
  const steps = [{...plan.steps[0], tip: 'SELECT subnet, gateway FROM networks WHERE vlan = 10;'}, plan.steps[1]]
  const {api} = harness({text: JSON.stringify({...plan, steps})})
  raises(() => api.geminiSession({...session, tasks: [unrelated]}), 'ai_topic')
  assert.equal(JSON.parse(api.geminiSession({...session, tasks: [related]})).steps[0].tip, steps[0].tip)
})
