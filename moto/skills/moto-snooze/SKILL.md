---
name: moto-snooze
description: Park a moto worker that waits on something, stop what it started, and report snooze so moto parks it.
argument-hint: "<what the task waits on>"
disable-model-invocation: true
---

# Snooze

The user runs this in a moto worker's pane, or in a session they started by hand, when the task has to wait, for example on a review or on another team. Get the worker ready to park, then report `snooze`. Once your turn ends, moto runs `moto snooze` on the task. Never run `moto snooze` on yourself: it closes your own pane mid-turn.

In a T3 Code thread that the T3 driver supervises, the moto CLI does not know the task, and the moto-t3 skill says how its worker reports. Follow the same steps, but cancel the helpers you started with `task_cancel` instead of `moto close`, and end by sending the driver thread `report snooze: <what it waits on>` with `t3_thread_send` instead of running `moto report snooze`. The driver snoozes the thread in T3, and the thread and its checkout stay.

1. **Know what the task waits on.** The user's argument says it:

   $ARGUMENTS

   If that is empty, ask the user. Done when you have it in one line.

2. **Stop what you started.** Your scope is what this session started: background shells, servers, Herdr or Rex tabs you opened for a stack, and workers you spawned with `moto spawn` (`moto list` shows them as "started by" you). Stop each one, and close spawned workers with `moto close <agent>`. Leave tasks you handed off with `moto spawn --to-driver` (shown as "requested by" you) running, since they are not yours to close. Keep running only what the user asks to keep, and note why for each. Done when everything you stopped has exited and everything still running is on that keep list.

3. **Leave a clean tree.** `moto snooze` refuses a worktree with uncommitted changes, so check `git status`. For uncommitted changes, ask the user whether to commit them (and push, if they say so) or throw them away, and do what they choose. Discard work only on the user's explicit word. Done when `git status` shows a clean tree.

4. **Report.** End with `moto report snooze "<what it waits on>"`. Add the PR URL if there is one, and anything you left running and why. Add the flag that wakes this session when the wait is over:
   - A wait on a pull request: `--until-pr <URL>`. It wakes this session for an approval, a merge, a review, a comment, a conflict or failing CI.
   - A PR that something else merges once it is approved: add `--automerge`. It wakes this session only for what blocks the merge, and closes the task quietly after the merge.
   - Another wait that one shell command can tell is over: `--until-check "<command>"`. The command exits 0 when the wait is over, and non-zero without output until then.

   With no flag, only `moto wake` brings the session back. If the wait changes later, the driver runs `moto snooze` on the snoozed task again with the new check, which replaces the old one without waking this session.
