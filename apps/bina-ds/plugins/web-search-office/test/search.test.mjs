// web-search-office (DGO-3640): the results page → the seam's sources; a page that is not one is said as a failure.
//   node --test apps/bina-ds/plugins/web-search-office/test/
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { OfficeSearchProvider, PROVIDER_ID, apply, citeUrl, googleSources, googleUrl, ownContainer, parse, target, text } from '../lib/index.js'

// the shape DuckDuckGo's HTML endpoint served on 2026-12-18 (bina-ds-hp, «Z.ai GLM models API»: 200, 10 results)
const PAGE = `<div id="links" class="results">
<div class="result results_links results_links_deep web-result">
 <h2 class="result__title"><a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fz.ai%2Fmodel%2Dapi&amp;rut=1abb">Z.ai API Platform &mdash; Start building with <b>GLM</b>-5.3</a></h2>
 <a class="result__snippet" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fz.ai%2Fmodel%2Dapi">The <b>GLM</b> models, priced per token &amp; served worldwide.</a>
</div>
<div class="result results_links results_links_deep result--ad">
 <h2 class="result__title"><a class="result__a" href="https://duckduckgo.com/y.js?ad_domain=x&amp;u3=1">An ad</a></h2>
</div>
<div class="result results_links results_links_deep web-result">
 <h2 class="result__title"><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fdocs.z.ai%2Fguides%2Fllm%2Fglm%2D5.4&amp;rut=2ae3">GLM-5.4 - Overview</a></h2>
 <a class="result__snippet" href="#">The newest model.</a>
</div>
<div class="result"><h2><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fz.ai%2Fmodel%2Dapi&amp;rut=zz">Z.ai again</a></h2></div>
</div>`

// as fetch answers: `ok` for any 2xx — DuckDuckGo's block is a 202, which only the page itself tells apart
const page = (status, body) => async () => ({ ok: status >= 200 && status < 300, status, text: async () => body })

test('a results page becomes url, title and snippet, in order: the ad and the repeat out', () => {
  assert.deepEqual(parse(PAGE), [
    { url: 'https://z.ai/model-api', title: 'Z.ai API Platform — Start building with GLM-5.3',
      snippet: 'The GLM models, priced per token & served worldwide.' },
    { url: 'https://docs.z.ai/guides/llm/glm-5.4', title: 'GLM-5.4 - Overview', snippet: 'The newest model.' },
  ])
})

test('an address is the result itself, never the engine', () => {
  assert.equal(target('//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa%3Fb%3D1&amp;rut=x'), 'https://example.com/a?b=1')
  assert.equal(target('https://duckduckgo.com/y.js?ad=1'), '')
  assert.equal(target('javascript:alert(1)'), '')
  assert.equal(text('a &amp; b&#39;s <b>c</b>&#x5D0;'), "a & b's cא")
})

test('the provider searches by the page\'s form, with no key, and leaves the cap to the seam', async () => {
  const calls = []
  const p = new OfficeSearchProvider(async (url, init) => { calls.push([url, init]); return page(200, PAGE)() })
  assert.equal(p.id, PROVIDER_ID)
  assert.equal(p.available(), true)
  const got = await p.search({ query: 'glm models', maxResults: 1 })
  assert.deepEqual(got.sources.map(s => s.url), ['https://z.ai/model-api', 'https://docs.z.ai/guides/llm/glm-5.4'],
    'every result: the seam truncates and says so')
  assert.equal(calls[0][0], 'https://html.duckduckgo.com/html/')
  assert.equal(calls[0][1].method, 'POST')
  assert.equal(new URLSearchParams(calls[0][1].body).get('q'), 'glm models')
  assert.ok(!Object.keys(calls[0][1].headers).some(h => /authorization|key|token|cookie/i.test(h)), 'no credential is sent')
})

