---
title: Quality
description: "qa «Quality»: every check of the DGO in one place, by its core and by app. What passed, what to fix, and a run of what changed or of everything."
---

## What it is

Quality (`qa`) gathers everything the DGO checks about itself: the checks of its core, the rules every app is held to, and each app's own. It finds them, runs them and shows what came out.

The checks do not live in it. Every app keeps its own in its own folder: install an app and its checks appear, remove it and they leave with it.

It is off in a new installation, and open to the DGO's admins.

## The screen

| Place | What you see |
|---|---|
| State | How many passed, what to fix, and the DGO's core. From here you run what changed, or everything |
| Apps | Every app and how it stands. Search, or show only what failed or only the apps with no checks |

An app opens its checks. A check opens what it said and its last runs.

A check has one of four results:

- **Passed**
- **Failed:** the screen shows what the check said.
- **Could not run here:** it needs something this computer does not have, such as an app that is not installed. This never counts as passed.
- **Not run yet**

## What runs by itself

Two switches at the bottom of State, both off until you turn them on:

- **After every change:** only the checks of what changed.
- **Every night:** the full set. It is long work, so turn it on where the computer is free.

## From the command line

| Command | What it does |
|---|---|
| `./dgo qa list` · `list calendar` | Every check, or one app's, with its last result |
| `./dgo qa list --kept` | The same list as it was last counted, with every result since: it answers at once and counts nothing |
| `./dgo qa run calendar` · `run calendar/wakes` | Run one app, or one check |
| `./dgo qa run --changed` · `--all` | What changed, or everything |
| `./dgo qa ask calendar` · `ask calendar/wakes` | Ask the runner beside the screen for the run, without waiting for it |
| `./dgo qa stop` | Stop after the check that is running |

## Adding a check to an app

A test file in an app's folder appears by itself. To show it in people's words, give it a line in the app's `qa/qa.json` (`id` is a short name for it, and may be left out):

```json
{ "checks": [{ "id": "wakes", "run": "tests/test_wake.py",
               "he": "אירוע מעיר את עזריה בזמן, פעם אחת בלבד",
               "en": "An entry wakes Azaria on time, once only" }] }
```
