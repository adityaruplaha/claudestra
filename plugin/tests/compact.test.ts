// The compaction logic against stand-ins for the engine: a typed /compact waits for a records turn, a small
// context is refused once, the plugin never compacts on its own, an automatic compaction is never held but noted
// ahead of time, and a request from `claudestra session compact` is answered.
import { expect, test } from 'claude-code/testing'
import { type Answer, Compaction, type Deps, HELD, NEAR, read, REPEAT_MS, type Request, SMALL } from '../hooks/compact'
import { PROTOCOL } from '../hooks/protocol'

function standIns(o: { tokens?: number; point?: number; staffer?: boolean; busy?: boolean } = {}) {
  const s = {
    tokens: o.tokens as number | undefined,
    point: o.point,
    staffer: o.staffer ?? true,
    busy: o.busy ?? false,
    now: 0,
    prompts: [] as string[],
    notes: [] as string[],
    compacted: [] as (string | undefined)[],
    answers: [] as Answer[],
  }
  const d: Deps = {
    tokens: async () => s.tokens,
    autoPoint: async () => s.point,
    isStaffer: async () => s.staffer,
    prompt: async text => void s.prompts.push(text),
    note: async text => void s.notes.push(text),
    compact: async instructions => {
      if (s.busy) throw new Error('a turn is running')
      s.compacted.push(instructions)
      return true
    },
    answer: async a => void s.answers.push(a),
    later: fn => fn(),
    now: () => s.now,
  }
  return { s, d }
}

// A request as claudestra writes one: every field, with what a test says of it.
const request = (said: Partial<Request> & { id: string }): Request => ({
  protocol: PROTOCOL,
  instructions: '',
  records: false,
  force: false,
  by: 'the user, at a terminal',
  compact: true,
  ...said,
})

const settle = async () => {
  for (let i = 0; i < 5; i++) await Promise.resolve() // what the stand-ins left running
}

test('a typed /compact waits for a turn that brings the records up to date, then compacts', async () => {
  const { s, d } = standIns({ tokens: 200_000 })
  const c = new Compaction(d)
  expect(await c.manual('keep the plan')).toBe(HELD)
  expect(s.prompts).toHaveLength(1)
  expect(s.prompts[0]).toContain('open items')
  expect(s.prompts[0]).toContain('state file if you have one')
  await c.turnEnded(false)
  await settle()
  expect(s.compacted).toEqual(['keep the plan'])
  // Once it stands, everything starts over: the next /compact waits for its own records turn.
  expect(await c.manual()).toBe(HELD)
})

test('a /compact typed again while the records turn runs goes ahead', async () => {
  const { d } = standIns({ tokens: 200_000 })
  const c = new Compaction(d)
  await c.manual()
  expect(await c.manual()).toBeUndefined()
})

test('an interrupted records turn does not compact', async () => {
  const { s, d } = standIns({ tokens: 200_000 })
  const c = new Compaction(d)
  await c.manual()
  await c.turnEnded(true)
  await settle()
  expect(s.compacted).toEqual([])
})

test('a /compact under the small threshold is refused once, and goes through when typed again soon', async () => {
  const { s, d } = standIns({ tokens: SMALL - 1 })
  const c = new Compaction(d)
  expect(await c.manual()).toContain('Type /compact again')
  s.now = REPEAT_MS - 1
  expect(await c.manual()).toBe(HELD)
  c.compacted()
  s.now = 10 * REPEAT_MS
  expect(await c.manual()).toContain('Type /compact again')
})

test('a session not on the staff compacts as typed', async () => {
  const { s, d } = standIns({ tokens: 1000, staffer: false })
  const c = new Compaction(d)
  expect(await c.manual()).toBeUndefined()
  expect(s.prompts).toEqual([])
})

test('however large its context, a staffer is never compacted by the plugin on its own', async () => {
  const { s, d } = standIns({ tokens: 900_000 })
  const c = new Compaction(d)
  await c.turnEnded(false)
  await c.turnEnded(false)
  await settle()
  expect(s.prompts).toEqual([])
  expect(s.compacted).toEqual([])
})

test('near the automatic point the staffer is told once, and told again after the next compaction', async () => {
  const { s, d } = standIns({ tokens: 0, point: 400_000 })
  const c = new Compaction(d)
  s.tokens = NEAR * 400_000 - 1
  await c.turnEnded(false)
  expect(s.notes).toEqual([])
  s.tokens = NEAR * 400_000
  await c.turnEnded(false)
  await c.turnEnded(false)
  expect(s.notes).toHaveLength(1)
  expect(s.notes[0]).toContain('compacted automatically at about 400K')
  c.compacted()
  await c.turnEnded(false)
  expect(s.notes).toHaveLength(2)
})

