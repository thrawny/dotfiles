# Desktop shell

A Quickshell desktop bar and launcher for Hyprland, using the
shared Monokai theme. Includes quota details and text/image clipboard history.

## Start

After installing the dotfiles with `just switch`, Hyprland starts the shell
that `desktop-shell` has chosen on login. From the repository root:

```sh
just shell::use       # Use Quickshell now
```

## Try Noctalia, Dux or Wayle

Three other shells, [Noctalia](https://github.com/noctalia-dev/noctalia),
[Dux](https://github.com/duxlabs-dev/dux-shell) and
[Wayle](https://github.com/wayle-rs/wayle), are installed beside this one
while Jonas picks a replacement. `desktop-shell` switches between the four at
once and remembers the choice for the next login:

```sh
desktop-shell use noctalia   # or dux, wayle, or custom for this shell
desktop-shell current
```

The Home Manager option `dotfiles.desktopShell` picks the shell a login starts
until `desktop-shell use` has run. The z13 sets it to `noctalia`.

Each of them shows workspace names, the agent usage and the keep-awake cup.
Noctalia and Dux take them as plugins from `config/noctalia/plugins` and
`config/dux/plugins`. Wayle runs the filters in `config/wayle` as custom modules.
Super+Space opens Noctalia's or Dux's own launcher, where `/p` in Noctalia and
`@` in Dux list projects. Wayle has no launcher. Beside any of the three,
`dotfiles-picker.service` runs this shell without its bar, so Alt+P opens the
projects picker below, worktrees included, and Super+Space opens this launcher
under Wayle. They show notifications themselves; mako runs only with this
shell. swayosd shows volume and brightness in all four.

## Use

- Super+Space opens the launcher. Tab switches apps/clipboard/projects; `?` lists modes.
- Left Alt+P opens projects. Enter focuses an existing project workspace or creates
  one with one terminal. Ctrl+O accepts an absolute directory path or `~/`.
  Projects come from zoxide Git roots, `~/code`, and `~/work/*/code`.
- Ctrl+G on a project asks for a worktree branch. Enter reuses an existing checkout
  or creates the folder `git-worktree-go` names, `~/.worktrees/<project>/<branch>`, then opens a workspace named
  `<project>/<branch>`. Local branches work offline; origin branches are fetched
  and tracked. New branches start from origin's default branch, or HEAD when
  there is no origin. Network failures stay visible rather than changing the base.
  Escape returns from path/branch entry; closing during an operation does not
  undo a Git command already running. The CLI and Herdr pickers remain available.
- Ctrl+K moves up; Ctrl+J moves down in every picker. Up/Down and Ctrl+P/N also work.
- Enter opens or copies the selected entry; Escape closes unless entering a path or branch.
- Ctrl+Delete removes a clipboard entry. Copying does not automatically paste.
- Images show thumbnails; selecting one copies the original image bytes.
- Click volume for audio settings, right-click to mute, or scroll to adjust it.
- Click the layout label to switch keyboards. Hover over network or battery for
  connection speeds and power details. Click the ellipsis to expand the laptop tray.
- Click the clock to change its display; right-click to lock.
- Click either quota indicator for usage windows, reset times, pace, spending
  and reset credits. Both providers appear together in the original Quotabar
  layout, with their logos. Failed refreshes keep the last data and label it stale.
- Click the coffee cup for keep-awake sessions and rules. Right-click toggles
  an indefinite manual session. Screen sleep and locking remain enabled by default.
  Sessions survive shell reloads and end at logout.

Cliphist stores clipboard history unencrypted in `~/.cache/cliphist/db`. Copied
passwords, tokens and images may remain there after their source app closes.
Cliphist 0.7 records entries up to 5 MB. Image previews use private temporary files
under `$XDG_RUNTIME_DIR/dotfiles-clipboard`, cleared when the picker closes.
The next image request removes abandoned sessions after a crash or reload, and
sessions older than one hour. Preview storage is capped at 32 images and 128 MiB;
copying always prepares the selected original again if needed.

Quotabar and the clipboard image adapter are installed through Nix.
Claude quota data remains visibly unavailable until login.

For development, checks, and troubleshooting, see [AGENTS.md](AGENTS.md).

## Keep awake

The separate `dotfiles-keepawake.service` supports Amphetamine's core session
types: indefinite, duration, until a clock time, while an app or PID runs, and
while a file downloads. Its configurable triggers cover Wi-Fi, running processes,
AC power, external displays, and weekly schedules. The original app's
[feature listing](https://apps.apple.com/us/app/amphetamine/id937984704) is the
reference.

On first start, the service creates `~/.config/keepawake/config.toml` from the
[laptop example](../config/keepawake/config.example.toml). Its example rules start
disabled. Click **Edit rules**, set the Wi-Fi SSID, and enable that rule:

```toml
version = 1
battery_floor = 20
keep_display_awake = false

[[rules]]
name = "Home Wi-Fi"
enabled = true
[rules.when]
wifi_ssid = "YOUR_WIFI_SSID"
```

Wi-Fi rules retain the last observed connection for 20 minutes after Wi-Fi
disconnects or its status cannot be read. Reconnecting resets this grace period;
connecting to a different SSID replaces the old connection immediately. Set
`wifi_grace_seconds` (default `1200`, `0` disables it) to adjust the delay, including
in existing configs. A daemon restart or wake clears Wi-Fi history, so grace
requires an observed connection first. Other rule conditions still apply during
grace: pausing or disabling a rule releases its hold.

Rules with `ac_power = true` keep matching for 20 minutes after UPower reports
battery power, because it can briefly misreport an unplug while the charger
stays in. Plugging back in resets the grace; the battery floor still applies.
Set `ac_grace_seconds` (default `1200`, `0` disables it) to adjust the delay.

All sessions and rules release their holds at or below the battery floor when
unplugged, and have no battery limit on AC. Manual sessions end at the floor;
automatic rules can reactivate when their conditions and power requirements match
again.

Hosts that set the Home Manager option `dotfiles.keepawake.deviceType = "desktop"`
start from the [desktop example](../config/keepawake/desktop.example.toml)
instead. It uses `device_type = "desktop"`, skips power monitoring, hides
battery and lid controls, and prevents suspend while connected to any Wi-Fi
network. Screen locking and monitor sleep remain enabled. Laptop configurations
default to `device_type = "laptop"` and retain battery protection. The service
copies the selected template whenever `~/.config/keepawake/config.toml` is
missing. Activation never overwrites an existing file, so edit it or delete it
and restart `dotfiles-keepawake.service`.

Each rule's `when` conditions use AND by default; `match = "any"` uses OR.
Supported conditions are `wifi_ssid` and `process` strings, `wifi_connected`,
`ac_power` and `external_display` booleans, and a `schedule` with `days`, `start`, and `end`.
Process names match the current user's processes, even in the background.
Schedules use local time, include their start and exclude their end. An overnight
window belongs to its start day. Rules may override `keep_display_awake` or
`allow_lid_closed`; both default to false. Configuration reloads every five
seconds. Invalid configuration releases all holds and shows the error.

The popup offers time presets, per-session end buttons, countdowns, and **Pause
all**. Ending a manual session leaves automatic rules active. Pausing temporarily
releases every hold; running timers still expire. Rules and controls are also
available from the terminal:

```sh
keepawake start                         # Indefinitely, subject to the battery floor
keepawake start --duration 1h30m
keepawake start --until 17:00            # Tomorrow if that time has already passed
keepawake start --process obs            # Process must already be running
keepawake start --pid 1234
keepawake start --file ~/Downloads/file.part --quiet-seconds 60
keepawake start --duration 2h --keep-display-awake --allow-lid-closed
keepawake status                        # JSON, including session IDs and rule reasons
keepawake stop --id SESSION_ID
keepawake stop                          # End all manual sessions
keepawake pause                         # Pause manual sessions and automatic rules
keepawake resume
keepawake check-config
```

File-download sessions watch an existing file's size and modification time.
They end after the configured quiet period or if the file disappears, including
when a browser renames its temporary file. A stalled download can therefore end
the session; this is not a browser download-progress API. End notifications can
be disabled with `notifications = false`.

The service gates hypridle's automatic suspend and display-off timeouts. It does
not block manual sleep, screen locking, or critical-battery hibernation. Optional
closed-lid sessions defer the undocked-laptop safety timer while power permits;
ordinary sessions leave that safety timer active. A missing, dead, or stale
daemon permits normal sleep. Changes to power and Wi-Fi are sampled every five
seconds, and a deferred idle action is retried every ten seconds. Sessions and
the pause state clear when the service stops, including at logout. Manual sessions
also end after system sleep; automatic rules reevaluate on wake.

State changes are logged to the user journal, including Wi-Fi loss/recovery,
grace start/expiry, power changes, rule/session holds, pause state, and read or
configuration errors. Unchanged polls are silent. Idle guards log why they allow
sleep, including missing, stale, or dead-daemon snapshots:

```sh
journalctl --user -u dotfiles-keepawake -u hypridle -u closed-lid-suspend-safety --since today
```

`keepawake status` includes the observed `wifi_ssids` and remaining grace seconds.
Logs contain local Wi-Fi and rule names; redact these before sharing.
