# Dux, installed beside the custom Quickshell config. bin/desktop-shell starts
# one of the two and switches at runtime; dotfiles.desktopShell only picks the
# one a fresh login starts.
{
  config,
  lib,
  pkgs,
  theme,
  ...
}:
let
  c = theme.semantic;
  duxTheme = {
    name = "Monokai";
    dark = {
      primary = c.accent;
      primaryText = c.background;
      secondary = c.accentAlt;
      surface = c.background;
      surfaceText = c.foreground;
      surfaceVariant = c.surface;
      surfaceVariantText = c.muted;
      surfaceTint = c.accent;
      inherit (c) background;
      backgroundText = c.foreground;
      outline = c.border;
      # Neutral greys like the custom launcher: rows on the background, the
      # search field and the selected row one step lighter. Dux tints these
      # with the accent when they are left out.
      surfaceContainerLowest = c.background;
      surfaceContainerLow = c.background;
      surfaceContainer = c.background;
      surfaceContainerHigh = c.surface;
      surfaceContainerHighest = c.surface;
      selectedContainer = c.surface;
      onSelectedContainer = c.foreground;
      softPrimaryContainer = c.surface;
      onPrimaryContainer = c.accent;
      inherit (c) error warning success;
      info = theme.syntax.type;
    };
  };
  duxThemeFile = pkgs.writeText "dux-monokai.json" (builtins.toJSON duxTheme);

  # The provider logos for the agent-usage widget, coloured like the custom
  # bar's quota buttons.
  quotaColors = theme.applications.quotabar;
  quotaLogos = pkgs.runCommand "quota-logos" { } ''
    mkdir $out
    sed 's/currentColor/${quotaColors.claudeIcon}/' ${../../../shell/assets/claude.svg} > $out/claude.svg
    sed 's/currentColor/${quotaColors.codexIcon}/' ${../../../shell/assets/openai.svg} > $out/openai.svg
  '';
  duxPlugins = pkgs.runCommand "dux-plugins" { } ''
    cp -r ${../../../config/dux/plugins} $out
    chmod -R u+w $out
    cp ${quotaLogos}/*.svg $out/dotfilesAgentUsage/
  '';
  duxPluginIds = builtins.attrNames (builtins.readDir ../../../config/dux/plugins);

  # Dux runs `dms` and `qs` from PATH.
  duxStart = pkgs.writeShellScript "dux-shell" ''
    export PATH="${
      lib.makeBinPath [
        pkgs.dux-shell
        pkgs.quickshell
      ]
    }''${PATH:+:$PATH}"
    exec ${lib.getExe pkgs.dux-shell} run --session
  '';
in
{
  options.dotfiles.desktopShell = lib.mkOption {
    type = lib.types.enum [
      "custom"
      "dux"
    ];
    default = "custom";
    description = ''
      Desktop shell a login starts when `desktop-shell use` has not picked one:
      the custom Quickshell config in shell/ or Dux.
    '';
  };

  config = {
    xdg.configFile."desktop-shell/default".text = config.dotfiles.desktopShell + "\n";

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
        ExecStart = "${duxStart}";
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
    # its settings window. A key set here replaces the settings.json value
    # whole, so barConfigs here freezes the bar layout.
    xdg.configFile."dms/config.d/dotfiles.json".text = builtins.toJSON {
      currentThemeName = "custom";
      customThemeFile = "${duxThemeFile}";
      # Its matugen templates would write themes for GTK, Ghostty, Hyprland
      # and other apps that Nix already themes.
      runDmsMatugenTemplates = false;
      runUserMatugenTemplates = false;
      osdVolumeEnabled = false;
      osdBrightnessEnabled = false;
      # wpaperd draws the wallpaper.
      screenPreferences.wallpaper = [ ];
      # hyprlock stays the locker. Dux would otherwise take the session lock
      # that hypridle's hyprlock holds, and crash.
      loginctlLockIntegration = false;
      customPowerActionLock = "pidof hyprlock || hyprlock";
      # Inter for the interface, Caskaydia for monospace text. Closer to the
      # custom bar: 24-hour clock, no motion or elevation.
      fontFamily = "Inter Variable";
      monoFontFamily = "CaskaydiaMono Nerd Font";
      fontWeight = 500;
      clockFormat = "24h";
      clockDateFormat = "yyyy-MM-dd";
      reduceMotion = true;
      barElevationEnabled = false;
      modalElevationEnabled = false;
      # Dux fills the keys a bar leaves out from its defaults.
      barConfigs = [
        {
          id = "default";
          name = "Main Bar";
          enabled = true;
          visible = true;
          position = 0;
          screenPreferences = [ "all" ];
          showOnLastDisplay = true;
          attachToScreenEdge = true;
          squareCorners = true;
          # Dux's default is 2, a 38px bar; 1 makes it 37px. At 36px and
          # below, Dux drops the bar's text a size.
          innerPadding = 1;
          leftWidgets = [
            "launcherButton"
            # Names only, such as "web"; an unnamed workspace shows its number.
            {
              id = "workspaceSwitcher";
              enabled = true;
              showWorkspaceIndex = false;
              showWorkspaceName = true;
              # Dux paints urgent workspaces in the theme's error colour, the
              # same pink as the selected one. Use Monokai's blue instead. The
              # custom bar's darker urgentBg is dimmer than Dux's idle pills.
              workspaceUrgentColorMode = "custom";
              workspaceUrgentCustomColor = theme.syntax.type;
            }
          ];
          centerWidgets = [ "clock" ];
          # The control center holds network, volume and Bluetooth.
          rightWidgets = [
            "dotfilesAgentUsage"
            "systemTray"
            "dotfilesKeepawake"
            "notificationButton"
            {
              id = "keyboard_layout_name";
              enabled = true;
              keyboardLayoutNameCompactMode = true;
            }
            "battery"
            "controlCenterButton"
          ];
        }
      ];
    };
    # The keep-awake, agent-usage and projects plugins from config/dux/plugins.
    # Linked file by file, so plugins installed from Dux's store still fit.
    xdg.configFile."dms/plugins" = {
      source = duxPlugins;
      recursive = true;
    };
    # Dux keeps plugin state in a writable file; enable ours without
    # dropping what its settings window wrote.
    home.activation.enableDuxPlugins = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      settings="${config.xdg.configHome}/dms/plugin_settings.json"
      mkdir -p "$(dirname "$settings")"
      [ -s "$settings" ] || echo '{}' > "$settings"
      ${lib.getExe pkgs.jq} '${
        lib.concatMapStringsSep " | " (id: ".${id}.enabled = true") duxPluginIds
      }' "$settings" > "$settings.tmp"
      mv "$settings.tmp" "$settings"
    '';
  };
}
