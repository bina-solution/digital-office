/**
 * web-search-office — עזריה's web_search, answered by the harness itself (DGO-3640).
 *
 * The owner, msg 5755 (2026-12-18): «עזריה יש לו מנוע חיפוש משל עצמו … זה צריך לקרות מקומית בהרנס כמו קלוד קוד».
 * The stock dsh-base gives web_search to DeepSeek's Search API, billed to the model provider's prepay: it died with
 * 402 «Insufficient Balance» (msg 5750), and with those rows disabled (9c0e9bc21) the tool answered «configured web
 * provider "deepseek-search-api" is not registered» — measured 04:11Z, the agent then guessed a URL to fetch.
 *
 * This provider registers in the `ctx.web` seam as `office-search` (the Bina profile selects it). No key, no
 * account, no model provider — the office's own ways, in order, all inside ONE budget (DGO-4351):
 *   1. the DGO's web search, the app web-search (SearXNG, apps/web-search): several engines at once, an answer in about
 *      a second, and when every engine refused it says which and why. Measured from inside azaria 2026-12-27: the
 *      owner's «בורסה תל אביב חדשות היום מדדים שיא» → 45 results from 5 engines in 2.6 s;
 *   2. DuckDuckGo's HTML results page, asked by the harness itself — for an office that does not run web-search yet.
 *      It blocks a server that searched a few times (202, «bots use DuckDuckGo too»: measured again 12-27);
 *   3. the office browser (browser42): Google in the office's own Chrome, over its agent door with the runner's token
 *      from the vault (browser42 names azaria a token reader). 38 s for one search at its best (12-18), and one at a
 *      time: it is one shared browser. Only with the time left in the budget, and never queued behind another search.
 * Why the budget (msg 8272, «Error: tool call timed out after 60000ms» twice): the harness's web_search allows 60 s
 * (the preset's searchTimeoutMs) and runs a call's queries AT ONCE. Before, each query waited 15 s on a blocked
 * DuckDuckGo and then queued for the one browser, so three queries were 3 × 38 s in a line and the call died with no
 * reason. Now each way has its own cap, the whole fits in BUDGET_MS, and a search that finds nothing says every way's
 * reason, never an empty «no results» and never a timeout.
 */

import { readFileSync } from 'node:fs'
import { hostname } from 'node:os'

export const name = '@bina/dsh-web-search-office'
export const inject = ['web']

export const PROVIDER_ID = 'office-search'
/** The DGO's web search (apps/web-search): SearXNG's JSON. */
export const DOOR = (process.env.WEB_SEARCH_URL || 'http://web-search:8080').replace(/\/+$/, '')
/** SearXNG gives every engine 3 s and a whole search 6 s (settings.yml): 10 s is its answer plus a loaded host. */
const DOOR_MS = 10000
const ENDPOINT = 'https://html.duckduckgo.com/html/'
const TIMEOUT_MS = 6000
const VAULT = (process.env.CONNECTIONS_URL || 'http://connections:8990').replace(/\/+$/, '')
const BROWSER = (process.env.BROWSER42_URL || 'http://browser42:8766').replace(/\/+$/, '')
const RUNNER = 'browser42-task-runner'
/** One search's whole time, every way included: under the 60 s the harness gives web_search, with room to say why. */
export const BUDGET_MS = 55000
/** The office browser is started only with this much of the budget left: one Google search took 38 s (12-18). */
const BROWSER_MIN_MS = 30000
/** The moment the browser waits before it opens a tab, so a sibling query's abort comes first. */
const PAUSE_MS = 250
const UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'

const ENTITIES = {
  amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', mdash: '—', ndash: '–', hellip: '…',
  lsquo: '‘', rsquo: '’', ldquo: '“', rdquo: '”', laquo: '«', raquo: '»', middot: '·', copy: '©', reg: '®', trade: '™',
}

