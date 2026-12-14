// What the plugin does about compaction, so that a staffer's records are current when its conversation is
// compacted (docs/architecture.md §6.8). Claude Code's own automatic compaction keeps a busy staffer's context in
// bounds; the plugin never compacts on its own. For a staffer:
// - a /compact typed into it waits for one turn, in which it brings its open items and its state file, if it
//   has one, up to date; the plugin compacts it as soon as that turn ends;
// - a /compact under SMALL tokens is refused once, since compacting that early saves little and pays to
//   cache the context again; typed again within REPEAT_MS it goes ahead;
// - an automatic compaction is never held, since the plugin cannot tell one that can wait from one that
//   cannot; instead the staffer is told once, at NEAR of the automatic point, to bring its records up to date.
// `claudestra session compact` asks for a compaction through a request file, which `requested` answers.
// A request may also ask for the records turn alone, with `compact: false`, after which the session is to be
// stopped; the plugin answers once that turn has ended. The request and the answer are messages of the protocol
// in protocol.ts, and `read` takes a request only of that protocol.
import { type Answer, PROTOCOL, type Request, REQUEST_FIELDS } from './protocol'

export type { Answer, Request }

export const SMALL = 100_000
export const NEAR = 0.9
export const REPEAT_MS = 120_000

const k = (tokens: number) => `${Math.round(tokens / 1000)}K`

const RECORDS =
  "your project's open items, or those you hold (`claudestra open-items`), and your state file if you have one"

export const recordsPrompt = (why: string) =>
  `claudestra: before this conversation is compacted (${why}), bring your records up to date: ${RECORDS}. ` +
  'Change only what is out of date, do nothing else, and end your turn; claudestra compacts the conversation as soon as it ends.'

export const stopPrompt = (by?: string) =>
  `claudestra: you are being stopped${by ? `, by ${by}` : ''}: this session stops when this turn ends. ` +
  `Bring your records up to date: ${RECORDS}. Change only what is out of date, do nothing else, and end your turn.`

export const nearNote = (tokens: number, point: number) =>
  `claudestra: this conversation holds about ${k(tokens)} tokens and is compacted automatically at about ${k(point)}. ` +
  `Bring your records up to date now, so that compaction loses nothing: ${RECORDS}. Then carry on with your work.`

const holds = (tokens: number | undefined) =>
  tokens === undefined ? 'has had nothing sent since it was last compacted' : `holds only about ${k(tokens)} tokens`

export const smallSkip = (tokens: number | undefined) =>
  `claudestra: the conversation ${holds(tokens)}, so compacting it now saves little and pays ` +
  'to cache it again. Type /compact again within two minutes to compact it anyway.'

export const HELD = 'claudestra: the staffer brings its records up to date first, and is compacted when that turn ends'

// What the compaction logic needs of the engine, so a test can stand in for it.
export type Deps = {
  tokens: () => Promise<number | undefined> // the context in use, as of the last response
  autoPoint: () => Promise<number | undefined> // where the engine compacts on its own
  isStaffer: () => Promise<boolean>
  prompt: (text: string) => Promise<unknown> // a turn of its own, once the session is idle
  note: (text: string) => Promise<unknown> // rides the next request
  compact: (instructions?: string) => Promise<boolean> // whether it compacted; rejects while a turn runs
  answer: (a: Answer) => Promise<unknown> // answer a request again, once its turn has ended
  later: (fn: () => void) => void
  now: () => number
}

const answer = (id: string, outcome: Answer['outcome'], reason?: string): Answer => ({
  protocol: PROTOCOL,
  id,
  outcome,
  ...(reason === undefined ? {} : { reason }),
})

