<img src=".github/media/dgo-logo.png" width="96" height="96" alt="DGO">

# DGO — the digital office

**A self-hosted AI agent, and everything it needs to run your business: installed together, on your own computers.**

The Digital Office is a lovable open AI setup and a base for individuals and organizations. Bina Solutions has
reinvented the human compute experience from the ground up, re-giving the public all the love open source has created
in this world, ready to run in your digital office at the click of a button.

Azaria is the one and only DGO agent, giving you the freedom to be superior on the intelligent models that are
evolving today faster than ever.

Azaria Chat is giving you the full Azaria experience right in your favorite chat apps (Telegram, WhatsApp (coming),
Discord\* (coming)). \*May be subject to provider policies. Azaria Chat is clawing everything you drop on him without
the annoying synchronous lag of working in sessions. You can drop in the chat an extreme load (and believe us, we took
it to the edge) of tasks, and it just does them all, replying to your message with updates on everything happening.

Today we introduce Azaria Live: switching it on gives you an infinite agent living in your DGO and working on all your
tasks through the apps sitting right next to him on the same machine.

Running on any models you choose, through local and remote providers like Bina Net (coming), OpenRouter, Z.ai,
AI Studio, etc.

In the DGO you get mail, drive, automations, and local document processing in Hebrew and English.

You can get Plane task management; we use it as our only business log, and we love it.

You get abilities to create new apps, images and talking voice.

You get Bina's full document and accounting solutions, tailored specifically for Israel's accounting and tax style.

Basically, giving you the best fully free, one-click-install business suite for any average Israeli business
(research and compare to other solutions).

DGO can run on your Mac, your Windows laptop and your phone, with only your OS's limits.

It can also run directly on your hardware with the Linux-based DGO ISO image (coming).

The entire DGO source code is released to the public every few days.

Together we want to offer a better way to compute, to organise and to operate in the digital ocean.

[הלשכה הדיגיטלית בעברית](README.he.md)

