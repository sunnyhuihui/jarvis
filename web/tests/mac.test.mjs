import { test } from 'node:test'
import { strict as assert } from 'node:assert'
import { macCommand, macPayload, readingDraft, planFromText } from '../src/intent.ts'

test('a spoken sequence keeps the order, titles and explicit targets for native review', () => {
  const steps = [
    { action: 'open', target: 'calendar' },
    { action: 'folder', target: 'downloads' },
    { action: 'tile', target: 'safari' },
  ]
  assert.deepEqual(
    macCommand('请帮我先打开日历，然后打开下载文件夹，最后让 Safari 和 Jarvis 分屏。'),
    steps,
  )
  assert.deepEqual(macCommand('打开日历再打开下载文件夹、分屏 Safari'), steps)
  assert.deepEqual(macCommand('切换到 VS Code'), [{ action: 'open', target: 'vscode' }])
  assert.deepEqual(macCommand('查找文件：Q2 计划，接着打开文稿文件夹'), [
    { action: 'find', target: 'Q2 计划' },
    { action: 'folder', target: 'documents' },
  ])
  assert.equal(macPayload(steps), JSON.stringify(steps))
})

test('unsupported or ambiguous steps never become a partial plan', () => {
  for (const input of [
    '先打开日历，然后发给团队',
    '打开日历，再',
    '查找文件：周报，然后运行脚本',
    '查看屏幕，然后打开日历',
    '打开日历\n启动终端',
    '帮我打开日历？',
    '如何打开日历，再打开访达',
    '搜索文件 密钥\u202e同意',
    '打开日历然后打开任意.app',
    '打开日历，打开日历，打开日历，打开日历，打开日历，打开日历，打开日历',
  ]) {
    assert.equal(macCommand(input), null, input)
  }
  assert.equal(macPayload([]), '')
  assert.equal(macPayload([{ action: 'find', target: ' \t ' }]), '')
  assert.equal(macPayload([{ action: 'find', target: 'abc\nxyz' }]), '')
  assert.equal(macPayload(Array(7).fill({ action: 'open', target: 'notes' })), '')
  assert.equal(macPayload([{ action: 'open', target: '__proto__' }]), '')
})

test('reading is its own manual mode and a quote cannot launch a local action', () => {
  for (const input of ['帮我识别窗口', '读一下屏幕。', '识别截图']) {
    assert.equal(macCommand(input), 'read')
  }
  assert.equal(macCommand('帮我识别窗口并发送给他'), null)
  for (const text of [
    '打开日历',
    '明天提醒我生成项目简报',
    '每天九点检查知识健康度',
    '读取窗口\n再打开下载',
  ]) {
    const draft = readingDraft(text)
    assert.ok(draft.includes(text))
    assert.equal(macCommand(draft), null)
    assert.equal(planFromText(draft).command, false)
  }
})

test('picture requests require their own mode and create a bounded PNG draft only', async () => {
  const { pictureDraft } = await import('../src/intent.ts')
  for (const input of ['帮我看一下这个窗口', '看图提问', '用截图提问', '带图提问'])
    assert.equal(macCommand(input), 'picture')
  assert.equal(macCommand('用截图提问，然后打开日历'), null)
  assert.equal(pictureDraft('file:///tmp/image.png'), null)
  assert.equal(pictureDraft('iVBORw0KGgo*'), null)
  const data =
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+CAtcAAAAASUVORK5CYII='
  const { draft, image } = pictureDraft(data)
  assert.equal(image.type, 'image/png')
  assert.equal(image.name, '画面.png')
  assert.equal(Buffer.from(await image.arrayBuffer()).toString('base64'), data)
  assert.equal(macCommand(draft), null)
  assert.equal(planFromText(draft).command, false)
})
