# The registry beside the panel (DGO-4364)

Moved here from `AGENT.md` (DGO-4463, 6000-byte budget): the story and the rules of `rdap.py`. AGENT.md keeps the
summary an agent needs.

The panel shows InterNIC's own database, not what the world resolves. On 2026-12-25 03:32Z the registrar (PDR,
PublicDomainRegistry, IANA id 303) held knesset.cloud because the registrant's e-mail was not verified within ICANN's
15 days; RDAP showed `ns1/ns2.verification-hold.suspended-domain.com` while the panel listed sitesdepot and nothing
wrong, and nobody saw it for ~42 hours. The hold was in the nameservers' NAMES only: the status list said just
«client transfer prohibited».

`rdap.py` reads every panel domain's RDAP record (from the registry that answers for its TLD, found in IANA's
bootstrap; rdap.org only as the fallback — it answered 429 on 2026-12-27) at every `domains` and once a day
(over the panel's last list, kept in `/data/registry.json`: the daily round never drives the browser). It flags a
hold (`clientHold`/`serverHold`/`verification-hold` in the status or in a nameserver's name), a registry nameserver set
that is not the panel's, and a gTLD 12+ days after registration with no evidence of verification: a reminder naming
the verification mail from the registrar to the registrant's address. Evidence is the registry itself (past day 15
and one more with no hold) or `registrant-verified` at the office's own shell (loopback only, as a consent). A finding
goes to the flow when it appears and once a day while it lasts; `registry.cleared` when the registry answers without
it. `.il` has no RDAP service: said, never flagged. Nothing here writes to the registrar: a registrant's contact
changes only with the owner's yes. Its tests: `test_rdap.py` (recorded answers in `testdata/rdap/`, no network).
