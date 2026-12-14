// claudestra's commands as tools the model calls, `mcp__claudestra__<name>`, each running the CLI, which
// stays the one implementation (docs/architecture.md §10): typed arguments, and a tool each that permission rules can
// allow or deny on its own. The reading tools print the command's JSON. Every command a session may run is a
// tool; what is the user's alone (purging the trash, preferences, permissions, machines, migrating the
// config) and what needs a terminal (attach, setup) stay on the command line, where claudestra refuses a
// session anyway. The tools sessions use most go in the prompt's tool list (`deferred: false`); the rest wait
// behind ToolSearch, so a session that never uses claudestra pays little for them.
//
// Arguments become argv, never a shell line, and every value a person or model gives follows `--` or an
// option, so none can pose as an option.

type Input = Record<string, unknown>

export type Tool = {
  name: string
  description: string
  inputSchema: Record<string, unknown>
  argv: (input: Input) => string[]
  deferred?: boolean // false: in the prompt's tool list; otherwise behind ToolSearch
  reports?: boolean // its exit status says whether it found problems, which are its answer, not a refusal
  timeoutMs?: number // how long the CLI may run; RUN_MS unless it waits on a session
}

export const RUN_MS = 120_000
// The longest a command may run under the hooks module; a tool that waits passes the CLI a timeout inside it.
export const LONG_MS = 600_000
const LONG_S = 540 // what a waiting tool gives the CLI at most, leaving time to stop or start after

const str = (v: unknown): string | undefined => (typeof v === 'string' && v !== '' ? v : undefined)
const opt = (flag: string, v: unknown): string[] => (str(v) === undefined ? [] : [flag, str(v)!])
const flag = (name: string, v: unknown): string[] => (v === true ? [name] : [])
const positional = (v: unknown): string[] => (str(v) === undefined ? [] : ['--', str(v)!])
const positionals = (...vs: unknown[]): string[] => {
  const given = vs.flatMap(v => (Array.isArray(v) ? v : [v])).filter(v => str(v) !== undefined) as string[]
  return given.length ? ['--', ...given] : []
}
const num = (v: unknown): number | undefined => (typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : undefined)
const numOpt = (flag: string, v: unknown): string[] => (num(v) === undefined ? [] : [flag, String(num(v))])
// A wait the CLI is given, never past what the hooks module lets it run.
const waitFor = (v: unknown): string[] => ['--timeout', String(Math.min(num(v) ?? LONG_S, LONG_S))]

