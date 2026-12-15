// claudestra's commands as tools the model calls, `mcp__claudestra__<name>`, each running the CLI, which
// stays the one implementation (docs/architecture.md §1): typed arguments, and a tool each that permission rules can
// allow or deny on its own. The reading tools print the command's JSON. Every command a session may run is a
// tool; what is the user's alone (purging the trash, preferences, permissions, machines, migrating the
// config) and what needs a terminal (attach, setup) stay on the command line, where claudestra refuses a
// session anyway (ABSENT). The tools sessions use most go in the prompt's tool list (`deferred: false`); the rest
// wait behind ToolSearch, so a session that never uses claudestra pays little for them.
//
// A tool is built from the command line's own description of its command (commands.ts): each input's flag, its
// place among the arguments, its type and its choices are the command's, and what is written here is only what
// the command line cannot say: the tool's name, what the model is told, and which of the command's parameters
// it offers. A tool that names a parameter its command lacks, or leaves one unaccounted for, fails as it is built.
//
// Arguments become argv, never a shell line, and every value a person or model gives follows `--` or an
// option, so none can pose as an option.
import { type Command, COMMANDS, GLOBAL, type Parameter } from './commands'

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

// What the model is told of an input, beyond what its parameter says.
type Told = {
  description?: string
  enum?: string[] // the values a parameter takes, where the command line checks them itself and names no choices
  minItems?: number
}

// An input: one of its command's parameters, under the input's own name unless `parameter` names another.
type Given = Told & {
  parameter?: string
  one?: boolean // a single value, for a parameter that takes many
  empty?: boolean // an empty string is a value too
}

// A tool as it is written here; `build` makes the Tool from it and its command.
type Spec = {
  name: string
  command: string // the words that run it
  description: string
  // read: its JSON, where the command has a JSON form. change: it changes something, so no question is asked,
  // and `dry_run` says what it would do. text: its output as the command prints it.
  kind: 'read' | 'change' | 'text'
  changedBy?: string[] // for a read: the inputs that, given, make it a change
  always?: string[] // flags of the command the tool always passes
  waits?: boolean // it waits on a session: the command's --timeout is given, inside what the hooks module allows
  inputs?: Record<string, Given>
  required?: string[]
  without?: Record<string, string> // the command's parameters it does not offer, each with why
  deferred?: boolean
  reports?: boolean
}

const SESSION: Given = {
  description: "A session: a staffer's name, a full session ID or an 8+ character prefix, or a title.",
}
const SESSIONS: Given = {
  description: "One or more sessions: each a staffer's name, a full session ID or an 8+ character prefix, or a title.",
  minItems: 1,
}
const STAFFER: Given = { description: "A staffer: its name, or its session's ID or an 8+ character prefix." }
const FOLDER: Given = { description: 'A folder, absolute or starting with ~.' }
const TIMEOUT: Given = { description: `Seconds to wait, at most ${LONG_S}.` }
const ITEM: Given = { description: "An open item's ULID, or its last 6 or more characters." }
const STATE: Given = { enum: ['open', 'waiting', 'blocked'] }
const WAITING_ON: Given = { description: "user, upstream, a staffer's name, or none." }
const RECENT: Given = { description: 'Refuse one whose session was written within this many minutes; 10 unless given.' }
const DRY_RUN = 'dry_run'
const CLAUDE = { claude: "which claude a session runs is the user's to say" }

// The commands with no tool, each with why.
const USERS = "the user's alone"
const TERMINAL = 'needs a terminal'
const PLUGINS = 'the plugin runs it itself when a session starts'
export const ABSENT: Record<string, string> = {
  help: 'the tools describe themselves',
  version: 'the plugin asks for the version itself',
  autostart: "the login unit's and the user's, and a device scope's only where the user allows it",
  setup: TERMINAL,
  uninstall: USERS,
  'session attach': TERMINAL,
  'session send': USERS,
  'session fetch': USERS,
  'trash purge': USERS,
  'machine add': USERS,
  'machine remove': USERS,
  'permissions allow': USERS,
  'permissions deny': USERS,
  'permissions edit': USERS,
  'permissions reset': USERS,
  'preferences set': USERS,
  'config migrate': USERS,
  'install login-unit': USERS,
  'install guard': PLUGINS,
  'install remote-control': USERS,
  'install completion': PLUGINS,
}

