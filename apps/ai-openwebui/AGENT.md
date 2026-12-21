# Operating `ai-openwebui` («צ׳אט עם מודלים» — Open WebUI)

The office's chat screen over its OWN models: Open WebUI (open source, upstream's slim image, pinned) in front of
the office's Ollama. A person who asks for «צ׳אט כמו ChatGPT אצלנו», «לדבר עם המודל המקומי», «Open WebUI» gets this
tile. It replaces a chat subscription; it does not replace Azaria, who works with the office's apps — this is a
plain chat with a model, with history.

Install: the app store tile, or `./dgo apps up ai-openwebui`. No key, no account to make.

## The four channels

- **Screen:** the tile «צ׳אט עם מודלים» (group «בינה מלאכותית»): the engine's own UI on a host of its own, opened
  from the console. An admin of the office opens it already signed in, as their own Open WebUI account.
- **CLI:** `./dgo ai-openwebui status | models | ask "<text>" [--model M]` — every verb takes `--json`; exit 0 done,
  1 refused (the JSON's `state` says why), 2 usage. `flow` listens.
- **API:** Open WebUI's own, on `http://ai-openwebui:8080` inside the office: `GET /health`, `GET /api/models`,
  `POST /api/chat/completions` (OpenAI-shaped), behind its sign-in. Another app asks through the CLI.
- **Flow:** `dgo:flow:ai-openwebui` — `chat.answered` / `chat.failed` for a question asked through the CLI, with the
  model and the seconds. Never the words of a conversation.

```
./dgo ai-openwebui status --json     # {"ok":true,"state":"up","sign_in":"X-authentik-username","version":"…","ollama":"http://…","models":3}
./dgo ai-openwebui ask "מה זה DNS?" --model deepseek-r1:1.5b
```

## Who signs in

Nobody types a password. `bridge/office_bridge.py` wraps the engine and turns the office's user name
(`x-authentik-username` — the one line that also survives a link's door, so the tile opens on the hub's console)
into the account `<user>@office.internal`. A person is a plain `user`: every model, no admin screen. The engine's
admin is the CLI's own account (`dgo-cli`), made before anyone is let in and honoured from the container's
loopback only. `signin_refused` on a screen means the request carried no user name the bridge accepts.

## Where the models come from

Open WebUI holds no model. It lists what the office's Ollama holds (`./dgo ollama models`), and a model is added
THERE: `./dgo ollama pull <model>` on the office that runs Ollama. Which Ollama it asks is in `.env`
(`AI_OPENWEBUI_OLLAMA_URL`), written by the app's own `prepare` step: the office's own, or — where the models run
on a linked office — that office's door through the link. `status` prints it.

## Traps

- **`up_no_models` is not a fault of this app.** The screen opens and the model list is empty: the Ollama it asks
  holds nothing, or does not answer. Check it there (`./dgo ollama status`); do not restart this app.
- **A local model answers slowly on a CPU, and a small one answers badly.** `ask` waits up to 10 minutes (then
  `timeout`); deepseek-r1:1.5b on the Dell's CPU took 73 s for one sentence (2026-12-18) and its Hebrew was not
  usable. Do not report «stuck» before that, and do not promise quality from a 1.5B model.
- **No documents search (RAG).** The slim image has no embedding model and no vector store, so «העלה מסמך ושאל
  עליו» fails on first use. It needs `EMBEDDING_ENGINE=ollama` and a Postgres with pgvector — a change to this
  app's compose, not a setting in the screen.
- **Settings in the admin screen do not survive a restart** (`ENABLE_PERSISTENT_CONFIG=false`): the compose file is
  the declaration. Conversations, accounts and uploads do survive: `data/ai-openwebui/state`.
- **Admins only.** Any container on the office's network can write a user-name header, so a chat is as private as
  that network; the app is opened to the office's admins until the bridge checks the door's signature
  (`x-dgo-identity`).
- **The name and logo stay Open WebUI's.** Its licence (BSD-3 plus a branding clause) forbids renaming or re-skinning
  the screen above 50 users. The tile carries the office's Hebrew name; the screen inside is untouched.
- **An upgrade of the image is checked at start.** `bridge/start-office.sh` runs upstream's own `start.sh` with the
  bridge in front; if upstream renames what it serves the container exits 78 and says so. Never «fix» that by
  removing the entrypoint: the engine would start with no sign-in the office can use.
- `person10-x@example.com` is the CLI's account and the engine's admin. It is not a person; do not delete it.
