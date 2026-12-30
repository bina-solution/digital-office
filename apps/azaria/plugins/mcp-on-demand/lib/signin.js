/**
 * What an MCP server is let in with, one file a server: `$DSH_HOME/mcp-access/<name>.json`, readable by this container
 * alone (DGO-4610). Either a key a person pasted (`key`), or the sign-in of OAuth: the client the server registered, its
 * tokens, and what a sign-in on its way needs. The door (adapter/mcp.mjs) signs in; the plugin uses and renews.
 */
import { randomUUID } from 'node:crypto'
import { chmodSync, existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import path from 'node:path'

export class Access {
  constructor(dir) { this.dir = dir }
  file(server) { return path.join(this.dir, `${server}.json`) }
  read(server) { try { return JSON.parse(readFileSync(this.file(server), 'utf8')) || {} } catch { return {} } }
  write(server, more) {
    const next = Object.fromEntries(Object.entries({ ...this.read(server), ...more }).filter(([, v]) => v !== undefined)), tmp = `${this.file(server)}.${randomUUID()}`
    mkdirSync(this.dir, { recursive: true, mode: 0o700 }); chmodSync(this.dir, 0o700)
    writeFileSync(tmp, JSON.stringify(next), { mode: 0o600 }); renameSync(tmp, this.file(server))
  }
  drop(server) { rmSync(this.file(server), { force: true }) }

  /** The harness's MCP client asks this for its tokens. `go(url)`: where a person signs in; with none, a server that wants
   *  a sign-in says so instead of opening one nobody sees. */
  provider(server, { back, go } = {}) {
    // the plugin writes only beside what is there: a server removed while it was in use does not come back
    const read = () => this.read(server), write = (o) => { if (go || existsSync(this.file(server))) this.write(server, o) }
    // a sign-in on its way keeps what it was given apart (`next`) until it ends, so one nobody ended leaves the first as it was
    const mine = () => { const a = read(); return !go ? a.client : a.next?.back === back ? a.next.client : a.back === back ? a.client : undefined }
    return {
      get redirectUrl() { return back || read().back || 'http://localhost/' },
      get clientMetadata() { return { client_name: 'Azaria', redirect_uris: [this.redirectUrl], grant_types: ['authorization_code', 'refresh_token'], response_types: ['code'], token_endpoint_auth_method: 'none' } },
      clientInformation: mine,                                      // registered for another address of this office, it could not come back here
      saveClientInformation: (client) => write(go ? { next: { client, back } } : { client }),
      tokens: () => read().tokens,
      saveTokens: (tokens) => { const { next } = read(); write({ tokens, ...(go ? { verifier: undefined, state: undefined, next: undefined, ...(next?.back === back ? next : {}) } : {}) }) },
      state: () => { const state = randomUUID(); if (go) write({ state, asked: Date.now(), asking: back }); return state },
      saveCodeVerifier: (verifier) => { if (go) write({ verifier }) },
      codeVerifier: () => { const { verifier } = read(); if (!verifier) throw new Error('no sign-in is on its way'); return verifier },
      discoveryState: () => read().found,
      saveDiscoveryState: (found) => write({ found }),
      invalidateCredentials: (what) => write({ ...(what === 'all' || what === 'client' ? { client: undefined, next: undefined } : {}), ...(what === 'all' || what === 'tokens' ? { tokens: undefined } : {}), ...(what === 'all' || what === 'verifier' ? { verifier: undefined } : {}), ...(what === 'all' || what === 'discovery' ? { found: undefined } : {}) }),
      redirectToAuthorization: (url) => { if (!go) throw new Error('it needs a sign-in: Azaria\'s settings, «חיבורי כלים»'); go(String(url)) },
    }
  }
}
