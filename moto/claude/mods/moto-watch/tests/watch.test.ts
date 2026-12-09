import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

import type { Pass } from '../types'

type World = { runs: number; prompts: string[]; status: (string | undefined)[]; refusals: number }

// Answers every event the mod raises beneath it: each moto pass hands out the next
// of `passes`, then quiet ones. The first `refusals` prompts are dropped.
function world(on: On, passes: Pass[], env: Record<string, string> = {}, hangs = 0, refusals = 0): World {
  const seen: World = { runs: 0, prompts: [], status: [], refusals }
  mock.env(on, env)
  on('session.info', () => ({ value: { transcriptPath: '/projects/moto/s1.jsonl' } }))
  on('session.start', ($, e) => ({ cwd: e.cwd }))
  on('session.end', ($, e) => ({ sessionId: e.sessionId }))
  on('turn.start', ($, e) => ({ turnId: e.turnId }))
  on('turn.complete', ($, e) => ({ text: e.answer }))
  on('ui.status', ($, e) => {
    seen.status.push(e.text)
    return { value: undefined }
  })
  on('process.run', () => {
    seen.runs += 1
    if (seen.runs <= hangs) {
      return new Promise<never>(() => undefined)
    }
    const pass = passes.shift() ?? { watching: 1, lines: [], notes: null, tasks: ['abc-1', 'abc-2'] }
    const stdout = JSON.stringify(pass)
    return {
      value: { exitCode: 0, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false },
    }
  })
  on('prompt.submit', ($, e) => {
    if (seen.refusals > 0) {
      seen.refusals -= 1
      return { drop: 'a Stop stands' }
    }
    seen.prompts.push(e.text)
    return { text: e.text }
  })
  return seen
}

const NEWS: Pass = { watching: 2, lines: ['abc-1 question: which?'], notes: null, tasks: ['abc-1', 'abc-2'] }
const MORE: Pass = {
  watching: 2,
  lines: ['abc-2: pane closed'],
  notes: '[job] Review widgets#7.',
  tasks: ['abc-1', 'abc-2'],
}

test('news reaches an idle driver as one tagged prompt', async ($, on) => {
  const clock = mock.clock(on)
  const seen = world(on, [NEWS])
  await $.session.start({ cwd: '/moto', surface: 'terminal', isInteractive: true })
  await clock.advance(3000)
  expect(seen.prompts).toEqual(['[moto watch]\nabc-1 question: which?'])
  expect(seen.status).toEqual(['watching 2'])
  await clock.advance(3000)
  expect(seen.prompts.length).toBe(1)
})

test('news and job notes found during a turn wait for its end', async ($, on) => {
  const clock = mock.clock(on)
  const seen = world(on, [NEWS, MORE])
  await $.session.start({ cwd: '/moto', surface: 'terminal', isInteractive: true })
  await $.turn.start({ text: 'hi', turnId: 't1' })
  await clock.advance(6000)
  expect(seen.runs).toBe(2)
  expect(seen.prompts).toEqual([])
  await $.turn.complete({
    answer: '',
    durationMs: 1,
    isAborted: false,
    turnId: 't1',
    reason: 'answer',
  })
  expect(seen.prompts).toEqual([
    '[moto watch]\nabc-1 question: which?\nabc-2: pane closed\n\n[job] Review widgets#7.',
  ])
})

test('a fork of the driver never polls', async ($, on) => {
  const clock = mock.clock(on)
  const seen = world(on, [NEWS], { MOTO_FORK: '1' })
  await $.session.start({ cwd: '/moto', surface: 'terminal', isInteractive: true })
  await clock.advance(9000)
  expect(seen.runs).toBe(0)
})

test('lines held for a task closed during the turn are dropped', async ($, on) => {
  const clock = mock.clock(on)
  const closed: Pass = { watching: 1, lines: [], notes: null, tasks: ['abc-2'] }
  const seen = world(on, [NEWS, closed, closed])
  await $.session.start({ cwd: '/moto', surface: 'terminal', isInteractive: true })
  await $.turn.start({ text: 'hi', turnId: 't1' })
  await clock.advance(3000)
  await $.turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId: 't1', reason: 'answer' })
  expect(seen.prompts).toEqual([])
})

const END = { sessionId: 'other', resume: { id: 'other' } } as const

test('a session end that is not an exit keeps polling', async ($, on) => {
  const clock = mock.clock(on)
  const seen = world(on, [])
  await $.session.start({ cwd: '/moto', surface: 'terminal', isInteractive: true })
  await clock.advance(3000)
  expect(seen.runs).toBe(1)
  for (const reason of ['clear', 'resume', 'other'] as const) {
    await $.session.end({ ...END, reason })
  }
  await clock.advance(6000)
  expect(seen.runs).toBe(3)
})

test('unloading the mod stops polling', async ($, on) => {
  const clock = mock.clock(on)
  const seen = world(on, [])
  await $.session.start({ cwd: '/moto', surface: 'terminal', isInteractive: true })
  await $.session.end({ ...END, reason: 'unload' })
  await clock.advance(9000)
  expect(seen.runs).toBe(0)
})

test('a hung moto watch does not stop later passes', async ($, on) => {
  const clock = mock.clock(on)
  const seen = world(on, [NEWS], {}, 1)
  await $.session.start({ cwd: '/moto', surface: 'terminal', isInteractive: true })
  await clock.advance(30_000)
  expect(seen.runs).toBe(1)
  await clock.advance(40_000)
  expect(seen.runs).toBeGreaterThan(1)
  expect(seen.prompts).toEqual(['[moto watch]\nabc-1 question: which?'])
})

test('a stopped timer comes back at the next turn', async ($, on) => {
  const clock = mock.clock(on)
  const seen = world(on, [])
  await $.session.start({ cwd: '/moto', surface: 'terminal', isInteractive: true })
  await $.session.end({ ...END, reason: 'unload' })
  await clock.advance(70_000)
  expect(seen.runs).toBe(0)
  await $.turn.start({ text: 'hi', turnId: 't1' })
  await clock.advance(3000)
  expect(seen.runs).toBe(1)
})

test('news a refused prompt carried reaches the driver with the next pass', async ($, on) => {
  const clock = mock.clock(on)
  const seen = world(on, [NEWS, MORE], {}, 0, 1)
  await $.session.start({ cwd: '/moto', surface: 'terminal', isInteractive: true })
  await clock.advance(3000)
  expect(seen.prompts).toEqual([])
  await clock.advance(3000)
  expect(seen.prompts).toEqual([
    '[moto watch]\nabc-1 question: which?\nabc-2: pane closed\n\n[job] Review widgets#7.',
  ])
})
