# xremap configuration for Linux systems
# Replaces keyd for key remapping with per-app exclusion support
#
# One unit, gated by ConditionEnvironment on XDG_CURRENT_DESKTOP, runs the
# native xremap-hypr build. Hyprland handles the Alt-a app-jump chords as Lua
# submaps in config/hypr.
{
  pkgs,
  xremap-flake,
  ...
}:
let
  # A lone Alt tap reaches apps as nothing, so Electron apps don't open their
  # menu bar. xremap holds back the Alt press until another key interrupts
  # it, then sends Alt first, so keyboard chords are not delayed. It cannot
  # see touchpad clicks: for Alt+drag and Alt+scroll, Alt is sent at the
  # first kernel autorepeat (250 ms). The timeout sits just under that delay,
  # because a lone Alt released after it is sent as a plain Alt tap.
  loneAltSendsNothing = key: {
    held = key;
    alone = [ ];
    alone_timeout_millis = 240;
  };

  sharedModmap = [
    # xremap applies the first modmap entry that lists a key, so the swapped
    # Super_L carries the lone-Alt rule here instead of in the entry below.
    {
      name = "Built-in keyboard Alt/Super swap";
      device.only = [ "AT Translated Set 2 keyboard" ];
      remap = {
        "Alt_L" = "Super_L";
        "Super_L" = loneAltSendsNothing "Alt_L";
      };
    }
    {
      name = "Lone Alt tap sends nothing";
      remap = {
        "Alt_L" = loneAltSendsNothing "Alt_L";
        "Alt_R" = loneAltSendsNothing "Alt_R";
      };
    }
    {
      name = "Global key remaps";
      remap = {
        "CapsLock" = "Esc";
      };
    }
  ];

  sharedKeymap = [
    # ISO keyboard: make < key behave like Mac (` and ~)
    {
      name = "ISO keyboard grave/tilde (Mac-style)";
      remap = {
        "KEY_102ND" = "Grave";
        "Shift-KEY_102ND" = "Shift-Grave";
      };
    }
    {
      name = "Right Alt Hex dictation";
      remap = {
        "Alt_R-p".launch = [
          "hex"
          "dictation"
          "toggle"
        ];
        "Super_R-p".launch = [
          "hex"
          "dictation"
          "toggle"
        ];
      };
    }
    {
      name = "macOS-style shortcuts (exclude Ghostty, Herdr and Rex Rune)";
      application = {
        not = [
          "com.mitchellh.ghostty"
          "com.thrawny.GhosttyScratchpad"
          "Ghostty"
          "herdr-app"
          # Rex Rune takes Cmd keys itself (config/rex-rune/shortcuts.json).
          "dev.shuv.rex-rune"
        ];
      };
      remap = {
        # Copy/paste/cut/select all
        "Super-a" = "C-a";
        "Super-c" = "C-c";
        "Super-v" = "C-v";
        "Super-x" = "C-x";
        "Super-r" = "C-r";

        # Undo/redo
        "Super-z" = "C-z";
        "Super-Shift-z" = "C-Shift-z";

        # Find/save/close/new tab
        "Super-f" = "C-f";
        "Super-s" = "C-s";
        "Super-w" = "C-w";
        "Super-t" = "C-t";
        "Super-Alt-i" = "C-Shift-i";

        # Navigation with Arrows (macOS-style)
        "Super-Up" = "C-Home";
        "Super-Down" = "C-End";

        # Text selection with Shift+Arrows
        "Super-Shift-Left" = "Shift-Home";
        "Super-Shift-Right" = "Shift-End";
        "Super-Shift-Up" = "C-Shift-Home";
        "Super-Shift-Down" = "C-Shift-End";
      };
    }
  ];

  hyprConfigFile = (pkgs.formats.yaml { }).generate "xremap-hypr.yml" {
    modmap = sharedModmap;
    keymap = sharedKeymap;
  };

  xremapHypr = xremap-flake.packages.${pkgs.stdenv.hostPlatform.system}.xremap-hypr;
in
{
  systemd.user.services.xremap-hypr = {
    Unit = {
      Description = "xremap (Hyprland variant)";
      # uwsm may or may not suffix the desktop name; accept both (|-prefixed
      # conditions of the same type are ORed).
      ConditionEnvironment = [
        "|XDG_CURRENT_DESKTOP=Hyprland"
        "|XDG_CURRENT_DESKTOP=Hyprland:uwsm"
      ];
      PartOf = [ "graphical-session.target" ];
      After = [ "graphical-session.target" ];
    };
    Service = {
      Type = "simple";
      ExecStart = "${xremapHypr}/bin/xremap --watch ${hyprConfigFile}";
    };
    Install.WantedBy = [ "graphical-session.target" ];
  };
}
