// claudestra's commands as tools the model calls, `mcp__claudestra__<name>`, each running the CLI, which
// stays the one implementation (docs/architecture.md §10): typed arguments, and a tool each that permission rules can
// allow or deny on its own. The reading tools print the command's JSON. A session reaches anything else,
// such as starting, stopping or hiring, through the CLI as before.
//
// Arguments become argv, never a shell line, and every value a person or model gives follows `--` or an
// option, so none can pose as an option.

type Input = Record<string, unknown>

export type Tool = {
  name: string
  description: string
  inputSchema: Record<string, unknown>
  argv: (input: Input) => string[]
}

const str = (v: unknown): string | undefined => (typeof v === 'string' && v !== '' ? v : undefined)
const opt = (flag: string, v: unknown): string[] => (str(v) === undefined ? [] : [flag, str(v)!])
const flag = (name: string, v: unknown): string[] => (v === true ? [name] : [])
const positional = (v: unknown): string[] => (str(v) === undefined ? [] : ['--', str(v)!])

const SESSION = {
  type: 'string',
  description: "A session: a staffer's name, a full session ID or an 8+ character prefix, or a title.",
}
const ITEM = { type: 'string', description: "An open item's ULID, or its last 6 or more characters." }
const STATE = { type: 'string', enum: ['open', 'waiting', 'blocked'] }
const WAITING_ON = { type: 'string', description: "user, upstream, a staffer's name, or none." }
const object = (properties: Record<string, unknown>, required: string[] = []) => ({
  type: 'object',
  properties,
  required,
  additionalProperties: false,
})

export const TOOLS: Tool[] = [
  {
    name: 'whoami',
    description:
      'Who claudestra takes this session to be, as the process chain shows it: its kind (device or folder ' +
      'scope, a specialist, or a session off the staff), who manages it, and what it may start, stop, type ' +
      'into, rename, move and dismiss. JSON.',
    inputSchema: object({}),
    argv: () => ['whoami', '--json'],
  },
  {
    name: 'show',
    description: 'One session in full: its names, staff file, scope, folder, state, runs and jobs. JSON.',
    inputSchema: object({ session: SESSION }, ['session']),
    argv: i => ['session', 'show', '--json', ...positional(i.session)],
  },
  {
    name: 'summary',
    description:
      'Whether a session is finished: the prompts the user typed, a count of what other sessions relayed, ' +
      'its subagents and compactions, and its last reply. JSON.',
    inputSchema: object({ session: SESSION }, ['session']),
    argv: i => ['session', 'summary', '--json', ...positional(i.session)],
  },
  {
    name: 'session_list',
    description: 'Every session on this machine, staffers first, then running ones: state, folder, last active. JSON.',
    inputSchema: object({}),
    argv: () => ['session', 'list', '--json'],
  },
  {
    name: 'staff_list',
    description:
      "The staff on every machine: each staffer's name, session, scope, the machine it lives on and its folder. JSON.",
    inputSchema: object({ scope: { type: 'string', description: 'device, folder, or both, comma-separated.' } }),
    argv: i => ['staff', 'list', '--json', ...opt('--scope', i.scope)],
  },
  {
    name: 'open_items_list',
    description:
      "A project's open items: a manager's own, or those a specialist holds; with no session, this " +
      "session's. `all` lists every manager's, which the user asks for only as 'across everything'. JSON.",
    inputSchema: object({ session: SESSION, all: { type: 'boolean' }, waiting_on: WAITING_ON }),
    argv: i => [
      'open-items',
      'list',
      '--json',
      ...flag('--all', i.all),
      ...opt('--waiting-on', i.waiting_on),
      ...positional(i.session),
    ],
  },
  {
    name: 'permissions',
    description:
      'Who may take each action that changes something, as the rules stand: on a session, by the ' +
      "caller's relation to it; otherwise, by the caller's kind. JSON.",
    inputSchema: object({}),
    argv: () => ['permissions', 'list', '--json'],
  },
  {
    name: 'open_items_add',
    description:
      "Add an open item to a manager's project: this manager's own, or with `manager`, one this session may " +
      'add to. An item is a summary and a pointer; the detail stays where `where` says.',
    inputSchema: object(
      {
        title: { type: 'string', description: 'What is open, in a line.' },
        description: { type: 'string' },
        state: STATE,
        waiting_on: WAITING_ON,
        held_by: { type: 'string', description: 'The specialist in the project holding it.' },
        where: { type: 'string', description: 'Where the project tracks it in detail.' },
        manager: { type: 'string', description: 'The manager whose project it is; this session, for a manager.' },
      },
      ['title'],
    ),
    argv: i => [
      'open-items',
      'add',
      '--yes',
      ...opt('--description', i.description),
      ...opt('--state', i.state),
      ...opt('--waiting-on', i.waiting_on),
      ...opt('--held-by', i.held_by),
      ...opt('--where', i.where),
      ...opt('--manager', i.manager),
      ...positional(i.title),
    ],
  },
  {
    name: 'open_items_update',
    description: "Change an open item's title, description, state, what it waits on, or where it is tracked.",
    inputSchema: object(
      {
        item: ITEM,
        title: { type: 'string' },
        description: { type: 'string' },
        state: STATE,
        waiting_on: WAITING_ON,
        where: { type: 'string' },
      },
      ['item'],
    ),
    argv: i => [
      'open-items',
      'update',
      '--yes',
      ...opt('--title', i.title),
      ...opt('--description', i.description),
      ...opt('--state', i.state),
      ...opt('--waiting-on', i.waiting_on),
      ...opt('--where', i.where),
      ...positional(i.item),
    ],
  },
  {
    name: 'open_items_delete',
    description: 'Delete an open item, once its manager has checked the work is done.',
    inputSchema: object({ item: ITEM }, ['item']),
    argv: i => ['open-items', 'delete', '--yes', ...positional(i.item)],
  },
]

type Ran = { exitCode: number; stdout: string; stderr: string }

// A tool's answer from the CLI's run: its output, or why it refused, as the CLI's own last lines say.
export function answer(ran: Ran | undefined): { result: string } | { deny: string } {
  if (ran === undefined) return { deny: 'claudestra did not run (not installed, or it ran past its time)' }
  if (ran.exitCode === 0) return { result: ran.stdout.trim() || 'done' }
  const said = ran.stderr
    .split('\n')
    .filter(l => l.trim() && !l.startsWith('restricted mode:') && !l.startsWith('caller:'))
    .join('\n')
  return { deny: said || ran.stdout.trim() || `claudestra exited with ${ran.exitCode}` }
}
