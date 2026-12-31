# Repository Guide

Cross-platform dotfiles managed with Nix Home Manager (`nix/`). See `nix/AGENTS.md` for nix specifics.

- Task runner is `just`, always from the repo root — if a command is missing, add a recipe rather than `cd`ing into subdirectories.
- Commit and push every dotfiles change directly to `main` by default. Use a pull request only when explicitly requested. Before reporting completion, verify the working tree is clean and the branch is up to date with its upstream. If pushing is blocked, report the blocker.
- Outside the sandbox, run `just switch-hm` or `just switch` without asking permission. Prefer `just switch-hm` for Home Manager-only changes. When `SANDBOX=1`, ask Jonas to run local activation outside the sandbox; remote deployments are allowed.
- Inside T3 Code, run every switch in zmx, because the switch can restart T3. On Linux, start it with `systemd-run --user --scope zmx run <session> -d just switch`: a plain `zmx run` stays in T3's cgroup.
- `bin/` is for runtime commands needed on `PATH`. Development and validation helpers go in `scripts/` or the owning component's `scripts/` directory, invoked through `just`.
- Scripts of 50+ lines live in standalone files; Nix exposes or configures them rather than containing the implementation.
- For custom desktop shell changes, including its Nix wiring, read [shell/AGENTS.md](shell/AGENTS.md).
- Before changing keyboard bindings, modifier remaps, or terminal key passthrough, read [keyboard rules](docs/keyboard-rules.md).
- This repo is public. Employer values (GitHub org and team, Jira site, internal repo names) live in the private `~/.config/work/config.toml`, read with `bin/work-config`. Code, tests, comments and commit messages use placeholders such as `acme/widgets` and `ABC-123`.

## Task guidance

Before reviewing changes or auditing code health, read
[CODING_STANDARDS.md](CODING_STANDARDS.md) at the working revision. Include this
requirement in review briefs.

## Tests

Run `just check` for the repository gate. `just test` runs the Python and Claude mod suites
and a Neovim startup check; Pi and shell suites also run in `just check`.
Use `just test-python [path or pytest arguments]` for focused Python runs.

Every test is code someone has to keep working, so a change ships without new tests by default. Check it by running it: the command itself, a reload, or a smoke test in the real app.

Add a test only when Jonas asks for one, or when all three hold:

1. The code is logic that can be wrong while still running cleanly: parsing, a state machine, ranking or ordering, or a check that runs before deleting or overwriting something.
2. A break would go unnoticed until it did damage. A keybinding, a launch or a config value breaks visibly on next use, so it gets no test.
3. The test can call that logic directly, or drive real local tools such as git in a temp directory, headless Neovim or offscreen Qt.

A bug fix earns a test only when the bug passes the same three conditions.

How to write one:

- Add it to the component's existing suite. Start a new test file only when the component has no suite.
- Search the suite first and extend an existing test when one already covers the behaviour.
- Assert outcomes: a return value, a file written, the state left behind. Message wording, glyphs, sizes, call order, mock arguments and config values stay unasserted.
- Keep fakes to a few lines at the edge. When a test would need a fake that answers like an external tool, such as a fake `gh` that mimics GitHub's API, move the logic into a function that takes plain data and test that, or write no test.
- Keep it deterministic, with no network and no real sleeps.
- Run the suite, then name each added test in your final message with the condition it meets.

When a change breaks an existing test, update it if it meets these rules and delete it if it doesn't.

## Source → target

Two symlink styles, and the difference matters:

- **Mutable** (`mkOutOfStoreSymlink`, edit takes effect immediately): `config/claude/` → `~/.claude/`, `config/codex/` → `~/.codex/`, `config/pi/` → `~/.pi/agent/`, `config/hypr/` → `~/.config/hypr/{hyprland.lua,lua/,.luarc.json}` (Hyprland Lua config; `hyprlock.conf` stays Nix-generated).
- **Immutable** (store-backed, needs `just switch` to take effect): `config/nvim/lua` is copied into the nix-built Neovim package (`nix/lib/nvim-package.nix`); each folder in `skills/` → `~/.claude/skills/<skill>`, `~/.pi/agent/skills/<skill>`, `~/.codex/skills/<skill>` per the selection in `nix/lib/agent-skills.nix`; `config/codex/commands/` → `~/.codex/skills/` only.

`moto job` schedules work: job files live in `$MOTO_HOME/jobs/`, not here, and
`just moto-jobs-dev` runs the scheduler in the foreground for iteration.
`moto when` adds a one-off check that the same scheduler runs until it passes or expires. It lives in moto's state folder (`~/.local/state/moto/when.json`), so it needs no file in `$MOTO_HOME`. `moto job list` shows it, and `moto job rm` cancels it.

Before changing moto's code, skills or briefs, read [moto/MODEL.md](moto/MODEL.md) and name its change case in the commit message.

Each folder in `moto/skills/` is an opt-in skill: it goes to `~/.claude/skills/` only on a host that names it in `dotfiles.agentSkills.enabled`, store-backed like `skills/`. The work skills in `$MOTO_HOME/skills/` stay outside Home Manager: `moto link` symlinks them, and every Home Manager switch runs it. To use a work skill in place of a generic one of the same name, leave the generic one out of the host's list.

Zsh, ghostty, direnv, starship etc. are generated entirely by Nix — no files in `config/`; edit the module in `nix/`.

## Hyprland and Rex Lua configs

After editing `config/hypr/` or `config/rex/`, run `just check-lua-configs`. It type-checks both with lua_ls and the `.luarc.json` Neovim reads, then loads `init.lua` with `rex config check`. The Hyprland types are the stubs Hyprland generates, built by `nix/packages/hyprland-lua-stubs.nix` and linked to `~/.local/share/lua-stubs/hyprland`. Rex ships none, so `config/rex/types/rex.meta.lua` is written from the [Lua API reference](https://www.superlogical.com/rex/docs/reference/lua). Add to it when the config calls an API it lacks. `Hyprland --verify-config` crashes on this config outside a session; on a running one, use `hyprctl reload` and `hyprctl configerrors`.

## Theme

Colors live in one canonical document, `nix/themes/monokai.json` (semantic/syntax/terminal/diff roles plus per-app `applications` overrides). `nix/lib/theme.nix` loads and validates it; Home Manager passes it to modules as the `theme`/`themeLib` args and publishes a runtime copy at `~/.config/dotfiles/theme.json` for mutable consumers (Neovim fallback, the Pi status line). Never add `#RRGGBB` literals to themed consumers — edit the theme and run `just switch`; `just check-theme` enforces this.

`config/claude/` is the user's global `~/.claude/`; `.claude/` in this repo is project-specific and not symlinked anywhere.

## Example/live settings pairs

Claude (`config/claude/settings.example.json`), Codex (`config/codex/config.example.toml`), and Pi (`config/pi/settings.example.json`) each have a gitignored live counterpart without the `example` infix. Update the example first, then update the live file by default without asking. Only leave the live file unchanged when the user explicitly requests it.

A machine with `dotfiles.claude.manageSettings = false` has no `config/claude/settings.json`. Its live Claude settings file is `~/.claude/settings.json` itself, a real file managed by hand. Update the example, then edit that file.
