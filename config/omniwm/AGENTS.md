# OmniWM Notes

Workspace names must be numbers; `displayName` carries the labels main, web and code.

`settings.luau` and `shell.luau` are linked to `~/.config/omniwm/settings.luau` and `~/.config/omniwm/shell/shell.luau`. OmniWM reloads edits without `just switch`.
OmniWM writes `omniwm-config.d.luau` and `shell/omniwm.d.luau`, the Luau types for those files, on every start. Read them for valid keys and hotkey action IDs, and leave them unlinked.
Leave `toggleShellWidget.*` hotkeys out of `settings.luau` unless one gets a binding: OmniWM adds them, and a second copy makes it reject the whole file.
Bindings follow `config/hypr/lua/binds.lua` (niri-like), with the same Option-key chords where OmniWM has an equivalent.

Version 0.9 replaced the TOML config with Luau and converted it once at first start. A Homebrew update replaces the app on disk but not the running process: restart OmniWM after one, or `omniwmctl` fails with `protocol_mismatch`.
`shell-widgets/workspaces` is a fork of the default widget with an `alwaysShown` option. After an OmniWM update, check `omniwmctl query shell-widgets`: a `fallback` state means the fork broke. Re-fork it from `~/.config/omniwm/shell/default/widgets/workspaces` and reapply the lines marked `dotfiles:`.

Differences from the Hyprland binds:

- Every workspace uses the `niri` layout (scrolling columns). `toggleWorkspaceLayout` is unbound, as Hyprland's layout toggle is.
- Option+F toggles the full-width column and Option+Shift+F is OmniWM fullscreen. Option+Minus and Option+Equal resize the column by 10 percent, Option+Backslash cycles the 1/3, 1/2 and 2/3 presets. Option+Shift+Backslash balances the column widths (`balanceSizes`).
- Unavailable in 0.7.6: new Ghostty window (Option+Return), directional monitor focus, window groups' next (Option+Shift+G), Option+Shift+W (close the workspace) and Option+B.
- Number keys use fixed workspace IDs, not Hyprland's position in the workspace list. OmniWM's `switchWorkspaceSlot.N` counts per monitor, so it would move `code` off Option+3.
- Option+scroll has no workspace switch. Option+Shift+scroll scrolls columns (`scrollModifierKey`).
- Option+O toggles 1Password (scratchpad 1) and Option+P toggles Spotify (scratchpad 2). The `omniwm-scratchpads` launchd agent runs `scratchpad-assign` on every window change. A new slot needs an entry there, a hotkey and a label. Since 0.9 an app rule takes a `scratchpad` slot, which could replace the agent. Unlike Hyprland, the toggle does not launch a closed app.
- Monitors are placed by `[monitors] ranking`: first connected entry is the main monitor, the next is secondary. `code` (workspace 3) uses secondary.
