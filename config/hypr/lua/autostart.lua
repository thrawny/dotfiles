-- Session autostart (exec-once equivalent). wpaperd is a systemd user service
-- and starts on its own (via uwsm's graphical-session.target).

local home = os.getenv("HOME")

hl.on("hyprland.start", function()
	hl.exec_cmd("swayosd-server")
	-- Starts the chosen shell: custom Quickshell with mako, or Dux.
	hl.exec_cmd("desktop-shell start")
	-- Rex Rune, where the host's Home Manager config installs its unit.
	hl.exec_cmd("systemctl --user cat rex-rune.service >/dev/null 2>&1 && systemctl --user start rex-rune.service")

	hl.dispatch(hl.dsp.exec_cmd("ghostty +new-window --working-directory=" .. home .. "/dotfiles", {
		workspace = "3",
	}))
	hl.dispatch(hl.dsp.exec_cmd("helium --profile-directory=Default", { workspace = "2" }))
end)
