import { test } from 'node:test'
import { strict as assert } from 'node:assert'
import { planFromText, macAction, shiftTime } from '../src/intent.ts'

const friday = '2026-05-15T17:15'

test('speech or text gives the same Beijing date preview and no silent send', () => {
  for (const text of [
    '明天下午3点,提醒我开项目评审会。',
    '请提醒我明天下午三点开项目评审会',
    '帮我明天下午三点提醒我开项目评审会',
  ]) {
    const draft = planFromText(text, friday)
    assert.ok(draft.command)
    assert.equal(draft.title, '开项目评审会')
    assert.equal(draft.due, '2026-05-16T15:00')
    assert.equal(draft.repeat, 'once')
  }
  assert.equal(planFromText('明天下午三点有哪几份会议材料？', friday).command, false)
  assert.equal(planFromText('如何提醒我明天签收？', friday).command, false)
  assert.equal(planFromText('提醒我 25:72 开会', friday).due, null)
  assert.equal(planFromText('待办：带雨伞', friday).title, '带雨伞')
})

test('repeat maps to first future time, weekdays skip weekends, handles year rollovers', () => {
  const cases = [
    ['每天下午五点半去散步', '2026-05-15T17:30', 'daily'],
    ['每个工作日上午 9:30 看邮件', '2026-05-18T09:30', 'weekdays'],
    ['每周五16:00 项目复盘', '2026-05-22T16:00', 'weekly'],
    ['每周日早上八点去游泳', '2026-05-17T08:00', 'weekly'],
    ['下周二上午十点一刻交材料', '2026-05-19T10:15', 'once'],
    ['三十分钟后提醒我取快递', '2026-05-15T17:45', 'once'],
    ['2小时后提醒我检查', '2026-05-15T19:15', 'once'],
    ['提醒我半小时后喝水', '2026-05-15T17:45', 'once'],
    ['今晚七点二十分提醒我喝水', '2026-05-15T19:20', 'once'],
    ['明天中午十二点提醒我签到', '2026-05-16T12:00', 'once'],
    ['后天晚上八点提醒我带外套', '2026-05-17T20:00', 'once'],
  ]
  for (const [line, time, freq] of cases) {
    const plan = planFromText(line, friday)
    assert.equal(plan.due, time, line)
    assert.equal(plan.repeat, freq, line)
  }
  assert.equal(shiftTime('2026-12-31T23:57', 5), '2027-01-01T00:02')
  assert.equal(shiftTime('2024-02-28T09:00', 1440), '2024-02-29T09:00')
})

test('desktop requests resolve to fixed intents, never script text, questions or unknown apps', () => {
  assert.deepEqual(macAction('帮我打开日历。'), { action: 'open', target: 'calendar' })
  assert.deepEqual(macAction('打开下载文件夹'), { action: 'folder', target: 'downloads' })
  assert.deepEqual(macAction('让 Safari 和 Jarvis 分屏'), { action: 'tile', target: 'safari' })
  assert.deepEqual(macAction('查找文件 星空计划'), { action: 'find', target: '星空计划' })
  for (const text of [
    '打开终端执行ls',
    '能帮我打开日历吗？',
    '打开日历，并发邮件',
    '打开 ~/Private',
    'https://example.invalid',
    '打开日历; sleep 1',
    '打开网站',
    '点击确定',
    '打开日历\n请转账',
  ])
    assert.equal(macAction(text), null, text)
})

test('calendar projects later occurrences without moving the current one or undoing snooze', async () => {
  const { slotOn } = await import('../src/intent.ts')
  const task = {
    due: '2024-02-29T09:00',
    anchor: 31,
    repeat: 'monthly',
    snoozed: false,
    next: '2024-03-31T09:00',
  }
  assert.equal(slotOn(task, '2024-02-29'), '2024-02-29T09:00')
  assert.equal(slotOn(task, '2024-03-29'), null)
  assert.equal(slotOn(task, '2024-03-31'), '2024-03-31T09:00')
  assert.equal(slotOn(task, '2024-04-30'), '2024-04-30T09:00')
  assert.equal(slotOn(task, '2024-01-31'), null)
  assert.equal(slotOn({ ...task, repeat: 'once' }, '2024-04-30'), null)
  assert.equal(slotOn({ ...task, repeat: 'weekly' }, '2024-03-07'), '2024-03-07T09:00')
  assert.equal(slotOn({ ...task, repeat: 'weekdays' }, '2024-03-02'), null)
  assert.equal(slotOn({ ...task, repeat: 'weekdays' }, '2024-03-04'), '2024-03-04T09:00')
  const slept = {
    ...task,
    repeat: 'daily',
    due: '2024-02-29T23:55',
    snoozed: true,
    next: '2024-03-01T00:05',
  }
  assert.equal(slotOn(slept, '2024-02-29'), null)
  assert.equal(slotOn(slept, '2024-03-01'), '2024-03-01T00:05')
  assert.equal(slotOn(slept, '2024-03-02'), '2024-03-02T23:55')
  assert.equal(task.due, '2024-02-29T09:00')
})

test('common spoken requests and Chinese punctuation keep the action and correct time', () => {
  for (const [text, title, due] of [
    ['请你明天下午三点，帮我提醒我联系同事', '联系同事', '2026-05-16T15:00'],
    ['请提醒我，明天上午九点零五分签到。', '签到', '2026-05-16T09:05'],
    ['下周一早上8点，提醒我开会', '开会', '2026-05-18T08:00'],
    ['提醒我明天中午吃药', '吃药', '2026-05-16T12:00'],
    ['提醒我晚上十二点关灯', '关灯', '2026-05-16T00:00'],
    ['5月20号下午两点半提醒我复查', '复查', '2026-05-20T14:30'],
    ['提醒我2027年1月1日出门', '出门', '2027-01-01T09:00'],
    ['提醒我1月3日订票', '订票', '2027-01-03T09:00'],
    ['提醒我十五分钟以后取餐', '取餐', '2026-05-15T17:30'],
    ['十分钟后，提醒我给植物浇水', '给植物浇水', '2026-05-15T17:25'],
  ]) {
    const draft = planFromText(text, friday)
    assert.equal(draft.command, true, text)
    assert.equal(draft.title, title, text)
    assert.equal(draft.due, due, text)
  }
  for (const text of [
    '提醒我2月30日取书',
    '提醒我25:70开会',
    '提醒我明天下午25点开会',
    '提醒我零分钟后吃饭',
    '提醒我星期一9:8吃饭',
  ]) {
    const draft = planFromText(text, friday)
    assert.equal(draft.due, null, text)
    assert.equal(draft.unresolved, true, text)
  }
  for (const text of ['请假申请', '你的名字', '请款', '请教导师'])
    assert.equal(planFromText(text, friday).title, text)
})

test('fixed local job commands need deliberate words and time, queries stay in chat', () => {
  for (const [text, kind] of [
    ['每周五下午四点生成项目简报', 'briefing'],
    ['每天九点检查知识健康度', 'health'],
    ['请帮我明天上午十点运行知识健康检查', 'health'],
  ]) {
    const plan = planFromText(text, friday)
    assert.equal(plan.kind, kind)
    assert.ok(plan.due && plan.command)
  }
  for (const text of [
    '每天九点检查知识健康度吗？',
    '如何生成项目简报',
    '项目简报',
    '明天的项目简报里写什么？',
  ]) {
    assert.equal(planFromText(text, friday).command, false)
  }
  assert.equal(planFromText('明天提醒我生成项目简报', friday).kind, 'todo')
})
