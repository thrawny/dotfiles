import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Pass } from '../types'

// Each pass is one short `moto watch`, which hands over what changed since the last.
const POLL_MS = 3000
// A pass that outlives RUN_TIMEOUT_MS is cut. After STALE_MS without a finished
// pass, the next hook that fires restarts the timer and ignores a stuck pass.
const RUN_TIMEOUT_MS = 15_000
const STALE_MS = 60_000
const TAG = '[moto watch]'
const PANE = 'open-questions'
const WATCHING = {
  id: 'moto-watch:watching',
  scope: 'session',
  text: [
    'The moto-watch mod runs `moto watch` every 3 seconds for this session, so never run it yourself:',
    'a pass hands its news over once. When a worker needs you, a prompt starting with',
    `${TAG} arrives after your turn, with one line per worker. Notes from scheduled jobs`,
    'arrive in the same prompt, each starting with [job].',
  ].join(' '),
} as const

const lines = atom({ plugin: 'moto-watch', key: 'lines' } as const, [] as readonly string[])
const notes = atom({ plugin: 'moto-watch', key: 'notes' } as const, [] as readonly string[])
const questions = atom({ plugin: 'moto-watch', key: 'questions' } as const, '')

// Turns under way. News waits for the last to end, then arrives as one prompt.
const turns = new Set<string>()
let isPolling = false
let pollStartedAt = 0
let pollId = 0
let lastPassAt = 0
let isFork = true
let questionsPath = ''
// -1 until the first look. Each session start resets it, because the
// questions atom starts empty while the module and the file's mtime stay.
let questionsMtime = -1
// The module outlives /clear and a resume, which end a session without a
// `session.start` after, so the timer must survive their `session.end`.
let pollTimer: { cancel: () => void } | undefined
let background: string | undefined

