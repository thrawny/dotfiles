{
  agentAssets,
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.dotfiles.agentSkills;
  optedOut = lib.attrNames (
    lib.filterAttrs (
      name: skill: (skill.optIn or false) && !(builtins.elem name cfg.enabled)
    ) agentAssets.skillCatalog
  );
  enabledSkillsFor =
    agent:
    builtins.removeAttrs (agentAssets.skillEntriesFor pkgs agent) (
      cfg.disabled
      ++ optedOut
      ++ (
        if cfg.herdrTui then
          [ "herdr-core" ]
        else
          [
            "herdr"
            "herdr-demo"
          ]
      )
      # The rex skill drives the Rex CLI, which only Rex hosts install.
      # A host that imports this module without rex.nix lacks the option.
      ++ lib.optional (!(config.dotfiles.rex.enable or false)) "rex"
    );
in
{
  imports = [ ./private-agent-skills.nix ];

  options.dotfiles.agentSkills = {
    disabled = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = "Skill names to leave out for every agent on this host.";
    };
    enabled = lib.mkOption {
      type = lib.types.listOf (
        lib.types.enum (
          lib.attrNames (lib.filterAttrs (_: skill: skill.optIn or false) agentAssets.skillCatalog)
        )
      );
      default = [ ];
      description = "Opt-in skills, such as the moto ones, to install on this host.";
    };
    herdrTui = lib.mkEnableOption "legacy Herdr TUI skills instead of the herdr-core trigger";
  };

  config.dotfiles.agentSkills.disabled = agentAssets.pausedSkills;

  config.home.file =
    agentAssets.skillFiles "claude" (enabledSkillsFor "claude")
    // agentAssets.skillFiles "codex" (enabledSkillsFor "codex")
    // agentAssets.skillFiles "pi" (enabledSkillsFor "pi");
}
