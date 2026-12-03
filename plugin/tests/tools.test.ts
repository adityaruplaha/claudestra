// claudestra's tools build the CLI's argv from typed input, with every given value behind `--` or an option,
// and answer with the CLI's output or the reason it refused.
import { expect, test } from 'claude-code/testing'
import { answer, LONG_MS, TOOLS } from '../hooks/tools'

const tool = (name: string) => TOOLS.find(t => t.name === name)!

test('each tool has a short name and an object schema', () => {
  for (const t of TOOLS) {
    expect(t.name).toMatch(/^[a-z_]{1,64}$/)
    expect(t.inputSchema.type).toBe('object')
  }
})

test('the reading tools ask for JSON, and a session follows --', () => {
  expect(tool('whoami').argv({})).toEqual(['whoami', '--json'])
  expect(tool('show').argv({ session: '--all' })).toEqual(['session', 'show', '--json', '--', '--all'])
  expect(tool('open_items_list').argv({ all: true, waiting_on: 'user' })).toEqual([
    'open-items',
    'list',
    '--json',
    '--all',
    '--waiting-on',
    'user',
  ])
  expect(tool('open_items_list').argv({ all: 'yes' })).toEqual(['open-items', 'list', '--json'])
})

test('the changing tools pass --yes, their options, then the item or title', () => {
  expect(tool('open_items_add').argv({ title: 'Do it', state: 'waiting', waiting_on: 'user' })).toEqual([
    'open-items',
    'add',
    '--yes',
    '--state',
    'waiting',
    '--waiting-on',
    'user',
    '--',
    'Do it',
  ])
  expect(tool('open_items_update').argv({ item: 'ABC123', title: '-n' })).toEqual([
    'open-items',
    'update',
    '--yes',
    '--title',
    '-n',
    '--',
    'ABC123',
  ])
  expect(tool('open_items_delete').argv({ item: 'ABC123' })).toEqual(['open-items', 'delete', '--yes', '--', 'ABC123'])
})

test("an answer is the CLI's output, or its refusal without the lines every run prints", () => {
  expect(answer({ exitCode: 0, stdout: '{"a":1}\n', stderr: 'caller: x\n' })).toEqual({ result: '{"a":1}' })
  expect(
    answer({ exitCode: 1, stdout: '', stderr: 'restricted mode: …\ncaller: x\nrefused: not yours\n' }),
  ).toEqual({ deny: 'refused: not yours' })
  expect(answer(undefined)).toHaveProperty('deny')
  // doctor and audit exit 1 when they find something: what they found is the answer.
  expect(answer({ exitCode: 1, stdout: '[{"name":"x","status":"fail"}]', stderr: '' }, true)).toEqual({
    result: '[{"name":"x","status":"fail"}]',
  })
})

test('the tools sessions use most are in the prompt, and the rest wait behind ToolSearch', () => {
  const shown = TOOLS.filter(t => t.deferred === false).map(t => t.name)
  expect(shown.sort()).toEqual(
    [
      'whoami',
      'show',
      'summary',
      'session_list',
      'staff_list',
      'open_items_list',
      'permissions',
      'open_items_add',
      'open_items_update',
      'open_items_delete',
    ].sort(),
  )
  expect(new Set(TOOLS.map(t => t.name)).size).toBe(TOOLS.length)
})

test('a tool that waits gives the CLI a timeout inside the time the hooks module allows', () => {
  for (const t of TOOLS.filter(t => t.argv({ sessions: ['a'], session: 'a', staffer: 'a' }).includes('--timeout')))
    expect(t.timeoutMs).toBe(LONG_MS)
  expect(tool('session_wait').argv({ sessions: ['a', 'b'], timeout: 9999 })).toEqual([
    'session',
    'wait',
    '--timeout',
    '540',
    '--',
    'a',
    'b',
  ])
  expect(tool('session_wait').argv({ sessions: ['a'] })).toContain('540')
  expect(tool('session_wait').argv({ sessions: ['a'], timeout: 30 })).toContain('30')
})

test('several values all follow --, and tags lists unless given a change', () => {
  expect(tool('session_type').argv({ session: 'a', text: '--help' })).toEqual([
    'session',
    'type',
    '--yes',
    '--',
    'a',
    '--help',
  ])
  expect(tool('tags').argv({})).toEqual(['tags', '--json'])
  expect(tool('tags').argv({ targets: ['~/w'], set: '' })).toEqual(['tags', '--yes', '--set', '', '--', '~/w'])
  expect(tool('tags').argv({ targets: ['~/w'], add: 'no-trash', folder: true })).toEqual([
    'tags',
    '--yes',
    '--add',
    'no-trash',
    '--folder',
    '--',
    '~/w',
  ])
})