/** Text of an HTML fragment: tags out, entities decoded, whitespace folded. */
export function text(html) {
  return String(html || '')
    .replace(/<[^>]+>/g, '')
    .replace(/&(#x[0-9a-f]+|#\d+|[a-z0-9]+);/gi, (m, e) => {
      if (e[0] === '#') {
        const n = e[1] === 'x' || e[1] === 'X' ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10)
        return Number.isFinite(n) && n >= 0 && n <= 0x10ffff ? String.fromCodePoint(n) : m
      }
      return ENTITIES[e.toLowerCase()] ?? m
    })
    .replace(/\s+/g, ' ')
    .trim()
}

/** The result's own address: DuckDuckGo links through `//duckduckgo.com/l/?uddg=<url>`; an ad link is none. */
export function target(href) {
  const h = text(href)
  try {
    const u = new URL(h, 'https://duckduckgo.com')
    if (u.hostname.endsWith('duckduckgo.com') && u.pathname === '/l/') {
      const real = u.searchParams.get('uddg')
      return real && /^https?:\/\//.test(real) ? real : ''
    }
    if (u.hostname.endsWith('duckduckgo.com') || u.pathname === '/y.js') return ''   // an ad or the engine's own page
    return /^https?:$/.test(u.protocol) ? u.href : ''
  } catch {
    return ''
  }
}

/** The results page → [{url, title, snippet}], in the page's order, each address once. */
export function parse(html) {
  const out = []
  const seen = new Set()
  // one result block: its title link (class result__a) and, after it, its snippet (class result__snippet)
  const re = /<a[^>]*class="[^"]*result__a[^"]*"[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>([\s\S]*?)(?=<a[^>]*class="[^"]*result__a|$)/g
  for (const m of String(html || '').matchAll(re)) {
    const url = target(m[1])
    if (!url || seen.has(url)) continue
    seen.add(url)
    const snip = /class="[^"]*result__snippet[^"]*"[^>]*>([\s\S]*?)<\/(?:a|div|td)>/.exec(m[3])
    const title = text(m[2])
    const snippet = snip ? text(snip[1]) : ''
    out.push({ url, ...(title ? { title } : {}), ...(snippet ? { snippet } : {}) })
  }
  return out
}

/** A page that is a results page: it has the results container, even when the query found nothing. */
export function isResultsPage(html) {
  return /class="[^"]*\bresults\b|class="[^"]*no-results|id="links"/.test(String(html || ''))
}

/** A Google result's address from its `cite` line («https://z.ai › model-api» → https://z.ai/model-api); "" when the
 * line is no address (a video's «650 views») or is cut short («…»). */
export function citeUrl(cite) {
  const c = String(cite || '').trim()
  if (!/^https?:\/\/\S/.test(c) || /…|\.\.\./.test(c)) return ''
  const parts = c.split(/\s*›\s*/)
  try {
    return new URL(parts.shift() + (parts.length ? '/' + parts.map(encodeURIComponent).join('/') : '')).href
  } catch {
    return ''
  }
}

/** Google's results page, read in the office browser: [{t: title, c: cite, s: snippet, h: the link's href}]. */
export const GOOGLE_EXPR = "JSON.stringify([...document.querySelectorAll('a h3')].map(h=>{const a=h.closest('a');" +
  "const r=a.closest('[data-hveid],div.g,div[jscontroller]');return {t:h.innerText," +
  "c:((r&&r.querySelector('cite'))||{}).innerText||'',s:((r&&r.querySelector('.VwiC3b,[data-sncf]'))||{}).innerText||''," +
  "h:a.href}}))"

/** A result's own address: its link when that is the site itself, a Google `/url?q=` unwrapped, and the cite line
 * only for Google's opaque `/goto` (the cite is a breadcrumb for display — it drops ids, the second reader). */
