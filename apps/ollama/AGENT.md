# Operating «מודלים מקומיים» (the `ollama` app)

Local language models on the office's own hardware: Ollama, behind the office's SSO at `/a/ollama/`.
bina-ds can route to it, and the operatives are injected on its routes. In the herd it belongs on
the Dell (`apps/computers/herd.yaml`). It ships off.

## Three services: the front, the engine and the watcher (EXU-21, DGO-1797)

`ollama` is a small Caddy front (`front/Caddyfile`). It owns the name and the port everyone uses. A browser's `/`
gets the models screen (`front/index.html`); every other request passes through to the engine, `ollama-engine`
(Ollama itself, container `ollama-engine-<office>`), streaming. To exec inside Ollama, use the service `ollama-engine`
(`dcx exec -T ollama-engine …`) or the container `ollama-engine-<office>`, never `ollama`. The old container name
`ollama-<office>` no longer exists, so a stale command fails instead of reaching Caddy.

`ollama-watch` (`watch/watch.py`) puts what the models do in «כל מקביל», row «מודלים מקומיים»: a bar for each
model while it is in memory (from `/api/ps`; «נשאר בזיכרון» when keep-alive is -1) and a bar for each
chat/generate/embed turn (from the front's access log, `/log/access.json`). It only publishes the flow.

## From inside the office network (`http://ollama:11434`, capability `llm-local`)

```bash
GET  /api/tags        # the models it holds
GET  /api/ps          # what is loaded now
POST /api/generate | /api/chat | /api/embeddings   # use a model
```

From the shell, two reads: `./dgo ollama models` (what it holds) and `loaded` (what is in memory
now); and to use a model, `generate`/`chat "<text>" -m <model>` (thinking off unless `--think`), `embed`, `show
<model>`, `unload <model>` — each with `--office <office>` for a linked office's Ollama (apps/ollama/llm.py). The
models it keeps are the list in `OLLAMA_PULL` (`.env`). At start it pulls any that are missing,
and a failed pull is retried at the next start.

**«How fast is this machine» is `./dgo ollama bench <model> [--office <office>]`** — never a llama.cpp or a GGUF
installed beside the office (the owner, msg 3783). It measures as the leaderboard's speed pass does and keeps
each row in `.state/ollama/bench.jsonl` of the office that ran it, said beside the model's earlier rows; run the
machines from one office to compare them. Measured on examplen (8 vCPU EPYC, 32 GB, no GPU), qwen3.5:4b: 10.6
tokens/s out, 59 in, with 6 threads; a 4B model is what such a host serves an agent with, and the first answer of a
session waits for its whole prompt (2.5k tokens, about a minute).

## Rules

- Using a model is free of money but not of the machine: a large one takes the host's memory and
  CPU. Check load before a long run.
- **Add a model with `./dgo ollama pull <model>`** (`dgo via <office> …` for a linked one): it
  writes `OLLAMA_PULL`, refuses under 10 GB free, and fetches it now. Never edit that line by
  hand, and don't call `/api/pull` or `/api/delete` yourself.
- Any container on the office network can reach it, with no key: keep it on the internal network.

## Traps

- Threads follow `OLLAMA_CPUS`: the entrypoint gives the runner the CPUs of the limit (LLAMA_ARG_THREADS), since
  Ollama alone takes every core of the host and a smaller limit then throttles it (3.4 against 10.6 tokens/s on
  examplen, DGO-3099). Keep the limit whole CPUs. The context is 32,768 tokens. A small GPU needs
  16,384.
- README.md names hostnames and an override file from an older deployment. The compose is current.

Gates: G23 (a gallery app ships disabled).
