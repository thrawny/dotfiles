{
  agentAssets,
  config,
  direnvAssets,
  lib,
  pkgs,
  llm-agents,
  thrawny-pkgs,
  zmx,
  ...
}:
let
  inherit (pkgs.stdenv.hostPlatform) system;
  llmPkgs = llm-agents.packages.${system};
  preferences = import ../lib/t3code-preferences.nix { inherit pkgs; };
  zmxPkg = zmx.packages.${system}.zmx-main;

  uid = 3103;
  home = "/srv/t3code";
  codexHome = "${home}/.codex";
  claudeHome = "${home}/.claude";
  state = "${home}/.t3code";
  repos = "${home}/repos";
  port = 3773;
  defaultCodexModel = "gpt-6.2-astra";
  customCodexModels = [
    defaultCodexModel
    "gpt-6.2-sol"
  ];
  forgejoHost = "forgejo.${config.dotfiles.tailnetDomain}";
  forgejoUrl = "https://${forgejoHost}";
  forgejoUser = "thrawny";
  gitIgnores = import ../lib/git-ignore.nix;

  # Both agents reach Linear with LINEAR_API_KEY from /srv/t3code/env.
  linearMcpUrl = "https://mcp.linear.app/mcp";
  claudeLinearMcp = pkgs.writeText "t3code-claude-linear-mcp.json" (
    builtins.toJSON {
      type = "http";
      url = linearMcpUrl;
      # Claude Code expands the variable when it starts the server.
      headers.Authorization = "Bearer \${LINEAR_API_KEY}";
    }
  );

  codexConfig = pkgs.runCommand "t3code-codex-config.toml" { } ''
    cat ${lib.escapeShellArg (toString agentAssets.codexFiles.config)} > "$out"
    cat >> "$out" <<'EOF'

    [mcp_servers.linear]
    url = "${linearMcpUrl}"
    bearer_token_env_var = "LINEAR_API_KEY"

    [projects."/srv/t3code/repos"]
    trust_level = "trusted"
    EOF
  '';

  # Each of these needs a tool t3code lacks: prctl, gh, nvim-here,
  # blueprint-html, fork-window or spawn-session.
  unavailableSkills = [
    "blueprint"
    "fork-window"
    "nvim-here"
    "pr"
    "pr-explain"
  ];
  unavailableClaudeCommands = [
    "fork-window.md"
    "spawn.md"
  ];

  skillsFor =
    agent:
    builtins.removeAttrs (agentAssets.skillEntriesFor pkgs agent) (
      agentAssets.pausedSkills ++ unavailableSkills
    );
  codexSkills = skillsFor "codex";
  codexSkillLinks = lib.concatStringsSep "\n" (
    lib.mapAttrsToList (name: skill: ''
      link_store_path ${lib.escapeShellArg "${codexHome}/skills/${name}"} ${lib.escapeShellArg (toString skill.source)}
    '') codexSkills
  );

  # Claude Code never writes under skills/, so the whole folder is one store
  # link. Each deploy replaces the set, and dropped skills leave with it.
  claudeSkills = pkgs.linkFarm "t3code-claude-skills" (
    lib.mapAttrs (_: skill: skill.source) (skillsFor "claude")
  );
  # Copied, not linked, like the commands folder it replaces. rm fails the
  # build if an excluded command is renamed.
  claudeCommands = pkgs.runCommand "t3code-claude-commands" { } ''
    cp -r ${agentAssets.claudeFiles.commands} "$out"
    chmod -R u+w "$out"
    rm ${
      lib.concatMapStringsSep " " (name: "\"$out\"/${lib.escapeShellArg name}") unavailableClaudeCommands
    }
  '';
  # Unattended work only: T3 sets the permission mode per thread, and Jonas's
  # interactive settings (hooks, status line, output style) stay out.
  claudeSettings = pkgs.writeText "t3code-claude-settings.json" (
    builtins.toJSON {
      env.DISABLE_AUTOUPDATER = "1";
      skipDangerousModePermissionPrompt = true;
      attribution.commit = "🤖 Generated with Claude Code";
    }
  );

  package = thrawny-pkgs.packages.${system}.t3code-nightly;

  codexWithDirenv = pkgs.writeShellApplication {
    name = "t3code-codex";
    runtimeInputs = [
      pkgs.direnv
      llmPkgs.codex
    ];
    text = ''
      set -euo pipefail

      export DIRENV_LOG_FORMAT=
      exec direnv exec "$PWD" ${lib.getExe llmPkgs.codex} "$@"
    '';
  };

  claudeWithDirenv = pkgs.writeShellApplication {
    name = "t3code-claude";
    runtimeInputs = [
      pkgs.direnv
      llmPkgs.claude-code
    ];
    text = ''
      set -euo pipefail

      export DIRENV_LOG_FORMAT=
      exec direnv exec "$PWD" ${lib.getExe llmPkgs.claude-code} "$@"
    '';
  };

  codexProviderSettings = {
    enabled = true;
    binaryPath = lib.getExe codexWithDirenv;
    homePath = codexHome;
    shadowHomePath = "";
    launchArgs = "";
    customModels = customCodexModels;
  };
  claudeProviderSettings = {
    enabled = true;
    binaryPath = lib.getExe claudeWithDirenv;
    homePath = "";
    launchArgs = "";
    customModels = [ ];
  };

  serverSettings = pkgs.writeText "t3code-settings.json" (
    builtins.toJSON {
      storageCleanup = {
        worktreeKeepWhen = "any-local-files";
        worktreeAfterDays = 14;
        worktreeSettledAfterDays = 7;
        worktreeOnMerge = true;
        worktreeOnDelete = true;
        worktreeUnchanged = false;
        browserArtifactsAfterDays = 7;
        logsAfterDays = 14;
      };
      providers = {
        codex = codexProviderSettings;
        claudeAgent = claudeProviderSettings;
        cursor.enabled = false;
        grok.enabled = false;
        opencode.enabled = false;
      };
      providerInstances = {
        codex = {
          driver = "codex";
          displayName = "Codex";
          enabled = true;
          config = codexProviderSettings;
        };
        claudeAgent = {
          driver = "claudeAgent";
          displayName = "Claude Code";
          enabled = true;
          config = claudeProviderSettings;
        };
        cursor = {
          driver = "cursor";
          enabled = false;
          config = {
            enabled = false;
            binaryPath = "cursor-agent";
            apiEndpoint = "";
            customModels = [ ];
          };
        };
        grok = {
          driver = "grok";
          enabled = false;
          config = {
            enabled = false;
            binaryPath = "grok";
            customModels = [ ];
          };
        };
        opencode = {
          driver = "opencode";
          enabled = false;
          config = {
            enabled = false;
            binaryPath = "opencode";
            serverUrl = "";
            serverPassword = "";
            customModels = [ ];
          };
        };
        pi = {
          driver = "pi";
          enabled = false;
          config = {
            enabled = false;
            binaryPath = "pi";
            customModels = [ ];
          };
        };
      };
      textGenerationModelSelection = {
        instanceId = "codex";
        model = defaultCodexModel;
        options = [
          {
            id = "reasoningEffort";
            value = "low";
          }
        ];
      };
      sourceControlWriterModelSelection = null;
    }
  );

  gitConfig = pkgs.writeText "t3code-gitconfig" ''
    [user]
        name = Jonas Lergell
        email = jonas@lergell.se

    [core]
        excludesFile = ${home}/.config/git/ignore

    [credential "${forgejoUrl}"]
        helper = store
        username = ${forgejoUser}

    [credential "https://github.com"]
        helper =
        helper = !${lib.getExe pkgs.gh} auth git-credential

    [init]
        defaultBranch = main

    [push]
        default = simple

    [url "${forgejoUrl}/"]
        insteadOf = forgejo:
  '';

  gitIgnore = pkgs.writeText "t3code-global-gitignore" (lib.concatStringsSep "\n" gitIgnores + "\n");

  forgejoGuide = pkgs.writeText "t3code-forgejo.md" ''
    # Forgejo

    Host: ${forgejoUrl}
    User: ${forgejoUser}

    Git and fj auth are preconfigured from ~/.config/forgejo/token.

    Useful commands:

    - Add a Forgejo remote manually: `git remote add forgejo forgejo:<owner>/<repo>.git`
    - Push a branch: `git push -u forgejo HEAD`
    - Create a repo: `fj repo create <repo> --private`
    - Create a PR from a branch: `fj pr create --repo <owner>/<repo> --head <branch> --base main --autofill`
    - Check auth outside a repo: `fj -H ${forgejoHost} whoami`
    - Check auth inside a repo with a Forgejo remote: `fj whoami`
  '';

  zshrc = pkgs.writeText "t3code-zshrc" ''
    export PATH=/run/current-system/sw/bin:$PATH
    export COLORTERM=truecolor
    export CODEX_HOME=${lib.escapeShellArg codexHome}
    export DOCKER_HOST=${lib.escapeShellArg "unix:///run/user/${toString uid}/podman/podman.sock"}
    export FJ_FALLBACK_HOST=${lib.escapeShellArg forgejoUrl}
    export T3CODE_HOME=${lib.escapeShellArg state}
    export XDG_RUNTIME_DIR=${lib.escapeShellArg "/run/user/${toString uid}"}

    if [ -d ${lib.escapeShellArg repos} ]; then
      cd ${lib.escapeShellArg repos}
    fi

    eval "$(${lib.getExe pkgs.direnv} hook zsh)"
    eval "$(${lib.getExe pkgs.starship} init zsh)"
  '';

  zshenv = pkgs.writeText "t3code-zshenv" ''
    if [ -z "''${T3CODE_DIRENV_ZSHENV:-}" ] && command -v direnv >/dev/null 2>&1; then
      export T3CODE_DIRENV_ZSHENV=1
      export DIRENV_LOG_FORMAT="''${DIRENV_LOG_FORMAT-}"
      eval "$(direnv export zsh 2>/dev/null || true)"
      unset T3CODE_DIRENV_ZSHENV
    fi
  '';

  direnvrc = direnvAssets.rcFor pkgs;
  direnvConfig = pkgs.writeText "t3code-direnv.toml" ''
    [whitelist]
    prefix = [${builtins.toJSON repos}, ${builtins.toJSON "${state}/worktrees"}]
  '';

  prepare = pkgs.writeShellApplication {
    name = "t3code-prepare";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.findutils
      pkgs.jq
    ];
    text = ''
      set -euo pipefail

      old_home=/srv/agents/t3code/home
      old_state=/srv/agents/t3code/state
      old_workspace=/srv/agents/t3code/workspace

      install -d -m 0750 ${lib.escapeShellArg home}
      install -d -m 0750 ${lib.escapeShellArg repos}
      install -d -m 0750 ${lib.escapeShellArg state}
      install -d -m 0700 ${lib.escapeShellArg codexHome}
      install -d -m 0750 ${lib.escapeShellArg "${codexHome}/skills"}
      install -d -m 0700 ${lib.escapeShellArg claudeHome}
      # gauntlet's Claude reviewer keeps its token in ~/.config/gauntlet.
      install -d -m 0700 ${lib.escapeShellArg "${home}/.config"}
      install -d -m 0700 ${lib.escapeShellArg "${home}/.config/gauntlet"}
      install -d -m 0750 ${lib.escapeShellArg "${home}/.config/direnv"}
      install -d -m 0750 ${lib.escapeShellArg "${home}/.config/git"}
      install -d -m 0700 ${lib.escapeShellArg "${home}/.config/forgejo"}
      install -d -m 0700 ${lib.escapeShellArg "${home}/.local/share/forgejo-cli"}

      old_codex_auth="$old_home/.codex/auth.json"
      codex_auth=${lib.escapeShellArg "${codexHome}/auth.json"}
      if [ -d "$old_home/.codex" ] && [ ! -e "$codex_auth" ]; then
        cp -a "$old_home/.codex/." ${lib.escapeShellArg codexHome}
      elif [ -e "$old_codex_auth" ] && [ "$old_codex_auth" -nt "$codex_auth" ]; then
        install -m 0600 "$old_codex_auth" "$codex_auth"
      fi
      if [ -d "$old_home/.config/forgejo" ] && [ ! -e ${lib.escapeShellArg "${home}/.config/forgejo/token"} ]; then
        cp -a "$old_home/.config/forgejo/." ${lib.escapeShellArg "${home}/.config/forgejo"}
      fi
      if [ -e "$old_home/.git-credentials" ] && [ ! -e ${lib.escapeShellArg "${home}/.git-credentials"} ]; then
        cp -a "$old_home/.git-credentials" ${lib.escapeShellArg "${home}/.git-credentials"}
      fi
      if [ -d "$old_state" ] && [ ! -e ${lib.escapeShellArg "${state}/userdata/settings.json"} ]; then
        cp -a "$old_state/." ${lib.escapeShellArg state}
      fi
      if [ -d "$old_workspace" ] && [ ! -e ${lib.escapeShellArg "${repos}/FORGEJO.md"} ]; then
        cp -a "$old_workspace/." ${lib.escapeShellArg repos}
      fi

      link_store_path() {
        dest="$1"
        source="$2"
        if [ -e "$dest" ] && [ ! -L "$dest" ]; then
          rm -rf "$dest"
        fi
        ln -sfn "$source" "$dest"
      }

      link_store_path ${lib.escapeShellArg "${codexHome}/AGENTS.md"} ${lib.escapeShellArg (toString agentAssets.codexFiles.agents)}
      link_store_path ${lib.escapeShellArg "${codexHome}/config.toml"} ${lib.escapeShellArg (toString codexConfig)}
      link_store_path ${lib.escapeShellArg "${codexHome}/hooks.json"} ${lib.escapeShellArg (toString agentAssets.codexFiles.hooks)}
      link_store_path ${lib.escapeShellArg "${codexHome}/hooks"} ${lib.escapeShellArg (toString agentAssets.codexFiles.hooksDir)}
      # Replace every skill link, so skills dropped from the set leave.
      # Codex's own .system folder is not a link, so it stays.
      find ${lib.escapeShellArg "${codexHome}/skills"} -mindepth 1 -maxdepth 1 -type l -delete
      ${codexSkillLinks}

      link_store_path ${lib.escapeShellArg "${claudeHome}/CLAUDE.md"} ${lib.escapeShellArg (toString agentAssets.claudeFiles.instructions)}
      link_store_path ${lib.escapeShellArg "${claudeHome}/skills"} ${lib.escapeShellArg (toString claudeSkills)}
      link_store_path ${lib.escapeShellArg "${claudeHome}/commands"} ${lib.escapeShellArg (toString claudeCommands)}
      install -m 0644 ${claudeSettings} ${lib.escapeShellArg "${claudeHome}/settings.json"}

      # Claude Code keeps user MCP servers in ~/.claude.json beside its own
      # state, so set only the Linear entry. A file that is not one JSON
      # object is left as it is for inspection, and the service still starts.
      claude_state=${lib.escapeShellArg "${home}/.claude.json"}
      if [ ! -e "$claude_state" ]; then
        printf '{}\n' > "$claude_state"
      fi
      claude_state_tmp="$(mktemp "$claude_state.XXXXXX")"
      trap 'rm -f "$claude_state_tmp"' EXIT
      if jq --slurp --slurpfile linear ${claudeLinearMcp} '
          if length == 0 then {}
          elif length == 1 and (.[0] | type) == "object" then .[0]
          else error("not one JSON object")
          end
          | .mcpServers.linear = $linear[0]
        ' "$claude_state" > "$claude_state_tmp"; then
        mv "$claude_state_tmp" "$claude_state"
      else
        echo "t3code-prepare: cannot update $claude_state; Claude has no Linear MCP server" >&2
      fi

      settings_path=${lib.escapeShellArg "${state}/userdata/settings.json"}
      if [ ! -e "$settings_path" ]; then
        install -d -m 0750 "$(dirname "$settings_path")"
        install -m 0600 ${serverSettings} "$settings_path"
      fi
      settings_tmp="$(mktemp)"
      jq \
        --slurpfile managed ${serverSettings} \
        --arg claude_binary ${lib.escapeShellArg (lib.getExe claudeWithDirenv)} \
        --arg codex_binary ${lib.escapeShellArg (lib.getExe codexWithDirenv)} \
        --arg codex_home ${lib.escapeShellArg codexHome} \
        '
          .storageCleanup = $managed[0].storageCleanup
          | .providers.codex = {
            enabled: true,
            binaryPath: $codex_binary,
            homePath: $codex_home,
            shadowHomePath: "",
            launchArgs: "",
            customModels: ${builtins.toJSON customCodexModels}
          }
          | .providers.claudeAgent = {
            enabled: true,
            binaryPath: $claude_binary,
            homePath: "",
            launchArgs: "",
            customModels: []
          }
          | .providers.cursor = {
            enabled: false,
            binaryPath: "cursor-agent",
            apiEndpoint: "",
            customModels: []
          }
          | .providers.grok = {
            enabled: false,
            binaryPath: "grok",
            customModels: []
          }
          | .providers.opencode = {
            enabled: false,
            binaryPath: "opencode",
            serverUrl: "",
            serverPassword: "",
            customModels: []
          }
          | .providerInstances.codex = {
            driver: "codex",
            displayName: "Codex",
            enabled: true,
            config: .providers.codex
          }
          | .providerInstances.claudeAgent = {
            driver: "claudeAgent",
            displayName: "Claude Code",
            enabled: true,
            config: .providers.claudeAgent
          }
          | .providerInstances.cursor = {
            driver: "cursor",
            enabled: false,
            config: .providers.cursor
          }
          | .providerInstances.grok = {
            driver: "grok",
            enabled: false,
            config: .providers.grok
          }
          | .providerInstances.opencode = {
            driver: "opencode",
            enabled: false,
            config: .providers.opencode
          }
          | .providerInstances.pi = {
            driver: "pi",
            enabled: false,
            config: {
              enabled: false,
              binaryPath: "pi",
              customModels: []
            }
          }
          | .textGenerationModelSelection = {
            instanceId: "codex",
            model: "${defaultCodexModel}",
            options: [{id: "reasoningEffort", value: "low"}]
          }
          | .sourceControlWriterModelSelection = null
        ' \
        "$settings_path" > "$settings_tmp"
      install -m 0600 "$settings_tmp" "$settings_path"
      rm -f "$settings_tmp"
      ${lib.getExe preferences} ${lib.escapeShellArg state} ${../../config/t3code/preferences.json}

      install -m 0600 ${gitConfig} ${lib.escapeShellArg "${home}/.gitconfig"}
      install -m 0644 ${gitIgnore} ${lib.escapeShellArg "${home}/.config/git/ignore"}
      install -m 0644 ${direnvConfig} ${lib.escapeShellArg "${home}/.config/direnv/direnv.toml"}
      install -m 0644 ${direnvrc} ${lib.escapeShellArg "${home}/.config/direnv/direnvrc"}
      install -m 0644 ${zshenv} ${lib.escapeShellArg "${home}/.zshenv"}
      install -m 0644 ${zshrc} ${lib.escapeShellArg "${home}/.zshrc"}
      install -m 0644 ${forgejoGuide} ${lib.escapeShellArg "${repos}/FORGEJO.md"}

      token_path=${lib.escapeShellArg "${home}/.config/forgejo/token"}
      fj_keys_path=${lib.escapeShellArg "${home}/.local/share/forgejo-cli/keys.json"}
      git_credentials=${lib.escapeShellArg "${home}/.git-credentials"}
      if [ -r "$token_path" ]; then
        token="$(tr -d '\r\n' < "$token_path")"
        if [ -n "$token" ]; then
          keys_tmp="$(mktemp)"
          jq -n \
            --arg host ${lib.escapeShellArg forgejoHost} \
            --arg name ${lib.escapeShellArg forgejoUser} \
            --arg token "$token" \
            '{hosts: {($host): {type: "Application", name: $name, token: $token}}, aliases: {}, default_ssh: []}' \
            > "$keys_tmp"
          install -m 0600 "$keys_tmp" "$fj_keys_path"
          rm -f "$keys_tmp"

          credentials_tmp="$(mktemp)"
          encoded_user="$(jq -rn --arg value ${lib.escapeShellArg forgejoUser} '$value | @uri')"
          encoded_token="$(jq -rn --arg value "$token" '$value | @uri')"
          printf 'https://%s:%s@%s\n' "$encoded_user" "$encoded_token" ${lib.escapeShellArg forgejoHost} > "$credentials_tmp"
          install -m 0600 "$credentials_tmp" "$git_credentials"
          rm -f "$credentials_tmp"
        fi
      fi
    '';
  };
