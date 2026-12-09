// What one `moto watch` prints.
export type Pass = {
  watching: number
  lines: string[]
  notes: string | null
  // Every task moto tracks.
  tasks: string[]
  // Set, with nothing else found, when the calling session is not the driver: the driver's session id.
  other_driver?: string
}

declare module 'claude-code' {
  interface PluginState {
    // What passes found while a turn ran, held for the turn's end: worker lines and job notes.
    // questions: the text of questions.md, which the pane draws.
    'moto-watch': { lines: readonly string[]; notes: readonly string[]; questions: string }
  }
}
