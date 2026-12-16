{
  config,
  dotfiles,
  ...
}:
let
  link = path: config.lib.file.mkOutOfStoreSymlink "${dotfiles}/config/omniwm/${path}";
in
{
  # OmniWM window manager configuration
  home.file.".config/omniwm/settings.luau".source = link "settings.luau";
  home.file.".config/omniwm/shell/shell.luau".source = link "shell.luau";
  # Forked from the Default profile to hide empty workspaces; see shell.luau.
  home.file.".config/omniwm/shell/widgets/workspaces".source = link "shell-widgets/workspaces";

  # Moves 1Password and Spotify windows into their scratchpad slots as they open.
  launchd.agents.omniwm-scratchpads = {
    enable = true;
    config = {
      ProgramArguments = [
        "/opt/homebrew/bin/omniwmctl"
        "watch"
        "windows-changed"
        "--reconnect"
        "--exec"
        "${dotfiles}/config/omniwm/scratchpad-assign"
      ];
      RunAtLoad = true;
      KeepAlive = true;
      ThrottleInterval = 10;
    };
  };
}
