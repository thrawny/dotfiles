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
  questions = ''
    ## Questions

    When clarification is needed, use an available structured question tool that supports the current mode. Prefer asynchronous questions when available, and continue independent work while waiting. If no suitable tool is available, ask in plain text. Never treat an unanswered question as approval.
  '';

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

    Before you reach for a one-off, check with `command -v <cmd>` that the tool is missing.
    If a needed tool/library is missing, prefer reproducible one-offs over ad hoc scripts or global installs.

    Prefer `, <cmd> ...` for one-off CLI tools by executable name.
    Examples: `, magick in.png out.jpg`, `, tesseract in.png stdout`.

    Use `nix shell nixpkgs#<pkg> -c <cmd> ...` when you need an explicit package, multiple tools, or comma fails.
    Use `nix run` only when the package's default app is exactly the command you need.

    For PDF-to-Markdown extraction, prefer `pymupdf4llm`.

    Use `uv run --with <pkg> python ...` for Python libs not available in the current environment.
    Examples: `uv run --with pillow python image.py`, `uv run --with pandas --with openpyxl python sheet.py`.

    For inline heredoc Python scripts that make HTTP requests, prefer `requests` via `uv run --with requests python` over Python stdlib modules like `urllib.request` or `http.client`.

    PDF example: `import pymupdf4llm; print(pymupdf4llm.to_markdown("document.pdf"))`.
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

  # on: block name -> bool, whether that block is enabled for this host.
  backgroundTasks = on: ''
    ## Background tasks and long-running processes

    Run builds, tests, linters, and other gates in the foreground — their result decides your next step, so backgrounding them only adds latency and invites moving on without the verdict. Reserve background tasks for work that genuinely runs while you do something else: delegated agent turns, such as Claude subagents or a gauntlet review, and bounded readiness waits.

    Only background commands that provably exit. The completion notification only fires on process exit, so a never-terminating background command hangs silently forever.

    - Never background a persistent service or a supervisor/restart loop.${
      if on "zmxRule" then
        " Dev stacks and servers run in zmx (`zmx run -d`), which survives the session and is visible to other sessions. Inspect via `zmx history`; on observed failure restart once, never via a loop."
      else if on "rexRule" then
        " Inside Rex, dev stacks and servers run in a tab of your session, opened with `rex run --focus=false` as the `rex` skill shows, so the user sees them. On observed failure restart once, never via a loop."
      else
        ""
    }
    - Readiness waits must be bounded and must match failure output as well as the ready banner: `timeout 300 bash -c 'until <ready-or-failed>; do sleep 2; done'`, or use the Monitor tool, which enforces a timeout.
    - Before ending a session or handing off, stop background tasks you started; anything deliberately left running must be named in the handoff.
  '';

  piWorkflow = ''
    Prefer `fd` over `find` for file discovery when available; it is faster, respects ignore files by default, and has friendlier syntax.

    Keep the main agent thread responsive: long waits belong in background execution, never in an open foreground tool call. The Bash tool's own guidelines govern when and how.
  '';

  # Each agent gets the blocks that list it, in this order. Every block is a
  # `dotfiles.agentInstructions.<name>.enable` option. `default` is a bool or a
  # function of the host platform, and is true when left out. `text` is a string,
  # or a function of `on` (block name -> bool) when it changes with other blocks.
  # A block with no agents only carries its option.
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
      name = "questions";
      text = questions;
      agents = [
        "claude"
        "codex"
      ];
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
    {
      name = "backgroundTasks";
      text = backgroundTasks;
      agents = [ "claude" ];
    }
    {
      # Switch off on a host whose dev stacks run somewhere other than zmx.
      name = "zmxRule";
      text = "";
      agents = [ ];
    }
    {
      # Switch on, with zmxRule off, on a host whose dev stacks run in Rex tabs.
      name = "rexRule";
      text = "";
      agents = [ ];
      default = false;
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
      on = name: isEnabled (builtins.head (builtins.filter (block: block.name == name) blocks));
      textOf = block: if builtins.isFunction block.text then block.text on else block.text;
      textsFor =
        agent:
        map textOf (builtins.filter (block: builtins.elem agent block.agents && isEnabled block) blocks);
    in
    {
      claudeGlobal = render "# Global Claude Code Instructions" (textsFor "claude");
      codexGlobal = render "# Global Codex Instructions" (textsFor "codex");
      piGlobal = render "# Global Pi Instructions" (textsFor "pi");
    };

  inherit (mkInstructions { }) claudeGlobal codexGlobal piGlobal;
}