test("claudestra's request is refused for a small context unless forced", async () => {
  const { s, d } = standIns({ tokens: 40_000 })
  const c = new Compaction(d)
  const a = await c.requested(request({ id: 'r1', records: true }))
  expect(a.outcome).toBe('skipped')
  expect(a.reason).toContain('40K')
  expect((await c.requested(request({ id: 'r2', force: true }))).outcome).toBe('compacting')
  expect(s.compacted).toEqual([''])
})

test("claudestra's request has the records brought up to date first, when it asks", async () => {
  const { s, d } = standIns({ tokens: 200_000 })
  const c = new Compaction(d)
  expect(await c.requested(request({ id: 'r1', records: true, instructions: 'x', by: 'its manager' }))).toEqual({
    protocol: PROTOCOL,
    id: 'r1',
    outcome: 'compacting',
  })
  expect(s.prompts[0]).toContain('from its manager')
  await c.turnEnded(false)
  await settle()
  expect(s.compacted).toEqual(['x'])
})

test("claudestra's request on a busy session compacts when the turn ends", async () => {
  const { s, d } = standIns({ tokens: 200_000, busy: true })
  const c = new Compaction(d)
  await c.requested(request({ id: 'r1', instructions: 'y' }))
  await settle()
  expect(s.compacted).toEqual([])
  s.busy = false
  await c.turnEnded(false)
  await settle()
  expect(s.compacted).toEqual(['y'])
})

test('a compaction the plugin makes starts everything over, since it does not hear its own as an event', async () => {
  const { s, d } = standIns({ tokens: 310_000 })
  const c = new Compaction(d)
  expect(await c.manual()).toBe(HELD) // the records turn
  await c.turnEnded(false) // which ends: compacted
  await settle()
  expect(s.compacted).toHaveLength(1)
  expect(c.held).toBe(false)
  expect(await c.manual()).toBe(HELD) // a /compact typed later waits for a records turn again
  expect(s.prompts).toHaveLength(2)
})

test('just after a compaction, the context is not known, and the refusal says so', async () => {
  const { d } = standIns({ tokens: undefined })
  expect(await new Compaction(d).manual()).toContain('nothing sent since it was last compacted')
})

test("a request for the records turn alone is answered again when the turn ends", async () => {
  const { s, d } = standIns({ tokens: 40_000 })
  const c = new Compaction(d)
  expect(await c.requested(request({ id: 'r1', records: true, compact: false, by: 'its manager' }))).toEqual({
    protocol: PROTOCOL,
    id: 'r1',
    outcome: 'recording',
  })
  expect(s.prompts[0]).toContain('stopped, by its manager')
  expect(s.prompts[0]).toContain('open items')
  await c.turnEnded(false)
  await settle()
  expect(s.answers).toEqual([{ protocol: PROTOCOL, id: 'r1', outcome: 'recorded' }])
  expect(s.compacted).toEqual([])
})

test("an interrupted records turn before a stop is reported, not taken as done", async () => {
  const { s, d } = standIns({ tokens: 400_000 })
  const c = new Compaction(d)
  await c.requested(request({ id: 'r1', compact: false }))
  await c.turnEnded(true)
  expect(s.answers).toEqual([{ protocol: PROTOCOL, id: 'r1', outcome: 'skipped', reason: 'the records turn was interrupted' }])
  expect(s.prompts).toHaveLength(1) // and no compaction's records turn follows
})

test("a request file is taken as a request only when it is one of the plugin's protocol", () => {
  const asked = request({ id: 'r1', records: true })
  expect(read(JSON.stringify(asked))).toEqual(asked)
  expect(read(JSON.stringify(asked).slice(0, 20))).toBeUndefined() // half written
  expect(read(JSON.stringify({ records: true }))).toBeUndefined() // names no request
  // Another protocol's, or with a field this one does not write so: answered, and not acted on.
  expect(read(JSON.stringify({ ...asked, protocol: PROTOCOL + 1 }))).toMatchObject({ id: 'r1', outcome: 'skipped' })
  expect(read(JSON.stringify({ id: 'r1', records: true }))).toMatchObject({ id: 'r1', outcome: 'skipped' })
  expect(read(JSON.stringify({ ...asked, force: 'yes' }))).toMatchObject({
    outcome: 'skipped',
    reason: expect.stringContaining('force'),
  })
})
