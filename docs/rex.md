# Rex

[Rex](https://www.superlogical.com/rex/docs) is Superlogical's terminal multiplexer. The M1 and the work Mac run the Rex app, and z13 runs a personal Rex server that the M1's app reaches over SSH. The work Mac keeps Herdr installed beside Rex to fall back on.

## Install

- **Mac app.** Install the DMG from `https://blob.superlogical.com/download/rex-app/preview/latest.dmg` into `/Applications`. The app updates itself, so Nix leaves it alone.
- **Home Manager.** `dotfiles.rex.enable` installs the `rex` CLI from the Rex flake, Rex's terminfo entry, and `~/.config/rex/init.lua` as a link to `config/rex/init.lua`. It is on for the M1, the work Mac and z13. On a Rex host, agents also get the `rex` skill.
- **z13 server.** `dotfiles.rex.server` runs the personal server as the systemd user unit `rex`. Linger keeps it running after logout.
- **z13 client.** Superlogical has no Linux client yet. `dotfiles.rex.client` installs [Rex Rune](https://github.com/shuv1337/rex-rune), an unofficial one, from its flake. The flake input is pinned to a release tag. To update, change the tag in `nix/flake.nix` and run `nix flake update rex-rune` from `nix/`. Rex Rune builds from source, because its Cachix cache is not in `nix/lib/nix-caches.nix`.

The flake input tracks the preview channel, the only channel with releases so far. `nix flake update rex` from `nix/` moves it to the newest preview. The app and the server can run different versions, and the server refuses a client that is too far apart.

## Connecting

On the M1, the app's local server declares z13 in `init.lua` as `ssh://thrawny@thrawny-z13`. The work Mac is not on that tailnet, so its server does not declare z13. If the app does not list it, choose Add Remote Host and enter that address. Rex then runs `rex` on z13 over SSH. Both machines take SSH through Tailscale SSH, which signs you in by your tailnet identity, so Rex needs no key and no port of its own.

After `just switch-hm` on z13, check the server:

```sh
systemctl --user status rex
rex server status
```

From the M1, run `rex -S ssh://thrawny@thrawny-z13 ls`.

Rex for iOS connects the same way. With the Tailscale app connected, add `ssh://thrawny@thrawny-z13` and `ssh://thrawny@thrawnym1` under Settings > Remote Hosts. The M1 address reaches the Rex app's own server, which keeps running with the app's window closed while the Mac is awake. To match the Mac's colors, paste the color lines of `~/.config/ghostty/config` into Settings > Themes > Import Theme: `background`, `foreground`, `cursor-color`, `cursor-text`, the two `selection-` lines and the 16 `palette` lines.

On z13, Hyprland's autostart starts the systemd user unit `rex-rune` at login, which opens Rex Rune, attached to the M1's server at `ssh://thrawnym1`. The address is `dotfiles.rex.client.endpoint` in z13's host config. It has no user because z13's own Rex server already lists the M1 as `ssh://thrawnym1`. Rex Rune merges the two, so the sidebar shows the M1 once; with `thrawny@` it shows the M1 twice. Closing the window stops the unit until the next login; the sessions keep running on the M1. Start it again with `systemctl --user start rex-rune`. Rex Rune saves its hosts and look in `~/.config/rex-rune/workspace.json`, outside Nix.

Rex Rune reads `init.lua` from the host it shows, with `cmd` as Super, but off macOS it puts its own keys on Ctrl. `config/rex-rune/shortcuts.json`, linked to `~/.config/rex-rune/shortcuts.json`, removes every Ctrl key Rex Rune binds and gives its actions the Cmd keys Rex for Mac uses, so Ctrl keys all reach the terminal. That file outranks `init.lua`, so it leaves out the keys `init.lua` binds, except where Rex Rune lacks the Mac action: Cmd+= / Cmd+- / Cmd+0 change the font size of every tab, Cmd+G opens the session switcher, and Cmd+Shift+M goes back in Rex Rune's history. It also removes `init.lua`'s Ctrl+Shift+H/L in Rex Rune. xremap leaves Rex Rune out of its Cmd-to-Ctrl translation.

## Keys

`init.lua` gives Rex the keys of the [Herdr desktop app](herdr-app.md). An agent is a terminal whose program reports its status to Rex, as Claude Code does. Agents are numbered in sidebar order. Each server runs the file for its own sessions, so the keys act on the host the app is showing.

| Keys | Action |
| --- | --- |
| Cmd+1–9 | Focus the numbered agent |
| Cmd+J/K | Next / previous tab across all sessions, in sidebar order, skipping the `background` session |
| Cmd+O | Next agent with a blocked or done state you have not looked at yet, blocked first, then oldest wait first. Shows "Nothing needs you" when none waits |
| Cmd+Shift+J/K | Move the focused tab forward / back in its session |
| Cmd+Shift+O | Show the moto driver, starting it when none runs |
| Cmd+P | Open a project |
| Cmd+G | Rex's Go to Anything picker |
| Cmd+Shift+P | Rex's command palette |
| Cmd+R | Review a pull request, on the work Mac only |
| Cmd+Enter / Cmd+Shift+Enter | Split right / new tab |
| Cmd+W / Cmd+Shift+W | Close pane / close tab |
| Cmd+F | Zoom pane |
| Cmd+= / Cmd+- / Cmd+0 | Text bigger / smaller / Ghostty's size, in every tab and session |
| Cmd+Shift+= / Cmd+Shift+- / Cmd+Shift+0 | The same for the current tab only |
| Cmd+H/L, Ctrl+Shift+H/L | Previous / next tab |
| Cmd+M / Cmd+Shift+M | Next pane in this tab / back to the previous tab, in any session; press again to return |
| Cmd+B | Toggle the sidebar |

These replace Rex's own keys on Cmd+1–9 (tabs), Cmd+K (session switcher), Cmd+P (Go to Anything), Cmd+F (find), Cmd+Enter and Cmd+Shift+Enter (split and zoom), and Cmd+Shift+W (close window). Find and the other displaced actions stay in the command palette. A Rex server does not watch `init.lua`. Every Home Manager switch runs `rex config reload` against the running server, and `rex config reload` by hand applies an edit between switches. A shortcut set in the app's Change Shortcut command wins over `init.lua`. On the Mac, every Home Manager switch removes Cmd+H from the app's Hide Rex menu item, so the key reaches `init.lua`. A running app picks that up after a restart.

Cmd+O never visits a working agent. A blocked or done agent counts as visited once its tab becomes the active tab of its session, by mouse, key or script. It also counts once you press Cmd+O from it. The agent counts again when its next turn ends or it blocks again. A worker's open question, the decorator's blocked `moto` record, makes it blocked.

`init.lua` gets no Rex events, so it starts `config/rex/visits.lua` with `rex do --all`, one per server. That script hears `active_window_changed` and calls the `agent_visit_window` action. Visits live in `~/.local/state/rex/visits.json`, so a config reload keeps them. Two focus changes send no event, so they do not count as a visit: moving between panes of one tab, and opening a session whose active tab is already the agent. Rex's own viewed flag stays unreadable from Lua. After an edit to `visits.lua`, kill the watcher (its pid is in `~/.local/state/rex/visits-watcher.pid`) and run `rex config reload`.

Cmd+P lists the same projects as `bin/project-picker --list`: zoxide history and the repositories under the code folders. Typing a path that is not listed opens that path. A project opens as a new tab in the session that works on it. That session is one labelled with the project's name, or one with most of its terminals in the project folder. Without such a session, Cmd+P starts a session named after the project.

Cmd+R opens a floating layer over the current tab that runs `bin/pr-review`. The layer becomes the review, because pr-review reviews in place when it runs in Rex. `init.lua` binds the key only when the private work config exists.

The text size keys change the app's Terminal Font Size setting (`client.setting.terminal.typography.size`), the same value the Mac defaults set at each switch, so a change reaches every tab and persists. Rex's own `client.font.*` actions only change the current tab, and they stay on the Shift keys.

The sidebar's look, such as vertical tabs and the Activity grouping, stays an app setting.

## Look

On the Mac, every Home Manager switch writes the app's look into its defaults: Ghostty's colors as the dark theme "Dotfiles Monokai", Ghostty's font, size and padding, and tabs in a sidebar on the left. Rex's own default puts the tabs above the panes, with no sidebar. `scripts/rex-app-defaults.py` writes only these settings and replaces only that one custom theme. A running app shows the change after a restart.

## moto

moto runs workers in Rex when it starts from a Rex terminal. Each worker gets a tab in its repo's session, so the sidebar shows one row per repo. The tab and the block's label both show the agent name (`moto spawn --name`), and a task finds its worker by block id. The repo is the main checkout's name, also for a worker in a worktree. moto finds the session as Cmd+P does and starts one named after the repo when none exists. `moto spawn --group SESSION` opens the tab in the session of that name instead, and creates it when missing, so workers on one ticket or batch sit together. The tab keeps the agent name. The decorator adds the repo to its label when the session's label contains the task's Jira key (see Decorator). `--group` is for Rex only: Herdr and hc ignore it with a note on stderr. `moto close` closes the worker's tab, and its session too when that leaves it empty, unless it is `moto` or `background`. A session an older moto named after its worker is renamed to the repo. The `moto` and `background` sessions are never a repo's. Claude Code's status reports give moto the agent's state.

Cmd+Shift+O runs `moto focus --rex`. It finds the Claude session in `MOTO_HOME`, or starts one in a session named `moto` with the moto-watch mod. It shows that session and keeps its place in the sidebar. Only a session it starts goes to the top, right below `background`. `moto pin` moves the driver's session to the top, below `background` too. `moto focus` from a Rex terminal does the same, but it can switch the app only while Remote Control is on in the app's General settings. `spawn-session --focus` has the same limit.

## Decorator

`bin/rex-decorator` adds moto's data to the sidebar, for moto workers only. Start it with `just rex-decorator` in a tab of the `background` session. It rewrites every worker's label when it starts. A stopped decorator leaves the labels as they were. The decorator also keeps the session labelled `background` first in the sidebar: each tick it moves that session above any other that has passed it, because Rex sends no event when a session moves.

The Rex sidebar shows only a tab's label and a state icon, so the decorator writes into those two places:

- **Tab label.** The agent name, then its PR's icon, number and checks mark, as in herdr-decorator. The Jira key comes from the branch, then from the start of the agent name, as in `abc-123-retry`. It shows only when there is no PR and the name does not already contain it. If the tab's session label contains the task's key, the label leaves the key out and starts with the repo instead, as in `repo · retry #12`. The repo is the main checkout's name, also for a worktree. An eye shows while the worker babysits a PR. GitHub is asked every 2 minutes.
- **Status record.** A worker's open question or blocker becomes a blocked status record with the id `moto`. Rex shows its text in place of the label, with a blue dot, until you view the tab. The record goes back to idle once the worker works again. The driver's tab shows the number of questions in `questions.md` the same way.

The decorator writes the status record into the worker's terminal with OSC 7501, the escape sequence programs use to report their status to Rex. Rex picks a tab's icon from the program running in it, so the icon can't show PR state.

## Not set up

- `rex skill setup` would write a skill and hook into this repository's `config/claude`, so it stays unrun. `skills/rex` is the dotfiles copy: it runs `rex skill show`, and adds where dev servers go.
- The SSH guard needs Home Manager to own `~/.ssh/config`. Without it, Rex terminals use `TERM=xterm-256color`. `rex terminfo setup` adds the guard to a hand-kept `~/.ssh/config`.
