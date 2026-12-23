/**
 * web-search-office — עזריה's web_search, answered by the harness itself (DGO-3640).
 *
 * The owner, msg 5755 (2026-12-18): «עזריה יש לו מנוע חיפוש משל עצמו … זה צריך לקרות מקומית בהרנס כמו קלוד קוד».
 * The stock dsh-base gives web_search to DeepSeek's Search API, billed to the model provider's prepay: it died with
 * 402 «Insufficient Balance» (msg 5750), and with those rows disabled (9c0e9bc21) the tool answered «configured web
 * provider "deepseek-search-api" is not registered» — measured 04:11Z, the agent then guessed a URL to fetch.
 *
 * This provider registers in the `ctx.web` seam as `office-search` (the Bina profile selects it). No key, no
 * account, no model provider — two of the office's own ways, in order:
 *   1. DuckDuckGo's HTML results page, asked by the harness itself: under a second when it answers. Measured from the
 *      HP 12-18 04:2xZ it blocks a server that searched a few times (202, «bots use DuckDuckGo too»), as do Bing,
 *      Mojeek, Brave and Yahoo — so it is only the fast first try;
 *   2. the office browser (browser42): Google in the office's own Chrome, over its agent door with the runner's token
 *      from the vault (browser42 names bina-ds a token reader). Measured from inside bina-ds 04:4xZ: «ענן הכנסת» → 8
 *      results, knesset.cloud first, in 38 s. One search at a time: it is one shared browser.
 * A way that answers nothing usable is said with the other's reason, never an empty «no results».
 */

import { readFileSync } from 'node:fs'
import { hostname } from 'node:os'

export const name = '@bina/dsh-web-search-office'
export const inject = ['web']

export const PROVIDER_ID = 'office-search'
const ENDPOINT = 'https://html.duckduckgo.com/html/'
const TIMEOUT_MS = 15000
const VAULT = (process.env.CONNECTIONS_URL || 'http://connections:8990').replace(/\/+$/, '')
const BROWSER = (process.env.BROWSER42_URL || 'http://browser42:8766').replace(/\/+$/, '')
const RUNNER = 'browser42-task-runner'
const BROWSER_MS = 120000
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
        return Number.isFinite(n) ? String.fromCodePoint(n) : m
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
  constructor(fetchImpl = globalThis.fetch) {
    this.id = PROVIDER_ID
    this.title = 'חיפוש של הלשכה'
    this.description = {
      en: 'The harness searches by itself: a search engine\'s public results page, else Google in the office browser. No key, no model provider\'s balance.',
      he: 'ההרנס מחפש בעצמו: בדף התוצאות של מנוע חיפוש, ואם לא — ב-Google בדפדפן הלשכה. בלי מפתח ובלי יתרה של ספק מודל.',
    }
    this.fetchImpl = fetchImpl
    this.queue = Promise.resolve()      // the office browser is one: its searches go one after another
    this.token = ''
  }

  available() {
    return typeof this.fetchImpl === 'function'
  }

  async search(request, signal) {
    const query = String(request?.query || '').trim()
    if (!query) return { sources: [], truncated: false }
    let first
    try {
      return await this.searchPage(query, signal)
    } catch (e) {
      if (signal?.aborted) throw e
      first = e
    }
    try {
      return await this.searchBrowser(query, signal)
    } catch (e) {
      if (signal?.aborted) throw e
      throw Object.assign(new Error(`${first.message}; and the office browser: ${e.message}`), { code: 'WEB_PROVIDER_FAILED' })
    }
  }

  /** One search in the office browser's Google: start → js → finish, one at a time. */
  searchBrowser(query, signal) {
    const run = this.queue.then(() => this.browserOnce(query, signal))
    this.queue = run.catch(() => {})
    return run
  }

  async browserOnce(query, signal) {
    const deadline = AbortSignal.timeout(BROWSER_MS)
    const sig = signal ? AbortSignal.any([signal, deadline]) : deadline
    const slug = 'office-search-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6)
    try {
      await this.task(['start', slug, 'https://www.google.com/search?hl=he&num=10&q=' + encodeURIComponent(query)], sig)
      const got = await this.task(['js', slug, GOOGLE_EXPR], sig)
      const rows = JSON.parse(got.result ?? got.value ?? '[]')
      const sources = googleSources(rows)
      if (!sources.length) throw new Error('Google in the office browser showed no results')
      return { sources, truncated: false }
    } finally {
      await this.close(slug)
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
      throw Object.assign(new Error(`office-search: the search engine answered ${res.status} without a results page (${text(html).slice(0, 160)})`),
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
