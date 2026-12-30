/**
 * lang.js — the timeline's words in the DGO's own language (DGO-3313).
 *
 * `L(he, en)` answers the one the DGO speaks: `active` of the compiler's `.generated/registry/locale.json`, else its
 * `default`, else Hebrew. Read again at most once a minute, so a language changed in Settings reaches the next bar
 * without a restart and a busy session never reads the file per event.
 */
import { readFileSync } from 'node:fs'

const EVERY_MS = 60_000
let known = { lang: 'he', until: 0 }

export function readLanguage (root = process.env.DSH_OFFICE_ROOT) {
  try {
    const doc = JSON.parse(readFileSync(`${String(root || '.').replace(/\/+$/, '')}/.generated/registry/locale.json`, 'utf8'))
    for (const code of [doc?.active, doc?.default]) if (typeof code === 'string' && /^[a-z]{2}$/.test(code)) return code
  } catch { /* no compiled locale: the default below */ }
  return 'he'
}

/** Hold one language whatever the file says (the tests); no argument goes back to the file. */
export function holdLanguage (lang) {
  known = lang ? { lang, until: Infinity } : { lang: 'he', until: 0 }
}

export function L (he, en) {
  if (Date.now() >= known.until) known = { lang: readLanguage(), until: Date.now() + EVERY_MS }
  return known.lang === 'he' ? he : en
}
