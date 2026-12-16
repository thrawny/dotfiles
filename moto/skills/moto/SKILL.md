---
name: moto
description: How a worker session runs moto. Load before any `moto` command, such as spawning a worker, reporting to the driver, or telling, listing or closing workers you started.
---

# moto for workers

A driver session started you with `moto spawn`. moto tracks each worker as a task and carries reports between workers and the driver. Who decides what, who owns a task, and what a report means are in [MODEL.md](../../MODEL.md). Read it once. This skill is only the worker's commands. The driver's commands, such as `snooze`, `settle` and `watch`, are not yours to run.

## Report

End a turn with `moto report done|question|blocked "<one line>"` when the task changed state and its owner must act. Put the PR URL in a `done` line. The report goes to the task's owner.

- `--to-driver` sends the report to the driver at once, whoever owns the task. It is the one way a task the user owns reaches the driver. Use it when the report asks the driver to act, such as creating a ticket, and when the user asks you to pass something on.
- `wrap` and `snooze` belong to the moto-wrap and moto-snooze skills. Use those skills, not a bare report. Once your turn ends, moto closes or snoozes the task itself.

## The user owns the task

A message without a `[driver]` or parent tag is the user typing, and it makes the task the user's for good. moto records this itself. A task the driver launched with a flow it does not own is the user's from the start, and its brief says so. While the user owns the task:

- Answer and ask in the pane. Send no `question` or `blocked` report.
- A `done` stays on the task for `moto list` and wakes nobody. Report to the driver only with `--to-driver`.
- When the user names a flow, run it from where the work stands.

## Spawn a worker

Spawn when part of the task belongs in another session: work in another repo, or a long test run you want out of your own context.

- **A helper you supervise**: plain `moto spawn`. You own it. Its `done`, `question` and `blocked` reports arrive in your pane after your turn ends, tagged as in `[widgets-fix done]`. Answer with `moto tell <agent> "<answer>"`, and close it with `moto close <agent>` when it is done. `moto handoff <agent> "<goal>"` moves an idle helper to a fresh session, with an optional brief on stdin.
- **A separate task for the driver**: `moto spawn --to-driver`. The driver owns it when its `--flow` is one the driver owns, and the user owns it otherwise. You cannot `moto tell` it.
- **A task the user owns from the start**, such as a review session: `moto spawn --user`. The driver hears only its `--to-driver` reports.

```bash
moto spawn --repo widgets --name abc-123-login-redirect --worktree <<'EOF'
Fix the login redirect loop in widgets. ...
EOF
```

- `--repo` (required): a repo name under `~/code`, or a path with a `/` or a leading `~`. It must be a git checkout.
- `--name <agent>` (required): the task's one name. It labels the tab, names the Claude session and, with `--worktree`, the branch. Write the ticket key and a short slug in lower case, as in `abc-123-retry-timeouts`, or a short slug without a ticket. It must match `[a-z][a-z0-9_-]{0,31}`.
- The brief goes on stdin and must not be empty. Write it for a session that knows nothing: the goal, where to look. With `--flow`, moto adds the flow line. moto adds the tag and the report rules.
- `--worktree` gives the worker its own linked worktree on a branch named after the agent. Read the target repo's `AGENTS.md` first: leave it out when the repo commits on main. `--worktree <branch>` reuses a branch that exists, such as a PR's. A new branch must match `--name`. `--base <ref>` picks the new branch's start, by default the remote's default branch.
- `--host <label>` runs the worker on another machine, named by its label in `rex hosts`. Its repo must sit at the same place under that machine's home. Use it only when the user names the machine. A helper you spawn runs on your machine unless you pass `--host`.
- `--group <session>`: under Rex, open the worker's tab in the Rex session of that name, created when missing, instead of its repo's session. Use it so workers on one ticket or batch sit together, as in `ABC-820 platform music`. The tab keeps the agent name. Herdr and hc ignore it. `moto close` ends the session when its last worker closes.
- `--flow ship|verify|grill|answer`: optional. moto opens the brief with a `Flow: <flow>.` line, unless your brief already starts with one. It also saves the flow on the task and shows it in `moto list --json`.
- `--model` and `--effort low|medium|high|xhigh|max`: set them only when the brief or the user asks. Defaults: `opus` and `medium`.

Spawn fails inside the sandbox (`SANDBOX=1`), outside Herdr, Rex or hc, or on a bad flag. It can take a minute or more. If it ends with "Launch ... was not confirmed", run `moto list` before you retry, because the worker may already exist.

## See your workers

`moto list` shows every task with its live state, owner, PR and last report. Yours show "started by <you>" (you own and close them) or "requested by <you>" (the driver owns and closes them).
