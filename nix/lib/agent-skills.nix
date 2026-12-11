{
  agent-browser,
  anthropic-skills,
  containerAssets,
  cursor-plugins,
  herdr,
  herdr-core-skills,
  janestreet-skills,
  lib,
  mattpocock-skills,
  ...
}:
let
  configRoot = containerAssets.config;
  skillsRoot = containerAssets.skills;
  motoSkillsRoot = containerAssets.motoSkills;
  agentInstructions = import ./agent-instructions.nix;
  codexCommandsRoot = configRoot + "/codex/commands";

  agents = [
    "claude"
    "codex"
    "pi"
  ];
  skillTargets = {
    claude = ".claude/skills";
    codex = ".codex/skills";
    pi = ".pi/agent/skills";
  };

  skillDirs =
    root:
    if builtins.pathExists root then
      lib.filterAttrs (name: type: type == "directory" && !(lib.hasPrefix "." name)) (
        builtins.readDir root
      )
    else
      { };
  discoveredSkills =
    root:
    lib.mapAttrs (name: _: {
      source = root + "/${name}";
    }) (skillDirs root);
  withAgents = selectedAgents: skill: skill // { agents = selectedAgents; };
  validateSkill =
    name: skill:
    # A skill built from skillCommand has no source to check until it is built.
    if skill ? skillCommand then
      skill
    else
      assert lib.assertMsg (builtins.pathExists (
        skill.source + "/SKILL.md"
      )) "agent skill '${name}' is missing SKILL.md at ${toString skill.source}";
      skill;
  materializeSkill =
    pkgs: name: skill:
    skill
    // lib.optionalAttrs (skill ? skillCommand) {
      source = pkgs.runCommand "agent-skill-${name}" { } ''
        mkdir -p "$out"
        ${skill.skillCommand pkgs} > "$out/SKILL.md"
      '';
    }
    // lib.optionalAttrs (skill ? patches) {
      source = pkgs.applyPatches {
        name = "agent-skill-${name}";
        src = skill.source;
        inherit (skill) patches;
      };
    };

  localSkillOverrides = {
    zmx.agents = [
      "claude"
      "codex"
    ];
    zmx-pi.agents = [ "pi" ];
  };
  localSharedSkills = lib.mapAttrs (name: skill: skill // (localSkillOverrides.${name} or { })) (
    discoveredSkills skillsRoot
  );
  codexSlashCommands = lib.mapAttrs (_: withAgents [ "codex" ]) (discoveredSkills codexCommandsRoot);
  externalSkills = {
    agent-browser.source = agent-browser + "/skills/agent-browser";
    domain-modeling.source = mattpocock-skills + "/skills/engineering/domain-modeling";
    frontend-design.source = anthropic-skills + "/skills/frontend-design";
    grill-with-docs.source = mattpocock-skills + "/skills/engineering/grill-with-docs";
    grilling.source = mattpocock-skills + "/skills/productivity/grilling";
    # The herdr binary prints its own skill, so generate it from the version we
    # install rather than vendoring a copy that would describe an older herdr.
    herdr.skillCommand =
      pkgs: "${herdr.packages.${pkgs.stdenv.hostPlatform.system}.default}/bin/herdr --skill";
    herdr-core.source = herdr-core-skills + "/skills/herdr-core";
    socratic-tutor = {
      source = janestreet-skills + "/socratic-tutor";
      # Tutoring starts only when the user asks for it.
      patches = [ ../patches/skills/socratic-tutor-disable-model-invocation.patch ];
    };
    retro.source = mattpocock-skills + "/skills/engineering/retro";
    writing-for-agents.source = mattpocock-skills + "/skills/productivity/writing-for-agents";
    to-tickets.source = mattpocock-skills + "/skills/engineering/to-tickets";
    teach = {
      source = mattpocock-skills + "/skills/productivity/teach";
      # Lets the learner paste quiz results back to the teacher agent.
      patches = [ ../patches/skills/teach-copy-results-button.patch ];
    };
    codebase-design.source = mattpocock-skills + "/skills/engineering/codebase-design";
    improve-codebase-architecture.source =
      mattpocock-skills + "/skills/engineering/improve-codebase-architecture";
    unslop = {
      source = cursor-plugins + "/pstack/skills/unslop";
      # Upstream disables automatic invocation; global instructions rely on the model invoking it.
      patches = [ ../patches/skills/unslop-enable-model-invocation.patch ];
    };
  };

  # A host gets these only by naming them in dotfiles.agentSkills.enabled.
  motoSkills = lib.mapAttrs (_: skill: skill // { optIn = true; }) (
    lib.mapAttrs (_: withAgents [ "claude" ]) (discoveredSkills motoSkillsRoot)
  );

  skillCatalog = lib.mapAttrs validateSkill (
    localSharedSkills // codexSlashCommands // externalSkills // motoSkills
  );

in
rec {
  inherit
    agents
    configRoot
    skillCatalog
    skillTargets
    ;

  # Herdr skills are paused everywhere without removing their sources.
  pausedSkills = [
    "herdr"
    "herdr-core"
    "herdr-demo"
  ];

  claudeFiles = {
    instructions = builtins.toFile "claude-CLAUDE.md" agentInstructions.claudeGlobal;
    commands = configRoot + "/claude/commands";
  };

  codexFiles = {
    agents = builtins.toFile "codex-AGENTS.md" agentInstructions.codexGlobal;
    config =
      if builtins.pathExists (configRoot + "/codex/config.toml") then
        configRoot + "/codex/config.toml"
      else
        configRoot + "/codex/config.example.toml";
    hooks = configRoot + "/codex/hooks.json";
    hooksDir = configRoot + "/codex/hooks";
  };

  skillEntriesFor =
    pkgs: agent:
    lib.mapAttrs (materializeSkill pkgs) (
      lib.filterAttrs (_: skill: builtins.elem agent (skill.agents or agents)) skillCatalog
    );
  skillFiles =
    agent: skills:
    lib.mapAttrs' (
      name: skill:
      lib.nameValuePair "${skillTargets.${agent}}/${name}" {
        inherit (skill) source;
        force = true;
      }
    ) skills;
}
