// claudestra's plugin: when a session starts, check that the claudestra CLI this plugin pins is installed,
// and say how to install it if not, or install it when the user has turned on `auto_install`; then put
// claudestra's guard and shell completion in place (docs/architecture.md §6.5, §10), and remind the user to run
// `claudestra setup` until they have chosen their preferences. The guard is the CLI's own, a PreToolUse hook and deny
// rules in the user's settings, so it holds whether or not this plugin is enabled; the plugin puts it
// back at every session's start once the pinned claudestra is installed, and offers no way to leave it out.
// It also looks after compaction (compact.ts), and answers `claudestra session compact` through the files
// in claudestra's state folder that ops/compact.py describes (protocol.ts); and it offers claudestra's commands as tools
// (tools.ts).
import type { EngineInterface, Register } from 'claude-code'
import { Compaction, type Deps, read } from './compact'
import { type Marker, PROTOCOL } from './protocol'
import { VERSION } from './commands'
import { answer, RUN_MS, type Tool, TOOLS } from './tools'

// The claudestra this plugin pins is the one its tools are built from (commands.ts).
export { VERSION }
export const RELEASE = `git+https://github.com/adityaruplaha/claudestra@v${VERSION}`

// A git source given without a version is pinned to this plugin's, so a machine that installs over SSH
// (`git+ssh://…/claudestra.git`) sets it once and keeps step with every update.
export const pinned = (source: string): string =>
  source.startsWith('git+') && !(source.split('/').pop() ?? '').includes('@') ? `${source}@v${VERSION}` : source

// How uv installs claudestra from a source. A local folder is a checkout someone is developing, so it is
// installed editable, as they would.
export const installArgs = (source: string): string[] => [
  '--force',
  ...(source.startsWith('/') || source.startsWith('~') ? ['--editable'] : []),
  source,
]

// The install command as the user would type it, quoting any argument the shell would split.
const quoted = (arg: string) => (/^[\w@%+=:,./~-]+$/.test(arg) ? arg : `'${arg.replaceAll("'", "'\\''")}'`)
export const installCommand = (source: string): string =>
  ['uv', 'tool', 'install', ...installArgs(source)].map(quoted).join(' ')

type Ran = { exitCode: number; stdout: string; stderr: string }

// What the install step needs of the engine, so a test can stand in for it.
export type Io = {
  run: (argv: string[], timeoutMs?: number) => Promise<Ran | undefined>
  status: (text: string | undefined) => void
  toast: (text: string, timeoutMs?: number) => void
}

export const io = ($: EngineInterface): Io => ({
  run: async (argv, timeoutMs = 30_000) => {
    try {
      return await $.process.run(argv, { timeoutMs })
    } catch {
      return undefined // not installed, or ran past its time
    }
  },
  status: text => $.ui.status(text),
  toast: (text, timeoutMs) => $.ui.toast(text, { timeoutMs }),
})

const said = (r: Ran | undefined) => (r === undefined ? 'did not run' : (r.stderr.trim().split('\n').pop() ?? ''))

// The CLI is found through uv's own bin folder, so it need not be on the PATH the session was started with.
// Without `auto_install` the plugin installs nothing: it says what to run, and without the pinned claudestra
// there is nothing to put the guard in place with.
export async function ensure(io: Io, source: string, autoInstall: boolean): Promise<string | undefined> {
  const dir = await io.run(['uv', 'tool', 'dir', '--bin'])
  if (dir?.exitCode !== 0) {
    io.toast('claudestra needs uv (https://docs.astral.sh/uv/) to install it; its guard is not in place')
    return undefined
  }
  const cli = `${dir.stdout.trim()}/claudestra`
  const have = await io.run([cli, '--version'])
  if (have?.exitCode !== 0 || have.stdout.trim() !== VERSION) {
    if (!autoInstall) {
      const found = have?.exitCode === 0 ? `${have.stdout.trim()} is installed` : 'it is not installed'
      const say = `claudestra ${VERSION} is needed and ${found}, so its guard is not in place.`
      io.toast(`${say} Install it with: ${installCommand(source)}`, 30_000)
      return undefined
    }
    io.status(`claudestra: installing ${VERSION}`)
    const got = await io.run(['uv', 'tool', 'install', '--quiet', ...installArgs(source)], 600_000)
    io.status(undefined)
    if (got?.exitCode !== 0) {
      io.toast(`claudestra could not be installed from ${source}: ${said(got)}`)
      return undefined
    }
  }
  const guard = await io.run([cli, 'install', 'guard', '-y'])
  if (guard?.exitCode !== 0) io.toast(`claudestra's guard could not be put in place: ${said(guard)}`)
  await io.run([cli, 'install', 'completion', '-y']) // a convenience; a failure is not worth a toast
  return cli
}

