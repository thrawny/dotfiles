-- Look, input, and layout options:
-- Molokai borders, 8px gaps, rounded corners, flat mouse profile, au/se layout.

local home = os.getenv("HOME")

hl.env("XCURSOR_THEME", "Adwaita")
hl.env("XCURSOR_SIZE", "16")
hl.env("HYPRCURSOR_SIZE", "16")
hl.env("GDK_BACKEND", "wayland,x11,*")
hl.env("QT_QPA_PLATFORM", "wayland;xcb")
hl.env("SDL_VIDEODRIVER", "wayland")
hl.env("MOZ_ENABLE_WAYLAND", "1")
-- Also export these to systemd and D-Bus: apps started by the shell's
-- launcher (a systemd user service) would otherwise run under XWayland,
-- unscaled because of force_zero_scaling.
hl.env("ELECTRON_OZONE_PLATFORM_HINT", "wayland", true)
hl.env("NIXOS_OZONE_WL", "1", true)
hl.env("EDITOR", "nvim")
hl.env("HYPRSHOT_DIR", home .. "/Screenshots")

-- Preferred resolution and automatic placement; override per host in host.lua.
hl.monitor({ output = "", mode = "preferred", position = "auto", scale = 1 })
-- Z13 laptop panel scale; external screens stay at 100%.
hl.monitor({ output = "eDP-1", mode = "preferred", position = "auto", scale = 5 / 3 })

hl.config({
	cursor = {
		enable_hyprcursor = false,
	},

	general = {
		layout = "scrolling",
		gaps_in = 4,
		gaps_out = 8,
		border_size = 2,
		["col.active_border"] = "rgba(f92672ee)",
		["col.inactive_border"] = "rgba(3a3a3aaa)",
		-- Drag a window border to resize it, no modifier needed.
		resize_on_border = true,
		extend_border_grab_area = 15,
		hover_icon_on_border = true,
		allow_tearing = false,
	},

	scrolling = {
		column_width = 0.5,
		explicit_column_widths = "0.333, 0.5, 0.667, 1.0",
		-- A lone window keeps its column width instead of spanning the screen (niri behavior).
		fullscreen_on_one_column = false,
		focus_fit_method = 1,
		follow_focus = true,
		wrap_focus = false,
		wrap_swapcol = false,
	},

	decoration = {
		rounding = 12,
		inactive_opacity = 0.9,
		shadow = {
			enabled = false,
			range = 15,
			render_power = 3,
			color = "rgba(00000077)",
		},
		blur = {
			enabled = true,
			size = 5,
			passes = 2,
		},
	},

	-- Only window movement is animated; see the animation leaves below.
	animations = {
		enabled = true,
	},

	input = {
		kb_layout = "au,se",
		kb_options = "caps:escape",
		numlock_by_default = true,
		repeat_rate = 30,
		repeat_delay = 200,
		follow_mouse = 1,
		sensitivity = 0,
		accel_profile = "flat",
		touchpad = {
			natural_scroll = true,
			scroll_factor = 0.3,
			tap_to_click = true,
			clickfinger_behavior = true,
			disable_while_typing = false,
		},
	},

	misc = {
		disable_hyprland_logo = true,
		disable_splash_rendering = true,
		focus_on_activate = false,
	},

	xwayland = {
		force_zero_scaling = true,
	},

	ecosystem = {
		no_update_news = true,
	},
})

-- Raise touchpad acceleration without changing the flat mouse profile.
hl.device({
	name = "snsl0028:00-2c2f:0028-touchpad",
	accel_profile = "adaptive",
})

-- Keep other transitions instant, with a short ease-out for scrolling columns.
hl.animation({ leaf = "global", enabled = false })
hl.curve("scrollEase", {
	type = "bezier",
	points = { { 0, 0 }, { 0.58, 1 } },
})
hl.animation({ leaf = "windowsMove", enabled = true, speed = 1.5, bezier = "scrollEase" })
