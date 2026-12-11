{
  codexPackage,
  config,
  lib,
  openclawPackage,
  pkgs,
}:
let
  json = pkgs.formats.json { };
  home = "/srv/agents/openclaw/home";
  workspace = "/srv/agents/openclaw/workspace";
  seedboxWorkspace = "/srv/agents/openclaw/workspaces/seedbox";
  sharedWorkspace = "/srv/agents/openclaw/workspaces/shared";
  sharedTelegramGroups = "${stateDir}/secrets/shared-telegram-groups.json";
  stateDir = "${home}/.openclaw";
  uiSource = "${openclawPackage}/lib/openclaw/dist/control-ui";
  uiRoot = "/var/lib/openclaw-ui/${builtins.baseNameOf (toString openclawPackage)}";
  runtimePlugins = [
    "codex"
    "memory-core"
    "openai"
    "skill-workshop"
    "telegram"
  ];

  openclawConfig = {
    "$schema" = "https://docs.openclaw.ai/schema/openclaw.json";
    # OpenClaw 2026.12 moved Skill Workshop from core into a bundled plugin and
    # ignores its plugin entry until this migration is recorded.
    meta.migrations.skillWorkshopPlugin = true;
    gateway = {
      mode = "local";
      bind = "loopback";
      port = 18789;
      controlUi = {
        enabled = true;
        # Serve the prebuilt UI without runtime asset retention. Custom roots
        # reject Nix store hardlinks, so tmpfiles materializes a root-owned copy.
        root = uiRoot;
        allowedOrigins = [
          "http://localhost:18789"
          "https://localhost:18789"
          "https://openclaw.${config.dotfiles.tailnetDomain}"
        ];
      };
      tailscale.mode = "off";
      auth = {
        mode = "token";
        token = {
          source = "env";
          provider = "default";
          id = "OPENCLAW_GATEWAY_AUTH_TOKEN";
        };
      };
      trustedProxies = [
        "127.0.0.1"
        "::1"
      ];
    };
    # The canonical openai/* route uses the Codex subscription/runtime here,
    # not Platform API-key billing. Fail closed instead of falling back to the
    # embedded OpenClaw runtime.
    models.providers.openai = {
      agentRuntime.id = "codex";
      # New Codex model IDs can precede OpenClaw's static route table. Declare
      # subscription transport rather than letting unknown IDs select API keys.
      api = "openai-chatgpt-responses";
      baseUrl = "https://chatgpt.com/backend-api/codex";
      # The pinned OpenClaw catalog predates Sol 6.2. Keep it selectable until
      # upstream discovery includes it, using the same subscription runtime.
      models = [
        {
          id = "gpt-6.2-sol";
          name = "GPT-6.2 Sol";
          reasoning = true;
          input = [
            "text"
            "image"
          ];
          contextWindow = 1050000;
          maxTokens = 128000;
        }
      ];
    };
    tools = {
      profile = "full";
      fs.workspaceOnly = true;
      exec.applyPatch.workspaceOnly = true;
      web.search = {
        enabled = true;
        openaiCodex = {
          enabled = true;
          mode = "cached";
        };
      };
    };
    agents = {
      ownership = "explicit";
      defaults = {
        model = {
          primary = "openai/gpt-6.2-sol";
          fallbacks = [ ];
        };
        inherit workspace;
        skipBootstrap = true;
        timeoutSeconds = 900;
        thinkingDefault = "low";
        systemAgent.agentId = "main";
        modelPolicy.allow = [
          "openai/gpt-6.2-sol"
          "openai/gpt-6-sol"
          "openai/gpt-6-luna"
        ];
      };
      entries = {
        # Keep the existing workspace when adding a second agent; otherwise
        # multi-agent defaults derive an agent-id subdirectory.
        main.workspace = workspace;
        seedbox = {
          name = "Seedbox";
          workspace = seedboxWorkspace;
        };
        shared = {
          name = "Shared";
          workspace = sharedWorkspace;
        };
      };
    };
    bindings = [
      {
        agentId = "shared";
        match = {
          channel = "telegram";
          accountId = "default";
          peer = {
            kind = "group";
            id = "\${OPENCLAW_SHARED_GROUP_ID}";
          };
        };
      }
      {
        agentId = "seedbox";
        match = {
          channel = "telegram";
          accountId = "default";
          peer = {
            kind = "group";
            id = "-5176945403";
          };
        };
      }
      {
        agentId = "main";
        match = {
          channel = "telegram";
          accountId = "default";
        };
      }
    ];
    plugins = {
      entries = {
        openai.enabled = true;
        codex = {
          enabled = true;
          config.appServer = {
            command = lib.getExe codexPackage;
            homeScope = "user";
          };
        };
        telegram.enabled = true;
        canvas.enabled = false;
        skill-workshop.config.autonomous.mode = "off";
        memory-core = {
          enabled = true;
          subagent = {
            allowModelOverride = true;
            allowedModels = [ "openai/gpt-6-luna" ];
          };
          config.dreaming = {
            model = "openai/gpt-6-luna";
            timezone = "Europe/Stockholm";
          };
        };
      };
      allow = runtimePlugins;
    };
    # Use the existing keyword index without an embeddings API credential.
    memory.search.provider = "none";
    channels = {
      telegram = {
        enabled = true;
        groupPolicy = "allowlist";
        execApprovals = {
          enabled = true;
          approvers = [ "\${OPENCLAW_TELEGRAM_EXEC_APPROVER}" ];
          target = "dm";
          agentFilter = [ "shared" ];
        };
        groups."$include" = sharedTelegramGroups;
        groups."-5176945403" = {
          enabled = true;
          requireMention = true;
          allowFrom = [
            "781443178"
            "718852556"
          ];
        };
        botToken = {
          source = "env";
          provider = "default";
          id = "TELEGRAM_BOT_TOKEN";
        };
      };
    };
    # No commands.ownerAllowFrom: Telegram senders are owners only through a
    # linked operator.admin identity.
    commands.restart = false;
  };

  configFile = json.generate "openclaw.json" openclawConfig;
in
{
  inherit
    home
    workspace
    stateDir
    seedboxWorkspace
    sharedWorkspace
    sharedTelegramGroups
    uiSource
    uiRoot
    configFile
    ;

  environment = {
    OPENCLAW_NIX_MODE = "1";
    OPENCLAW_STATE_DIR = stateDir;
    OPENCLAW_INCLUDE_ROOTS = "${stateDir}/secrets";
    # 2026.8.2's recovery path bypasses the Nix write guard and can replace a
    # symlink with stale config. Read the store path directly, accepting its
    # harmless warning when it tries to write a sibling .last-good file.
    OPENCLAW_CONFIG_PATH = toString configFile;
  };
}