**DGO, the digital office: one operating system for people and agents, built so an agent can do a business's work
alone and securely, on the computers you own or rent — with mail, documents and their automations, meetings,
projects, files, chat and an AI agent. Open source and self-hosted. By [BINA Solutions](https://bina-solutions.co.il) —
[digital-office.co.il](https://digital-office.co.il).**

[Live demo](https://digital-office.co.il/en/demo.html) · [Download](https://digital-office.co.il/en/download.html) · [Discussions](https://github.com/bina-solution/digital-office/discussions) · [Community chat](https://community.bina-solutions.digital-office.co.il/#/home) · [Contributing](.github/CONTRIBUTING.md) · [Security](.github/SECURITY.md) · AGPL-3.0

<p align="center"><img src=".github/media/dgo-home-phone.jpg" width="320" alt="A DGO's home screen on a phone: its apps, and a bar to write or talk to Azaria"></p>

DGO runs a small business's office on machines it owns or rents — a server, a laptop, or a Mac. Almost every app
is a container, the whole set is compiled from declarations, and one command brings it up. The office's data stays
on those machines; the AI agent talks to the model provider whose key you give it. The screens speak English and
Hebrew, left to right and right to left: a new office takes its machine's language (English or Hebrew), and `./dgo lang en` sets it.

**Status:** 0.4 — early, and used every day by the businesses that build it and their first clients. Expect it to
move fast. (Not related to the Israeli government service of the same Hebrew name.)

## The agent, and what it works with

An agent harness gives you an agent, and you connect it to your mail, your files and your projects. DGO installs both:
Azaria, the agent, and the apps Azaria works in.

| | |
|---|---|
| **Models** | Claude, Gemini, DeepSeek, GLM, or a local model through Ollama; each conversation can use a different one |
| **Where you talk to it** | the console, your phone, or a Telegram group, in text or by voice |
| **What it works with** | the mail, documents, automations, meetings, projects and files listed below, behind the same sign-in |
| **Its own browser** | a real browser it drives on websites; you can watch it and take over |
| **More than one computer** | linked DGOs lend each other their apps over an encrypted link |
| **Where it runs** | Linux, macOS and Windows; one command, below |

## What you get

| | |
|---|---|
| **One home screen** | the console: every app of the office behind one sign-in, on desktop and phone |
| **Mail** | the office's own mail, with labels and rules |
| **Incoming documents** | invoices and receipts read by OCR, sorted and filed by automations |
| **Automations** | n8n workflows, kept in the repository as code |
| **Meetings** | video meetings (Jitsi) with recordings and transcripts |
| **Projects** | a project board (Plane) with tasks and modules |
| **Files** | a shared drive, with Google Drive alongside |
| **Chat** | the office's chat, with WhatsApp and Telegram through its connections |
| **An AI agent** | an agent that works inside the office, with the office's tools — and a browser it can drive |
| **Linked offices** | offices link to each other over an encrypted link and lend each other apps, without opening them to the internet |

**[The app catalogue](apps/README.md)** lists every app of this release, from its own manifest; each app's folder
says what it is (`app.json`) and how it is operated (`AGENT.md`).

## Install

**The app — download, the official way:** [digital-office.co.il/en/download.html](https://digital-office.co.il/en/download.html)
has the latest desktop app for Windows, macOS and Linux, and the Android app (beta), with each file's size, SHA-256
and install steps. To run the office itself on a server, use the command below.

**One command** (Debian/Ubuntu and macOS; on Windows it explains the WSL preparation):

```bash
curl -fsSL https://digital-office.co.il/install.sh | bash
```

**From a clone**, on a Debian or Ubuntu server:

```bash
git clone https://github.com/bina-solution/digital-office
cd digital-office
./debian-install.sh       # Docker and its compose plugin, and a .env from .env.ex (an existing .env is kept)
./dgo run                # compile the office, then bring it up
```

Before `dgo run`, set your domain, your business name and the other values in `.env`. If the install script added
you to the `docker` group, log out and back in first.

**No domain — a laptop, or a first look:** skip the `.env`, and the office makes a local one by itself:

```bash
DGO_LOCAL=1 ./debian-install.sh   # Docker and its compose plugin, and no .env
./dgo run                        # no .env: a local office, every app at <name>.localhost
```

A machine that already ran an office and lost its `.env` is refused, not given a new one: new secrets would not open
the data that is there.

- **macOS:** clone, then `./dgo run` — it sets up its own engine and writes a local `.env`; the office is at
  `http://console.localhost:8080` ([packaging/macos.md](packaging/macos.md)).
- **Windows:** once per machine, from PowerShell as administrator: `wsl --install -d Ubuntu`, restart, open Ubuntu
  once. Then clone into a folder on `C:`, and from it run `dgo.cmd install windows` (it may ask for one
  `wsl --shutdown` and a second run), then `dgo.cmd run` ([context/dgo/running-on-wsl.md](context/dgo/running-on-wsl.md)).
- **With Claude Code:** `/plugin marketplace add bina-solution/digital-office`, then
  `/plugin install digital-office@digital-office`, and the agent installs the office for you.

**What a host needs:** an office of about 60 containers, with public sites and meeting recordings, runs on 2 CPUs and
8 GB of RAM with swap, and takes about 44 GB of disk for its images and data. An 8 GB Apple Silicon Mac runs a local
office. Fewer apps need less ([context/dgo/running-the-stack.md](context/dgo/running-the-stack.md)).

## The first hour

1. **Become the admin.** The first `./dgo run` prints one line,
   `[forward-auth] first run: open <sign-in address>/setup?code=…`. Open it before anyone else: you choose a name and a
   password of at least 12 characters and are the office's first admin. The link stops working once you are.
2. **Open the console** — `http://console.localhost` (`:8080` on a Mac), or your domain's console address
   (`CONSOLE_BASE_URL` in `.env`).
3. **Give the agent a model.** In «Connections», add a key of the model provider you choose; the agent uses it.
4. **Turn on what you need:** `./dgo apps enable <app>`, or the app manager's screen.

Day to day: `./dgo status` shows what runs; `./dgo stop` takes the office down and keeps the data; `git pull` then
`./dgo run` brings in a new version; `./dgo export` / `./dgo import` carry the whole office to another machine.

## How it works

- **Declarations, not scripts.** Each app is a folder: its manifest (`apps/<app>/app.json`) and, when it runs a
  service, its compose file. The compiler (`platform/manager/reconcile.py`) reads them with the office's own choices
  (`platform.state.yaml`) and renders the running set into `.generated/`; `dgo` brings Docker in line with it.
- **A core every office gets** (`platform-base/`): the console, sign-in (authentik), the edge (Traefik), Postgres and
  Redis, the app manager, the credential vault, notifications and security.
- **Apps an office chooses** (`apps/`): each with its own screen, API and CLI (`./dgo <app> …`), to one standard
  ([context/dgo/app-cli-api-standard.md](context/dgo/app-cli-api-standard.md)).
- **One look.** Every screen is built from one design system — one palette, right-to-left first.
- **Ask the office, not a document.** `./dgo context [app]` says what the office and each app are and do now;
  `./dgo computers map` draws the whole network of linked offices, live.

Do not run `docker compose` directly: the services are compiled into `.generated/`, so a bare `docker compose up`
starts nothing. Use `./dgo`, or `./scripts/dc` for compose itself. `./dgo help` lists every command.

## Contributing

Start with [CONTRIBUTING.md](.github/CONTRIBUTING.md) and [AGENTS.md](AGENTS.md) — the short entry file for people and
for AI coding agents. [context/dgo/build-your-first-app.md](context/dgo/build-your-first-app.md) shows how an app is
written, and `scripts/refactor/` holds the gates every change passes. Report a security problem privately:
[.github/SECURITY.md](.github/SECURITY.md).


## License

DGO — the digital office
Copyright (C) 2023 Bina Solutions

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU Affero General Public License as published
by the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU Affero General Public License for more details.

You should have received a copy of the GNU Affero General Public License
along with this program.  If not, see <https://www.gnu.org/licenses/>.

Third-party components keep their own licenses: see [NOTICE.md](NOTICE.md) and [LICENSES/](LICENSES/).