export function googleUrl(href, cite) {
  try {
    const u = new URL(String(href || ''))
    if (!/^https?:$/.test(u.protocol)) return citeUrl(cite)
    if (!/(^|\.)google\.[a-z.]+$/.test(u.hostname)) return u.href
    const q = u.searchParams.get('q') || u.searchParams.get('url') || ''
    if (u.pathname === '/url' && /^https?:\/\//.test(q)) return q
    return citeUrl(cite) || u.href
  } catch {
    return citeUrl(cite)
  }
}

/** The rows GOOGLE_EXPR returned → the seam's sources, each address once. */
export function googleSources(rows) {
  const out = []
  const seen = new Set()
  for (const r of Array.isArray(rows) ? rows : []) {
    const url = googleUrl(r?.h, r?.c)
    if (!url || seen.has(url)) continue
    seen.add(url)
    const title = String(r?.t || '').trim()
    const snippet = String(r?.s || '').trim()
    out.push({ url, ...(title ? { title } : {}), ...(snippet ? { snippet } : {}) })
  }
  return out
}

/** SearXNG's JSON → the seam's sources, each address once, in its order (its score: several engines agreeing first).
 * Its titles and contents are plain text already: whitespace folded, nothing decoded or stripped («vector<int>» stays). */
export function doorSources(data) {
  const plain = (v) => String(v ?? '').replace(/\s+/g, ' ').trim()
  const out = []
  const seen = new Set()
  for (const r of Array.isArray(data?.results) ? data.results : []) {
    const url = String(r?.url || '').trim()
    if (!/^https?:\/\//.test(url) || seen.has(url)) continue
    seen.add(url)
    const title = plain(r?.title)
    const snippet = plain(r?.content)
    out.push({ url, ...(title ? { title } : {}), ...(snippet ? { snippet } : {}) })
  }
  return out
}

/** The engines that did not answer, as SearXNG names them ([[engine, why], …]). */
export function refused(data) {
  const pairs = Array.isArray(data?.unresponsive_engines) ? data.unresponsive_engines : []
  return pairs.filter(p => Array.isArray(p) && p.length >= 2).map(p => [String(p[0]), String(p[1])])
}

/** …as one line: «duckduckgo: CAPTCHA; bing: timeout». */
export function refusals(data) {
  return refused(data).map(([e, why]) => `${e}: ${why}`).join('; ')
}

/** No results is a failure only when EVERY engine the door asks refused (the second reader, DGO-4351: duckduckgo
 * refuses on every search, so «some engine refused» would turn each true «nothing found» into a fall to the browser).
 * `engines` is the door's own list of web engines; unknown (its /config did not answer) counts any refusal. */
export function everyEngineRefused(data, engines) {
  const out = new Set(refused(data).map(([e]) => e))
  if (!out.size) return false
  if (!Array.isArray(engines) || !engines.length) return true
  return engines.every(e => out.has(e))
}

/** This container's id, as the vault knows a caller (X-Conn-Container — newsflow's way, DGO-1152). */
export function ownContainer(read = (p) => readFileSync(p, 'utf8')) {
  for (const [path, re] of [['/proc/self/cgroup', /\/docker\/([0-9a-f]{64})/], ['/proc/self/mountinfo', /\/containers\/([0-9a-f]{64})\//]]) {
    try {
      const m = re.exec(read(path))
      if (m) return m[1]
    } catch {}
  }
  return hostname()
}

export class OfficeSearchProvider {
  constructor(fetchImpl = globalThis.fetch, now = Date.now) {
    this.id = PROVIDER_ID
    this.title = 'חיפוש של הלשכה'
    this.description = {
      en: 'The harness searches by itself: the DGO\'s web search (SearXNG, several engines at once), else a search engine\'s public results page, else Google in the office browser. No key, no model provider\'s balance.',
      he: 'ההרנס מחפש בעצמו: בחיפוש ברשת של הלשכה (SearXNG, כמה מנועים בבת אחת), ואם לא — בדף התוצאות של מנוע חיפוש, ואם לא — ב-Google בדפדפן הלשכה. בלי מפתח ובלי יתרה של ספק מודל.',
    }
    this.fetchImpl = fetchImpl
    this.now = now
    this.browserBusy = false            // the office browser is one: a second search is told so, never queued
    this.closing = Promise.resolve()    // the last browser tab's finish, running behind its answer
    this.token = ''
    this.engines = { at: -Infinity, names: null }   // the door's web engines, read from its /config
  }

  available() {
    return typeof this.fetchImpl === 'function'
  }

  /** Every way in order, inside BUDGET_MS; the first that answers wins, and none answering is said with each reason. */
  async search(request, signal) {
    const query = String(request?.query || '').trim()
    if (!query) return { sources: [], truncated: false }
    const now = this.now
    const start = now()
    const why = []
    const ways = [
      ['the DGO\'s web search', () => this.searchDoor(query, signal)],
      ['DuckDuckGo', () => this.searchPage(query, signal)],
      ['the office browser', () => {
        const left = BUDGET_MS - (now() - start)
        if (this.browserBusy) throw new Error('busy with another search (one shared browser)')
        if (left < BROWSER_MIN_MS) throw new Error(`not tried: ${Math.max(0, Math.round(left / 1000))} s left of the search's ${BUDGET_MS / 1000} s, and one Google search there takes ~38 s`)
        return this.searchBrowser(query, signal, left)
      }],
    ]
    for (const [name, way] of ways) {
      try {
        return await way()
      } catch (e) {
        if (signal?.aborted) throw e
        why.push(`${name}: ${e.message}`)
      }
    }
    throw Object.assign(new Error(`office-search found nothing usable — ${why.join('; ')}`), { code: 'WEB_PROVIDER_FAILED' })
  }

  /** The DGO's web search: SearXNG's JSON. No results with engines refusing is a failure that names them; no results
   * with every engine answering is the true answer «nothing found». */
  async searchDoor(query, signal) {
    const timeout = AbortSignal.timeout(DOOR_MS)
    const url = `${DOOR}/search?${new URLSearchParams({ q: query, format: 'json' })}`
    let res
    try {
      res = await this.fetchImpl(url, { headers: { Accept: 'application/json' }, signal: signal ? AbortSignal.any([signal, timeout]) : timeout })
    } catch (e) {
      if (signal?.aborted) throw e
      throw new Error(timeout.aborted ? `no answer in ${DOOR_MS / 1000} s` : `not reachable (${e.cause?.code || e.message}) — is the app web-search up on this DGO?`)
    }
    if (!res.ok) throw new Error(`answered ${res.status}`)
    const data = await Promise.resolve().then(() => res.json()).catch(() => null)
    if (!data || !Array.isArray(data.results)) throw new Error('answered something that is not its JSON')
    const sources = doorSources(data)
    if (!sources.length && refused(data).length && everyEngineRefused(data, await this.doorEngines(signal))) {
      throw new Error(`every engine refused (${refusals(data)})`)
    }
    return { sources, truncated: false }
  }

  /** The door's web engines (its /config: enabled, category general), read again every 10 minutes; null when it does
   * not say — then any refusal of an empty answer counts as all (everyEngineRefused). */
  async doorEngines(signal) {
    if (this.now() - this.engines.at < 600000) return this.engines.names
    let names = null
    try {
      const timeout = AbortSignal.timeout(3000)
      const res = await this.fetchImpl(`${DOOR}/config`, { headers: { Accept: 'application/json' }, signal: signal ? AbortSignal.any([signal, timeout]) : timeout })
      const conf = res.ok ? await res.json() : null
      const list = (Array.isArray(conf?.engines) ? conf.engines : [])
        .filter(e => e?.enabled && Array.isArray(e.categories) && e.categories.includes('general')).map(e => String(e.name))
      names = list.length ? list : null
    } catch {
      if (signal?.aborted) throw signal.reason
    }
    this.engines = { at: this.now(), names }
    return names
  }

  /** One search in the office browser's Google: start → js, never two at once. The answer (or its reason) goes back
   * the moment it is known; the tab is finished behind it (up to 3 × 20 s), and the browser stays busy until then —
   * awaiting that close is what would spend the budget a second time. */
  async searchBrowser(query, signal, ms = BUDGET_MS) {
    this.browserBusy = true
    const slug = 'office-search-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6)
    const tab = { opened: false }
    try {
      // a moment before the tab: the sibling queries of one call reach this step together, and one told «busy» aborts
      // the call — then no tab is opened only to be closed (the second reader, DGO-4351)
      await new Promise(r => setTimeout(r, PAUSE_MS))
      if (signal?.aborted) throw signal.reason ?? new Error('aborted')
      return await this.browserOnce(query, slug, signal, ms - PAUSE_MS, tab)
    } finally {
      // a tab never opened has nothing to finish: the browser is free at once
      if (tab.opened) this.closing = this.close(slug).finally(() => { this.browserBusy = false })
      else this.browserBusy = false
    }
  }

  async browserOnce(query, slug, signal, ms = BUDGET_MS, tab = {}) {
    const deadline = AbortSignal.timeout(ms)
    const sig = signal ? AbortSignal.any([signal, deadline]) : deadline
    try {
      tab.opened = true
      await this.task(['start', slug, 'https://www.google.com/search?hl=he&num=10&q=' + encodeURIComponent(query)], sig)
      const got = await this.task(['js', slug, GOOGLE_EXPR], sig)
      const rows = JSON.parse(got.result ?? got.value ?? '[]')
      const sources = googleSources(rows)
      if (!sources.length) throw new Error('Google there showed no results')
      return { sources, truncated: false }
    } catch (e) {
      if (deadline.aborted && !signal?.aborted) throw new Error(`no answer in the ${Math.round(ms / 1000)} s left`)
      throw e
    }
  }

  /** The tab closed the way the runner accepts it (newsflow's way): finish refuses a task no screenshot verified
   * (the second reader: three searches left their Google tabs open, and six fill the shared browser's tab cap). */
  async close(slug) {
    for (const verb of ['screenshot', 'verify', 'finish']) {
      try {
        await this.task([verb, slug], AbortSignal.timeout(20000))
      } catch {
        if (verb === 'finish') return   // the runner's watchdog and reaper end a task left behind
      }
    }
  }

  /** One verb on the office browser's agent door, with the runner's token (asked of the vault again on a 401). */
  async task(argv, signal) {
    for (const fresh of [false, true]) {
      if (!this.token || fresh) this.token = await this.runnerToken(signal)
      const res = await this.fetchImpl(BROWSER + '/v1/task', {
        method: 'POST',
        headers: { 'content-type': 'application/json', ...(this.token ? { Authorization: 'Bearer ' + this.token } : {}) },
        body: JSON.stringify({ argv }),
        signal,
      })
      if (res.status === 401 && !fresh) continue
      const body = await res.json().catch(() => ({}))
      if (!res.ok || body.ok === false) {
        throw new Error(`browser42 ${argv[0]} answered ${res.status} ${body.error?.code || ''} ${String(body.error?.message || '').slice(0, 120)}`.trim())
      }
      return body
    }
    throw new Error('browser42 refused the runner token twice')
  }

  async runnerToken(signal) {
    try {
      const res = await this.fetchImpl(`${VAULT}/api/agent-token/${RUNNER}`, { headers: { 'X-Conn-Container': ownContainer() }, signal })
      const body = await res.json().catch(() => ({}))
      return String(body.token || '').trim()
    } catch {
      return ''
    }
  }

  async searchPage(query, signal) {
    const timeout = AbortSignal.timeout(TIMEOUT_MS)
    // a POST of the page's own form: repeated GETs are answered 202 with a bot challenge, the form is not (the second
    // reader, measured back to back from the HP: GET 202 with 0 results, POST 200 with 10)
    const res = await this.fetchImpl(ENDPOINT, {
      method: 'POST',
      headers: {
        'User-Agent': UA, 'Accept-Language': 'he,en;q=0.8', Accept: 'text/html',
        'Content-Type': 'application/x-www-form-urlencoded', Referer: 'https://html.duckduckgo.com/',
      },
      body: new URLSearchParams({ q: query, kl: 'wt-wt', b: '' }).toString(),
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    })
    const html = await res.text()
    if (!res.ok || !isResultsPage(html)) {
      // a block or a changed page is said as itself: the model then fetches a known page instead of trusting «nothing»
      throw Object.assign(new Error(`answered ${res.status} without a results page (${text(html).slice(0, 160)})`),
        { code: 'WEB_PROVIDER_FAILED' })
    }
    // every result: the seam caps them to maxResults and says so (tool-web's «Refine the query for more»)
    return { sources: parse(html), truncated: false }
  }
}

export function apply(ctx) {
  // the seam ties the registration to this plugin's fiber: disposed with it, as the stock provider's is
  ctx.web.registerSearchProvider(new OfficeSearchProvider())
}
