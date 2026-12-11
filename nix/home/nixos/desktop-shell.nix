# Noctalia, Dux and Wayle, installed beside the custom Quickshell config while Jonas
# tries them. bin/desktop-shell starts one of the four and switches at runtime;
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
      inherit (c) error;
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

  # The provider logos for the agent-usage widgets, coloured like the custom
  # bar's quota buttons.
  quotaColors = theme.applications.quotabar;
  quotaLogos = pkgs.runCommand "quota-logos" { } ''
    mkdir $out
    sed 's/currentColor/${quotaColors.claudeIcon}/' ${../../../shell/assets/claude.svg} > $out/claude.svg
    sed 's/currentColor/${quotaColors.codexIcon}/' ${../../../shell/assets/openai.svg} > $out/openai.svg
  '';
  withLogos =
    name: plugins: widget:
    pkgs.runCommand name { } ''
      cp -r ${plugins} $out
      chmod -R u+w $out
      cp ${quotaLogos}/*.svg $out/${widget}/
    '';
  noctaliaPlugins = withLogos "noctalia-plugins" ../../../config/noctalia/plugins "agent-usage";
  duxPlugins = withLogos "dux-plugins" ../../../config/dux/plugins "dotfilesAgentUsage";
  duxPluginIds = builtins.attrNames (builtins.readDir ../../../config/dux/plugins);

  # Wayle's custom modules show symbolic icons from its own icon folder.
  wayleIcons = pkgs.runCommand "wayle-icons" { } ''
    export XDG_DATA_HOME=$out XDG_CONFIG_HOME=$TMPDIR HOME=$TMPDIR
    # wayle builds its HTTP client before parsing the command.
    export SSL_CERT_FILE=${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt
    ${lib.getExe' pkgs.wayle "wayle"} icons import ${../../../shell/assets/claude.svg} claude
    ${lib.getExe' pkgs.wayle "wayle"} icons import ${../../../shell/assets/openai.svg} openai
  '';
  jq = lib.getExe pkgs.jq;
  agentUsageModule = provider: icon: color: {
    id = provider;
    command = "quotabar snapshot | ${jq} -c --arg provider ${provider} -f ${../../../config/wayle/agent-usage.jq}";
    interval-ms = 30000;
    icon-name = icon;
    icon-color = color;
    icon-bg-color = "transparent";
    label-color = "fg-default";
  };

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
      "noctalia"
      "dux"
      "wayle"
    ];
    default = "custom";
    description = ''
      Desktop shell a login starts when `desktop-shell use` has not picked one:
      the custom Quickshell config in shell/, Noctalia, Dux or Wayle.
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
        # The official and community sources are Noctalia's defaults; listing
        # any source replaces them.
        plugins.source = [
          {
            name = "official";
            kind = "git";
            location = "https://github.com/noctalia-dev/official-plugins";
          }
          {
            name = "community";
            kind = "git";
            location = "https://github.com/noctalia-dev/community-plugins";
          }
          {
            name = "dotfiles";
            kind = "path";
            location = "${noctaliaPlugins}";
          }
        ];
        plugins.enabled = [
          "dotfiles/keepawake"
          "dotfiles/agent-usage"
          "dotfiles/projects"
        ];
        # wpaperd draws the wallpaper.
        wallpaper.enabled = false;
        # swayosd shows volume and brightness from the media keys.
        osd.kinds = {
          volume = false;
          brightness = false;
        };
        # Show Hyprland's workspace names, such as web and code, not numbers.
        widget.workspaces = {
          label_source = "name";
          show_labels = true;
          max_label_chars = 12;
          focused_color = "primary";
          occupied_color = "surface_container";
          empty_color = "surface_container";
        };
        # Icons only, like the custom bar on the laptop screen; the tray
        # opens as a drawer.
        widget.tray.drawer = true;
        widget.network.show_label = false;
        widget.volume.show_label = false;
        # The custom bar's coffee cup, from config/noctalia/plugins.
        widget.keepawake.type = "dotfiles/keepawake:widget";
        widget.agent-claude = {
          type = "dotfiles/agent-usage:widget";
          provider = "claude";
        };
        # Closer to the custom bar: its font and height, full width, no
        # shadows, blur or animations.
        shell = {
          font_family = "CaskaydiaMono Nerd Font";
          popup_shadows = false;
          animation.enabled = false;
        };
        bar.default = {
          thickness = 30;
          radius = 0;
          margin_ends = 0;
          padding = 8;
          shadow = false;
          contact_shadow = false;
          compositor_blur = false;
          concave_edge_corners = false;
          font_family = "CaskaydiaMono Nerd Font";
          font_weight = 700;
          start = [
            "launcher"
            "workspaces"
          ];
          center = [ "clock" ];
          # The control center holds Bluetooth and the session actions.
          end = [
            "agent-claude"
            "tray"
            "keepawake"
            "notifications"
            "network"
            "volume"
            "battery"
            "control-center"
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
      # Closer to the custom bar: its font, 24-hour clock, no motion or
      # elevation.
      fontFamily = "CaskaydiaMono Nerd Font";
      monoFontFamily = "CaskaydiaMono Nerd Font";
      fontWeight = 700;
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
          leftWidgets = [
            "launcherButton"
            # Labels such as "1: web".
            {
              id = "workspaceSwitcher";
              enabled = true;
              showWorkspaceIndex = true;
              showWorkspaceName = true;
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

    # Wayle has no launcher, so Super+Space and Alt+P use the custom shell's
    # through dotfiles-picker.service.
    services.wayle = {
      enable = true;
      settings = {
        general = {
          font-sans = "CaskaydiaMono Nerd Font";
          font-mono = "CaskaydiaMono Nerd Font";
        };
        styling = {
          theme-provider = "wayle";
          palette = {
            bg = c.background;
            inherit (c) surface;
            elevated = c.selection;
            fg = c.foreground;
            fg-muted = c.muted;
            primary = c.accent;
            red = c.error;
            yellow = c.warning;
            green = c.success;
            blue = theme.syntax.type;
          };
        };
        # wpaperd draws the wallpaper and swayosd shows the media keys.
        wallpaper.engine-enabled = false;
        osd.enabled = false;
        bar = {
          # About the custom bar's height on the z13.
          scale = 0.8;
          padding = 0.2;
          button-label-padding = 0.7;
          button-variant = "basic";
          button-bg-opacity = 0;
          button-label-weight = "bold";
          dropdown-shadow = false;
          layout = [
            {
              monitor = "*";
              left = [ "hyprland-workspaces" ];
              center = [ "clock" ];
              right = [
                "custom-claude"
                "systray"
                "custom-keepawake"
                "notifications"
                "network"
                "volume"
                "battery"
                "dashboard"
              ];
            }
          ];
        };
        modules = {
          hyprland-workspaces = {
            label-use-name = true;
            show-special = false;
            active-color = "accent";
          };
          clock = {
            format = "%H:%M · %Y-%m-%d";
            icon-show = false;
            label-color = "fg-default";
          };
          # One colour for the status icons; the defaults give each its own.
          notifications = {
            label-show = false;
            icon-color = "fg-default";
          };
          network = {
            label-show = false;
            icon-color = "fg-default";
          };
          volume = {
            label-show = false;
            icon-color = "fg-default";
          };
          battery = {
            icon-color = "fg-default";
            label-color = "fg-default";
          };
          dashboard = {
            icon-color = "fg-default";
            dropdown-lock-command = "pidof hyprlock || hyprlock";
          };
          custom = [
            (agentUsageModule "claude" "cm-claude-symbolic" quotaColors.claudeIcon)
            {
              id = "keepawake";
              command = "keepawake status | ${jq} -c -f ${../../../config/wayle/keepawake.jq}";
              interval-ms = 5000;
              label-show = false;
              icon-map = {
                on = "tb-coffee-symbolic";
                off = "tb-coffee-off-symbolic";
              };
              # index.scss mutes the cup while nothing keeps the machine awake.
              icon-color = "accent";
              icon-bg-color = "transparent";
              # The battery floor refuses a toggle; say why.
              left-click = ''out=$(keepawake toggle 2>&1) || notify-send "Keep awake" "$out"'';
              on-action = "keepawake status | ${jq} -c -f ${../../../config/wayle/keepawake.jq}";
            }
          ];
        };
      };
    };
    systemd.user.services.wayle.Install.WantedBy = lib.mkForce [ ];
    xdg.configFile."wayle/styles/index.scss".source = ../../../config/wayle/index.scss;
    xdg.dataFile."wayle/icons" = {
      source = "${wayleIcons}/wayle/icons";
      recursive = true;
    };
  };
}