const SPECS: Spec[] = [
  {
    name: 'whoami',
    command: 'whoami',
    kind: 'read',
    deferred: false,
    description:
      'Who claudestra takes this session to be, as the process chain shows it: its kind (device or folder ' +
      'scope, a specialist, or a session off the staff), who manages it, and what it may start, stop, type ' +
      'into, rename, move and dismiss. JSON.',
    without: { chain: 'the JSON always holds the chain' },
  },
  {
    name: 'show',
    command: 'session show',
    kind: 'read',
    deferred: false,
    description: 'One session in full: its names, staff file, scope, folder, state, runs and jobs. JSON.',
    inputs: { session: SESSION },
    required: ['session'],
  },
  {
    name: 'summary',
    command: 'session summary',
    kind: 'read',
    deferred: false,
    description:
      'Whether a session is finished: the prompts the user typed, a count of what other sessions relayed, ' +
      'its subagents and compactions, and its last reply. JSON.',
    inputs: {
      session: { ...SESSION, parameter: 'sessions', one: true },
      reply_chars: { description: 'How much of its last reply to show.' },
    },
    required: ['session'],
  },
  {
    name: 'session_list',
    command: 'session list',
    kind: 'read',
    deferred: false,
    description: 'Every session on this machine, staffers first, then running ones: state, folder, last active. JSON.',
  },
  {
    name: 'staff_list',
    command: 'staff list',
    kind: 'read',
    deferred: false,
    description:
      "The staff on every machine: each staffer's name, session, scope, the machine it lives on and its folder. JSON.",
    inputs: {
      scope: { description: 'device, folder, or both, comma-separated.' },
      resident: { description: 'Those living on this machine.' },
      non_resident: { description: 'Those living on another machine with a folder here.' },
      visitors: { description: 'Those from another machine with no folder here.' },
      tree: { description: 'Who manages whom on this machine.' },
    },
  },
  {
    name: 'open_items_list',
    command: 'open-items list',
    kind: 'read',
    deferred: false,
    description:
      "A project's open items: a manager's own, or those a specialist holds; with no session, this " +
      "session's. `all` lists every manager's, which the user asks for only as 'across everything'. JSON.",
    inputs: { all: { parameter: 'everything' }, waiting_on: WAITING_ON, session: SESSION },
  },
  {
    name: 'permissions',
    command: 'permissions list',
    kind: 'read',
    deferred: false,
    description:
      'Who may take each action that changes something, as the rules stand: on a session, by the ' +
      "caller's relation to it; otherwise, by the caller's kind. JSON.",
  },
  {
    name: 'open_items_add',
    command: 'open-items add',
    kind: 'change',
    deferred: false,
    description:
      "Add an open item to a manager's project: this manager's own, or with `manager`, one this session may " +
      'add to. An item is a summary and a pointer; the detail stays where `where` says.',
    inputs: {
      title: { description: 'What is open, in a line.' },
      description: {},
      state: STATE,
      waiting_on: WAITING_ON,
      held_by: { description: 'The specialist in the project holding it.' },
      where: { description: 'Where the project tracks it in detail.' },
      manager: { description: 'The manager whose project it is; this session, for a manager.' },
    },
    required: ['title'],
  },
  {
    name: 'open_items_update',
    command: 'open-items update',
    kind: 'change',
    deferred: false,
    description: "Change an open item's title, description, state, what it waits on, or where it is tracked.",
    inputs: { item: ITEM, title: {}, description: {}, state: STATE, waiting_on: WAITING_ON, where: {} },
    required: ['item'],
  },
  {
    name: 'open_items_delete',
    command: 'open-items delete',
    kind: 'change',
    deferred: false,
    description: 'Delete an open item, once its manager has checked the work is done.',
    inputs: { item: ITEM },
    required: ['item'],
  },
  // Behind ToolSearch from here on.
  {
    name: 'doctor',
    command: 'doctor',
    kind: 'read',
    reports: true,
    description:
      'Check the facts about Claude Code that claudestra relies on, or only the checks named; `deep` reads ' +
      'every transcript. JSON.',
    inputs: { names: {}, deep: {} },
  },
  {
    name: 'audit',
    command: 'audit',
    kind: 'read',
    changedBy: ['fix'],
    reports: true,
    description:
      "What is out of order in claudestra's records and Claude Code's, or only the reports named; `fix` " +
      'fixes what claudestra can fix safely.',
    inputs: { reports: {}, fix: {} },
  },
  {
    name: 'log',
    command: 'log',
    kind: 'read',
    description: 'What claudestra has done, newest last, or only what it did to one session. JSON.',
    inputs: { session: SESSION, last: { description: 'How many entries.' } },
  },
  {
    name: 'session_start',
    command: 'session start',
    kind: 'change',
    description:
      "Start (resume) stopped sessions in claudestra's tmux, from the folders they are filed under. A staffer " +
      'with a rotation pending is not resumed: its start carries the rotation out.',
    inputs: {
      sessions: SESSIONS,
      effort: { description: 'How hard they think from this start on; default: as before.' },
    },
    required: ['sessions'],
    without: CLAUDE,
  },
  {
    name: 'session_stop',
    command: 'session stop',
    kind: 'change',
    waits: true,
    description:
      "Stop sessions running in claudestra's tmux, keeping their conversations. A running staffer first brings " +
      'its records up to date in a turn of its own; `compact` compacts it after that turn (the default where the ' +
      "user's `compact-when` is `every-stop`). One in the middle of a turn is refused: `session_wait` for it " +
      'first; `force` stops it at once with no records turn.',
    inputs: { sessions: SESSIONS, compact: {}, force: {} },
    required: ['sessions'],
  },
  {
    name: 'session_restart',
    command: 'session restart',
    kind: 'change',
    waits: true,
    description:
      "Stop and start sessions in claudestra's tmux; the stop is `session_stop`'s, records turn included. A staffer " +
      'with a rotation pending starts its new session instead of resuming. `outdated` adds every running staffer on ' +
      'an older Claude Code than a start would run, except one whose session was written within `recent_minutes` ' +
      '(10 unless given), which may be in use; give `sessions`, `outdated` or both.',
    inputs: {
      sessions: SESSIONS,
      compact: {},
      force: {},
      outdated: {},
      recent_minutes: {},
      effort: { description: 'How hard they think from this start on; default: as before.' },
    },
    without: CLAUDE,
  },
  {
    name: 'session_type',
    command: 'session type',
    kind: 'change',
    description:
      "Type text into an idle session running in claudestra's tmux, as if at its prompt; brief a running " +
      'staffer by message instead, and use this for one that no message reaches.',
    inputs: { session: SESSION, text: {} },
    required: ['session', 'text'],
  },
  {
    name: 'session_peek',
    command: 'session peek',
    kind: 'read',
    description: "The end of a running session's screen, as lines: often a question or prompt waiting on the user. JSON.",
    inputs: { session: SESSION, lines: {} },
    required: ['session'],
  },
  {
    name: 'session_wait',
    command: 'session wait',
    kind: 'text',
    waits: true,
    description: `Wait until sessions are idle or stopped, for at most \`timeout\` seconds (${LONG_S} at most).`,
    inputs: { sessions: SESSIONS, timeout: TIMEOUT },
    required: ['sessions'],
  },
  {
    name: 'session_compact',
    command: 'session compact',
    kind: 'change',
    waits: true,
    description:
      "Compact a session: a running staffer through claudestra's plugin, which has it bring its records up to " +
      'date first; a stopped one is resumed only to compact it, which costs its context twice. `force` ' +
      'compacts however little it holds.',
    inputs: { session: SESSION, instructions: {}, timeout: TIMEOUT, force: {} },
    required: ['session'],
    without: CLAUDE,
  },
  {
    name: 'session_spawn',
    command: 'session spawn',
    kind: 'change',
    always: ['--staff'], // a session's spawn is always hired
    description:
      'Start a new session in a folder, hired as a specialist: give its staff name, what it works on, and ' +
      'its first prompt.',
    inputs: {
      folder: FOLDER,
      name: { description: 'Its staff name.' },
      description: { description: 'What it works on.' },
      prompt: { description: 'Its first prompt: the brief.' },
      model: { description: "The model it runs on, as claude --model takes it; default: claude's." },
      effort: { description: "How hard it thinks, as claude --effort takes it; default: claude's." },
    },
    required: ['folder', 'name', 'description', 'prompt'],
    without: CLAUDE,
  },
  {
    name: 'session_rename',
    command: 'session rename',
    kind: 'change',
    description: "Rename a session; a staffer's staff file follows.",
    inputs: { session: SESSION, name: {} },
    required: ['session', 'name'],
  },
  {
    name: 'session_move',
    command: 'session move',
    kind: 'change',
    description:
      'Move a stopped session to another folder on this machine, rewriting where Claude Code files it; ' +
      "`copy_memory` copies the project's memory too, adding only.",
    inputs: {
      session: SESSION,
      folder: FOLDER,
      from: { parameter: 'src', description: 'The folder it is filed under, where that cannot be told without it.' },
      exact: { description: 'Rewrite only paths equal to its folder, not those beneath.' },
      copy_memory: {},
    },
    required: ['session', 'folder'],
  },
  {
    name: 'staff_hire',
    command: 'staff hire',
    kind: 'change',
    description: 'Put a session on the staff, with a staff name, its folder and what it works on.',
    inputs: { session: SESSION, name: {}, folder: FOLDER, description: {} },
    required: ['session', 'name', 'description'],
  },
  {
    name: 'staff_dismiss',
    command: 'staff dismiss',
    kind: 'change',
    description: 'Take a stopped staffer off the staff; its session and conversation are kept.',
    inputs: { staffer: STAFFER },
    required: ['staffer'],
  },
  {
    name: 'staff_rotate',
    command: 'staff rotate',
    kind: 'change',
    description:
      'Log a rotation for a stopped staffer, which its next start carries out: a new session takes its place, ' +
      'keeping its staff entry, scope and autostart, and the old one goes to the trash. Give the brief (where its ' +
      'work stands) and why, for its history; logging again replaces it, and `cancel` drops it. A running ' +
      'staffer is refused: stop it first.',
    inputs: {
      staffer: STAFFER,
      prompt: {},
      reason: {},
      model: { description: "The model its new session runs on; default: claude's." },
      effort: { description: "How hard its new session thinks; default: claude's." },
      cancel: {},
      recent_minutes: RECENT,
    },
    required: ['staffer'],
  },
  {
    name: 'staff_describe',
    command: 'staff describe',
    kind: 'change',
    description: 'Change what a staffer works on, as its staff file says.',
    inputs: { staffer: STAFFER, description: {} },
    required: ['staffer', 'description'],
  },
  {
    name: 'staff_scope',
    command: 'staff scope',
    kind: 'read',
    changedBy: ['value'],
    description:
      "A staffer's scope, or with `value` a change to it (device, folder or none), where the user has delegated it.",
    inputs: { staffer: STAFFER, value: { enum: ['device', 'folder', 'none'] } },
    required: ['staffer'],
  },
  {
    name: 'staff_autostart',
    command: 'staff autostart',
    kind: 'read',
    changedBy: ['value'],
    description:
      'Whether a staffer starts at login, or with `value` (on or off) a change to it, where the user has delegated it.',
    inputs: { staffer: STAFFER, value: { enum: ['on', 'off'] }, machine: {} },
    required: ['staffer'],
  },
  {
    name: 'staff_history_list',
    command: 'staff history list',
    kind: 'read',
    description: 'The sessions a staffer had before, oldest first, with when and why each was given up. JSON.',
    inputs: { staffer: STAFFER },
    required: ['staffer'],
  },
  {
    name: 'staff_history_add',
    command: 'staff history add',
    kind: 'change',
    description: "Record a session a staffer gave up, as a spawn and a dismissal leave it, in the staffer's history.",
    inputs: { staffer: STAFFER, session: SESSION, at: {}, reason: {} },
    required: ['staffer', 'session'],
  },
  {
    name: 'staff_local_folder_assign',
    command: 'staff local-folder assign',
    kind: 'change',
    description: 'Give a staffer that lives on another machine a folder on this one.',
    inputs: { staffer: STAFFER, folder: FOLDER },
    required: ['staffer', 'folder'],
  },
  {
    name: 'staff_local_folder_remove',
    command: 'staff local-folder remove',
    kind: 'change',
    description: "Take away a staffer's folder on this machine, where it lives on another.",
    inputs: { staffer: STAFFER },
    required: ['staffer'],
  },
  {
    name: 'staff_local_folder_list_missing',
    command: 'staff local-folder list-missing',
    kind: 'read',
    description: 'The staffers from other machines with no folder on this one. JSON.',
  },
  {
    name: 'tags',
    command: 'tags',
    kind: 'read',
    changedBy: ['add', 'remove', 'set'],
    description:
      'What is tagged (machine-bound, folder-bound, no-trash, no-purge), or with `targets` and one of add, ' +
      "remove or set (comma-separated tags), a change to folders' or sessions' tags, where the user allows it.",
    inputs: {
      targets: {},
      add: {},
      remove: {},
      set: { parameter: 'set_', empty: true },
      folder: { description: 'Take the targets as folders.' },
      session: { description: 'Take the targets as sessions.' },
      machine: { description: 'The machine whose folders they are, as trust.yaml names it; default: this one.' },
    },
  },
  {
    name: 'open_items_get',
    command: 'open-items get',
    kind: 'read',
    description: 'One open item in full. JSON.',
    inputs: { item: ITEM },
    required: ['item'],
  },
  {
    name: 'open_items_search',
    command: 'open-items search',
    kind: 'read',
    description:
      "Open items whose title or description holds the text: this session's project's, or with `all` every one. JSON.",
    inputs: { text: {}, session: SESSION, all: { parameter: 'everything' } },
    required: ['text'],
  },
  {
    name: 'open_items_reassign',
    command: 'open-items reassign',
    kind: 'change',
    description: "Move an open item to another manager's project, or to a specialist in it.",
    inputs: { item: ITEM, to: { description: 'A manager or specialist.' } },
    required: ['item', 'to'],
  },
  {
    name: 'trash_list',
    command: 'trash list',
    kind: 'read',
    description: "claudestra's trash: each entry, when it was trashed and why. JSON.",
  },
  {
    name: 'trash_add',
    command: 'trash add',
    kind: 'change',
    description: 'Move stopped sessions off the staff to the trash, where trash_restore finds them.',
    inputs: { sessions: SESSIONS, recent_minutes: RECENT },
    required: ['sessions'],
  },
  {
    name: 'trash_restore',
    command: 'trash restore',
    kind: 'change',
    description: 'Put a trashed session back where it was.',
    inputs: { entry: { description: 'A trash entry, as trash_list names it.' } },
    required: ['entry'],
  },
  {
    name: 'machine_list',
    command: 'machine list',
    kind: 'read',
    description: "The machines in claudestra's config, and the staffers living on each. JSON.",
  },
  {
    name: 'preferences_list',
    command: 'preferences list',
    kind: 'read',
    description:
      "The user's choices about how sessions work for them; follow them, and ask where one is not chosen. JSON.",
  },
  {
    name: 'config_show',
    command: 'config show',
    kind: 'read',
    description: 'trust.yaml as claudestra reads it.',
  },
  {
    name: 'config_check',
    command: 'config check',
    kind: 'read',
    description: 'trust.yaml, the staff files and the preferences, checked against this machine. JSON.',
  },
]