// A tool's call, answered with the CLI's output or its refusal. A session's tools are registered when it starts,
// and a later session's start may install another claudestra, so a refusal from a CLI other than the one this
// plugin pins says so: it may be the tool's arguments that the other CLI does not take.
export async function call(io: Io, cli: string, t: Tool, input: Record<string, unknown>) {
  const a = answer(await io.run([cli, ...t.argv(input)], t.timeoutMs ?? RUN_MS), t.reports)
  if (!('deny' in a)) return a
  const have = await io.run([cli, '--version'])
  const version = have?.exitCode === 0 ? have.stdout.trim() : VERSION
  if (version === VERSION) return a
  return {
    deny:
      `${a.deny}\n(this session's claudestra tools are ${VERSION}'s and the claudestra it runs is ${version}; ` +
      'a restart of the session, `claudestra session restart`, brings them in step)',
  }
}

// The user's preferences as `preferences list --json` gives them: each one's value, null where not chosen. Until
// every one is chosen, the user is reminded to run setup.
export async function preferences(io: Io, cli: string): Promise<Record<string, unknown> | undefined> {
  const got = await io.run([cli, 'preferences', 'list', '--json'])
  if (got?.exitCode !== 0) return undefined
  let values: Record<string, unknown>
  try {
    const shown = JSON.parse(got.stdout) as Record<string, { value: unknown }>
    values = Object.fromEntries(Object.entries(shown).map(([k, v]) => [k, v.value]))
  } catch {
    return undefined
  }
  if (Object.values(values).some(v => v === null))
    io.toast('claudestra is not set up yet: run `claudestra setup` in a terminal')
  return values
}

// Where claudestra and this plugin talk about compacting: `compact/` in claudestra's state folder.
const requests = async ($: EngineInterface) => {
  const state = (await $.env.get('XDG_STATE_HOME')) || `${await $.env.get('HOME')}/.local/state`
  return `${state}/claudestra/compact`
}

const STAFFER_TTL_MS = 60_000 // how long a reading of whether the session is on the staff stands
const POLL_MS = 5_000 // how often the plugin looks for a request from `claudestra session compact`

export const deps = ($: EngineInterface, cli: () => string | undefined, sid: () => Promise<string>): Deps => {
  let staffer: { at: number; is: boolean } | undefined
  return {
    tokens: async () => (await $.session.usage()).context.tokens,
    autoPoint: async () => {
      const b = (await $.session.usage({ breakdown: 'summary' })).context.breakdown
      if (b === undefined) return undefined
      return b.rawMaxTokens - b.categories.filter(c => c.kind === 'buffer').reduce((n, c) => n + c.tokens, 0)
    },
    isStaffer: async () => {
      const now = await $.clock.now()
      if (staffer !== undefined && now - staffer.at < STAFFER_TTL_MS) return staffer.is
      const path = cli()
      if (path === undefined) return false
      const shown = await io($).run([path, 'session', 'show', await sid(), '--json'])
      let is = false
      try {
        is = shown?.exitCode === 0 && typeof JSON.parse(shown.stdout).staffer === 'string'
      } catch {}
      staffer = { at: now, is }
      return is
    },
    prompt: text => $.prompt.submit({ text }),
    note: text => $.session.append({ message: { type: 'user', content: [{ type: 'text', text }] } }),
    compact: async instructions => (await $.session.compact(instructions ? { instructions } : {})).skip === undefined,
    answer: async a => {
      const id = await sid()
      await $.fs.write(`${await requests($)}/${id}.answer.json`, JSON.stringify(a))
    },
    later: fn => void $.clock.after(0, fn),
    now: () => Date.now(),
  }
}

