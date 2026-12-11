{
  config,
  configSource,
  lib,
  pkgs,
  rex,
  rex-rune,
  ...
}:
let
  cfg = config.dotfiles.rex;
  rexRune = rex-rune.packages.${pkgs.stdenv.hostPlatform.system}.default;
  ghostty = config.programs.ghostty.settings;
  # Home Manager normalizes Ghostty settings to lists. Ghostty uses the last
  # value of a setting, and the first font family (the rest are fallbacks).
  setting = key: lib.last (lib.toList ghostty.${key});
  optionAsAlt = lib.last (lib.toList (ghostty.macos-option-as-alt or false));
  # The Rex app's look: Ghostty's colors, font and padding, with the sidebar
  # on the left. scripts/rex-app-defaults.py writes it into the app's defaults.
  appLook = pkgs.writeText "rex-app-look.json" (
    builtins.toJSON {
      name = "Dotfiles Monokai";
      colors = {
        background = setting "background";
        foreground = setting "foreground";
        cursor = setting "cursor-color";
        cursorText = setting "cursor-text";
        selectionBackground = setting "selection-background";
        selectionForeground = setting "selection-foreground";
      };
      # Ghostty's palette entries read N=#RRGGBB, in order.
      ansi = map (entry: lib.last (lib.splitString "=" entry)) (lib.toList ghostty.palette);
      # Each setting is a defaults key and { <defaults write type> = value; }.
      settings = {
        "Workspace.appearance".string = "dark";
        # Rex's default puts the tabs above the panes, with no sidebar.
        "Workspace.tabStyle".string = "vertical";
        "Workspace.sidebarPosition".string = "left";
        "Workspace.playsProgramActivitySounds".bool = false;
        # Unfocused panes keep full opacity; the border in the theme's red marks the active one.
        "Workspace.inactivePaneContentOpacity".float = 1;
        "Workspace.inactivePaneSurfaceOpacity".float = 1;
        "Workspace.showsActivePaneBorder".bool = true;
        "Workspace.activePaneBorderColor".string = "red";
        "Workspace.terminalFontName".string = lib.head (lib.toList ghostty.font-family);
        "Workspace.terminalFontPointSize".float = setting "font-size";
        "Workspace.terminalPaddingX".float = setting "window-padding-x";
        "Workspace.terminalPaddingY".float = setting "window-padding-y";
        "Workspace.terminalSynthesizesMissingStyles".bool = setting "font-synthetic-style";
        "Workspace.terminalOptionKeyBehavior".string = if optionAsAlt then "actsAsAlt" else "automatic";
      }
      # The app stores an unblinking cursor as a custom interval of 0.
      // lib.optionalAttrs (!setting "cursor-style-blink") {
        "Workspace.terminalCursorBlinkIntervalMilliseconds".int = 0;
        "Workspace.terminalCursorBlinkUsesCustomInterval".bool = false;
      };
    }
  );