const text = (v: unknown, empty = false): string | undefined =>
  typeof v === 'string' && (empty || v !== '') ? v : undefined
const count = (v: unknown): number | undefined =>
  typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : undefined

// An input's value as the words it adds to the command line, none where it is not given: an option with its flag,
// an argument bare, to follow `--`.
function words(p: Parameter, g: Given, v: unknown): string[] {
  const flag = p.flags?.[0]
  if (p.type === 'boolean') return v === true && flag !== undefined ? [flag] : []
  const one = (x: unknown) => (p.type === 'string' ? text(x, g.empty) : count(x) === undefined ? undefined : String(x))
  const given = (p.many && !g.one && Array.isArray(v) ? v : [v]).map(one).filter(x => x !== undefined) as string[]
  return flag === undefined ? given : given.flatMap(x => [flag, x])
}

function property(p: Parameter, g: Given): Record<string, unknown> {
  const told: Record<string, unknown> = {}
  if (g.description !== undefined) told.description = g.description
  const choices = p.choices ?? g.enum
  if (p.many && !g.one)
    return { type: 'array', items: { type: 'string' }, ...(g.minItems ? { minItems: g.minItems } : {}), ...told }
  return {
    type: p.type === 'string' ? 'string' : p.type === 'boolean' ? 'boolean' : 'number',
    ...(choices ? { enum: choices } : {}),
    ...told,
  }
}

