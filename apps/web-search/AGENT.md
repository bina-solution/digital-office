# web-search — «חיפוש ברשת», the DGO's own web search (DGO-4351)

One door every agent asks for a web search: SearXNG, the open-source metasearch engine (AGPL-3.0), from its official
image. No API key, no account, no model provider's balance. It asks several engines at once and answers in about a
second; when every engine refuses, its answer says which and why (`unresponsive_engines`). The owner's demand, msg 8272:
open, free, no key, stable for years, very fast.

## Who asks it (all over the office's network, none over a route — it has no tile and no address outside)
- **Azaria's harness**, `web_search` for every model it runs (DeepSeek, Gemini, OpenRouter…):
  `apps/azaria/plugins/web-search-office` asks this door first, then DuckDuckGo's page, then Google in the office
  browser, inside the tool's 60 s and saying each way's reason when none answers.
- **The MCP tool** `web_search` (`apps/mcp/mcp.py`): Claude sessions and Azaria see it as `mcp__azaria-tools__web_search`.
- **The CLI**:
```bash
./dgo web-search find "מחיר הזהב היום"          # results, the engines that answered, and who refused and why
./dgo web-search find "<words>" -n 20 --json    # {q, took_ms, total, results[{url,title,snippet,engines}], unresponsive}
./dgo web-search engines                        # which engines are on, each one's last error (CAPTCHA, 429, suspended)
```
- Raw, from any container on the network: `http://web-search:8080/search?q=<words>&format=json`.

## The engines (settings.yml says why each)
google cse (best Hebrew; a bonus that may break in 2027), bing, yahoo, yandex, mwmbl (open index), wikipedia (official
API), duckduckgo. An engine that blocks the office is suspended (1 h access denied, 6 h CAPTCHA, 15 min 429) and asked
again after. Measured from the HP 2026-12-27: 0.35–1.4 s a search, 20–87 results; DuckDuckGo and Brave refused.

## Keeping it alive
- **Update the pin every week or two** (`docker-compose.yml`, tag + index digest, gate G15): engines are fixed upstream
  almost weekly. After the bump: `./dgo apps up web-search`, then `./dgo web-search engines` and one `find`.
- `./dgo web-search engines` shows the refusers. One refusing is normal; when only one engine still answers, that is
  the moment to look at upstream issues (github.com/searxng/searxng/issues) and update.
- No limiter, no valkey, no volume: nothing to back up. The secret is made at each start (`SEARXNG_SECRET`).
