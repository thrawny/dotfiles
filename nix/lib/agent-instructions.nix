let
  render = title: texts: builtins.concatStringsSep "\n" ([ title ] ++ texts) + "\n";
  allAgents = [
    "claude"
    "codex"
    "pi"
  ];
  # Callers without a host platform get Linux defaults.
  linux = {
    isDarwin = false;
  };
in
rec {
  quickAnswers = ''
    ## Quick answers

    The user may answer any question you ask, in a grill or elsewhere, with a code instead of a full reply. A code can follow an option number, as in "3 - tnt", and then qualifies that choice.

    - `tnt` (tentative): accepted for now, but the user lacks the information or knowledge for a firm yes or no. Treat the point as settled enough to go on, mark it tentative wherever the decision is recorded, and come back to it if later facts challenge it.
    - `du` (don't understand): explain the point again in simpler terms, with less jargon and a concrete example, then ask the same question again.
  '';

  unslop = ''
    ## Unslop

    Invoke the `unslop` skill before drafting or editing prose intended for people, including documentation, READMEs, ADRs, PR descriptions, release notes, commit messages, and emails.
  '';

  docs = ''
    ## Docs

    `README.md` is for people: what the thing is and how to start, kept short. `AGENTS.md` is for agents: the checks to run, the conventions, and the gotchas the code does not show. A fact lives in one of them and the other links to it. A repo's own instructions override this split.
  '';

  issueTracker = ''
    ## Issue tracker

    Default to my personal Linear workspace for issues and tickets, including `to-tickets`. Explicit user requests and repository instructions take precedence. Use the available Linear integration; ask if the target team or project is ambiguous. For agent-ready tickets, use the `ready-for-agent` label; if it is missing, ask which existing label to use.
  '';

  goModernize = ''
    ## Go modernization

    After creating or modifying Go files, run `golangci-lint run --no-config --enable-only=modernize --max-issues-per-linter=0 --max-same-issues=0 --uniq-by-line=false --new-from-rev=<base> --fix ./...` from each touched module's root, with golangci-lint v2.6.0 or newer. `<base>` is the commit before the task's first change: `HEAD` while the work is uncommitted, or the branch's merge base once it is committed. The linter type-checks the whole module but reports and fixes only lines changed since `<base>`, untracked files included. Never pass file paths: a file alone fails type-checking. Review the diff, then rerun without `--fix` and address remaining suggestions before finishing.
  '';

  ephemeralTools = ''
    ## Ephemeral tools

    Run a missing CLI with `, <cmd>` or `nix shell nixpkgs#<pkg> -c <cmd>`, and a missing Python library with `uv run --with <pkg> python`, rather than installing it.
  '';

  shellPortability = ''
    ## Shell portability

    Zsh has special parameters with ordinary-looking names. In shell snippets that may run under zsh, never use `status` or `history` as variable names because they are read-only, or `path` because it is tied to `PATH`. Other collision-prone names include `argv`, `aliases`, `builtins`, `commands`, `functions`, `keymaps`, `modules`, `options`, `parameters`, `prompt`, `watch`, and `widgets`. When unsure, inspect `''${parameters[$name]}` and avoid types containing `special`.
    Prefer descriptive names such as `exit_code`, `cmd_status`, `history_text`, or a command-specific name such as `review_status`.
  '';

  gnuTools = ''
    ## GNU tools on macOS

    `sed` and coreutils on `PATH` are the GNU versions from Nix, not the BSD ones macOS ships. Write `sed -i 's/a/b/' file`, with no `'''` after `-i`.
  '';

  sandbox = ''
    ## Sandbox

    - When `SANDBOX=1`, host secrets/configs are intentionally unavailable; do not try to bypass the sandbox.
    - Never inspect or edit `.secrets*`; sandbox startup handles them. Use targeted `printenv VAR` checks; `env`/`printenv` are sandbox-redacted.
  '';

  piWorkflow = ''
    Prefer `fd` over `find` for file discovery when available; it is faster, respects ignore files by default, and has friendlier syntax.

    Keep the main agent thread responsive: long waits belong in background execution, never in an open foreground tool call. The Bash tool's own guidelines govern when and how.
  '';

  # Each agent gets the blocks that list it, in this order. Every block is a
  # `dotfiles.agentInstructions.<name>.enable` option. `default` is a bool or a
  # function of the host platform, and is true when left out.
  blocks = [
    {
      name = "piWorkflow";
      text = piWorkflow;
      agents = [ "pi" ];
    }
    {
      name = "unslop";
      text = unslop;
      agents = [ "claude" ];
    }
    {
      name = "docs";
      text = docs;
      agents = allAgents;
    }
    {
      name = "quickAnswers";
      text = quickAnswers;
      agents = [
        "claude"
        "codex"
      ];
    }
    {
      name = "goModernize";
      text = goModernize;
      agents = allAgents;
    }
    {
      name = "issueTracker";
      text = issueTracker;
      agents = allAgents;
    }
    {
      name = "ephemeralTools";
      text = ephemeralTools;
      agents = allAgents;
    }
    {
      name = "shellPortability";
      text = shellPortability;
      agents = allAgents;
    }
    {
      name = "gnuTools";
      text = gnuTools;
      agents = allAgents;
      default = platform: platform.isDarwin;
    }
    {
      name = "sandbox";
      text = sandbox;
      agents = allAgents;
      default = platform: !platform.isDarwin;
    }
  ];

  defaultFor =
    platform: block:
    let
      value = block.default or true;
    in
    if builtins.isFunction value then value platform else value;

  # enabled: block name -> bool. Blocks left out fall back to their Linux default.
  mkInstructions =
    enabled:
    let
      isEnabled = block: enabled.${block.name} or (defaultFor linux block);
      textsFor =
        agent:
        map (block: block.text) (
          builtins.filter (block: builtins.elem agent block.agents && isEnabled block) blocks
        );
    in
    {
      claudeGlobal = render "# Global Claude Code Instructions" (textsFor "claude");
      codexGlobal = render "# Global Codex Instructions" (textsFor "codex");
      piGlobal = render "# Global Pi Instructions" (textsFor "pi");
    };

  inherit (mkInstructions { }) claudeGlobal codexGlobal piGlobal;
}