const countOpen = (text: string) => text.match(/^## /gm)?.length ?? 0
const paneTitle = (open: number) => `Open questions · ${open}`

function questionsSection(path: string) {
  return {
    id: 'moto-watch:questions',
    scope: 'session',
    text: [
      `Questions waiting on the user live in ${path}, which a pane beside this chat shows.`,
      'Keep it with Write and Edit. Each question is a `## <n> - <title>` heading with free Markdown below it.',
      'Number a new question one above the highest number in the file, or 1 when it is empty.',
      'Copy in only the worker questions you cannot answer yourself, and pass the answer on with `moto tell`.',
      'The user answers as "<n> - <answer>". Act on the answer, then delete that section.',
    ].join(' '),
  } as const
}

async function stateHome($: EngineInterface) {
  return (await $.env.get('XDG_STATE_HOME')) || `${await $.env.get('HOME')}/.local/state`
}

// The terminal's own background, so the pane body matches the chat beside it.
async function themeBackground($: EngineInterface) {
  try {
    const theme = JSON.parse(await $.fs.read(`${await $.env.get('HOME')}/.config/dotfiles/theme.json`))
    return typeof theme?.terminal?.background === 'string' ? theme.terminal.background : undefined
  } catch {
    return undefined
  }
}

async function refreshQuestions($: EngineInterface) {
  const mtime = await $.fs.stat(questionsPath).then(
    stat => stat.mtimeMs,
    () => 0,
  )
  if (mtime === questionsMtime) {
    return
  }
  questionsMtime = mtime
  const text = mtime === 0 ? '' : await $.fs.read(questionsPath)
  await update($, questions, () => text)
  const open = countOpen(text)
  if (open === 0) {
    await $.ui.close({ id: PANE })
    return
  }
  await $.ui.open({ id: PANE, title: paneTitle(open) })
}

// The pass that found them already marked them seen, so a refused prompt puts
// them back for the next pass to deliver. Not awaited: a submit from the
// turn.complete hook waits for that turn to end.
async function deliver($: EngineInterface) {
  if (turns.size > 0) {
    return
  }
  let held: readonly string[] = []
  let left: readonly string[] = []
  await update($, lines, now => ((held = now), []))
  await update($, notes, now => ((left = now), []))
  if (held.length === 0 && left.length === 0) {
    return
  }
  const parts = held.length > 0 ? [[TAG, ...held].join('\n'), ...left] : left
  const putBack = async (why: string) => {
    $.ui.status(`moto watch: prompt refused (${why}), retrying`)
    await update($, lines, now => [...held, ...now])
    await update($, notes, now => [...left, ...now])
  }
  void $.prompt.submit({ text: parts.join('\n\n') }).then(
    result => (result.drop === undefined ? undefined : putBack(result.drop)),
    error => putBack(error instanceof Error ? error.message : String(error)),
  )
}

// A transcript file is named after its session.
async function sessionId($: EngineInterface) {
  const { transcriptPath } = await $.session.info()
  return transcriptPath.split('/').pop()?.replace(/\.jsonl$/, '') ?? ''
}

async function poll($: EngineInterface) {
  const startedAt = await $.clock.now()
  if (isPolling && startedAt - pollStartedAt < STALE_MS) {
    return
  }
  isPolling = true
  pollStartedAt = startedAt
  const mine = ++pollId
  try {
    await refreshQuestions($).catch(error => {
      $.ui.status(error instanceof Error ? error.message : String(error))
    })
    const session = await sessionId($)
    const { exitCode, stdout, stderr } = await $.process.run(
      ['moto', 'watch', ...(session ? ['--session', session] : [])],
      { timeoutMs: RUN_TIMEOUT_MS },
    )
    if (exitCode !== 0) {
      $.ui.status(stderr.trim().split('\n')[0] || `moto watch exited ${exitCode}`)
      return
    }
    const pass = JSON.parse(stdout) as Pass
    if (pass.other_driver !== undefined) {
      $.ui.status(`not the driver: session ${pass.other_driver} is`)
      return
    }
    $.ui.status(`watching ${pass.watching}`)
    // A line held for a task closed since is no longer news.
    const tracked = new Set(pass.tasks)
    await update($, lines, before =>
      [...before, ...pass.lines].filter(line => tracked.has(line.split(/[\s:]/, 1)[0] ?? '')),
    )
    const note = pass.notes
    if (note !== null) {
      await update($, notes, before => [...before, note])
    }
    await deliver($)
  } catch (error) {
    $.ui.status(`moto watch failed: ${error instanceof Error ? error.message : String(error)}`)
  } finally {
    // A pass that was ignored as stuck must not free its successor's flag.
    if (pollId === mine) {
      isPolling = false
      lastPassAt = await $.clock.now()
    }
  }
}

function startTimer($: EngineInterface) {
  pollTimer?.cancel()
  pollTimer = isFork ? undefined : $.clock.every(POLL_MS, () => void poll($))
}

// Any hook that still fires revives a timer that died, or one whose passes stopped.
async function ensureTimer($: EngineInterface) {
  if (isFork || (pollTimer !== undefined && (await $.clock.now()) - lastPassAt < STALE_MS)) {
    return
  }
  startTimer($)
  lastPassAt = await $.clock.now()
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const result = await next(e)
    questionsPath = `${await stateHome($)}/moto/questions.md`
    background = await themeBackground($)
    questionsMtime = -1
    isPolling = false
    pollId += 1
    lastPassAt = await $.clock.now()
    // A fork of the driver owns no task; moto refuses to watch from one.
    isFork = (await $.env.get('MOTO_FORK')) !== undefined
    startTimer($)
    if (!isFork) {
      void refreshQuestions($).catch(() => undefined)
    }
    return result
  })

  // Only `unload` stops polling for good. /clear and a resume end a session that
  // the module outlives, and a subagent or fork ending is none of this chat's.
  on('session.end', async ($, e, next) => {
    if (e.reason === 'unload') {
      pollTimer?.cancel()
      pollTimer = undefined
    }
    return next(e)
  })

  on('prompt.compose', async ($, e, next) => {
    await ensureTimer($)
    const { sections } = await next(e)
    return { sections: [...sections, WATCHING, questionsSection(questionsPath)] }
  })

  on('turn.start', async ($, e, next) => {
    turns.add(e.turnId)
    await ensureTimer($)
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    const result = await next(e)
    turns.delete(e.turnId)
    await ensureTimer($)
    // A fresh pass first, so a task the turn closed drops its held lines.
    await poll($)
    await deliver($)
    return result
  })

  // Read only: the user answers in the chat, and the driver edits the file.
  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Markdown } = $.ui.resolve(e)
    const text = await read($, questions)
    return (
      <Box flexDirection="column" backgroundColor={background} minHeight={e.props.scroll.bodyRows} paddingX={1}>
        <Markdown key="questions" text={text} />
      </Box>
    )
  })
}