const TOOL_PREFIX = 'mcp__claudestra__'
// A call of a tool as its hook is given it: the tool's name and, beside it, the tool's input.
type ToolCall = { tool: string } & Record<string, unknown>
type ToolAnswer = { result: unknown } | { deny: string }
type ToolHook = ($: EngineInterface, e: ToolCall, next: (e: ToolCall) => Promise<ToolAnswer>) => Promise<ToolAnswer>
type OnTool = (event: 'tool.run', matcher: { tool: RegExp }, hook: ToolHook) => unknown

export const register: Register = (on, options) => {
  const source = typeof options.source === 'string' && options.source !== '' ? pinned(options.source) : RELEASE
  const autoInstall = options.auto_install === true
  let cli: string | undefined
  let compaction: Compaction | undefined
  const handled = new Set<string>()

  on('session.start', async ($, e, next) => {
    const started = await next(e)
    for (const t of TOOLS)
      await $.tool.register({
        name: t.name,
        description: t.description,
        inputSchema: t.inputSchema,
        isDeferred: t.deferred ?? true,
      })
    const env = async () => await $.process.hookEnv()
    const sid = async () => (await env()).CLAUDE_CODE_SESSION_ID ?? ''
    compaction = new Compaction(deps($, () => cli, sid))
    // An install can take a while; the session does not wait.
    $.clock.after(0, async () => {
      cli = await ensure(io($), source, autoInstall)
      if (cli === undefined) return
      await preferences(io($), cli) // reminds the user to run setup until every preference is chosen
      const folder = await requests($)
      const id = await sid()
      const marker: Marker = { protocol: PROTOCOL, pid: Number((await env()).CLAUDE_PID), version: VERSION }
      await $.fs.write(`${folder}/${id}.plugin.json`, JSON.stringify(marker))
      $.clock.every(POLL_MS, async () => {
        let asked: ReturnType<typeof read>
        try {
          asked = read(await $.fs.read(`${folder}/${id}.request.json`))
        } catch {
          return // no request
        }
        if (asked === undefined || handled.has(asked.id) || compaction === undefined) return
        handled.add(asked.id)
        const a = 'outcome' in asked ? asked : await compaction.requested(asked)
        await $.fs.write(`${folder}/${id}.answer.json`, JSON.stringify(a))
      })
    })
    return started
  })

  // One hook, on claudestra's tools alone, finds the tool by the name the call gives. It matches no other
  // tool, since a hook that may match a tool changes how that tool's output is carried. The hook's type is
  // written out: left to work out a matched hook's type over every tool a session has connected, the compiler
  // gives up where there are some hundreds of them.
  const tools = new Map(TOOLS.map(t => [t.name, t]))
  ;(on as unknown as OnTool)('tool.run', { tool: new RegExp(`^${TOOL_PREFIX}`) }, async ($, e, next) => {
    const t = tools.get(e.tool.slice(TOOL_PREFIX.length))
    if (t === undefined) return next(e)
    if (cli === undefined) return { deny: `claudestra ${VERSION} is not installed; the notice when this session started says how` }
    return call(io($), cli, t, e)
  })

  on('session.compact', async ($, e, next) => {
    if (e.agentId === undefined && e.trigger === 'manual' && compaction !== undefined) {
      const skip = await compaction.manual(e.instructions).catch(() => undefined) // on a failure, it compacts
      if (skip !== undefined) return { skip }
    }
    const done = await next(e)
    if (e.agentId === undefined && e.trigger !== 'precompute' && done.messages !== undefined) compaction?.compacted()
    return done
  })

  on('turn.complete', async ($, e, next) => {
    const ended = await next(e)
    if (e.agentId === undefined) $.clock.after(0, () => void compaction?.turnEnded(e.isAborted))
    return ended
  })
}
