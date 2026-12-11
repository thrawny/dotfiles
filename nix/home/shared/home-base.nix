{
  config,
  homeSource,
  lib,
  pkgs,
  ...
}@args:
let
  containerAssets = args.containerAssets or null;
  dotfiles = args.dotfiles or null;
  # Where personal checkouts live, for consumers that prefer a local clone over
  # a pinned one. Hosts override it when ~/code is spoken for.
  devDir = args.devDir or "$HOME/code";
  repoBacked = homeSource == "repo";
  storeBacked = homeSource == "store";
  # moto link reads the host's disabled moto skills from MOTO_SKIP_SKILLS, both
  # here at activation and when run by hand.
  motoSkipSkills = lib.concatStringsSep " " (
    lib.filter (lib.hasPrefix "moto") config.dotfiles.agentSkills.disabled
  );
  gitIdentity = {
    name = null;
    email = null;
  }
  // (args.gitIdentity or { });
  configPath =
    rel: if repoBacked then "${dotfiles}/config/${rel}" else containerAssets.config + "/${rel}";
  configSource =
    rel: if repoBacked then config.lib.file.mkOutOfStoreSymlink (configPath rel) else configPath rel;
in
{
  imports = [ ./theme.nix ];

  _module.args = {
    inherit
      configPath
      configSource
      ;
  };

  assertions = [
    {
      assertion = repoBacked || storeBacked;
      message = "dotfiles homeSource must be either repo or store.";
    }
    {
      assertion = repoBacked || containerAssets != null;
      message = "Store-backed home config requires containerAssets to be provided.";
    }
    {
      assertion = (!repoBacked) || dotfiles != null;
      message = "Repo-backed home config requires dotfiles to be provided.";
    }
  ];

  nix = {
    package = lib.mkDefault pkgs.nix;
    extraOptions = ''
      !include access-tokens.conf
    '';
    settings.experimental-features = [
      "nix-command"
      "flakes"
    ];
  };

  home = {
    stateVersion = "24.05";

    activation = {
      createNixAccessTokensFile = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
        tokens_file="${config.xdg.configHome}/nix/access-tokens.conf"
        if [ ! -e "$tokens_file" ]; then
          install -d -m0700 "$(dirname "$tokens_file")"
          : > "$tokens_file"
          chmod 0600 "$tokens_file"
        fi
      '';

      createProtectedDirectory = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
        install -d -m0700 "${config.home.homeDirectory}/Protected"
      '';
    }
    // lib.optionalAttrs repoBacked {
      # moto is an editable uv tool, so an edit in dotfiles takes effect at once.
      # A failed install leaves the old moto in place and the switch going.
      installMoto = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
        if ! run ${pkgs.uv}/bin/uv tool install --quiet --editable \
          --python ${pkgs.python3}/bin/python3 "${dotfiles}/moto"; then
          echo "moto: uv tool install failed, so moto stays as it was" >&2
        fi
      '';
      # The links point into the checkout, so skill edits need no switch.
      linkMotoSkills =
        lib.hm.dag.entryAfter
          [
            "installMoto"
            "linkGeneration"
          ]
          ''
            if ! run env MOTO_SKIP_SKILLS=${lib.escapeShellArg motoSkipSkills} \
              "${config.home.homeDirectory}/.local/bin/moto" link; then
              echo "moto link incomplete; rerun moto link after fixing it" >&2
            fi
          '';
    };

    sessionPath = [
      "$HOME/.cargo/bin"
      "$HOME/.bun/bin"
      # bun add -g puts commands here while XDG_CACHE_HOME is set.
      "$HOME/.cache/.bun/bin"
      "$HOME/.local/share/nix-wrappers/bin"
      "$HOME/.npm-global/bin"
      "$HOME/.local/share/pnpm"
      "$HOME/.local/bin"
      "$HOME/go/bin"
    ]
    ++ lib.optionals repoBacked [ "${config.home.homeDirectory}/dotfiles/bin" ]
    ++ lib.optionals storeBacked [ "${containerAssets.bin}" ];

    sessionVariables = {
      DOTFILES_DEV_DIR = devDir;
      FZF_CTRL_R_OPTS = "--bind esc:print-query --bind ctrl-c:print-query";
      PYTHONDONTWRITEBYTECODE = "1";
      PYTHONPYCACHEPREFIX = "${config.xdg.cacheHome}/python-pycache";
      PYTHONUNBUFFERED = "1";
      GOPATH = "$HOME/go";
      PNPM_HOME = "$HOME/.local/share/pnpm";
      EDITOR = "nvim";
      VISUAL = "nvim";
      MANPAGER = "nvim +Man!";
      AWS_PAGER = "";
      LANG = "en_US.UTF-8";
      LC_ALL = "en_US.UTF-8";
      LC_CTYPE = "en_US.UTF-8";
      KUBECTL_EXTERNAL_DIFF = "kubectl-dyff";
    }
    // lib.optionalAttrs (motoSkipSkills != "") { MOTO_SKIP_SKILLS = motoSkipSkills; };

    file = {
      ".gitconfig.local" = lib.mkIf (gitIdentity.name != null || gitIdentity.email != null) {
        text =
          lib.concatStringsSep "\n" (
            [ "[user]" ]
            ++ lib.optionals (gitIdentity.name != null) [ "\tname = ${gitIdentity.name}" ]
            ++ lib.optionals (gitIdentity.email != null) [ "\temail = ${gitIdentity.email}" ]
          )
          + "\n";
      };
    };
  };
}