in
{
  imports = [ rex.homeManagerModules.default ];

  options.dotfiles.rex = {
    enable = lib.mkEnableOption "the Rex CLI and the shared init.lua";
    server = lib.mkEnableOption "a personal Rex server that clients reach over SSH (Linux)";
    client = {
      enable = lib.mkEnableOption "Rex Rune, an unofficial Rex client for Linux, opened with the graphical session";
      endpoint = lib.mkOption {
        type = lib.types.str;
        example = "ssh://user@host";
        description = "The Rex server Rex Rune opens at login, as `rex-rune --endpoint` takes it.";
      };
    };
  };

  config = lib.mkIf cfg.enable {
    programs.rex.enable = true;
    # The guard needs programs.ssh, and ~/.ssh/config is hand-owned. Without
    # it Rex terminals keep TERM=xterm-256color, which every host knows.
    programs.rex.sshGuard = false;
    services.rex.enable = cfg.server;

    assertions = [
      {
        assertion = cfg.client.enable -> pkgs.stdenv.hostPlatform.isLinux;
        message = "dotfiles.rex.client: Rex Rune publishes Linux builds only.";
      }
    ];
    home.packages = lib.mkIf cfg.client.enable [ rexRune ];
    # Rex Rune puts its own keys on Ctrl off macOS. This file moves them to
    # Cmd (Super), as Rex for Mac has them. Mutable, so an edit applies when
    # the window regains focus.
    xdg.configFile."rex-rune/shortcuts.json" = lib.mkIf cfg.client.enable {
      source = configSource "rex-rune/shortcuts.json";
    };
    # Hyprland's autostart opens the client at login. A WantedBy target would
    # make every Home Manager switch reopen a closed window. Closing it ends
    # the service until the next login; the sessions stay on the server.
    systemd.user.services.rex-rune = lib.mkIf cfg.client.enable {
      Unit = {
        Description = "Rex Rune, a Rex client";
        PartOf = [ "graphical-session.target" ];
        After = [ "graphical-session.target" ];
        # A client that crashes at launch gives up after three tries.
        StartLimitIntervalSec = 60;
        StartLimitBurst = 3;
      };
      Service = {
        ExecStart = "${rexRune}/bin/rex-rune --endpoint ${lib.escapeShellArg cfg.client.endpoint}";
        Slice = "app-graphical.slice";
        Restart = "on-failure";
        RestartSec = 5;
      };
    };

    # Mutable, so `rex config reload` applies an edit without a switch.
    xdg.configFile."rex/init.lua" = {
      source = configSource "rex/init.lua";
      # Replace a hand-made copy instead of failing activation.
      force = true;
    };
    # The focus watcher that init.lua starts with `rex do`.
    xdg.configFile."rex/visits.lua".source = configSource "rex/visits.lua";
    # lua_ls settings and the Rex API types, also when init.lua is opened from
    # ~/.config.
    xdg.configFile."rex/.luarc.json".source = configSource "rex/.luarc.json";
    xdg.configFile."rex/types".source = configSource "rex/types";

    # Rex reads init.lua only when its server starts or is told to reload, so
    # a running server keeps old keys and actions after an edit. Reload it on
    # every switch, without starting a server that is not running.
    home.activation.rexConfigReload = lib.hm.dag.entryAfter [ "linkGeneration" ] ''
      if ! $DRY_RUN_CMD ${config.programs.rex.package}/bin/rex --autostart=false --timeout 5s \
        config reload >/dev/null 2>&1; then
        echo "rex: init.lua not reloaded; no server running, or it refused"
      fi
    '';

    # The app owns its settings, so this rewrites only the look on each
    # switch. A running app shows it after a restart.
    home.activation.rexAppLook = lib.mkIf pkgs.stdenv.hostPlatform.isDarwin (
      lib.hm.dag.entryAfter [ "writeBoundary" ] ''
        $DRY_RUN_CMD ${pkgs.python3}/bin/python3 -I ${../../../scripts/rex-app-defaults.py} ${appLook}
      ''
    );

    # Releases Cmd+H to init.lua's previous-tab key, as Ghostty's menu is
    # released for Herdr. Cmd+M's Minimize is released for every app.
    home.activation.unbindRexMenuShortcuts = lib.mkIf pkgs.stdenv.hostPlatform.isDarwin (
      lib.hm.dag.entryAfter [ "writeBoundary" ] ''
        $DRY_RUN_CMD /usr/bin/defaults write com.superlogical.rex NSUserKeyEquivalents \
          -dict-add "Hide Rex" '\0'
      ''
    );

    # Rex puts the running server's own rex first on PATH in its terminals.
    # The macOS profile above re-prepends the Nix profile, which would put this
    # pinned CLI ahead of the app's newer one, so restore Rex's choice.
    programs.zsh.profileExtra = lib.mkIf pkgs.stdenv.hostPlatform.isDarwin (
      lib.mkAfter ''
        if [ -n "''${REX_BIN_DIR:-}" ]; then
          path=("$REX_BIN_DIR" $path)
        fi
      ''
    );
  };
}