test('an empty results page is no results; a block is a failure that says what came back', async () => {
  const empty = new OfficeSearchProvider(page(200, '<div class="no-results">No results.</div>'))
  assert.deepEqual(await empty.search({ query: 'zzzz' }), { sources: [], truncated: false })
  const blocked = new OfficeSearchProvider(page(202, '<html>Unfortunately, bots use DuckDuckGo too.</html>'))
  await assert.rejects(blocked.search({ query: 'x' }), /answered 202 without a results page \(Unfortunately, bots/)
})

// Google's rows as the office browser read them from inside bina-ds, 12-18 04:4xZ («ענן הכנסת»: 8 results)
const ROWS = [
  { t: 'ענן הכנסת', c: 'https://knesset.cloud', s: 'כל הקולות של ישראל במקום אחד', h: 'https://www.google.com/goto?url=AAA' },
  { t: 'מיחשוב ענן בממשלה', c: 'https://main.knesset.gov.il › research › pages › incident', s: '', h: 'https://www.google.com/goto?url=BBB' },
  { t: 'ערוץ הכנסת - עמוד ענן', c: 'מעל 650 צפיות · לפני 14 שנים', s: '', h: 'https://www.google.com/goto?url=CCC' },
  { t: 'again', c: 'https://knesset.cloud', s: '', h: 'https://www.google.com/goto?url=DDD' },
]
const BLOCK = '<html>Unfortunately, bots use DuckDuckGo too.</html>'

/** A fake of the three hosts: DuckDuckGo (blocking), the vault and browser42's door; every call recorded. */
function herd({ tokens = ['t1'], js = JSON.stringify(ROWS), refuseFirst = false } = {}) {
  const calls = []
  let n = 0
  const fetchImpl = async (url, init = {}) => {
    const argv = init.body && url.endsWith('/v1/task') ? JSON.parse(init.body).argv : null
    calls.push({ url, argv, auth: init.headers?.Authorization || '' })
    if (url.startsWith('https://html.duckduckgo.com')) return page(202, BLOCK)()
    if (url.includes('/api/agent-token/browser42-task-runner')) {
      return { ok: true, status: 200, json: async () => ({ token: tokens[Math.min(n++, tokens.length - 1)] }) }
    }
    if (refuseFirst && init.headers?.Authorization === 'Bearer t1') return { ok: false, status: 401, json: async () => ({}) }
    // as the runner: finish refuses a task no screenshot + verify accepted (group-manager task_finish)
    const done = calls.filter(c => c.argv?.[1] === argv[1]).map(c => c.argv[0])
    if (argv[0] === 'finish' && !(done.includes('screenshot') && done.includes('verify'))) {
      return { ok: false, status: 409, json: async () => ({ ok: false, error: { code: 'result_not_accepted' } }) }
    }
    const body = argv[0] === 'js' ? { ok: true, result: js } : { ok: true }
    return { ok: true, status: 200, json: async () => body }
  }
  return { calls, fetchImpl }
}

test('a Google cite line is the address; a video\'s line or a cut one is none', () => {
  assert.equal(citeUrl('https://z.ai › model-api'), 'https://z.ai/model-api')
  assert.equal(citeUrl('https://knesset.cloud'), 'https://knesset.cloud/')
  assert.equal(citeUrl('מעל 650 צפיות · לפני 14 שנים'), '')
  assert.equal(citeUrl('https://example.com › a › …'), '')
  assert.deepEqual(googleSources(ROWS).map(s => s.url), [
    'https://knesset.cloud/', 'https://main.knesset.gov.il/research/pages/incident', 'https://www.google.com/goto?url=CCC'])
})

test('a result\'s own link wins over its cite breadcrumb, which drops ids', () => {
  assert.equal(googleUrl('https://www.imdb.com/title/tt0111161/', 'https://www.imdb.com › title'), 'https://www.imdb.com/title/tt0111161/')
  assert.equal(googleUrl('https://www.google.com/url?q=https://example.com/a%3Fb&sa=U', 'https://example.com › a'), 'https://example.com/a?b')
  assert.equal(googleUrl('https://www.google.com/goto?url=XYZ', 'https://z.ai › model-api'), 'https://z.ai/model-api')
  assert.equal(googleUrl('https://www.google.com/goto?url=XYZ', 'views'), 'https://www.google.com/goto?url=XYZ')
})

test('when DuckDuckGo blocks, the office browser\'s Google answers — with the vault\'s token, the tab finished', async () => {
  const h = herd()
  const got = await new OfficeSearchProvider(h.fetchImpl).search({ query: 'ענן הכנסת' })
  assert.equal(got.sources[0].url, 'https://knesset.cloud/')
  assert.equal(got.sources[0].title, 'ענן הכנסת')
  const verbs = h.calls.filter(c => c.argv).map(c => c.argv[0])
  assert.deepEqual(verbs, ['start', 'js', 'screenshot', 'verify', 'finish'])
  assert.match(h.calls.find(c => c.argv?.[0] === 'start').argv[2], /^https:\/\/www\.google\.com\/search\?hl=he&num=10&q=%D7%A2/)
  assert.ok(h.calls.filter(c => c.argv).every(c => c.auth === 'Bearer t1'))
})

test('a runner token the runner rotated is asked of the vault again, once', async () => {
  const h = herd({ tokens: ['t1', 't2'], refuseFirst: true })
  await new OfficeSearchProvider(h.fetchImpl).search({ query: 'x' })
  assert.equal(h.calls.filter(c => c.url.includes('/api/agent-token/')).length, 2)
  assert.ok(h.calls.filter(c => c.argv?.[0] === 'js').every(c => c.auth === 'Bearer t2'))
})

test('both ways failing is said with both reasons, and the tab is still finished', async () => {
  const h = herd({ js: '[]' })
  await assert.rejects(new OfficeSearchProvider(h.fetchImpl).search({ query: 'x' }),
    /answered 202 without a results page .*; and the office browser: Google in the office browser showed no results/)
  assert.equal(h.calls.filter(c => c.argv?.[0] === 'finish').length, 1)
})

test('the office browser takes one search at a time', async () => {
  const order = []
  const h = herd()
  const slow = async (url, init) => {
    const argv = init?.body && url.endsWith('/v1/task') ? JSON.parse(init.body).argv : null
    if (argv) { order.push(argv[0]); await new Promise(r => setTimeout(r, 5)) }
    return h.fetchImpl(url, init)
  }
  const p = new OfficeSearchProvider(slow)
  await Promise.all([p.search({ query: 'a' }), p.search({ query: 'b' })])
  assert.deepEqual(order, ['start', 'js', 'screenshot', 'verify', 'finish', 'start', 'js', 'screenshot', 'verify', 'finish'])
})

test('the vault knows the caller by its container id', () => {
  const id = 'a'.repeat(64)
  assert.equal(ownContainer(p => p === '/proc/self/cgroup' ? `0::/docker/${id}\n` : ''), id)
  assert.equal(ownContainer(p => p === '/proc/self/mountinfo' ? `x /var/lib/docker/containers/${id}/hostname /etc/hostname` : ''), id)
})

test('apply registers it in the web seam under its id', () => {
  const got = []
  apply({ web: { registerSearchProvider: (p) => { got.push(p.id); return () => {} } } })
  assert.deepEqual(got, ['office-search'])
})
