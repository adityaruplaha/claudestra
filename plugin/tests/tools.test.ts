// claudestra's tools are built from the command line's description of itself, build the CLI's argv from typed
// input, with every given value behind `--` or an option, and answer with the CLI's output or the reason it refused.
import { expect, test } from 'claude-code/testing'
import { type Command, COMMANDS } from '../hooks/commands'
import { ABSENT, answer, build, COMMAND_OF, LONG_MS, TOOLS } from '../hooks/tools'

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

test('every command is a tool, or is named with why it is not', () => {
  const commands = COMMANDS.map(c => c.path.join(' '))
  const tools = Object.values(COMMAND_OF)
  expect(commands.filter(c => !tools.includes(c) && !(c in ABSENT))).toEqual([])
  expect(Object.keys(ABSENT).filter(c => !commands.includes(c) || tools.includes(c))).toEqual([])
})

test("a tool takes its inputs' flags, types and choices from its command", () => {
  const restart = tool('session_restart').inputSchema.properties as Record<string, Record<string, unknown>>
  const command = COMMANDS.find(c => c.path.join(' ') === 'session restart')!
  expect(restart.effort!.enum).toEqual(command.parameters.find(p => p.name === 'effort')!.choices)
  expect(restart.recent_minutes!.type).toBe('number')
  expect(restart.sessions).toMatchObject({ type: 'array', items: { type: 'string' } })
  expect(tool('session_move').argv({ session: 'a', folder: '~/w', from: '~/v' })).toEqual([
    'session',
    'move',
    '--yes',
    '--from',
    '~/v',
    '--',
    'a',
    '~/w',
  ])
})

test('a tool that does not fit its command is refused as it is built', () => {
  const command: Command = {
    path: ['thing', 'change'],
    help: '',
    json: true,
    parameters: [
      { name: 'thing', kind: 'argument', type: 'string', many: false, required: false, help: '' },
      { name: 'size', kind: 'option', type: 'integer', many: false, required: false, help: '', flags: ['--size'] },
    ],
  }
  const spec = { name: 'thing_change', command: 'thing change', description: '', kind: 'change' as const }
  const made = (more: object) => () => build({ ...spec, ...more }, [command])
  expect(made({ inputs: { thing: {}, size: {} } })().argv({ thing: 'a', size: 2 })).toEqual([
    'thing',
    'change',
    '--yes',
    '--size',
    '2',
    '--',
    'a',
  ])
  // An option the command takes and the tool neither offers nor leaves out for a reason.
  expect(made({ inputs: { thing: {} } })).toThrow('also takes size')
  expect(made({ inputs: { thing: {} }, without: { size: 'never needed' } })).not.toThrow()
  // An input, a flag or a required name the command does not have.
  expect(made({ inputs: { thing: {}, size: {}, colour: {} } })).toThrow('no parameter colour')
  expect(made({ inputs: { thing: {}, size: {} }, always: ['--loud'] })).toThrow('no flag --loud')
  expect(made({ inputs: { thing: {}, size: {} }, required: ['colour'] })).toThrow('colour is not one of its inputs')
  expect(() => build({ ...spec, command: 'thing remove' }, [command])).toThrow('no command')
})

test('a tool that changes something can say what it would do instead, and a reading one cannot', () => {
  expect(tool('trash_add').argv({ sessions: ['a'], dry_run: true })).toEqual([
    'trash',
    'add',
    '--yes',
    '--dry-run',
    '--',
    'a',
  ])
  expect(tool('staff_scope').argv({ staffer: 'a', dry_run: true })).toEqual(['staff', 'scope', '--json', '--', 'a'])
  expect(tool('staff_scope').argv({ staffer: 'a', value: 'folder', dry_run: true })).toEqual([
    'staff',
    'scope',
    '--yes',
    '--dry-run',
    '--',
    'a',
    'folder',
  ])
  expect(Object.keys(tool('session_list').inputSchema.properties as object)).toEqual([])
})
