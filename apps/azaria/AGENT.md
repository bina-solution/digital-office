# Operating «עזריה» (the `azaria` app, DGO-3933)

The office's agent since 2026-12-21 (the owner, msg 6801: «להקים יישום חדש … שהמזהה שלו הוא עזריה»): the
successor of the app `bina-ds`, whose harness, adapter, plugins and connections it kept. It
declares `office-agent` (agent.v1) at `http://azaria:3081` (host loopback 3081), answers at
`azaria.<domain>` and `bina.<domain>`, and is the console tile `bina` («עזריה»). Its home is the volume
`azaria_home`, which holds every conversation bina-ds had. Callers find it by the capability, not by
name: `./dgo azaria …` (the CLI), the group's relay, the timeline.

- **A session costs money and acts**: `new`, `send`, `do`, `goal set` start model work with full access
  to the office. Hand it only what the owner asked, in his words, with the work item's ref.
- **Never recreate `azaria` from inside a session running in it**: the compose guard hands it to
  `hooks/self-update` (waits for quiet, health-gated, rolls back).
- Every file Azaria makes lives in «קבצים» under `עזריה/` (DGO-3923).
- `bina-ds` is no app any more (DGO-4081). An office that still ran it is moved by `hooks/migrate` on its next
  bring-up: conversations, port, limits, state. Its volume `<project>_bina_ds_home` stays, read by nothing;
  the app as it was: `git show 77b224344:apps/bina-ds/…`.

Gates: none registered for this app yet; its own tests (`test_*.py`, `tools/*selfcheck*.py`).
