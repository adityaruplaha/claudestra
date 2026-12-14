// The messages of the channel through which claudestra asks a session's plugin for a compaction or a records turn,
// as src/claudestra/ops/compact.py defines them: three files for each session in `compact/` in claudestra's state
// folder. Written by `uv run python plugin/generate.py` and never by hand; a test fails when it is not what that writes.

// The protocol these messages are of; the plugin takes only requests that carry its own.
export const PROTOCOL = 1

// Written by the plugin when its session starts: the session's process, and the plugin's version.
export type Marker = {
  protocol: number
  pid: number
  version: string
}

// Written by claudestra: compact the session, after a turn in which it brings its records up to date (`records`) and however little its context holds (`force`); or with `compact` false, give that turn alone.
export type Request = {
  protocol: number
  id: string
  instructions: string
  records: boolean
  force: boolean
  by: string
  compact: boolean
}
// What each field of a request must be, for the plugin to check what it reads.
export const REQUEST_FIELDS: Record<string, string> = { protocol: 'number', id: 'string', instructions: 'string', records: 'boolean', force: 'boolean', by: 'string', compact: 'boolean' }

// Written by the plugin, under the request's id: what it is doing about it, and why where it is not.
export type Answer = {
  protocol: number
  id: string
  outcome: 'compacting' | 'skipped' | 'recording' | 'recorded'
  reason?: string
}
