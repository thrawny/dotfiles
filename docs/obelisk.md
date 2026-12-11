# Obelisk

## Deploy

From the dotfiles repository root:

```sh
just nix::deploy obelisk
```

This deploys the pinned NixOS configuration, including system packages and
Home Manager for `thrawny`. It can restart services. If a live switch is blocked,
the recipe installs the next boot generation and asks before rebooting.

Deployment requires SSH access as `root@obelisk`. The remote Nix daemon trusts
only root to import unsigned, locally built store paths. Using `thrawny` for
the copy step fails with "lacks a signature by a trusted key"; activation via
`--sudo` does not elevate that copy step. Regular SSH sessions still use
`thrawny`.

To validate without deploying:

```sh
just nix::eval-host obelisk
just nix::build-host obelisk
```

## What runs here

Obelisk runs OpenClaw for Telegram, plus Forgejo with its PostgreSQL database and
the thechalkboard CI runner. T3 Code, the software factory and `thrawny`'s
managed agent configuration and skills left on 2026-12-11. The factory runs on
the Z13. The agent CLIs that OpenClaw uses, such as Codex and Claude Code, stay
installed system-wide. See
[openclaw.md](../nix/hosts/obelisk/openclaw.md) and
[forgejo.md](../nix/hosts/obelisk/forgejo.md).

## Shared editor

All users can run the same configured Neovim package through `nvim`, `vim`, or
`vi`. `EDITOR` and `VISUAL` select `nvim`. The aliases share one Nix store
closure; they do not install separate copies per user. Editor state and caches still live in each user's home.
