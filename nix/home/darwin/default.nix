{
  config,
  pkgs,
  username,
  ...
}:
{
  imports = [
    # Import all shared cross-platform modules
    ../shared

    # Darwin-specific modules
    ./ghostty.nix
    ./setup.nix
    ./t3code.nix
    ./openclaw-node.nix
    ./nightly-app-update.nix
  ];

  # Determinate owns the Nix installation, daemon, and configuration on macOS.
  # Do not let Home Manager generate nix.conf or add upstream Nix to PATH.
  nix = {
    enable = false;
    package = null;
  };

  # Determinate's daemon has no `nix.gc` of its own, so a weekly user agent
  # expires Home Manager generations and then collects the store, both after
  # 14 days. The NixOS hosts do the same through `nix.gc` in modules/default.nix.
  services.home-manager.autoExpire = {
    enable = true;
    frequency = "weekly";
    timestamp = "-14 days";
    store = {
      cleanup = true;
      options = "--delete-older-than 14d";
    };
  };

  # Force XDG paths on macOS (apps default to ~/Library/Application Support/ otherwise)
  xdg.enable = true;

  # Keep zsh dotfiles in ~ (not ~/.config/zsh) despite xdg.enable
  programs.zsh.dotDir = config.home.homeDirectory;

  home = {
    inherit username;
    homeDirectory = "/Users/${username}";
    packages = [ pkgs.flock ];
  };
}
