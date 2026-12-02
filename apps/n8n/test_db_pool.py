#!/usr/bin/env python3
"""n8n's connection pools fit inside its postgres, with room to spare.

Every n8n process that talks to the database holds a pool of DB_POSTGRESDB_POOL_SIZE connections. They were 25 each,
four processes = 100 = postgres's max_connections, so a migration, a backup or any reader through N8N_DB_DSN found no
connection left (issues/indox-completion-loop-root-cause-2026-08-10.yaml, DGO-1848). This reads the compose file as
it ships — each service's default pool and postgres's max_connections — and holds the sum to at most 70% of it.

A NEW office keeps n8n's database on the platform's sql (DGO-2542: the part n8n-postgres off), a server it shares
with supabase's own clients — 13 connections on vps1, 2026-11-25. There n8n's pools are those of the services a new
office runs (the parts the product default names off left out: n8n-worker-2), held to at most half of that server's
max_connections — PostgreSQL's default 100 where platform-base/postgres sets none, as it sets none today.

    python3 apps/n8n/test_db_pool.py
"""
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
COMPOSE = HERE / "docker-compose.yml"
HEADROOM = 0.7          # the pools may take at most this share of max_connections
SQL_COMPOSE = HERE.parents[1] / "platform-base" / "postgres" / "docker-compose.yml"
DEFAULT_STATE = HERE.parents[1] / "platform.state.default.yaml"
SHARED = 0.5            # on the platform's sql, n8n's pools may take at most this share: the rest is supabase's
PG_DEFAULT_MAX = 100    # PostgreSQL's own max_connections, where a server's command line sets none
POOL = r"DB_POSTGRESDB_POOL_SIZE=\$\{DB_POSTGRESDB_POOL_SIZE:-(\d+)\}"


def pools_by_service(text):
    """{service: its default pool}: each `  <name>:` block of the compose file, and the pool its environment names."""
    out, name = {}, None
    for line in text.splitlines():
        head = re.match(r"^  ([A-Za-z0-9._-]+):[ \t]*(#.*)?$", line)
        if head:
            name = head.group(1)
        elif re.match(r"^[^ \t#]", line):
            name = None
        else:
            p = re.search(POOL, line)
            if p and name:
                out[name] = out.get(name, 0) + int(p.group(1))
    return out


def shared_server(text) -> int:
    """A new office: n8n's pools without the parts the product default names off, against the platform's sql."""
    parts = json.loads((HERE / "app.json").read_text(encoding="utf-8")).get("parts") or []
    default = DEFAULT_STATE.read_text(encoding="utf-8")
    off = {s for p in parts if re.search(rf"^  {re.escape(p['id'])}:\s*\{{\s*enabled:\s*false\s*\}}", default, re.M)
           for s in p.get("services") or []}
    if "n8n-postgres" not in off:
        print("FAIL the product default no longer names n8n-postgres off — this check reads a new office's server wrong")
        return 1
    pools = {s: n for s, n in pools_by_service(text).items() if s not in off}
    m = re.search(r"max_connections=(\d+)", SQL_COMPOSE.read_text(encoding="utf-8"))
    limit = int(m.group(1)) if m else PG_DEFAULT_MAX
    total, ceiling = sum(pools.values()), int(limit * SHARED)
    ok = bool(pools) and total <= ceiling
    print(("ok   " if ok else "FAIL ") + f"a new office: {len(pools)} pool(s) {sorted(pools.items())} = {total} connections "
          f"on the platform's sql, under {ceiling} of its max_connections={limit} (the rest is supabase's own)")
    return 0 if ok else 1


def main() -> int:
    text = COMPOSE.read_text(encoding="utf-8")
    m = re.search(r"max_connections=(\d+)", text)
    if not m:
        print("FAIL n8n-postgres declares no max_connections — the pools cannot be checked against it")
        return 1
    limit = int(m.group(1))
    pools = [int(x) for x in re.findall(r"DB_POSTGRESDB_POOL_SIZE=\$\{DB_POSTGRESDB_POOL_SIZE:-(\d+)\}", text)]
    if not pools:
        print("FAIL no service declares DB_POSTGRESDB_POOL_SIZE — the check would measure nothing")
        return 1
    total, ceiling = sum(pools), int(limit * HEADROOM)
    ok = total <= ceiling
    print(("ok   " if ok else "FAIL ")
          + f"{len(pools)} pool(s) of {pools} = {total} connections, under {ceiling} of max_connections={limit}")
    return max(0 if ok else 1, shared_server(text))


if __name__ == "__main__":
    sys.exit(main())