const SESSION = {
  type: 'string',
  description: "A session: a staffer's name, a full session ID or an 8+ character prefix, or a title.",
}
const SESSIONS = { type: 'array', items: SESSION, minItems: 1, description: 'One or more sessions.' }
const STAFFER = { type: 'string', description: "A staffer: its name, or its session's ID or an 8+ character prefix." }
const FOLDER = { type: 'string', description: 'A folder, absolute or starting with ~.' }
const TIMEOUT = { type: 'number', description: `Seconds to wait, at most ${LONG_S}.` }
const ITEM = { type: 'string', description: "An open item's ULID, or its last 6 or more characters." }
const STATE = { type: 'string', enum: ['open', 'waiting', 'blocked'] }
const EFFORT = { type: 'string', enum: ['low', 'medium', 'high', 'xhigh', 'max'] }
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
    deferred: false,
    description:
      'Who claudestra takes this session to be, as the process chain shows it: its kind (device or folder ' +
      'scope, a specialist, or a session off the staff), who manages it, and what it may start, stop, type ' +
      'into, rename, move and dismiss. JSON.',
    inputSchema: object({}),
    argv: () => ['whoami', '--json'],
  },
  {
    name: 'show',
    deferred: false,
    description: 'One session in full: its names, staff file, scope, folder, state, runs and jobs. JSON.',
    inputSchema: object({ session: SESSION }, ['session']),
    argv: i => ['session', 'show', '--json', ...positional(i.session)],
  },
  {
    name: 'summary',
    deferred: false,
    description:
      'Whether a session is finished: the prompts the user typed, a count of what other sessions relayed, ' +
      'its subagents and compactions, and its last reply. JSON.',
    inputSchema: object(
      { session: SESSION, reply_chars: { type: 'number', description: 'How much of its last reply to show.' } },
      ['session'],
    ),
    argv: i => ['session', 'summary', '--json', ...numOpt('--reply-chars', i.reply_chars), ...positional(i.session)],
  },
  {
    name: 'session_list',
    deferred: false,
    description: 'Every session on this machine, staffers first, then running ones: state, folder, last active. JSON.',
    inputSchema: object({}),
    argv: () => ['session', 'list', '--json'],
  },
  {
    name: 'staff_list',
    deferred: false,
    description:
      "The staff on every machine: each staffer's name, session, scope, the machine it lives on and its folder. JSON.",
    inputSchema: object({
      scope: { type: 'string', description: 'device, folder, or both, comma-separated.' },
      resident: { type: 'boolean', description: 'Those living on this machine.' },
      non_resident: { type: 'boolean', description: 'Those living on another machine with a folder here.' },
      visitors: { type: 'boolean', description: 'Those from another machine with no folder here.' },
      tree: { type: 'boolean', description: 'Who manages whom on this machine.' },
    }),
    argv: i => [
      'staff',
      'list',
      '--json',
      ...opt('--scope', i.scope),
      ...flag('--resident', i.resident),
      ...flag('--non-resident', i.non_resident),
      ...flag('--visitors', i.visitors),
      ...flag('--tree', i.tree),
    ],
  },
  {
    name: 'open_items_list',
    deferred: false,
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
    deferred: false,
    description:
      'Who may take each action that changes something, as the rules stand: on a session, by the ' +
      "caller's relation to it; otherwise, by the caller's kind. JSON.",
    inputSchema: object({}),
    argv: () => ['permissions', 'list', '--json'],
  },
  {
    name: 'open_items_add',
    deferred: false,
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
    deferred: false,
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
    deferred: false,
    description: 'Delete an open item, once its manager has checked the work is done.',
    inputSchema: object({ item: ITEM }, ['item']),
    argv: i => ['open-items', 'delete', '--yes', ...positional(i.item)],
  },
  // Behind ToolSearch from here on.
  {
    name: 'doctor',
    description:
      "Check the facts about Claude Code that claudestra relies on, or only the checks named; `deep` reads " +
      'every transcript. JSON.',
    inputSchema: object({ names: { type: 'array', items: { type: 'string' } }, deep: { type: 'boolean' } }),
    argv: i => ['doctor', '--json', ...flag('--deep', i.deep), ...positionals(i.names)],
    reports: true,
  },
  {
    name: 'audit',
    description:
      "What is out of order in claudestra's records and Claude Code's, or only the reports named; `fix` " +
      'fixes what claudestra can fix safely.',
    inputSchema: object({ reports: { type: 'array', items: { type: 'string' } }, fix: { type: 'boolean' } }),
    argv: i => [
      'audit',
      ...(i.fix === true ? ['--yes', '--fix'] : ['--json']),
      ...positionals(i.reports),
    ],
    reports: true,
  },
  {
    name: 'log',
    description: "What claudestra has done, newest last, or only what it did to one session. JSON.",
    inputSchema: object({ session: SESSION, last: { type: 'number', description: 'How many entries.' } }),
    argv: i => ['log', '--json', ...numOpt('--last', i.last), ...positional(i.session)],
  },
  {
    name: 'session_start',
    description:
      "Start (resume) stopped sessions in claudestra's tmux, from the folders they are filed under. A staffer " +
      'with a rotation pending is not resumed: its start carries the rotation out.',
    inputSchema: object(
      { sessions: SESSIONS, effort: { ...EFFORT, description: 'How hard they think from this start on; default: as before.' } },
      ['sessions'],
    ),
    argv: i => ['session', 'start', '--yes', ...opt('--effort', i.effort), ...positionals(i.sessions)],
  },
  {
    name: 'session_stop',
    description:
      "Stop sessions running in claudestra's tmux, keeping their conversations. A running staffer first brings " +
      'its records up to date in a turn of its own; `compact` compacts it after that turn (the default where the ' +
      "user's `compact-when` is `every-stop`). One in the middle of a turn is refused: `session_wait` for it " +
      'first; `force` stops it at once with no records turn.',
    inputSchema: object({ sessions: SESSIONS, compact: { type: 'boolean' }, force: { type: 'boolean' } }, ['sessions']),
    argv: i => [
      'session', 'stop', '--yes', ...waitFor(undefined), ...flag('--compact', i.compact), ...flag('--force', i.force),
      ...positionals(i.sessions),
    ],
    timeoutMs: LONG_MS,
  },
  {
    name: 'session_restart',
    description:
      "Stop and start sessions in claudestra's tmux; the stop is `session_stop`'s, records turn included. A staffer " +
      'with a rotation pending starts its new session instead of resuming. `outdated` adds every running staffer on ' +
      'an older Claude Code than a start would run, except one whose session was written within `recent_minutes` ' +
      '(10 unless given), which may be in use; give `sessions`, `outdated` or both.',
    inputSchema: object({
      sessions: SESSIONS,
      compact: { type: 'boolean' },
      force: { type: 'boolean' },
      outdated: { type: 'boolean' },
      recent_minutes: { type: 'number' },
      effort: { ...EFFORT, description: 'How hard they think from this start on; default: as before.' },
    }),
    argv: i => [
      'session', 'restart', '--yes', ...waitFor(undefined), ...flag('--compact', i.compact), ...flag('--force', i.force),
      ...flag('--outdated', i.outdated), ...numOpt('--recent-minutes', i.recent_minutes), ...opt('--effort', i.effort),
      ...positionals(i.sessions),
    ],
    timeoutMs: LONG_MS,
  },
  {
    name: 'session_type',
    description:
      "Type text into an idle session running in claudestra's tmux, as if at its prompt; brief a running " +
      'staffer by message instead, and use this for one that no message reaches.',
    inputSchema: object({ session: SESSION, text: { type: 'string' } }, ['session', 'text']),
    argv: i => ['session', 'type', '--yes', ...positionals(i.session, i.text)],
  },
  {
    name: 'session_peek',
    description: "The end of a running session's screen, as lines: often a question or prompt waiting on the user. JSON.",
    inputSchema: object({ session: SESSION, lines: { type: 'number' } }, ['session']),
    argv: i => ['session', 'peek', '--json', ...numOpt('--lines', i.lines), ...positional(i.session)],
  },
  {
    name: 'session_wait',
    description: `Wait until sessions are idle or stopped, for at most \`timeout\` seconds (${LONG_S} at most).`,
    inputSchema: object({ sessions: SESSIONS, timeout: TIMEOUT }, ['sessions']),
    argv: i => ['session', 'wait', ...waitFor(i.timeout), ...positionals(i.sessions)],
    timeoutMs: LONG_MS,
  },
  {
    name: 'session_compact',
    description:
      "Compact a session: a running staffer through claudestra's plugin, which has it bring its records up to " +
      'date first; a stopped one is resumed only to compact it, which costs its context twice. `force` ' +
      'compacts however little it holds.',
    inputSchema: object(
      { session: SESSION, instructions: { type: 'string' }, timeout: TIMEOUT, force: { type: 'boolean' } },
      ['session'],
    ),
    argv: i => [
      'session',
      'compact',
      '--yes',
      ...waitFor(i.timeout),
      ...flag('--force', i.force),
      ...positionals(i.session, i.instructions),
    ],
    timeoutMs: LONG_MS,
  },
  {
    name: 'session_spawn',
    description:
      "Start a new session in a folder, hired as a specialist: give its staff name, what it works on, and " +
      'its first prompt.',
    inputSchema: object(
      {
        folder: FOLDER,
        name: { type: 'string', description: 'Its staff name.' },
        description: { type: 'string', description: 'What it works on.' },
        prompt: { type: 'string', description: 'Its first prompt: the brief.' },
        model: { type: 'string', description: "The model it runs on, as claude --model takes it; default: claude's." },
        effort: { ...EFFORT, description: "How hard it thinks, as claude --effort takes it; default: claude's." },
      },
      ['folder', 'name', 'description', 'prompt'],
    ),
    argv: i => [
      'session',
      'spawn',
      '--yes',
      '--staff',
      ...opt('--name', i.name),
      ...opt('--description', i.description),
      ...opt('--prompt', i.prompt),
      ...opt('--model', i.model),
      ...opt('--effort', i.effort),
      ...positional(i.folder),
    ],
  },
  {
    name: 'session_rename',
    description: "Rename a session; a staffer's staff file follows.",
    inputSchema: object({ session: SESSION, name: { type: 'string' } }, ['session', 'name']),
    argv: i => ['session', 'rename', '--yes', ...positionals(i.session, i.name)],
  },
  {
    name: 'session_move',
    description:
      "Move a stopped session to another folder on this machine, rewriting where Claude Code files it; " +
      "`copy_memory` copies the project's memory too, adding only.",
    inputSchema: object(
      {
        session: SESSION,
        folder: FOLDER,
        exact: { type: 'boolean', description: 'Rewrite only paths equal to its folder, not those beneath.' },
        copy_memory: { type: 'boolean' },
      },
      ['session', 'folder'],
    ),
    argv: i => [
      'session',
      'move',
      '--yes',
      ...flag('--exact', i.exact),
      ...flag('--copy-memory', i.copy_memory),
      ...positionals(i.session, i.folder),
    ],
  },
  {
    name: 'staff_hire',
    description: 'Put a session on the staff, with a staff name, its folder and what it works on.',
    inputSchema: object(
      { session: SESSION, name: { type: 'string' }, folder: FOLDER, description: { type: 'string' } },
      ['session', 'name', 'description'],
    ),
    argv: i => [
      'staff',
      'hire',
      '--yes',
      ...opt('--name', i.name),
      ...opt('--folder', i.folder),
      ...opt('--description', i.description),
      ...positional(i.session),
    ],
  },
  {
    name: 'staff_dismiss',
    description: 'Take a stopped staffer off the staff; its session and conversation are kept.',
    inputSchema: object({ staffer: STAFFER }, ['staffer']),
    argv: i => ['staff', 'dismiss', '--yes', ...positional(i.staffer)],
  },
  {
    name: 'staff_rotate',
    description:
      'Log a rotation for a stopped staffer, which its next start carries out: a new session takes its place, ' +
      'keeping its staff entry, scope and autostart, and the old one goes to the trash. Give the brief (where its ' +
      'work stands) and why, for its history; logging again replaces it, and `cancel` drops it. A running ' +
      'staffer is refused: stop it first.',
    inputSchema: object(
      {
        staffer: STAFFER,
        prompt: { type: 'string' },
        reason: { type: 'string' },
        cancel: { type: 'boolean' },
        model: { type: 'string', description: "The model its new session runs on; default: claude's." },
        effort: { ...EFFORT, description: "How hard its new session thinks; default: claude's." },
      },
      ['staffer'],
    ),
    argv: i => [
      'staff',
      'rotate',
      '--yes',
      ...opt('--prompt', i.prompt),
      ...opt('--reason', i.reason),
      ...opt('--model', i.model),
      ...opt('--effort', i.effort),
      ...flag('--cancel', i.cancel),
      ...positional(i.staffer),
    ],
  },
  {
    name: 'staff_describe',
    description: 'Change what a staffer works on, as its staff file says.',
    inputSchema: object({ staffer: STAFFER, description: { type: 'string' } }, ['staffer', 'description']),
    argv: i => ['staff', 'describe', '--yes', ...positionals(i.staffer, i.description)],
  },
  {
    name: 'staff_scope',
    description:
      "A staffer's scope, or with `value` a change to it (device, folder or none), where the user has delegated it.",
    inputSchema: object({ staffer: STAFFER, value: { type: 'string', enum: ['device', 'folder', 'none'] } }, ['staffer']),
    argv: i => ['staff', 'scope', str(i.value) ? '--yes' : '--json', ...positionals(i.staffer, i.value)],
  },
  {
    name: 'staff_autostart',
    description:
      'Whether a staffer starts at login, or with `value` (on or off) a change to it, where the user has delegated it.',
    inputSchema: object(
      { staffer: STAFFER, value: { type: 'string', enum: ['on', 'off'] }, machine: { type: 'string' } },
      ['staffer'],
    ),
    argv: i => [
      'staff',
      'autostart',
      str(i.value) ? '--yes' : '--json',
      ...opt('--machine', i.machine),
      ...positionals(i.staffer, i.value),
    ],
  },
  {
    name: 'staff_history_list',
    description: 'The sessions a staffer had before, oldest first, with when and why each was given up. JSON.',
    inputSchema: object({ staffer: STAFFER }, ['staffer']),
    argv: i => ['staff', 'history', 'list', '--json', ...positional(i.staffer)],
  },
  {
    name: 'staff_history_add',
    description: "Record a session a staffer gave up, as a spawn and a dismissal leave it, in the staffer's history.",
    inputSchema: object(
      { staffer: STAFFER, session: SESSION, at: { type: 'string' }, reason: { type: 'string' } },
      ['staffer', 'session'],
    ),
    argv: i => [
      'staff',
      'history',
      'add',
      '--yes',
      ...opt('--at', i.at),
      ...opt('--reason', i.reason),
      ...positionals(i.staffer, i.session),
    ],
  },
  {
    name: 'staff_local_folder_assign',
    description: 'Give a staffer that lives on another machine a folder on this one.',
    inputSchema: object({ staffer: STAFFER, folder: FOLDER }, ['staffer', 'folder']),
    argv: i => ['staff', 'local-folder', 'assign', '--yes', ...positionals(i.staffer, i.folder)],
  },
  {
    name: 'staff_local_folder_remove',
    description: "Take away a staffer's folder on this machine, where it lives on another.",
    inputSchema: object({ staffer: STAFFER }, ['staffer']),
    argv: i => ['staff', 'local-folder', 'remove', '--yes', ...positional(i.staffer)],
  },
  {
    name: 'staff_local_folder_list_missing',
    description: 'The staffers from other machines with no folder on this one. JSON.',
    inputSchema: object({}),
    argv: () => ['staff', 'local-folder', 'list-missing', '--json'],
  },
  {
    name: 'tags',
    description:
      'What is tagged (machine-bound, folder-bound, no-trash, no-purge), or with `targets` and one of add, ' +
      "remove or set (comma-separated tags), a change to folders' or sessions' tags, where the user allows it.",
    inputSchema: object({
      targets: { type: 'array', items: { type: 'string' } },
      add: { type: 'string' },
      remove: { type: 'string' },
      set: { type: 'string' },
      folder: { type: 'boolean', description: 'Take the targets as folders.' },
      session: { type: 'boolean', description: 'Take the targets as sessions.' },
    }),
    argv: i => [
      'tags',
      ...(str(i.add) ?? str(i.remove) ?? (typeof i.set === 'string' ? i.set : undefined)) === undefined
        ? ['--json']
        : ['--yes'],
      ...opt('--add', i.add),
      ...opt('--remove', i.remove),
      ...(typeof i.set === 'string' ? ['--set', i.set] : []),
      ...flag('--folder', i.folder),
      ...flag('--session', i.session),
      ...positionals(i.targets),
    ],
  },
  {
    name: 'open_items_get',
    description: 'One open item in full. JSON.',
    inputSchema: object({ item: ITEM }, ['item']),
    argv: i => ['open-items', 'get', '--json', ...positional(i.item)],
  },
  {
    name: 'open_items_search',
    description: "Open items whose title or description holds the text: this session's project's, or with `all` every one. JSON.",
    inputSchema: object({ text: { type: 'string' }, session: SESSION, all: { type: 'boolean' } }, ['text']),
    argv: i => ['open-items', 'search', '--json', ...flag('--all', i.all), ...positionals(i.text, i.session)],
  },
  {
    name: 'open_items_reassign',
    description: "Move an open item to another manager's project, or to a specialist in it.",
    inputSchema: object({ item: ITEM, to: { type: 'string', description: 'A manager or specialist.' } }, ['item', 'to']),
    argv: i => ['open-items', 'reassign', '--yes', ...positionals(i.item, i.to)],
  },
  {
    name: 'trash_list',
    description: "claudestra's trash: each entry, when it was trashed and why. JSON.",
    inputSchema: object({}),
    argv: () => ['trash', 'list', '--json'],
  },
  {
    name: 'trash_add',
    description: 'Move stopped sessions off the staff to the trash, where trash_restore finds them.',
    inputSchema: object({ sessions: SESSIONS }, ['sessions']),
    argv: i => ['trash', 'add', '--yes', ...positionals(i.sessions)],
  },
  {
    name: 'trash_restore',
    description: 'Put a trashed session back where it was.',
    inputSchema: object({ entry: { type: 'string', description: 'A trash entry, as trash_list names it.' } }, ['entry']),
    argv: i => ['trash', 'restore', '--yes', ...positional(i.entry)],
  },
  {
    name: 'machine_list',
    description: "The machines in claudestra's config, and the staffers living on each. JSON.",
    inputSchema: object({}),
    argv: () => ['machine', 'list', '--json'],
  },
  {
    name: 'preferences_list',
    description: "The user's choices about how sessions work for them; follow them, and ask where one is not chosen. JSON.",
    inputSchema: object({}),
    argv: () => ['preferences', 'list', '--json'],
  },
  {
    name: 'config_show',
    description: 'trust.yaml as claudestra reads it.',
    inputSchema: object({}),
    argv: () => ['config', 'show'],
  },
  {
    name: 'config_check',
    description: "trust.yaml, the staff files and the preferences, checked against this machine. JSON.",
    inputSchema: object({}),
    argv: () => ['config', 'check', '--json'],
  },
]

type Ran = { exitCode: number; stdout: string; stderr: string }

// A tool's answer from the CLI's run: its output, or why it refused, as the CLI's own last lines say.
export function answer(ran: Ran | undefined, reports = false): { result: string } | { deny: string } {
  if (ran === undefined) return { deny: 'claudestra did not run (not installed, or it ran past its time)' }
  if (ran.exitCode === 0 || (reports && ran.exitCode === 1 && ran.stdout.trim()))
    return { result: ran.stdout.trim() || 'done' }
  const said = ran.stderr
    .split('\n')
    .filter(l => l.trim() && !l.startsWith('restricted mode:') && !l.startsWith('caller:'))
    .join('\n')
  return { deny: said || ran.stdout.trim() || `claudestra exited with ${ran.exitCode}` }
}
