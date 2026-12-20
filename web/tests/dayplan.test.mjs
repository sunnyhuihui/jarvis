import { test } from 'node:test'
import { strict as assert } from 'node:assert'
import { planFromText, plansFromText, reportTime } from '../src/intent.ts'

const now = '2026-12-31T16:32'

test('a single spoken agenda shares the stated day across time-only clauses', () => {
  const words = '帮我安排明天上午九点写周报，十点半开会，下午三点核对发布清单。'
  assert.equal(planFromText(words, now).command, true)
  const rows = plansFromText(words, now)
  assert.deepEqual(
    rows.map((p) => [p.title, p.due]),
    [
      ['写周报', '2027-01-01T09:00'],
      ['开会', '2027-01-01T10:30'],
      ['核对发布清单', '2027-01-01T15:00'],
    ],
  )
  assert.deepEqual(
    plansFromText('明天下午三点提醒我带资料，然后后天上午九点提醒我提交', now).map((t) => t.due),
    ['2027-01-01T15:00', '2027-01-02T09:00'],
  )
  assert.equal(plansFromText('后天九点出发，十点到达', now)[1].due, '2027-01-02T10:00')
  assert.equal(plansFromText('明天九点，提醒我复盘，再记录问题', now).length, 1)
})

test('explicit checklist, recurrence, unresolved time and ordinary questions', () => {
  const rows = plansFromText('待办：整理文档；每周五下午三点提醒我检查；提醒我25:90修电脑', now)
  assert.equal(rows[0].title, '整理文档')
  assert.equal(rows[1].repeat, 'weekly')
  assert.equal(rows[2].due, null)
  assert.ok(rows[2].unresolved)
  assert.equal(plansFromText('1. 明天上午十点看展\n- 备份图片\n• 写记录', now)[2].title, '写记录')
  assert.equal(planFromText('你怎么安排明天的计划？', now).command, false)
  assert.equal(planFromText('安排表是谁做的', now).command, false)
  assert.equal(planFromText('未来几天的晚报怎么写', now).command, false)
  assert.equal(plansFromText('明天九点记下价格，数量，客户名字', now).length, 1)
  assert.equal(plansFromText('明天九点开会、下午三点看展', now).length, 2)
  assert.equal(plansFromText('整理笔记；最后期限待确认', now)[1].title, '最后期限待确认')
})

test('personal briefs are deliberate local jobs and the default time is always future', () => {
  for (const [text, kind, due] of [
    ['每天早上八点生成晨报', 'morning', '2027-01-01T08:00'],
    ['每个工作日晚上九点给我一份晚报', 'evening', '2026-12-31T21:00'],
  ]) {
    const plan = planFromText(text, now)
    assert.equal(plan.kind, kind)
    assert.equal(plan.due, due)
    assert.ok(plan.command)
  }
  assert.equal(planFromText('每天早上八点提醒我写晨报', now).kind, 'todo')
  assert.equal(planFromText('明天八点生成晨报吗？', now).command, false)
  assert.equal(reportTime('morning', now), '2027-01-01T08:00')
  assert.equal(reportTime('evening', now), '2026-12-31T20:00')
  assert.equal(reportTime('morning', '2026-03-04T08:00'), '2026-03-05T08:00')
})
test('manual times check future recurrences, snoozes, edits and closed tasks', async () => {
  const { overlaps } = await import('../src/intent.ts')
  const row = {
    id: 'a',
    kind: 'todo',
    finished: null,
    next: null,
    anchor: 31,
    due: '2026-01-31T09:00',
    repeat: 'monthly',
  }
  const due = '2026-02-28T09:00'
  assert.ok(overlaps(due, [row]))
  assert.equal(overlaps(due, [row], 'a'), false)
  assert.equal(overlaps(due, [{ ...row, kind: 'health' }]), false)
  assert.equal(overlaps(due, [{ ...row, finished: due }]), false)
  const copy = { ...row, snoozed: true, next: '2026-01-31T09:10' }
  assert.equal(overlaps(row.due, [copy]), false)
  assert.ok(overlaps(copy.next, [copy]))
})
