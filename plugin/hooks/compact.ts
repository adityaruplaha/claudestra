// What the plugin does about compaction, so that a staffer's records are current when its conversation is
// compacted and a busy staffer's context stays small (docs/architecture.md §6.8). For a staffer:
// - a /compact typed into it waits for one turn, in which it brings its open items and its state file, if it
//   has one, up to date; the plugin compacts it as soon as that turn ends;
// - a /compact under SMALL tokens is refused once, since compacting that early saves little and pays to
//   cache the context again; typed again within REPEAT_MS it goes ahead;
// - past `compactAt` tokens, the plugin compacts it itself, records first;
// - an automatic compaction is never held, since the plugin cannot tell one that can wait from one that
//   cannot; instead the staffer is told once, at NEAR of the automatic point, to bring its records up to date.
// `claudestra session compact` asks for a compaction through a request file, which `requested` answers.
// `claudestra staff rotate` asks the same way for the records turn alone, with `compact: false`, and stops
// the session once the plugin reports that the turn has ended.

export const SMALL = 100_000
export const NEAR = 0.9
export const REPEAT_MS = 120_000

const k = (tokens: number) => `${Math.round(tokens / 1000)}K`

const RECORDS =
  "your project's open items, or those you hold (`claudestra open-items`), and your state file if you have one"

export const recordsPrompt = (why: string) =>
  `claudestra: before this conversation is compacted (${why}), bring your records up to date: ${RECORDS}. ` +
  'Change only what is out of date, do nothing else, and end your turn; claudestra compacts the conversation as soon as it ends.'

export const rotatePrompt = (by?: string) =>
  `claudestra: you are being rotated${by ? `, by ${by}` : ''}: this session stops when this turn ends, and a new one ` +
  `takes your place, starting from your staff file and the brief it is given. Bring your records up to date: ${RECORDS}. ` +
  'Change only what is out of date, do nothing else, and end your turn.'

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

export type Request = {
  id: string
  instructions?: string
  records?: boolean
  force?: boolean
  by?: string
  compact?: boolean // false: the records turn alone, which claudestra stops the session after
}
export type Answer = { id: string; outcome: 'compacting' | 'skipped' | 'recording' | 'recorded'; reason?: string }

export class Compaction {
  // A compaction waiting for the turn now running, or about to: the records turn, or a busy session's.
  pending?: { instructions?: string }
  held = false // the staffer has had its records turn since the last compaction
  noted = false // the staffer has been told it nears the automatic point since the last compaction
  smallAt?: number // when a /compact was last refused for a small context
  recording?: string // the request whose records turn, with no compaction after it, is running

  constructor(
    private d: Deps,
    public compactAt: number, // set again from `compact-at` once claudestra is found
  ) {}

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
      await this.d.answer(
        aborted ? { id, outcome: 'skipped', reason: 'the records turn was interrupted' } : { id, outcome: 'recorded' },
      )
      return // claudestra stops the session now, so nothing else is started
    }
    if (this.pending !== undefined) {
      const { instructions } = this.pending
      this.pending = undefined
      if (!aborted) this.d.later(() => void this.run(instructions).catch(() => {}))
      return
    }
    const tokens = await this.d.tokens()
    if (tokens === undefined) return
    if (this.compactAt > 0 && tokens >= this.compactAt && !this.held && (await this.d.isStaffer())) {
      this.hold(`it holds about ${k(tokens)} tokens, past the ${k(this.compactAt)} at which claudestra compacts a staffer`)
      return
    }
    if (this.noted) return
    const point = await this.d.autoPoint()
    if (point === undefined || tokens < NEAR * point || !(await this.d.isStaffer())) return
    this.noted = true
    await this.d.note(nearNote(tokens, point))
  }

  // `claudestra session compact` asked, through its request file.
  async requested(r: Request): Promise<Answer> {
    if (r.compact === false) {
      this.recording = r.id
      this.d.later(() => void this.d.prompt(rotatePrompt(r.by)))
      return { id: r.id, outcome: 'recording' }
    }
    const tokens = await this.d.tokens()
    if (!r.force && (tokens ?? 0) < SMALL)
      return { id: r.id, outcome: 'skipped', reason: `the conversation ${holds(tokens)}; --force compacts it anyway` }
    if (r.records && !this.held && (await this.d.isStaffer())) {
      this.hold(`claudestra session compact asked for it${r.by ? `, from ${r.by}` : ''}`, r.instructions)
      return { id: r.id, outcome: 'compacting' }
    }
    // Between turns it compacts at once; while a turn runs, as soon as the turn ends.
    this.d.later(() => void this.run(r.instructions).catch(() => (this.pending = { instructions: r.instructions })))
    return { id: r.id, outcome: 'compacting' }
  }
}
