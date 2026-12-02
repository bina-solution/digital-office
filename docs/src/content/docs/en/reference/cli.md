---
title: The command line
description: Every command of bbox, the office's command, by subject.
---

## Summary

```bash
./dgo <command> [arguments]
./dgo <app> <verb> [arguments]
./dgo help
```

On Windows: `dgo.cmd` instead of `./dgo`. Without a command, `bbox` shows the help.

The `--force` flag is accepted by every command, and skips the confirmation question.

## The life cycle

| Command | What it does |
|---|---|
| `dgo run [svc...]` | Brings the office up, or only the services named. |
| `dgo stop` | Takes the office down. The containers come down, the data is kept. |
| `dgo reset [--force]` | **Deletes all the data.** Asks first. |
| `dgo status` | A snapshot: containers, automations and permissions. |
| `dgo context [app] [--json]` | What the office, or one app, is and does now: each app's brief, commands and state, read live. |
| `dgo computers map [--json]` | The whole network of offices as it is now: every office, its computer, the link to it and what runs there. Read live, not from a file in the repository. |
| `dgo verify [dependencies]` | A readiness check. Exits with a non-zero code when something is broken. |
| `dgo logs [svc] [-f]` | The logs of every service or of one. `-f` keeps following. |
| `dgo update <app…>` | Deploys a rebuilt app, waits for it to be healthy, and goes back if not. |
| `dgo follow [--dry-run\|heal\|status\|install]` | The office updates itself from the branch in `DGO_FOLLOW`. |
| `dgo agent <verb>` | The office's agent from the terminal. `dgo agent --help` shows everything. |
| `dgo remote [office [alias [path]]]` | The apps of a linked office. |
| `dgo via <office> <dgo args…>` | Runs a `bbox` command on a linked office. |
| `dgo dialable [-Check\|-Undo]` | Whether another office can call this office. |
| `dgo secrets check` | Keys in `.env` that are empty or still hold a value from a template. Names only. |
| `dgo secrets plan [KEY…]` | How to replace each such key, and who reads it. Writes nothing. |
| `dgo secrets take KEY --from <office> [--move]` | Writes a key's line in `.env` from the copy a linked office gave this office over the link. `.env` is backed up first. Shows fingerprints only and restarts nothing. An encryption key needs `--move`. |
| `dgo secrets retire [--plan] KEY…` | Removes a dead key's lines from `.env`, only when nothing reads it: no compose file, no tracked code or script, no running container. A key that is read is refused, and its readers are named. `.env` is backed up first. Names only. `--plan` writes nothing. |
| `dgo rename-address [--dry-run] <old-domain> <new-domain>` | The office moved to another domain: the people's addresses move with it. |

## Moving to another computer

| Command | What it does |
|---|---|
| `dgo export [--mode full\|config] [--quiesce] [--out DIR]` | Keeps everything that is not in the folder: databases, automations, documents, users. By default: `exports/`. |
| `dgo import [DIR]` | Restores an archive into this folder. |

## The computer

| Command | What it does |
|---|---|
| `dgo apparmor [status\|validate\|verify\|install\|uninstall]` | Checks the computer's AppArmor. `install` requires `sudo`. |
| `dgo host-power [status\|install\|uninstall]` | A laptop that runs an office: does not sleep, does not overheat. `install` requires `sudo`. |
| `dgo baseline` | A check from zero: deletes, builds, brings up and checks. |
| `dgo ui-map` | Captures every screen into one picture. |
| `dgo flow-qa [suite…]` | Runs every flow and checks the result. |
| `dgo seed` | Fills in demo data, so every screen shows content. |

## Automations (n8n)

| Command | What it does |
|---|---|
| `dgo n8n pull <app> [wfId ...]` | From the live system to code. |
| `dgo n8n push <app> <wfId ...>` | From code to the live system. |
| `dgo n8n status` | What changed, what was published, which permissions. |
| `dgo n8n test <app> <wfId>` | Triggers and returns a result. |
| `dgo n8n verify` | Checks the permissions and returns links to reconnect. |

`dgo help` shows every n8n command.

## Apps and the catalogue

| Command | What it does |
|---|---|
| `dgo apps list\|validate` | The office's plan; checking the declarations. |
| `dgo apps enable\|disable <app>…` | Turns on or off. The data is always kept. |
| `dgo catalog keygen` | Creates a signing key for the office. |
| `dgo catalog build` | Builds a signed catalogue from `apps/`. |
| `dgo catalog verify [ref]` | Checks the signature and every entry. |
| `dgo catalog list [ref]` | The entries in the catalogue. |
| `dgo catalog show <id>` | What the app will do, before the install. |
| `dgo catalog trust <key-id> <hex>` | Trusts a publisher's key. |
| `dgo app install <ref>` | Installs by id, address or folder. `--dry-run` only shows. |

## Install

| Command | What it does |
|---|---|
| `dgo install debian` | `git` and Docker on Debian or Ubuntu. |
| `dgo install windows` | Preparing WSL. Run through `dgo.cmd`, not through Docker Desktop. |
| `dgo install macos` | The office's engine on a Mac, with no administrator rights. |
| `dgo engine <verb>` | macOS only: `start`, `stop`, `status`, `shell`, `socket`, `doctor`, `destroy`. |

## First run

| Command | What it does |
|---|---|
| `dgo onboarding` | Checks requirements, brings up, waits for everything to be healthy, and checks. In an office where n8n is off (as in a new office) it waits for it for about four minutes and ends with «n8n REST not ready yet»: there, check with `dgo status` and `dgo verify`. |
| `dgo onboarding --auth-state` | Only checks permissions and returns links to reconnect. |

## Each app's verbs

```bash
./dgo <app> <verb>
```

Every app with a `hooks/` folder has verbs of its own. `dgo help` shows them, built from the files themselves. Some apps have a short name in `app.json`.

## Examples

```bash
./dgo status
./dgo logs -f
./dgo apps enable drive
./dgo drive find invoice
```

## See also

- [The apps](/en/apps)
- [For agents](/en/for-agents)
