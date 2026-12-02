# Operating «סופאבייס» (the `supabase` app)

Supabase over the office's own Postgres (`platform-base/postgres`; this app runs no database of its
own). It provides two capabilities other apps require, drive and indox among them:

- `object-storage`: `http://supabase-kong:8000/storage/v1` (put, get, list, delete);
- `data-api`: `http://supabase-kong:8000` (REST).

Studio, the screen for tables and storage, is `supabase-studio`, behind the office's SSO. Studio and
postgres-meta are a PART (app.json `parts`): a new office runs without them — rest, storage and kong
stay — and `dgo apps enable supabase-studio` takes them back. In the herd it belongs on the HP.

## Rules

- Read through the REST API with the key the calling app already holds. Never hand out the service
  key: with it, the gateway's `/pg/` route reaches postgres-meta as `supabase_admin`, which is SQL on
  the platform database.
- **Studio and its meta service act as `supabase_admin` on the platform database.** An edit there
  changes every app's data. Only on the owner's words, for the table he named.
- **Never rotate `SUPABASE_JWT_SECRET` on your own.** The anon and service keys are JWTs minted from
  it (`platform-base/postgres/hooks/keygen.py`), and n8n, drive, indox and apitools hold them. A rotation
  invalidates all of them, and a restart does not bring the apps back: the keys must be minted again.
- `hooks/backup` and `hooks/restore` are called by the deployment archive, never by hand.

## Traps

- **Publication is a declaration, and it is https only** (DGO-1557). The public API host is not
  written in this app's compose any more: `routing[0]` in app.json declares `https_only` (no
  plain-http twin at all) and `publish: "domain"` (the public routers exist only where the office
  names a real host). An office that publishes NOTHING says so with its host variable —
  `SUPABASE_BASE_URL=supabase.localhost` (Exampleu) renders the `supabase.localhost` twin and nothing
  else. Measured before the fix, on Exampleu: `/rest/v1/` and `/pg/` answered 401 to a keyless request
  from the internet — the API was ASKED, its keys were the only lock — while the https addresses the
  app hands to browsers (`STORAGE_PUBLIC_URL`) answered 404 for want of a router.
  What has not changed: kong's own key checks are still the only gate on that host, so never add a
  route to `kong.yml`, and never publish the API to "test" it.
- The storage route has no key check at the gateway: the storage service verifies each request
  itself (a JWT or an S3 signature).
- `kong.yml` routes `/auth`, `/realtime` and `/functions` to services this compose does not run, so
  those paths fail.
- The dashboard password (`SUPABASE_DASHBOARD_PASSWORD`) guards no route. Studio's sign-in is the
  office's SSO.

Gates: G23 (a gallery app ships disabled).
