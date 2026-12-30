// rules.mjs — the decisions that need no browser, each one a pure function with its test (test/rules.test.mjs).

// What a person typed in the address bar: an address, or words to search. Only http(s) ever opens: `file:` would
// read this container, and `javascript:` would run in the page that is open. Words go to Brave: Google answers this browser
// with «I am not a robot» in place of results, 4 searches of 4 (2026-12-29); google.com itself opens as any site does.
export function address(typed, search = "https://search.brave.com/search?q=") {
  const s = String(typed ?? "").trim();
  if (!s) return null;
  if (/^https?:\/\//i.test(s)) { try { return new URL(s).href; } catch { return null; } }
  if (s === "about:blank") return s;
  const bare = /^[^\s/?#@:]+(?::\d{1,5})?(?:[/?#]\S*)?$/.test(s);
  const host = s.split(/[/?#:]/)[0];
  if (bare && (/\.[^\s.\d][^\s.]*$/.test(host) || /^\d{1,3}(\.\d{1,3}){3}$/.test(host) || host === "localhost")) {
    try { return new URL(`https://${s}`).href; } catch { /* words, then */ }
  }
  if (/^[a-z][a-z0-9+.-]*:/i.test(s) && !/\s/.test(s) && !/^[^:]+:\d/.test(s)) return null;
  return search + encodeURIComponent(s);
}

// Is this address inside: this container, the DGO's network, the house it stands in? way-out.mjs refuses those.
export function inside(host) {
  const h = host.replace(/^\[|\]$/g, "").toLowerCase();
  if (h.includes(":")) return h === "::" || h === "::1" || /^f[cde]/.test(h) || /^::ffff:/.test(h);
  if (/^\d+(\.\d+){3}$/.test(h)) {
    const [a, b] = h.split(".").map(Number);
    return a === 0 || a === 10 || a === 127 || (a === 169 && b === 254) || (a === 172 && b >= 16 && b < 32) || (a === 192 && b === 168) || (a === 100 && b >= 64 && b < 128);
  }
  return !h.includes(".") || /\.(localhost|local|internal|lan|home|arpa)$/.test(h);
}

// The viewer's page lives on the console's own origin, so nothing that could run is ever served from it.
const PASSIVE = /^(image\/|font\/|text\/css\b|audio\/|video\/|application\/(font|x-font|vnd\.ms-fontobject))/i;
export function passive(type, u = "") {
  if (PASSIVE.test(type || "")) return type;
  if (/^(application\/octet-stream|binary\/octet-stream|)$/i.test((type || "").split(";")[0].trim())) {
    const ext = (u.split(/[?#]/)[0].match(/\.([a-z0-9]{2,5})$/i) || [])[1]?.toLowerCase();
    return { woff2: "font/woff2", woff: "font/woff", ttf: "font/ttf", otf: "font/otf", png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp", gif: "image/gif", avif: "image/avif", ico: "image/x-icon", css: "text/css" }[ext] || null;
  }
  return null;
}

// What the bytes themselves say they are, for a resource that comes with no header: a picture, a font, or nothing.
const SIGNS = [["89504e47", "image/png"], ["ffd8ff", "image/jpeg"], ["47494638", "image/gif"], ["774f4632", "font/woff2"], ["774f4646", "font/woff"], ["00010000", "font/ttf"], ["4f54544f", "font/otf"], ["00000100", "image/x-icon"]];
export function sniff(b) {
  const hex = b.subarray(0, 12).toString("hex"), found = SIGNS.find(([h]) => hex.startsWith(h));
  if (found) return found[1];
  if (hex.startsWith("52494646") && hex.endsWith("57454250")) return "image/webp";
  if (b.subarray(4, 12).toString("latin1") === "ftypavif") return "image/avif";
  return /^\s*(<\?xml[^>]*>\s*)?(<!--[\s\S]*?-->\s*)*(<!DOCTYPE svg[^>]*>\s*)?<svg[\s>]/i.test(b.subarray(0, 2000).toString("utf8")) ? "image/svg+xml" : "";
}

// A stylesheet that is served through here keeps naming its pictures and fonts through here.
export function throughHere(css, base, wrap) {
  const at = (u) => { try { return new URL(u, base).href; } catch { return null; } };
  const swap = (whole, u) => {
    if (/^(data:|blob:|#|about:)/i.test(u)) return whole;
    const abs = at(u);
    return abs ? `url("${wrap(abs)}")` : whole;
  };
  return css
    .replace(/@import\s+(["'])(.*?)\1/gi, (w, q, u) => `@import ${swap(w, u)}`)
    .replace(/url\(\s*(?:"([^"]*)"|'([^']*)'|([^)"'\s]+))\s*\)/gi, (w, a, b, c) => {
      const u = a ?? b ?? c ?? "";
      return u.startsWith(wrap("")) ? w : swap(w, u);
    });
}

const KEYS = { Enter: 13, Tab: 9, Escape: 27, Backspace: 8, Delete: 46, ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40, Home: 36, End: 35, PageUp: 33, PageDown: 34, " ": 32 };
for (let i = 1; i <= 12; i++) KEYS[`F${i}`] = 111 + i;
export function keyEvents({ key, code = "", mods = 0 }) {
  const one = typeof key === "string" && [...key].length === 1;
  if (!one && !KEYS[key]) return [];
  const windowsVirtualKeyCode = KEYS[key] || (/^[a-z0-9]$/i.test(key) ? key.toUpperCase().charCodeAt(0) : 0);
  const typed = key === "Enter" ? "\r" : one && !(mods & 0b0110) ? key : undefined;       // 2 = Ctrl, 4 = Meta
  const base = { key, code, modifiers: mods, windowsVirtualKeyCode };
  return [{ type: typed ? "keyDown" : "rawKeyDown", ...(typed ? { text: typed } : {}), ...base }, { type: "keyUp", ...base }];
}

export function screen({ w, h, dpr = 1, touch = false }) {
  const n = (v, lo, hi, or) => (Number.isFinite(+v) ? Math.min(hi, Math.max(lo, Math.round(+v))) : or);
  const width = n(w, 240, 2560, 1280), height = n(h, 200, 1600, 800);
  return { width, height, deviceScaleFactor: Math.min(3, Math.max(1, +dpr || 1)), mobile: Boolean(touch) && Math.min(width, height) < 700 };
}