// The tool a spec and its command make, or an error naming what in the spec the command line does not bear out.
export function build(spec: Spec, commands: Command[] = COMMANDS): Tool {
  const wrong = (what: string) => new Error(`the tool ${spec.name}: ${what}`)
  const command = commands.find(c => c.path.join(' ') === spec.command)
  if (command === undefined) throw wrong(`no command \`${spec.command}\``)
  const parameter = (name: string) => {
    const p = command.parameters.find(p => p.name === name)
    if (p === undefined) throw wrong(`\`${spec.command}\` has no parameter ${name}`)
    return p
  }
  const inputs = Object.entries(spec.inputs ?? {}).map(([name, g]) => ({ name, g, p: parameter(g.parameter ?? name) }))
  for (const { name, g, p } of inputs) {
    if (g.enum !== undefined && p.choices !== undefined) throw wrong(`${name} restates the choices its parameter names`)
    if (g.one && !p.many) throw wrong(`${name} is one of a parameter that takes one anyway`)
  }
  const always = (spec.always ?? []).map(flag => {
    const p = command.parameters.find(p => p.type === 'boolean' && p.flags?.includes(flag))
    if (p === undefined) throw wrong(`\`${spec.command}\` has no flag ${flag}`)
    return p.name
  })
  Object.keys(spec.without ?? {}).forEach(parameter)
  const timeout = spec.waits ? parameter('timeout') : undefined
  const accounted = new Set([
    ...inputs.map(i => i.p.name),
    ...always,
    ...Object.keys(spec.without ?? {}),
    ...(timeout ? [timeout.name] : []),
  ])
  const stray = command.parameters.filter(p => !accounted.has(p.name)).map(p => p.name)
  if (stray.length) throw wrong(`\`${spec.command}\` also takes ${stray.join(', ')}; offer each, or say why not`)
  for (const name of [...(spec.required ?? []), ...(spec.changedBy ?? [])])
    if (!inputs.some(i => i.name === name)) throw wrong(`${name} is not one of its inputs`)
  if (spec.kind === 'read' && !command.json && spec.changedBy) throw wrong('a command with no JSON form changes nothing')

  const changers = inputs.filter(i => spec.changedBy?.includes(i.name))
  const mayChange = spec.kind === 'change' || changers.length > 0
  if (mayChange && DRY_RUN in (spec.inputs ?? {})) throw wrong(`${DRY_RUN} is every changing tool's`)
  const options = inputs.filter(i => i.p.kind === 'option' && i.p !== timeout)
  const positional = command.parameters.filter(p => p.kind === 'argument').flatMap(p => inputs.filter(i => i.p === p))
  const properties = Object.fromEntries(inputs.map(i => [i.name, property(i.p, i.g)]))
  if (mayChange) properties[DRY_RUN] = { type: 'boolean', description: 'Say what it would do, and change nothing.' }

  return {
    name: spec.name,
    description: spec.description,
    inputSchema: { type: 'object', properties, required: spec.required ?? [], additionalProperties: false },
    argv: input => {
      const changes = spec.kind === 'change' || changers.some(i => words(i.p, i.g, input[i.name]).length > 0)
      const how = changes
        ? [GLOBAL.yes[0]!, ...(input[DRY_RUN] === true ? [GLOBAL.dry[0]!] : [])]
        : spec.kind === 'read' && command.json
          ? [GLOBAL.json[0]!]
          : []
      // A wait the CLI is given, never past what the hooks module lets it run.
      const wait = timeout ? [timeout.flags![0]!, String(Math.min(count(input.timeout) ?? LONG_S, LONG_S))] : []
      const after = positional.flatMap(i => words(i.p, i.g, input[i.name]))
      return [
        ...command.path,
        ...how,
        ...(spec.always ?? []),
        ...wait,
        ...options.flatMap(i => words(i.p, i.g, input[i.name])),
        ...(after.length ? ['--', ...after] : []),
      ]
    },
    ...(spec.deferred === undefined ? {} : { deferred: spec.deferred }),
    ...(spec.reports ? { reports: true } : {}),
    ...(spec.waits ? { timeoutMs: LONG_MS } : {}),
  }
}

export const TOOLS: Tool[] = SPECS.map(spec => build(spec))
// The command each tool runs, by the tool's name.
export const COMMAND_OF: Record<string, string> = Object.fromEntries(SPECS.map(s => [s.name, s.command]))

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
