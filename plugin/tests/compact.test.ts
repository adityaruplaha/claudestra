// The compaction logic against stand-ins for the engine: a typed /compact waits for a records turn, a small
// context is refused once, a busy staffer is compacted past its threshold, an automatic compaction is never
// held but noted ahead of time, and a request from `claudestra session compact` is answered.
import { expect, test } from 'claude-code/testing'
import { type Answer, Compaction, type Deps, HELD, NEAR, REPEAT_MS, SMALL } from '../hooks/compact'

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

const settle = async () => {
  for (let i = 0; i < 5; i++) await Promise.resolve() // what the stand-ins left running
}

test('a typed /compact waits for a turn that brings the records up to date, then compacts', async () => {
  const { s, d } = standIns({ tokens: 200_000 })
  const c = new Compaction(d, 300_000)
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
  const c = new Compaction(d, 300_000)
  await c.manual()
  expect(await c.manual()).toBeUndefined()
})

test('an interrupted records turn does not compact', async () => {
  const { s, d } = standIns({ tokens: 200_000 })
  const c = new Compaction(d, 300_000)
  await c.manual()
  await c.turnEnded(true)
  await settle()
  expect(s.compacted).toEqual([])
})

test('a /compact under the small threshold is refused once, and goes through when typed again soon', async () => {
  const { s, d } = standIns({ tokens: SMALL - 1 })
  const c = new Compaction(d, 300_000)
  expect(await c.manual()).toContain('Type /compact again')
  s.now = REPEAT_MS - 1
  expect(await c.manual()).toBe(HELD)
  c.compacted()
  s.now = 10 * REPEAT_MS
  expect(await c.manual()).toContain('Type /compact again')
})

test('a session not on the staff compacts as typed', async () => {
  const { s, d } = standIns({ tokens: 1000, staffer: false })
  const c = new Compaction(d, 300_000)
  expect(await c.manual()).toBeUndefined()
  expect(s.prompts).toEqual([])
})

test('past its threshold a staffer brings its records up to date and is compacted, once', async () => {
  const { s, d } = standIns({ tokens: 310_000 })
  const c = new Compaction(d, 300_000)
  await c.turnEnded(false)
  expect(s.prompts).toHaveLength(1)
  expect(s.prompts[0]).toContain('310K')
  s.tokens = undefined // nothing sent since the compaction
  await c.turnEnded(false) // the records turn
  await settle()
  expect(s.compacted).toEqual([undefined])
  s.tokens = 80_000
  await c.turnEnded(false)
  expect(s.prompts).toHaveLength(1)
})

test('with the threshold off, nothing is compacted however large the context', async () => {
  const { s, d } = standIns({ tokens: 900_000 })
  await new Compaction(d, 0).turnEnded(false)
  expect(s.prompts).toEqual([])
})

test('near the automatic point the staffer is told once, and told again after the next compaction', async () => {
  const { s, d } = standIns({ tokens: 0, point: 400_000 })
  const c = new Compaction(d, 0)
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
  const c = new Compaction(d, 300_000)
  const a = await c.requested({ id: 'r1', records: true })
  expect(a.outcome).toBe('skipped')
  expect(a.reason).toContain('40K')
  expect((await c.requested({ id: 'r2', force: true })).outcome).toBe('compacting')
  expect(s.compacted).toEqual([undefined])
})

test("claudestra's request has the records brought up to date first, when it asks", async () => {
  const { s, d } = standIns({ tokens: 200_000 })
  const c = new Compaction(d, 300_000)
  expect(await c.requested({ id: 'r1', records: true, instructions: 'x', by: 'its manager' })).toEqual({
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
  const c = new Compaction(d, 300_000)
  await c.requested({ id: 'r1', instructions: 'y' })
  await settle()
  expect(s.compacted).toEqual([])
  s.busy = false
  await c.turnEnded(false)
  await settle()
  expect(s.compacted).toEqual(['y'])
})

test('a compaction the plugin makes starts everything over, since it does not hear its own as an event', async () => {
  const { s, d } = standIns({ tokens: 310_000 })
  const c = new Compaction(d, 300_000)
  await c.turnEnded(false) // past the threshold: the records turn
  await c.turnEnded(false) // which ends: compacted
  await settle()
  expect(s.compacted).toHaveLength(1)
  expect(c.held).toBe(false)
  s.tokens = 320_000 // grown past it again
  await c.turnEnded(false)
  expect(s.prompts).toHaveLength(2)
})

test('just after a compaction, the context is not known, and the refusal says so', async () => {
  const { d } = standIns({ tokens: undefined })
  expect(await new Compaction(d, 300_000).manual()).toContain('nothing sent since it was last compacted')
})

test("a rotation's request has the records turn alone, and is answered again when the turn ends", async () => {
  const { s, d } = standIns({ tokens: 40_000 })
  const c = new Compaction(d, 300_000)
  expect(await c.requested({ id: 'r1', records: true, compact: false, by: 'its manager' })).toEqual({
    id: 'r1',
    outcome: 'recording',
  })
  expect(s.prompts[0]).toContain('rotated, by its manager')
  expect(s.prompts[0]).toContain('open items')
  await c.turnEnded(false)
  await settle()
  expect(s.answers).toEqual([{ id: 'r1', outcome: 'recorded' }])
  expect(s.compacted).toEqual([])
})

test("an interrupted records turn for a rotation is reported, not taken as done", async () => {
  const { s, d } = standIns({ tokens: 400_000 })
  const c = new Compaction(d, 300_000)
  await c.requested({ id: 'r1', compact: false })
  await c.turnEnded(true)
  expect(s.answers).toEqual([{ id: 'r1', outcome: 'skipped', reason: 'the records turn was interrupted' }])
  expect(s.prompts).toHaveLength(1) // past its threshold, but no compaction's records turn follows
})
