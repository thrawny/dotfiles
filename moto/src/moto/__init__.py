"""Track the worker sessions a driver session starts in Herdr or Rex.

The driver is a Claude session that hands each task to a worker: a Claude
session in its own Herdr tab or Rex tab, usually in its own worktree. This
command is the driver's toolbelt. It starts workers, lists them with their live
state from Herdr or Rex, takes reports from workers, waits until a worker
needs the driver, and cleans up after a merge. A task blocked for a while can
be snoozed: its worktree and workspace go away, its branch stays, and wake
brings them back on the same Claude session, in a linked worktree at the old
path and its own workspace. Snooze refuses a worker mid-turn, apart from one
whose turn ended and whose only background shells run `prctl watch`, the
babysit skill's wait: snooze stops those. When the branch is gone, wake recreates the
worktree detached, on the merged PR's commit or the default branch. Wake
refuses rather than fall back to the main checkout: when the main checkout
has the branch checked out, or when the session ran outside the worktree.
A task's worktree folder can vanish under it, because code-sync removes a
merged worktree, whether or not a process works in it. tell, close, attach, snooze and
handoff recreate it first, in the same way, and moto restore does it by hand.
Claude's PreToolUse hook runs moto restore --hook before each Bash call whose
folder is no git checkout. New worktrees go where git-worktree-go says,
~/.worktrees/<repo>/<branch>. Close removes a worktree only when the task's
checkout is a linked worktree. A task in a main checkout loses only its tab,
or only its pane when another task works in the same tab.
When the user resumes a worker's session in a new pane, moto attach moves the
task to that pane, so moto stops calling it gone. Claude's SessionStart hook
runs moto attach --hook, which records each worker's session id, including the
new one after /clear, and does that move by itself.

moto focus finds the driver by the session driver.json records: the pane whose
Claude process runs it, in any folder, found through Claude's
sessions/<pid>.json files. A recorded session that still runs with no pane to
show it, as a background session, makes focus fail and start nothing. A new
driver starts only when that session runs nowhere. With no recorded session,
focus falls back to an agent in MOTO_HOME.

moto finds the calling session by its Claude session id, CLAUDE_CODE_SESSION_ID,
because a session can carry another pane's environment, as a background session
does. A session that is a task's recorded session, or one the recorded session
continued in, is that worker, whatever MOTO_ROLE or HERDR_PANE_ID say, and a
report from it records the new id. The session driver.json names, or one it
continued in, is the driver. Only a session that neither names is found by its
pane.

Who decides, who owns a task, what a report means and what the driver hears
are in moto/MODEL.md in dotfiles. This help covers the mechanism only.

moto spawn records the owner MODEL.md gives a task, reading the flows the
driver owns with work-config moto.driver_flows. The watch and moto report mark
a task the user's, owner = "user" in tasks.json, at the user's first prompt in
its pane. A message queued mid-turn counts unless the user pulled it back
into the input box. Prompts from the driver, from the worker's parent, its
children's reports and the /handoff, /takeoff and /compact commands moto
submits are not the user's.

Each moto watch is one pass, printed as JSON. The moto-watch Claude Code mod,
which moto focus loads into the driver, runs a pass every few seconds and
prompts the driver with the lines. Notes that scheduled jobs left ride along.
A pass marks what it hands over as seen, so the mod passes its session id and
only the session driver.json names gets lines. A caller takes the record
when the recorded session has no transcript, because it never ran a turn. The
watch stays quiet about everything else and logs it as an absorb event:
a turn the worker already reported, a turn its background work outlives, and
the turns of a running handoff. A pane counts as closed once it has stayed
gone for PANE_GONE_GRACE, so a session resumed in a new pane, which attach
moves the task to, never counts. The task keeps a closed_at mark until a live
pane clears it.

The user ends a worker's work by running the moto-wrap skill in its pane, which
reports wrap, a done that also lists what still runs. The moto-snooze skill
parks a worker that waits on something: it reports snooze with what the task
waits on, and --until-pr, --automerge or --until-check for the wake check. A
worker that snoozes itself would close its own pane mid-turn. So once the
worker's turn is over, the watch starts moto end in the background, with no
driver turn. On a wrap it closes the task, or snoozes it as "PR #N in review"
while its PR is open. On a snooze report it snoozes the task with the report's
check, and on a closed pane it closes the task. When close or snooze refuses,
moto end leaves the driver a note. Its output goes to end-<task>.log in the
state folder.

The user also runs those skills in Claude sessions they started by hand, which
no task owns. A wrap or snooze from one adopts the session first: it
becomes a task built from its terminal pane, its git checkout and its Claude
session id, logged as an adopt event, and the report lands as usual. A report
sent with --to-driver adopts it too. Either way the task is the user's, so the
driver hears only its --to-driver reports. moto made
none of that session's surroundings, so close and snooze close only its tab,
and remove its checkout only when it is a linked worktree that no other tab
works in.

moto list shows which tasks the user owns, and what happened since the last
report in those and in snoozed tasks, because the driver sees none of it: the
user's turns in the worker's pane, the user's new commits on its branch, and
the last change to its PR.

Tasks live in $XDG_STATE_HOME/moto/tasks.json. herdr-decorator reads the same
file to show a worker's open question under its sidebar row. The driver keeps
the questions that wait on the user in questions.md in the same folder, one
"## <n> - <title>" section each, and deletes a section once it acts on the
answer. The moto-watch mod shows the file in a pane beside the driver's chat,
and herdr-decorator counts its sections under the driver's sidebar row.

Every command that changes a task also appends a line to events.jsonl in the
same folder, which nothing rewrites: a task's history outlives the task.
close and drop copy the whole task into their line before deleting it.
close refuses a worker that is mid-turn, that the user typed to since its last
report, or that the user owns, because a done report can be stale by then.
moto log prints those lines.

moto handoff moves a worker to a fresh session in the same pane. It checks that
the worker is idle, submits /handoff to its pane as typed, with no [driver] tag,
so the handoff mod runs it, then waits for the session start hook to record the
new session and for the takeoff turn to end, or to still run after 15 minutes,
which counts as handed off. It logs a handoff event with both
session ids and the goal, and then sends the brief from stdin, tagged as moto
tell tags it. While a handoff runs, a marker on the task makes the watch absorb
the handoff turn and the takeoff turn, since neither needs the driver.

A worker the driver owns that ends a turn without a report over
compact_tokens gets /compact, at most once per COMPACT_GROWTH tokens of growth.
The limit lives in MOTO_HOME/settings.toml.

moto doc-sizes warns when MODEL.md or the moto skill passes its character
limit, and checks the files a [doc_limits] table in MOTO_HOME/settings.toml
names, as in "roles/driver.md" = 15000.

moto link symlinks the work skills in MOTO_HOME/skills into ~/.claude/skills,
and every Home Manager switch runs it. Home Manager installs the generic moto
skills that a host lists in dotfiles.agentSkills.enabled. A host that wants a
work skill in place of a generic one leaves the generic one out of its list.

moto job runs work on a clock: a job file in MOTO_HOME/jobs names a time,
a cheap check, and whether the result wakes the driver or starts a worker.
Without a brief, the job follows the .md file of the same name beside it.
moto job loop is the scheduler, and its state is jobs.json beside tasks.json.

moto when waits once on a condition: a shell command the job loop runs every
so often, which fires when it exits 0. Its brief then goes to the driver, or
prompts the task --wake names, waking it first if it is snoozed, and the check
is gone. A check that errors several runs in a row tells the driver, and one
that has not passed by its expiry, a week by default, tells the driver it gave
up. Checks live in when.json beside jobs.json, never in MOTO_HOME. moto job
list shows them, moto job rm cancels one, and moto snooze --until-check parks
a task with the check that wakes it. For a task that waits on a pull request,
--until-pr (on snooze and on when) builds that check: it passes once the PR is
closed or merged, has a review decision, a review or comment newer than the
snooze, a conflict with its base, or a failed required CI check, and its output
says which. For a PR that something else merges once it is approved with CI
green, add --automerge: the check then ignores an approval, and counts only
reviews and comments from someone other than the PR's author. A merge ends it
quietly, with no wake: the check exits SETTLED_EXIT, and the job loop closes the
snoozed task as moto close does, or tells the driver if the close is refused.
To change what a snoozed task waits on, run moto snooze on it again with
--until-pr (and --automerge) or --until-check, and an optional new reason: it
cancels every check that would wake the task, adds the new one and updates the
reason, and the task stays snoozed. Nothing wakes, opens a pane or is sent, and
the session, worktree state and snooze record stay. The new check goes in first,
so one that errors or already passes leaves the old one running. moto when
--wake only adds a check.

A worker can start workers of its own, which the driver's watch leaves to it,
apart from a --to-driver report, and the wrap, snooze or closed pane that moto
end handles for any task. The watch carries a child's done,
question and blocked reports to its parent instead: it prompts the parent's
pane with each one, tagged as in [child done], once the parent is not mid-turn,
even while the user owns the parent. While the user owns the child, its
reports reach neither. A parent that is gone, snoozed or closed cannot take them, so the
driver gets them. moto tell and wake from a
worker's pane reach only the tasks it started, and tag the message with the
worker's name instead of [driver]. A worker that hands work off instead runs
moto spawn --to-driver: the task gets no parent, the driver watches it as its
own, and requested_by records the worker that asked for it.

moto spawn --host LABEL runs the worker on another machine, named by its label
in `rex hosts`. The task stays in this machine's tasks.json, with a host field,
and its terminal is the Rex block id followed by @LABEL, so every pane call goes
to that server with rex -S. Rex runs no command on another host without a
terminal, so moto runs one in a short-lived block there and copies its output
back with rex cp. That is how spawn starts spawn-session there, and how close,
snooze and wake run git there. Spawn picks the Claude session id, so the watch
copies the transcript it needs. The worker gets MOTO_INBOX and MOTO_HOST. Its
moto report and its SessionStart hook copy a request into the inbox folder in
the state folder here, and each watch pass files those as local reports. Its
other moto commands run here, in a short-lived block, with its Claude session
id, which finds its task. A helper it spawns runs on its host unless --host
names another. A host that does not answer shows its tasks
as unknown, which the watch skips, so a sleeping laptop closes nothing. Both
machines need Rex 1.0 or newer, and the other host's Rex must list this one.

fork-window starts a fork of a worker as a task of its own. moto fork names it,
as in abc-1-fork. fork-window picks the fork's session id, because Claude runs
no SessionStart hook when a fork starts, and moto fork --pane records the task
once Herdr lists the fork. The user owns it from the start. Its reports reach the driver, as for
moto spawn --to-driver, and requested_by records the worker it forked from. It
keeps that worker's flow, model, effort and role, and shares its checkout.
A fork of the driver, or of a session no task owns, starts with MOTO_FORK set
and is no task: the hooks skip it, and every command that changes a task or
speaks for the driver refuses to run in it.

A session that works inside MOTO_HOME takes a role, because MOTO_HOME's
CLAUDE.md cannot tell the driver from a worker there. A role is a Markdown file
in MOTO_HOME/roles. moto spawn --role starts a worker in MOTO_HOME, or a folder
in it, with MOTO_ROLE set in its tab, and the task keeps the role through snooze
and wake. moto focus starts the driver with MOTO_ROLE=driver, and a session
started so records itself in driver.json at each start, even over a driver
still running, because moto watch hands lines to that session alone. Claude's
SessionStart hook runs moto role --hook, which hands the session its role file
as context on every start, resume, clear and compact.

MOTO_ROLE lives in the tab's shell, so a driver restarted from a shell older
than its role has none. The hook then takes the driver role for a session in
MOTO_HOME that no task owns, the rule that records the driver's pane. spawn
and wake set MOTO_WORKER in a main-checkout tab, so a worker in MOTO_HOME
never passes for the driver before its task names its pane. Claude Code saves
hook context over 10,000 characters to a file and shows only a preview, so a
longer role file comes as an order to Read it in full.
"""
