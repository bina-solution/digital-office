# Reading InterNIC's zone editor — the details behind AGENT.md's traps

Moved here from `AGENT.md` (DGO-4463, 6000-byte budget). AGENT.md keeps the rule; this has the why.

- A zone row is identified by its FIELD NAMES, not its position: `select[name=rectype_<n>]` AND
  `input[name=specs_<n>]`, `<n>` being the TYPE's index. Every other row with a type select is a TEMPLATE
  (the add-record form, SRV sub-rows); read positionally they invented an apex A no resolver answers. The
  page also ships hidden blocks — `#office365_template` (six Microsoft CNAMEs it only OFFERS), `#default_records_template`,
  `#empty_zone_record` — whose rows carry per-record names: they are skipped, or the save dialog's count refuses.
- Its tests: `python3 apps/domain-internic/test_write_record.py`, `test_portal_write.py`, `test_rdap.py` (its
  app-level cases need fastapi: the app's image), and `test_portal_js.py` (needs Playwright with its Chromium;
  skipped without).
