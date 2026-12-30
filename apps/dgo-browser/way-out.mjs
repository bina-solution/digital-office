// way-out.mjs — the one road from the browser to the network, and it does not lead inside.
//
// Chromium sits on the DGO's shared network, where services answer whoever asks. A page of the internet must not
// reach them: not by their name, not by a public name that resolves inside, not by a redirect. So Chromium is given
// this proxy for everything (loopback included), and every connection is made to an address that was looked at
// AFTER the name was resolved.
import dns from "node:dns/promises";
import http from "node:http";
import net from "node:net";
import { inside } from "./rules.mjs";

export async function wayOut({ allow = [], lookup = (h) => dns.lookup(h, { all: true }) } = {}) {
  const open = new Set(allow);                       // "host:port", for the tests' own pages
  const find = async (host, port) => {
    const h = host.replace(/^\[|\]$/g, "");
    const all = net.isIP(h) ? [{ address: h }] : await lookup(h);
    const a = all.find((x) => open.has(`${h}:${port}`) || !inside(x.address));
    if (!a) throw new Error("inside");
    return a.address;
  };
  const no = (e) => (e.message === "inside" ? [403, "Forbidden"] : [502, "Bad Gateway"]);
  const server = http.createServer(async (req, res) => {
    try {
      const u = new URL(req.url);
      if (u.protocol !== "http:") throw new Error("inside");
      const port = Number(u.port) || 80;
      const host = await find(u.hostname, port);
      const headers = { ...req.headers, host: u.host };
      delete headers["proxy-connection"];
      const up = http.request({ host, port, method: req.method, path: u.pathname + u.search, headers }, (a) => { res.writeHead(a.statusCode, a.headers); a.pipe(res); a.on("error", () => res.destroy()); });
      up.on("error", () => { if (!res.headersSent) res.writeHead(502); res.end(); });
      res.on("close", () => up.destroy());
      req.pipe(up);
    } catch (e) { const [s, m] = no(e); res.writeHead(s, m, { "content-type": "text/plain" }); res.end(); }
  });
  server.on("connect", async (req, sock, head) => {
    sock.on("error", () => sock.destroy());
    try {
      const m = /^(\[[^\]]+\]|[^:]+):(\d+)$/.exec(req.url);
      if (!m) throw new Error("inside");
      const up = net.connect({ host: await find(m[1], +m[2]), port: +m[2], noDelay: true });
      up.once("connect", () => { sock.write("HTTP/1.1 200 OK\r\n\r\n"); if (head.length) up.write(head); up.pipe(sock); sock.pipe(up); });
      up.on("error", () => { if (up.connecting) sock.end("HTTP/1.1 502 Bad Gateway\r\n\r\n"); else sock.destroy(); });
      up.on("close", () => sock.destroy());
      sock.on("close", () => up.destroy());
    } catch (e) { const [s, t] = no(e); sock.end(`HTTP/1.1 ${s} ${t}\r\n\r\n`); }
  });
  server.on("clientError", (e, sock) => sock.destroy());
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  return { port: server.address().port, close: () => server.close() };
}
