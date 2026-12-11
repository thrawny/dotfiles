{
  lib,
  pkgs,
  thrawny-pkgs,
  ...
}:
let
  hyprlandLuaStubs = pkgs.callPackage ../../../packages/hyprland-lua-stubs.nix { };
in
{
  home.packages =
    with pkgs;
    [
      # LSPs
      rust-analyzer
      gopls
      lua-language-server
      vtsls
      terraform-ls
      yaml-language-server
      helm-ls
      vscode-json-languageserver
      nixd

      # Editor formatters/linters
      stylua
      taplo
      nixfmt
      statix
      deadnix

      # Nix maintenance
      nvd
      cachix

      # Diff/analysis tools
      difftastic
      dyff
      hyperfine
      usage

      # Diagrams
      d2

      # Build tools
      pkg-config

    ]
    ++ lib.optionals pkgs.stdenv.hostPlatform.isDarwin [
      # Linux's shared preview host supplies its broker-wrapped system package.
      thrawny-pkgs.packages.${pkgs.stdenv.hostPlatform.system}.portless
    ];

  # Hyprland's LuaLS types, where config/hypr/.luarc.json looks for them. Every
  # host gets them so the Hyprland config type-checks on the Macs too.
  xdg.dataFile."lua-stubs/hyprland".source = hyprlandLuaStubs;
}
