---
name: rex
description: Rex terminal sessions, tabs and panes through the rex CLI. Use inside Rex (REX_BLOCK is set) to open a tab or split, run a dev server or other long-running process, read another terminal's output, or show a session in the Rex app.
---

# Rex

Run `rex skill show` and follow the guide it prints. It comes from the installed Rex, so it matches this version's commands. If it fails, start with `rex whoami --json`, then `rex --help` and `rex COMMAND --help`.

## Dev servers

A dev server or other long-running process gets a tab in your own session, where the user sees it:

```sh
rex run --focus=false --label NAME -c "$PWD" --json -- COMMAND...
```

Keep the returned `.block_ids[0]`. Read its output with `rex capture -b BLOCK --trim`, and stop it with `rex block close BLOCK`. Before you end or hand off, close the tabs you opened, or name the ones you leave running.