in
{
  system.build.t3code-runtime = package;
  system.build.t3code-settings = serverSettings;

  users.groups.t3code = { };
  users.users.t3code = {
    inherit uid;
    description = "T3 Code service";
    isSystemUser = true;
    group = "t3code";
    inherit home;
    createHome = true;
    autoSubUidGidRange = true;
    linger = true;
    shell = pkgs.zsh;
  };

  fonts = {
    fontconfig.enable = true;
    packages = [ pkgs.dejavu_fonts ];
  };

  environment.systemPackages = [
    pkgs.direnv
    claudeWithDirenv
    codexWithDirenv
    llmPkgs.agent-browser
    pkgs.nix-direnv
    package
    pkgs.podman-compose
    prepare
    pkgs.starship
    zmxPkg
    pkgs.zsh
  ];

  systemd.tmpfiles.rules = [
    "d ${home} 0750 t3code t3code -"
    "d ${codexHome} 0700 t3code t3code -"
    "d ${codexHome}/skills 0750 t3code t3code -"
    "d ${claudeHome} 0700 t3code t3code -"
    "d ${state} 0750 t3code t3code -"
    "d ${repos} 0750 t3code t3code -"
  ]
  # systemd's own /tmp age rule skips private tmp folders, so the service's
  # PrivateTmp grew until T3 restarted. The daily clean removes what has been
  # untouched for 3 days inside the folders that grow: Claude's scratchpads,
  # and the pytest trees and Node compile caches left in each nix-shell TMPDIR.
  # A thread resumed after 3 idle days may find its scratch files gone.
  # Nothing else is cleaned: tmpfiles looks for live sockets by host path,
  # while processes bind /tmp/... inside the namespace, so it would unlink
  # live sockets such as T3's token broker or a dev server's. The [e] makes
  # tmpfiles list each nix-shell folder itself, which skips symlinks, so an
  # agent cannot point root's clean at another folder.
  ++ map (folder: "e /tmp/systemd-private-%b-t3code.service-*/tmp/${folder} - - - 3d") [
    "claude-${toString uid}"
    "nix-shell*/pytest-of-*"
    "nix-shell*/node-compile-cach[e]"
  ];

  systemd.services.t3code = {
    description = "T3 Code headless service";
    wantedBy = [ "multi-user.target" ];
    wants = [
      "network-online.target"
      "user@${toString uid}.service"
    ];
    after = [
      "network-online.target"
      "user@${toString uid}.service"
    ];
    path = [
      package
      claudeWithDirenv
      codexWithDirenv
      llmPkgs.agent-browser
      llmPkgs.claude-code
      llmPkgs.codex
      pkgs.bashInteractive
      pkgs.coreutils
      pkgs.direnv
      pkgs.fd
      pkgs.forgejo-cli
      pkgs.git
      pkgs.jq
      pkgs.nodejs
      pkgs.nix-direnv
      pkgs.nix
      pkgs.podman
      pkgs.python3
      pkgs.ripgrep
      pkgs.starship
      pkgs.uv
      zmxPkg
      pkgs.zsh
    ];
    environment = {
      HOME = home;
      USER = "t3code";
      LOGNAME = "t3code";
      CODEX_HOME = codexHome;
      DOCKER_HOST = "unix:///run/user/${toString uid}/podman/podman.sock";
      T3CODE_HOME = state;
      T3CODE_HOST = "127.0.0.1";
      T3CODE_PORT = toString port;
      T3CODE_TELEMETRY_ENABLED = "false";
      XDG_RUNTIME_DIR = "/run/user/${toString uid}";
    };
    serviceConfig = {
      User = "t3code";
      Group = "t3code";
      WorkingDirectory = repos;
      EnvironmentFile = "-${home}/env";
      ExecStartPre = "${lib.getExe prepare}";
      ExecStart = "${lib.getExe package} serve --base-dir ${state} --host 127.0.0.1 --port ${toString port} ${repos}";
      Restart = "always";
      RestartSec = 10;
      PrivateTmp = true;
      ProtectSystem = "strict";
      ReadWritePaths = [
        "/run/user/${toString uid}"
        home
      ];
      TasksMax = 4096;
      TimeoutStartSec = 900;
    };
  };

  services.tailscaleServe.services.t3code = {
    target = "http://127.0.0.1:${toString port}";
    wants = [ "t3code.service" ];
    after = [ "t3code.service" ];
  };
}
