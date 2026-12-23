# Operating «עזריה» (the `azaria` app, DGO-3933)

The office's agent since 2026-12-21 (the owner, msg 6801: «להקים יישום חדש … שהמזהה שלו הוא עזריה»): the
same harness, adapter, plugins and connections as `bina-ds`, which it replaced and which is now off. It
declares `office-agent` (agent.v1) at `http://azaria:3081` (host loopback 3081), answers at
`azaria.<domain>` and `bina.<domain>`, and is the console tile `bina` («עזריה»). Its home is the volume
`azaria_home`, which holds every conversation bina-ds had. Callers find it by the capability, not by
name: `./dgo agent …` / `./dgo azaria …` (the CLI), the group's relay, the timeline.

- **A session costs money and acts**: `new`, `send`, `do`, `goal set` start model work with full access
  to the office. Hand it only what the owner asked, in his words, with the work item's ref.
- **Never recreate `azaria` from inside a session running in it**: the compose guard hands it to
  `hooks/self-update` (waits for quiet, health-gated, rolls back).
- Every file Azaria makes lives in «קבצים» under `עזריה/` (DGO-3923).
- The old `bina-ds` app stays in the tree, disabled, under `-old` names (its volume `bina_ds_home` kept):
  the way back is `git revert` of the cut-over (611b4e50b) and `./dgo apps enable bina-ds`.

Gates: none registered for this app yet; its own tests (`test_*.py`, `tools/*selfcheck*.py`).
