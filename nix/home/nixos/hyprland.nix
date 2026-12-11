# Hyprland uses mutable Lua config; edits reload without a NixOS switch.
# hyprlock.conf remains Home Manager generated in hyprlock.nix.
{
  config,
  dotfiles,
  pkgs,
  quotabar,
  ...
}:
let
  quotabarPackage = quotabar.packages.${pkgs.stdenv.hostPlatform.system}.default;
  clipboardImagePackage = pkgs.callPackage ../../packages/shell-clipboard-image.nix { };
  # Apps the shell launches, such as the Herdr app and the hc core it
  # starts, inherit this PATH, so it extends the session's PATH (which UWSM
  # fills with home.sessionPath) rather than replacing it. The project
  # picker calls hyprland-project from the mutable checkout.
  shellScript = pkgs.writeShellScript "dotfiles-shell" ''
    export PATH="${
      pkgs.lib.makeBinPath [
        quotabarPackage
        clipboardImagePackage
      ]
    }''${PATH:+:$PATH}:${dotfiles}/bin:/etc/profiles/per-user/${config.home.username}/bin:/run/current-system/sw/bin"
    exec ${pkgs.quickshell}/bin/quickshell -c dotfiles
  '';
in
{
  home.packages = [
    pkgs.cliphist
    pkgs.hyprshot
    pkgs.quickshell
    quotabarPackage
    clipboardImagePackage
  ];

  services.hyprpolkitagent.enable = true;
  # UWSM exports XDG_CURRENT_DESKTOP before starting the session.
  systemd.user.services.hyprpolkitagent.Unit.ConditionEnvironment = "XDG_CURRENT_DESKTOP=Hyprland";

  # Started by Hyprland; stopped when the graphical session ends.
  systemd.user.services.dotfiles-shell = {
    Unit = {
      Description = "Dotfiles Quickshell desktop shell";
      PartOf = [ "graphical-session.target" ];
      Wants = [
        "dotfiles-keepawake.service"
        "shell-clipboard-text.service"
        "shell-clipboard-image.service"
      ];
      After = [
        "graphical-session.target"
        "dotfiles-keepawake.service"
      ];
    };
    Service = {
      # Quickshell selects its network backend once. During a switch it can
      # otherwise start before NetworkManager returns and stay offline forever.
      # Wait for daemon startup, not connectivity, so offline sessions still work.
      ExecStartPre = "${pkgs.networkmanager}/bin/nm-online --quiet --wait-for-startup --timeout=30";
      ExecStart = "${shellScript}";
      # Apps launched with execDetached must survive shell restarts.
      KillMode = "process";
      Restart = "on-failure";
      RestartSec = 2;
    };
  };

  # The same config without its bar, so the Alt+P project picker keeps
  # working while Noctalia or Dux draws the bar. bin/desktop-shell starts it
  # next to those shells.
  systemd.user.services.dotfiles-picker = {
    Unit = {
      Description = "Dotfiles Quickshell launcher and project picker without the bar";
      PartOf = [ "graphical-session.target" ];
      Conflicts = [ "dotfiles-shell.service" ];
      Wants = [
        "shell-clipboard-text.service"
        "shell-clipboard-image.service"
      ];
      After = [ "graphical-session.target" ];
    };
    Service = {
      Environment = [ "DOTFILES_SHELL_BAR=0" ];
      ExecStart = "${shellScript}";
      KillMode = "process";
      Restart = "on-failure";
      RestartSec = 2;
    };
  };

  systemd.user.services.shell-clipboard-text = {
    Unit = {
      Description = "Record text clipboard history";
      PartOf = [ "graphical-session.target" ];
      After = [ "graphical-session.target" ];
    };
    Service = {
      ExecStart = "${pkgs.wl-clipboard}/bin/wl-paste --type text --watch ${pkgs.cliphist}/bin/cliphist store";
      Restart = "on-failure";
      RestartSec = 2;
      UMask = "0077";
    };
  };

  systemd.user.services.shell-clipboard-image = {
    Unit = {
      Description = "Record image clipboard history";
      PartOf = [ "graphical-session.target" ];
      After = [ "graphical-session.target" ];
    };
    Service = {
      ExecStart = "${pkgs.wl-clipboard}/bin/wl-paste --type image --watch ${pkgs.cliphist}/bin/cliphist store";
      Restart = "on-failure";
      RestartSec = 2;
      UMask = "0077";
    };
  };

  home.file = {
    ".config/quickshell/dotfiles".source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/shell";
    ".config/hypr/hyprland.lua".source =
      config.lib.file.mkOutOfStoreSymlink "${dotfiles}/config/hypr/hyprland.lua";
    ".config/hypr/lua".source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/config/hypr/lua";
    # lua_ls settings and types, also when the file is opened from ~/.config.
    ".config/hypr/.luarc.json".source =
      config.lib.file.mkOutOfStoreSymlink "${dotfiles}/config/hypr/.luarc.json";
  };
}
