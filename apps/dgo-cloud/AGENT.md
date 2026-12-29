# Operating «בינה נט» / Bina Net (the `dgo-cloud` app)

One account with Bina (DGO-4078; the whole plan: `context/private/docs/bina-net.md`): a person signs up, Bina approves,
and they get 10 Zooz a week (1 Zooz = ₪1), keys with weekly budgets, and DeepSeek. Its product «לשכה בענן» (DGO-1893):
₪99 a month by Cardcom: a managed DGO on a Hostinger server, ₪24 of AI credit, Claude and OpenAI. Admin: «ניהול». Home: vps1. Notes: `context/private/notes/DGO-1893.md`; API facts:
`context/private/research/DGO cloud 2026-11-15/`. The container `dgo-net` is WireGuard's.

## The pieces (one stdlib-Python service, one SQLite file in `data/dgo-cloud/state`, the volume `dgo_cloud_data` until DGO-2019)

| module | what | the outside party |
|---|---|---|
| `accounts.py` | accounts: scrypt passwords, Google sign-in, httpOnly session (hash kept), one-time links, VIEW AS | Google OAuth |
| `member.py` | approval, the week's gift, keys and budgets, the waiting list | — |
| `billing.py` + `cardcom.py` | the plan, checkout on Cardcom's hosted page (`ChargeAndCreateToken` + tax invoice), monthly token charges, top-ups, cancel | Cardcom v11 |
| `provision.py` + `hostinger.py` | the warm pool, the claim, the nodes' door (hello/poll/jobs/progress), ACME httpreq | Hostinger API |
| `node/` | what runs ON a client server: `bootstrap.sh` (Hostinger's post-install, one boot token), `install.sh` (served at `/node/install.sh`), `agent.py` (dials out; closed verb list) | — |
| `router.py` + `prices.json` | the LLM router: OpenAI- and Anthropic-shaped doors, metering from the provider's own usage, the wallet | DeepSeek, OpenAI, Anthropic |
| `dnsd.py` | the authoritative name server of `cloud.digital-office.co.il` (node names, ACME TXT) | — |
| `server.py` | the doors, the scheduler (pool tick every 20 s; billing every 5 min) | — |

## Money rules (do not loosen)

- A payment counts only when `GetLpResult` says so (ResponseCode 0, the transaction's 0, the amount and ReturnValue
  ours). The return page and the webhook are triggers. `verify()` acts once (`UPDATE … WHERE status='pending'`).
- A renewal's idempotency key is `sub<id>-p<period>`; Cardcom refuses a repeat (608) and returns the first result.
- Agorot everywhere. Usage takes the gift (gone in 7 days, never piles up), then the plan's credit (gone at the period's
  end), then the top-up (never expires).
- Nothing is deleted: a subscription ends, a node is released (its row stays), a key is revoked. Every write is audited.

## Who may do what

- A buyer: their own account, subscription, server (password shown ONCE, then a new one by job), wallet, invoices.
- An admin (`accounts.admin`, seeded from `DGOCLOUD_ADMINS`): everything in «ניהול», VIEW AS a client (read-only, 60
  min, audited), wallet adjustments (±₪1,000), refunds, the pool, the price FX/margin, jobs to any node.
- A node: only through its secret, only for itself (ACME for its own name only), only the verbs in `agent.py`.
- The router: a `dk_` key; 402 when the wallet or the key's budget is at zero, 403 for a model outside the account's.

## The doors

`GET /api/me|dashboard|usage`, `POST /api/auth/signup|login|logout|forgot|reset|verify`, `GET /api/auth/google`,
`POST /api/account[/cloud-wait]`, `/api/keys[/<id>/budget|revoke]`, `/api/checkout {plan}`, `/api/topup {amount}`, `/api/pay/<id>/verify`, `/api/subscription/cancel|
resume`, `/api/my-dgo/reveal|new-password`; admin under `/api/admin/…` (overview, accounts, account/<id>[/approve|status|
credit|admin|cancel], nodes[/order], nodes/<id>/job|release|retry, node/<id>/jobs, pool, pricing, payments[/<id>/refund],
usage, audit, keys/new, view-as). Nodes: `/api/node/hello|poll|progress|job/<id>`, `/api/acme/present|cleanup`.
Cardcom: `/api/cardcom/webhook`. Router: any path on `dgo-llm.<domain>` (or `/llm/…`): `/v1/chat/completions`,
`/chat/completions`, `/v1/messages`, `/v1/models`. Browser writes carry `X-DGO: 1`.

## Running it

- A laptop: `.claude/launch.json` → `dgo-cloud-dev` (Cardcom and the provider simulated) and
  `python3 apps/dgo-cloud/tests/sim_node.py ci-artifacts/dgo-cloud-dev` for a stand-in server running the real agent.
- Tests, one by one: `for t in apps/dgo-cloud/tests/test_*.py; do python3 -m unittest $t; done`.
- vps1 (.env): `DGOCLOUD_ADMINS`, `CARDCOM_TERMINAL`/`CARDCOM_API_NAME`(/`CARDCOM_API_PASSWORD`), `HOSTINGER_API_TOKEN`,
  `DGOCLOUD_OPS_KEY` (Bina's ops public key — on vps1, its root's `/root/.ssh/id_ed25519.pub`), `DGOCLOUD_SSH_FROM`
  (Bina's addresses), `DGOCLOUD_ZONE_IP` (vps1's, 93.184.216.2), `DGOCLOUD_DNS_BIND=93.184.216.2` (the public address
  itself, NOT 0.0.0.0: systemd-resolved holds 127.0.0.53:53 and 127.0.0.54:53 there) +
  `DGOCLOUD_DNS_HOST_PORT=53` (and, once vps1 applies the host baseline, `HOST_DOORS_UDP_EXTRA=53`,
  `HOST_DOORS_TCP_EXTRA=53`), the three provider keys, and Google's client with the redirect
  `https://dgo-cloud.<domain>/api/auth/google/callback`. Then `dgo app enable dgo-cloud`;
  `dgo dgo-cloud admin <email>` makes the first admin without a verify mail.
- Wildcard only: `DGOCLOUD_ROLE=acme` (see compose).

## Traps

- `CARDCOM_SIMULATE=1` answers every payment locally — never on a live office (the admin overview says so in red).
- `DGOCLOUD_ZONE=sslip.io` gives each server `<a-b-c-d>.sslip.io` with no zone of ours — a laptop's and a test's path,
  NOT a sale's: sslip.io is not on the Public Suffix List (checked 2026-11-15), so its Let's Encrypt quota (50 new
  certificates a week) is shared with every sslip.io user in the world and an order can be refused any day. A paying
  client gets a name in our delegated zone (DGO-1894, the two InterNIC records).
- A node's first install takes 10–20 minutes; the pool absorbs it. Three failed installs in six hours stop buying until
  a person looks («שרתים»).
- `prices.json` dates its prices; a provider's price change is a commit there. The admin changes only FX and margin.
