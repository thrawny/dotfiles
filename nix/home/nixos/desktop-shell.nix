# Noctalia and Dux, installed beside the custom Quickshell config while Jonas
# tries them. bin/desktop-shell starts one of the three and switches at runtime;
# dotfiles.desktopShell only picks the one a fresh login starts.
{
  config,
  lib,
  pkgs,
  theme,
  ...
}:
let
  c = theme.semantic;
  term = theme.terminal;
  ansiNames = [
    "black"
    "red"
    "green"
    "yellow"
    "blue"
    "magenta"
    "cyan"
    "white"
  ];
  ansi = colors: lib.listToAttrs (lib.zipListsWith lib.nameValuePair ansiNames colors);

  noctaliaPalette = {
    version = 2;
    base = "Monokai";
    dark = {
      primary = c.accent;
      on_primary = c.background;
      secondary = c.accentAlt;
      on_secondary = c.background;
      tertiary = c.success;
      on_tertiary = c.background;
      error = c.error;
      on_error = c.background;
      surface = c.background;
      on_surface = c.foreground;
      surface_container = c.surface;
      on_surface_variant = c.muted;
      outline_variant = c.border;
      shadow = c.background;
      hover = c.selection;
      on_hover = c.foreground;
      terminal = {
        inherit (term) background foreground;
        cursor = term.foreground;
        cursor_text = term.background;
        selection_bg = term.selection;
        selection_fg = term.foreground;
        normal = ansi term.normal;
        bright = ansi term.bright;
      };
    };
  };

  duxTheme = {
    name = "Monokai";
    dark = {
      primary = c.accent;
      primaryText = c.background;
      primaryContainer = c.selection;
      secondary = c.accentAlt;
      surface = c.background;
      surfaceText = c.foreground;
      surfaceVariant = c.selection;
      surfaceVariantText = c.muted;
      surfaceTint = c.accent;
      background = c.background;
      backgroundText = c.foreground;
      outline = c.border;
      surfaceContainerLowest = c.background;
      surfaceContainerLow = c.background;
      surfaceContainer = c.surface;
      surfaceContainerHigh = c.selection;
      surfaceContainerHighest = c.selection;
      error = c.error;
      warning = c.warning;
      success = c.success;
      info = theme.syntax.type;
    };
  };
  duxThemeFile = pkgs.writeText "dux-monokai.json" (builtins.toJSON duxTheme);
in
{
  options.dotfiles.desktopShell = lib.mkOption {
    type = lib.types.enum [
      "custom"
      "noctalia"
      "dux"
    ];
    default = "custom";
    description = ''
      Desktop shell a login starts when `desktop-shell use` has not picked one:
      the custom Quickshell config in shell/, Noctalia, or Dux.
    '';
  };

  config = {
    xdg.configFile."desktop-shell/default".text = config.dotfiles.desktopShell + "\n";

    programs.noctalia = {
      enable = true;
      systemd.enable = true;
      customPalettes.Monokai = noctaliaPalette;
      settings = {
        theme = {
          mode = "dark";
          source = "custom";
          custom_palette = "Monokai";
          # gtk.nix owns the GNOME colour-scheme preference.
          sync_color_scheme = false;
        };
        # wpaperd draws the wallpaper.
        wallpaper.enabled = false;
        # swayosd shows volume and brightness from the media keys.
        osd.kinds = {
          volume = false;
          brightness = false;
        };
        bar.default = {
          start = [
            "launcher"
            "workspaces"
          ];
          center = [ "clock" ];
          end = [
            "tray"
            "keyboard-layout"
            "clipboard"
            "notifications"
            "network"
            "bluetooth"
            "volume"
            "battery"
            "control-center"
            "session"
          ];
        };
      };
    };
    # desktop-shell starts it; a login must not start every shell.
    systemd.user.services.noctalia.Install.WantedBy = lib.mkForce [ ];

    home.packages = [ pkgs.dux-shell ];
    # Follows the unit dux-shell ships, without Install so nothing starts it
    # but desktop-shell.
    systemd.user.services.dms = {
      Unit = {
        Description = "Dux Modular Shell";
        PartOf = [ "graphical-session.target" ];
        After = [ "graphical-session.target" ];
        Before = [ "tray.target" ];
      };
      Service = {
        Type = "notify";
        BusName = "org.freedesktop.Notifications";
        NotifyAccess = "main";
        Environment = [ "QS_DISABLE_CRASH_HANDLER=1" ];
        ExecStart = "${lib.getExe pkgs.dux-shell} run --session";
        ExecReload = "${pkgs.coreutils}/bin/kill -USR1 $MAINPID";
        Restart = "on-failure";
        RestartForceExitStatus = "TEMPFAIL";
        SuccessExitStatus = "TEMPFAIL";
        RestartSec = 2;
        TimeoutStartSec = "90s";
        TimeoutStopSec = 10;
      };
    };
    # Dux merges config.d/*.json under settings.json, which stays writable for
    # its settings window.
    xdg.configFile."dms/config.d/dotfiles.json".text = builtins.toJSON {
      currentThemeName = "custom";
      customThemeFile = "${duxThemeFile}";
      # Its matugen templates would write themes for GTK, Ghostty, Hyprland
      # and other apps that Nix already themes.
      runDmsMatugenTemplates = false;
      runUserMatugenTemplates = false;
      osdVolumeEnabled = false;
      osdBrightnessEnabled = false;
    };
  };
}
