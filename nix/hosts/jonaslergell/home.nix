{ pkgs, ... }:

{
  imports = [
    ../../home/darwin/default.nix
    ../../home/darwin/omniwm.nix
    ./gita.nix
    ./herdr.nix
  ];

  # terraform is BUSL-licensed. Setting nixpkgs.config makes Home Manager
  # re-import nixpkgs for this host; that is the price of the one package.
  nixpkgs.config.allowUnfree = true;

  # The settings file here is managed by hand: a switch leaves
  # ~/.claude/settings.json alone.
  dotfiles.claude.manageSettings = false;

  dotfiles.agentSkills.herdrTui = true;
  dotfiles.herdrApp.enable = true;
  # Rex is the main multiplexer here, with Herdr kept beside it to fall back
  # on. The Rex app itself is installed by hand and updates itself.
  dotfiles.rex.enable = true;

  # Dev servers here run in Rex tabs, not zmx. Pi keeps zmx-pi, its own
  # skill for background tasks.
  # A plugin loads its own language rules into every session here, and unslop
  # contradicts them on brackets and colons.
  dotfiles.agentSkills.disabled = [
    "zmx"
    "to-tickets"
    "unslop"
  ];
  # moto runs here under Rex, never T3, so the T3 moto skills stay out.
  dotfiles.agentSkills.enabled = [
    "moto"
    "moto-catchup"
    "moto-snooze"
    "moto-wrap"
  ];
  dotfiles.agentInstructions.issueTracker.enable = false;
  dotfiles.agentInstructions.unslop.enable = false;
  dotfiles.agentInstructions.zmxRule.enable = false;
  dotfiles.agentInstructions.rexRule.enable = true;

  home.packages = with pkgs; [
    terraform
    (google-cloud-sdk.withExtraComponents [ google-cloud-sdk.components.gke-gcloud-auth-plugin ])
    kubectx
    pyenv
    jira-cli-go
    ffmpeg
    atlas
    yt-dlp
    # 1Password CLI (unfree, covered by allowUnfree above). Signs in through the
    # desktop app, which is installed by hand.
    _1password-cli
  ];
}
