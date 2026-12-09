# The moto model

moto runs tasks for one user. A driver session hands each task to a worker session. This file is the model that moto's code, skills and briefs follow. Every rule elsewhere either follows from it or is mechanism.

## 1. Who decides

- The user decides new tasks, their flows, new tickets, merges, and when a task ends. The driver recommends a flow in one line.
- Otherwise the driver acts without asking only on bookkeeping that follows from clear evidence and can be undone. Examples: a ticket status, a label, closing a task whose PR merged, snoozing.
- A worker owns only the work in its brief.

## 2. Owners

Every task has exactly one owner at a time: the user, the driver, or the worker that started it.

- The driver owns a task only when it launched it with a flow from a configured list: `moto.driver_flows` in the work config, read with `work-config`. The default is every flow. A task a scheduled job starts is the driver's too. Every other task the driver launches is the user's from the start.
- A worker owns the tasks it starts.
- The user's first prompt in a task's pane makes the task the user's for good, also while the worker is mid-turn and the message waits in the queue.
- Messages from the driver, from a parent worker, and the commands moto types itself never take a task.

## 3. Reports

A report means "this task changed state, and its owner must act". The kinds are:

| Kind | Meaning |
|---|---|
| `done` | The deliverable is ready. Once per deliverable. |
| `question` | The worker needs an answer only the owner has. |
| `blocked` | The worker cannot go on. |
| `wrap` | The user ended the work. |
| `snooze` | The user parked the task until something happens. |

A revision in conversation with the user is not a report.

From a task it owns, the driver hears done, question, blocked, and one stall signal. The stall signal is a turn that ended with no report and no background work, or a worker waiting at an approval prompt.

From any other task, the driver hears only a report sent with `--to-driver`: a ticket request, or something the user asked to pass on. A task the user owns asks in its pane only. Its other reports stay on the task for `moto list`.

moto handles a wrap, a snooze and a closed pane itself, with no driver turn. A wrap closes the task, or snoozes it while its PR is open. A snooze report snoozes it, and a closed pane closes it.

## 4. Flows

Every task the driver launches has a flow. A flow sets what the worker may do without asking, and where it stops. The flow definitions live outside this repository. Research uses an "answer" flow, whose stop is the first answer. When the user names a flow, the worker runs it from where the work stands.

## 5. What ends a task

A task ends when its PR merged, the user wrapped it, or the user closed its pane. A `done` never ends a task.

## 6. Decisions made ahead of time

A scheduled job may start only what it names. Anything else it finds becomes a proposal for the user.

## 7. Changing moto

When something looks wrong, name the case first:

- (a) The code does not match the model. Fix the code.
- (b) The model is wrong or unclear. Change the model, which may delete rules.
- (c) A clear rule was ignored. Shorten the rule or move it. Never add a stronger copy.

The commit message names the case. Dates and incidents go in commit messages, never in rule text.

## Where the mechanism lives

moto adds nothing that Herdr already shows or does by itself.

- `moto --help`: commands, state files, and how the watch works.
- `skills/moto/SKILL.md`: the worker's side of each command.
- `moto doc-sizes`: warns when this file or another moto doc grows past its limit.
- `skills/moto-t3-driver/SKILL.md` and `skills/moto-t3/SKILL.md`: the same model in T3 Code, where T3's tools take the place of the moto CLI.

A change to this model updates both mechanisms, the moto code and the T3 skills, or its commit says why one needs no change.
