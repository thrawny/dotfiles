{
  config,
  pkgs,
  lib,
  theme,
  ...
}:
let
  # Eza only takes 256-color indexes; the palette-approximate indexes live in
  # the central theme (applications.eza).
  ezaColors =
    with theme.applications.eza;
    lib.concatStringsSep ":" [
      "di=38;5;${dir}"
      "ex=38;5;${executable}"
      "ln=38;5;${dir}"
      "ur=38;5;${permissions}"
      "uw=38;5;${permissions}"
      "ux=38;5;${permissions}"
      "ue=38;5;${permissions}"
      "gr=38;5;${permissions}"
      "gw=38;5;${permissions}"
      "gx=38;5;${permissions}"
      "tr=38;5;${permissions}"
      "tw=38;5;${permissions}"
      "tx=38;5;${permissions}"
      "uu=38;5;${owner}"
      "gu=38;5;${owner}"
      "da=38;5;${date}"
      "sn=38;5;${size}"
      "sb=38;5;${date}"
      "ga=38;5;${gitNew}"
      "gm=38;5;${gitModified}"
      "gd=38;5;${gitDeleted}"
      "gv=38;5;${gitRenamed}"
    ];
in
{
  # compinit -C below never looks for new completion files, so drop the dump
  # when Home Manager may have changed the installed packages.
  home.activation.resetZcompdump = lib.hm.dag.entryAfter [ "linkGeneration" ] ''
    run rm -f ${lib.escapeShellArg "${config.programs.zsh.dotDir}/.zcompdump"}
  '';

  programs = {
    zsh = {
      enable = true;
      enableCompletion = true;
      autosuggestion.enable = true;
      syntaxHighlighting.enable = true;

      # compinit's audit of every fpath directory costs about 60 ms a shell.
      # -C skips it and trusts the dump. Once the dump is a day old, one shell
      # runs the full compinit, which rewrites the dump when the number of
      # completion files or the zsh version changed. Activation deletes the
      # dump, so a Home Manager switch shows its new completions in the next
      # shell. A completion installed any other way, as by `brew install`,
      # can take a day to show, and `rm ~/.zcompdump` brings it at once.
      completionInit = ''
        autoload -U compinit
        zcompdump=''${ZDOTDIR:-$HOME}/.zcompdump
        zcompdump_fresh=($zcompdump(N.mh-24))
        if (( $#zcompdump_fresh )); then
          compinit -C
        else
          # -i skips a directory the audit calls insecure, such as a
          # group-writable Homebrew share/zsh, where compinit would stop to ask.
          compinit -i
          # Restart the day. A read-only home, as in the sandbox, cannot, so
          # once its dump is a day old every shell there runs the full compinit.
          [[ -w $zcompdump ]] && touch $zcompdump
        fi
        unset zcompdump zcompdump_fresh
      '';

      # Every zsh reads .zshenv, also an agent's command shell, `zsh -lc` and
      # a command run over ssh.
      envExtra = ''
        # An unquoted ? or * that matches no file reaches the command as typed,
        # as in bash. zsh's default aborts the whole command line, as with
        # `gh api repos/acme/widgets?per_page=1`.
        setopt NO_NOMATCH
      '';

      # macOS /etc/zprofile runs `path_helper`, which rebuilds PATH as
      # /etc/paths + /etc/paths.d/* + inherited-PATH-appended. Every nested
      # login shell therefore demotes the nix dirs and home.sessionPath to the
      # tail, and nothing restores them: both nix-daemon.sh and
      # hm-session-vars.sh early-return on their "sourced once" guards.
      # See nix-community/home-manager#8790 and NixOS/nix#4169.
      #
      # ~/.zprofile is read after /etc/zprofile by every login shell,
      # interactive or not, so re-assert precedence here. `typeset -U` keeps
      # the FIRST occurrence, so prepending promotes and drops the demoted
      # copies. Must stay top-level: `typeset` inside a function body would
      # make `path` function-local and clear the global on return.
      profileExtra = lib.optionalString pkgs.stdenv.hostPlatform.isDarwin ''
        typeset -U path PATH
        path=(
          "$HOME/.nix-profile/bin"
          /nix/var/nix/profiles/default/bin
        ${lib.concatMapStringsSep "\n" (p: "  \"${p}\"") config.home.sessionPath}
          $path
        )
      '';

      # Use nixpkgs zsh plugins
      plugins = [
        {
          name = "zsh-vi-mode";
          src = pkgs.zsh-vi-mode;
          file = "share/zsh-vi-mode/zsh-vi-mode.plugin.zsh";
        }
        {
          name = "zsh-history-substring-search";
          src = pkgs.zsh-history-substring-search;
          file = "share/zsh-history-substring-search/zsh-history-substring-search.zsh";
        }
        {
          name = "nix-shell";
          src = pkgs.zsh-nix-shell;
          file = "share/zsh-nix-shell/nix-shell.plugin.zsh";
        }
        {
          # OMZ git aliases only (gco, gst, gcan!, etc.)
          name = "omz-git";
          src = pkgs.oh-my-zsh;
          file = "share/oh-my-zsh/plugins/git/git.plugin.zsh";
        }
      ];

      history = {
        size = 50000;
        save = 50000;
        path = "$HOME/.zsh_history";
        extended = true;
        ignoreDups = true;
        ignoreSpace = true;
        share = true;
        append = true;
      };

      # Simple aliases (complex ones in initExtra)
      shellAliases = {
        h = "history";
        l = "ls -lh";
        fig = "docker compose";
        vim = "nvim";
        k = "kubectl";
        kp = "kubectl get pod";
        ka = "kubectl apply -f";
        kn = "kubectl -n kube-system";
        ku = "kubectl config use-context";
        gsha = "git rev-parse HEAD | cut -c1-9";
        hb = "gh repo view --web";
        gcam = "git add -A && git commit -m";
      }
      // lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
        unlock-keyring = ''${pkgs.python3}/bin/python3 -c 'import getpass, subprocess; password = getpass.getpass("Keyring password: "); subprocess.run(["${pkgs.gnome-keyring}/bin/gnome-keyring-daemon", "--unlock"], input=password.encode(), check=True)' '';
      }
      // lib.optionalAttrs pkgs.stdenv.hostPlatform.isDarwin {
        bu = "brew upgrade";
      }
      // {
        c = "claude";
        cy = "claude --dangerously-skip-permissions";
        gp = "git push --force-with-lease --force-if-includes";
        gw = "git worktree";
        tp = "terraform plan";
        ta = "terraform apply";
        taf = "terraform apply -auto-approve";
        cx = "codex";
        cxy = "codex --dangerously-bypass-approvals-and-sandbox";
        piw = "pi-worktree-new";
        spiw = "pi-worktree-new --sandbox";
        scx = "sandbox codex --dangerously-bypass-approvals-and-sandbox";
        sc = "sandbox claude --dangerously-skip-permissions";
        scw = "claude-worktree-new --sandbox";
        spi = "sandbox pi";
      };

      # Set options
      setOptions = [
        "AUTO_CD"
        "AUTO_PUSHD"
        "PUSHD_IGNORE_DUPS"
        "PUSHDMINUS"
        "HIST_EXPIRE_DUPS_FIRST"
        "HIST_VERIFY"
        "INC_APPEND_HISTORY"
        "INTERACTIVE_COMMENTS"
      ];

      initContent = lib.mkMerge [
        (lib.mkOrder 100 ''
          # Agents and scripts get a bare shell: no aliases, plugins or
          # functions. Claude Code sources this file from a non-interactive
          # zsh when a session starts and replays every alias, function and
          # option it finds before each command.
          [[ -o interactive ]] || return 0
        '')
        (lib.mkBefore ''
          # ===== Exports =====
          # Replicate Oh My Zsh's WORDCHARS behavior
          export WORDCHARS='_-'

          # ===== zsh-vi-mode configuration (before plugin loads) =====
          # Disable vi mode when running inside Neovim terminal
          if [ -n "$NVIM" ]; then
            ZVM_INIT_MODE=sourcing  # Prevent zvm from initializing
          else
            ZVM_VI_INSERT_ESCAPE_BINDKEY=jk
            ZVM_LINE_INIT_MODE=$ZVM_MODE_INSERT
          fi

          # ===== macOS: Homebrew =====
          # What `brew shellenv` prints, without starting brew in every shell.
          # It sits before compinit so Homebrew's completions are indexed.
          if [[ -x /opt/homebrew/bin/brew ]]; then
            export HOMEBREW_PREFIX=/opt/homebrew
            export HOMEBREW_CELLAR=/opt/homebrew/Cellar
            export HOMEBREW_REPOSITORY=/opt/homebrew
            export INFOPATH="/opt/homebrew/share/info:''${INFOPATH:-}"
            fpath[1,0]=/opt/homebrew/share/zsh/site-functions
            path[1,0]=(/opt/homebrew/bin /opt/homebrew/sbin)
          fi

          # ===== Autosuggestion configuration (before plugin loads) =====
          ZSH_AUTOSUGGEST_PARTIAL_ACCEPT_WIDGETS+=(
            forward-word
            emacs-forward-word
            vi-forward-word
          )
        '')
        ''
          if [[ $OSTYPE == darwin* ]]; then
            alias cct='security find-generic-password -s "Claude Code-credentials" -w | jq -c "{claudeAiOauth}"'
          fi

          # ===== Completion Configuration =====
          zstyle ':completion:*' matcher-list 'm:{a-z}={A-Za-z}'
          zstyle ':completion:*' list-colors "''${(s.:.)LS_COLORS}"
          zstyle ':completion:*' menu select

          # zmx's completion file defines _zmx without calling it, so loading
          # it from fpath completes nothing on the first Tab. Sourcing it works
          # at once and costs 2 ms.
          (( $+commands[zmx] )) && source <(zmx completions zsh)

          # kubectl's own _kubectl on fpath loads on first use. Generating it
          # here cost every shell 24 ms, so do that only where no file exists.
          (( $+_comps[kubectl] || ! $+commands[kubectl] )) || source <(kubectl completion zsh)

          # ===== Conditional aliases =====
          if (( $+commands[bat] )); then
            alias cat='bat --style=grid,snip --theme "Monokai Extended Origin"'
          fi

          if (( $+commands[eza] )); then
            alias ls='eza --icons --group-directories-first'
            # Monokai spectrum palette: purple dirs, orange exec, pink perms, cyan user
            export EZA_COLORS="${ezaColors}"
          fi

          if command -v wl-copy &>/dev/null; then
            alias pbcopy='wl-copy'
          fi
          if command -v wl-paste &>/dev/null; then
            alias pbpaste='wl-paste'
          fi

          # ===== Functions =====
          function gtrm() {
            git tag --delete $1 && git push --delete origin $1
          }

          function gpo() {
            git push -u origin $(git rev-parse --abbrev-ref HEAD)
          }

          function gwg() {
            cd "$(git-worktree-go "$1")"
          }


          function zmx-clear-all() {
            if ! command -v zmx >/dev/null 2>&1; then
              echo "zmx is not installed"
              return 1
            fi

            local killed=0
            while IFS= read -r session; do
              [[ -z "$session" ]] && continue
              zmx kill "$session"
              ((killed++))
            done < <(zmx list --short)

            if [[ $killed -eq 0 ]]; then
              echo "No zmx sessions to clear"
            fi
          }

          function al() {
            profile=''${AWS_PROFILE:-default}
            aws sso login --profile $profile
          }

          function ecr_login() {
            ACCOUNT_ID=$(aws --profile $1 sts get-caller-identity --query Account --output text)
            REGION=$(aws --profile $1 configure get region)
            ECR_URL="$ACCOUNT_ID.dkr.ecr.$REGION.amazonaws.com"
            echo "Logging into ecr for profile $1 with ECR URL $ECR_URL"
            aws --profile $1 ecr get-login-password | docker login --username AWS --password-stdin $ECR_URL
          }

          # ===== vi-mode / fzf compatibility =====
          # HM loads fzf, but vi-mode overrides keybindings - re-source after vi-mode init
          if [ -z "$NVIM" ]; then
            zvm_after_init() {
              source ${pkgs.fzf}/share/fzf/key-bindings.zsh
              source ${pkgs.fzf}/share/fzf/completion.zsh
              bindkey -M viins '^F' forward-word
              bindkey -M emacs '^F' forward-word
            }
          else
            # In Neovim terminal, no vi-mode - load fzf directly
            source ${pkgs.fzf}/share/fzf/key-bindings.zsh
            source ${pkgs.fzf}/share/fzf/completion.zsh
            bindkey ^e end-of-line
          fi

          # Bind Ctrl+F to forward-word for partial autosuggestion accept
          bindkey ^F forward-word
          bindkey ^f forward-word

          # ===== Zoxide =====
          eval "$(zoxide init --cmd cd zsh)"

          # ===== Secrets & Local Overrides =====
          if [[ -z "$SANDBOX" ]] && [ -f ~/.secrets ]; then
            set -a
            source ~/.secrets
            set +a
          fi
          [ -f ~/.zsh.local ] && source ~/.zsh.local

          if [[ -n "$SANDBOX" ]]; then
            SAVEHIST=0
            unsetopt APPEND_HISTORY
            unsetopt INC_APPEND_HISTORY
            unsetopt SHARE_HISTORY
          fi
        ''
        ''
          # Allow explicitly quiet automation shells to retain interactive
          # behavior without rendering prompts into task scrollback.
          if [[ -n "$QUIET_PROMPT" ]]; then
            PROMPT=
            RPROMPT=
            # direnv otherwise writes its whole export list into the scrollback
            # of every task. Exported because direnv reads it as a separate
            # process.
            export DIRENV_LOG_FORMAT=
          elif [[ "$TERM" != "dumb" ]]; then
            eval "$(${lib.getExe config.programs.starship.package} init zsh)"
          fi
        ''
      ];
      # Starship settings are configured separately in starship.nix.
      # Direnv is configured separately in direnv.nix
    };

    fzf = {
      enable = true;
      enableZshIntegration = true;
      defaultOptions = [
        "--height 40%"
        "--layout=reverse"
        "--border"
        "--info=inline"
      ];
      fileWidget.options = [ "--preview 'bat --style=numbers --color=always --line-range :100 {}'" ];
      changeDirWidget.command = "fd --type d --hidden --follow --exclude .git --exclude .venv --exclude node_modules";
      defaultCommand = "fd --type f --hidden --follow --exclude .git --exclude .venv --exclude node_modules";
    };

    zoxide = {
      enable = true;
      # Initialized in initContent above.
      enableZshIntegration = false;
    };
  };
}
