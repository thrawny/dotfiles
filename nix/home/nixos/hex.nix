# Hex local dictation (github:anomalyco/hex), the same app as on the Mac.
# xremap runs `hex dictation toggle` (see xremap.nix); Hyprland's portal
# ignores the shortcut Hex records, so dictation_hotkey stays unset.
{ hex, lib, ... }:
let
  replacements = {
    "veiland" = "Wayland";
    "neovim" = "Neovim";
    "nbin" = "nvim";
    "n-bar" = "env var";
    "n var" = "env var";
    ".files" = "dotfiles";
    "simlink" = "symlink";
    "sim linking" = "symlinking";
    "lasergit" = "lazygit";
    "operational shock" = "operational soc";
    "prequel" = "prequal";
    "czu" = "csv";
    "pubview" = "webview";
    "guitar action" = "github action";
    "throney" = "thrawny";
    "cashics" = "cachix";
    "kasex" = "Cachix";
    "zms" = "zmx";
    "groc" = "groq";
    "deer" = "dir";
    "in cus" = "incus";
    "psuedo" = "sudo";
    "cloudcod" = "claude code";
    "Pyre" = "Pi";
    "Kodis" = "Codex";
    "zulius" = "solis";
    "zulu" = "solis";
    "veko" = "weco";
    "cynic cell" = "sinexcel";
    "cmx" = "zmx";
    "inkis" = "incus";
    "hermi" = "hermes";
    ".file" = "dotfile";
  };
in
{
  imports = [ hex.homeManagerModules.hex ];

  programs.hex = {
    enable = true;
    autostart = true;
    model = "parakeet_unified_en";
    language = "en";
    installModel = true;
    settings = {
      shortcut_mode = "toggle";
      # Ctrl+Shift+V pastes in Ghostty as well as in GUI apps.
      paste_with_shift = true;
      indicator_position = "hidden";
      # Declaring the Global mode owns all of it: replacements, transformations
      # and rewriting edited in Hex's window are reset on the next switch.
      "dictation_processing.default_mode" = {
        name = "Global";
        replacements = lib.mapAttrsToList (matched_phrase: output: {
          inherit matched_phrase output;
        }) replacements;
      };
    };
  };
}