// What a request file holds: the request; the answer to give it without acting, where it is of another protocol
// or not as this one writes it; or nothing, for a file half written or naming no request.
export function read(text: string): Request | Answer | undefined {
  let raw: Record<string, unknown>
  try {
    raw = JSON.parse(text)
  } catch {
    return undefined
  }
  if (typeof raw !== 'object' || raw === null || typeof raw.id !== 'string') return undefined
  if (raw.protocol !== PROTOCOL)
    return answer(
      raw.id,
      'skipped',
      `this session's plugin speaks protocol ${PROTOCOL} of claudestra's compaction channel, and was asked in ` +
        `${typeof raw.protocol === 'number' ? `protocol ${raw.protocol}` : 'another'}; restart the session`,
    )
  const wrong = Object.entries(REQUEST_FIELDS).filter(([name, type]) => typeof raw[name] !== type)
  if (wrong.length)
    return answer(raw.id, 'skipped', `the request is not one of protocol ${PROTOCOL}: ${wrong.map(w => w[0]).join(', ')}`)
  return raw as Request
}

export class Compaction {
  // A compaction waiting for the turn now running, or about to: the records turn's.
  pending?: { instructions?: string }
  held = false // the staffer has had its records turn since the last compaction
  noted = false // the staffer has been told it nears the automatic point since the last compaction
  smallAt?: number // when a /compact was last refused for a small context
  recording?: string // the request whose records turn, with no compaction after it, is running

  constructor(private d: Deps) {}

  // Compact, and start over once it stands: the plugin does not hear its own compaction as an event.
  private run(instructions?: string): Promise<void> {
    return this.d.compact(instructions).then(done => {
      if (done) this.compacted()
    })
  }

  private hold(why: string, instructions?: string) {
    this.held = true
    this.pending = { instructions }
    this.d.later(() => void this.d.prompt(recordsPrompt(why)))
  }

  // A /compact typed into the session: why to skip it, or undefined to let it run.
  async manual(instructions?: string): Promise<string | undefined> {
    if (this.pending !== undefined) {
      this.pending = undefined // asked for again while the records turn runs: it goes ahead now
      return undefined
    }
    if (!(await this.d.isStaffer())) return undefined
    const tokens = await this.d.tokens()
    const now = this.d.now()
    if ((tokens ?? 0) < SMALL && (this.smallAt === undefined || now - this.smallAt > REPEAT_MS)) {
      this.smallAt = now
      return smallSkip(tokens)
    }
    if (this.held) return undefined
    this.hold('/compact was typed into it', instructions)
    return HELD
  }

  // A compaction stood: everything starts over.
  compacted() {
    this.pending = undefined
    this.held = false
    this.noted = false
    this.smallAt = undefined
  }

  // A turn of the main conversation ended.
  async turnEnded(aborted: boolean): Promise<void> {
    if (this.recording !== undefined) {
      const id = this.recording
      this.recording = undefined
      await this.d.answer(aborted ? answer(id, 'skipped', 'the records turn was interrupted') : answer(id, 'recorded'))
      return // claudestra stops the session now, so nothing else is started
    }
    if (this.pending !== undefined) {
      const { instructions } = this.pending
      this.pending = undefined
      if (!aborted) this.d.later(() => void this.run(instructions).catch(() => {}))
      return
    }
    if (this.noted) return
    const tokens = await this.d.tokens()
    if (tokens === undefined) return
    const point = await this.d.autoPoint()
    if (point === undefined || tokens < NEAR * point || !(await this.d.isStaffer())) return
    this.noted = true
    await this.d.note(nearNote(tokens, point))
  }

  // `claudestra session compact` asked, through its request file.
  async requested(r: Request): Promise<Answer> {
    if (!r.compact) {
      this.recording = r.id
      this.d.later(() => void this.d.prompt(stopPrompt(r.by)))
      return answer(r.id, 'recording')
    }
    const tokens = await this.d.tokens()
    if (!r.force && (tokens ?? 0) < SMALL)
      return answer(r.id, 'skipped', `the conversation ${holds(tokens)}; --force compacts it anyway`)
    if (r.records && !this.held && (await this.d.isStaffer())) {
      this.hold(`claudestra session compact asked for it${r.by ? `, from ${r.by}` : ''}`, r.instructions)
      return answer(r.id, 'compacting')
    }
    // Between turns it compacts at once; while a turn runs, as soon as the turn ends.
    this.d.later(() => void this.run(r.instructions).catch(() => (this.pending = { instructions: r.instructions })))
    return answer(r.id, 'compacting')
  }
}
