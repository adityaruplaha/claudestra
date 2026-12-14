// The plugin as the engine loads it: its tools are registered when a session starts, and a call of one is
// answered by the plugin, which refuses until it has found the claudestra it pins.
import { expect, test } from 'claude-code/testing'
import { TOOLS } from '../hooks/tools'

test("a session's start registers every tool, and a call before claudestra is found is refused", async ($, on) => {
  const registered: { name: string; isDeferred?: boolean }[] = []
  on('tool.register', (_, e) => {
    registered.push(e)
    return { value: { tool: `mcp__claudestra__${e.name}` } }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('tool.run', () => ({ result: 'the engine ran it' }))

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  expect(registered.map(t => t.name).sort()).toEqual(TOOLS.map(t => t.name).sort())
  expect(registered.filter(t => t.isDeferred === false)).toHaveLength(TOOLS.filter(t => t.deferred === false).length)

  // The engine's types name the tools of the session that wrote them, so a call by any other name is cast.
  const run = (tool: string) => $.tool.run({ tool, tool_use_id: tool } as Parameters<typeof $.tool.run>[0])
  expect(await run('mcp__claudestra__whoami')).toEqual({ deny: expect.stringContaining('is not installed') })
  // A tool of anyone else's is not the plugin's to answer.
  expect(await run('Bash')).toEqual({ result: 'the engine ran it' })
})
