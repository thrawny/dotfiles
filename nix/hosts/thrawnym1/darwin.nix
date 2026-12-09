{ lib, ... }:
let
  host = import ./default.nix;
in
{
  imports = [ ./linux-builder.nix ];

  nixpkgs.hostPlatform = "aarch64-darwin";
  system.stateVersion = 6;
  system.primaryUser = host.username;
  networking.hostName = "thrawnym1";
  networking.localHostName = "thrawnym1";
  users.users.${host.username}.home = "/Users/${host.username}";

  # Determinate continues to own the Nix daemon and nix.conf.
  nix.enable = false;
  programs.zsh = {
    enable = true;
    # Home Manager runs compinit and Starship draws the prompt. Left on, these
    # repeat both in /etc/zshrc for every interactive shell.
    enableGlobalCompInit = false;
    promptInit = "";
  };

  services.tailscale.enable = true;
  launchd.daemons.tailscaled.serviceConfig.KeepAlive = true;

  # tailscaled writes this resolver itself and refuses the store-backed symlink.
  environment.etc."resolver/ts.net".enable = false;
  system.activationScripts.etc.text = lib.mkAfter ''
    if [ ! -e /etc/resolver/ts.net ]; then
      mkdir -p /etc/resolver
      printf 'nameserver 100.100.100.100\n' > /etc/resolver/ts.net
      chmod 644 /etc/resolver/ts.net
    fi
  '';
}
