"""Where n8n's database is, for a script that reads it with `docker exec … psql` (DGO-2542).

n8n keeps its database in its own Postgres — the container `n8n-postgres-<DEPLOYMENT_NAME>` — where the office
runs that PART of n8n (apps/n8n/app.json `parts`), and in the platform's sql — `supabase-db-<DEPLOYMENT_NAME>`,
a database and a role of its own — where it does not: a NEW office (the owner's decision C of DGO-2520). The
compiler names every part an office does not run in .generated/parts.off.

Either server is asked the same way: `psql -h 127.0.0.1 -U <POSTGRES_USER> -d <POSTGRES_DB>` (HOST below). Both
trust 127.0.0.1; supabase-db's socket maps a root `docker exec` to `postgres` alone, so a socket login as n8n's
role works on n8n's own Postgres and fails on the platform's. scripts/lib.sh's PG_CONTAINER is the same rule for
the shell; keep the two together.

    import n8n_db                       # with scripts/ on sys.path
    n8n_db.container("staging")         # 'n8n-postgres-staging', or 'supabase-db-staging' on a new office
    ["docker", "exec", n8n_db.container(dn), "psql", *n8n_db.HOST, "-U", user, "-d", db, …]
"""
import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]
#: the address both servers trust from inside their own container
HOST = ("-h", "127.0.0.1")
#: n8n's part that is its own Postgres (apps/n8n/app.json)
PART = "n8n-postgres"


def own_postgres_off(repo=REPO) -> bool:
    """Does this office run n8n WITHOUT its own Postgres? Read from the compiler's .generated/parts.off; no file
    (never compiled, or every part on) is an office that runs it."""
    try:
        return PART in (pathlib.Path(repo) / ".generated" / "parts.off").read_text(encoding="utf-8").split()
    except OSError:
        return False


def container(dn: str, repo=REPO) -> str:
    """The container that holds n8n's database on the office whose DEPLOYMENT_NAME is `dn`."""
    return f"{'supabase-db' if own_postgres_off(repo) else 'n8n-postgres'}-{dn}"
