// test_identity_source.mjs — who may say who is signed in (DGO-4354).
//
//   node apps/azaria/tools/test_identity_source.mjs
//
// Azaria's harness believes one request header about who the person is, and its port is on the DGO's shared network.
// harness/customize.sh patches a gate into the harness's web server; this lifts that very code out of the file and holds
// it: the edge's header stays, a neighbour container's is taken off before anything reads it, a recreated edge is known
// again, and a name DNS dropped is a stranger. The group's own server is held by apps/azaria-group/test_server.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const source = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "harness", "customize.sh"), "utf8");
const rule = /const rule = `\n([\s\S]*?)\n`\n/.exec(source)?.[1];
assert.ok(rule?.includes("binaEdgeOnly"), "customize.sh carries the gate");
assert.ok(source.includes('this.server.prependListener("request", binaEdgeOnly)') && source.includes('this.server.prependListener("upgrade", binaEdgeOnly)'),
  "it stands before every listener, of a page and of a live socket");
const code = rule.split("\n").filter((l) => !l.startsWith("import ")).join("\n");

const HEADER = "x-authentik-username";
function gate({ peers = "edge", table = { edge: ["10.0.0.2"] } } = {}) {
  const clock = { now: 1_000_000 }, warned = [];
  const lookup = async (name) => {
    if (!table[name]) throw Object.assign(new Error("gone"), { code: "ENOTFOUND" });
    return table[name].map((address) => ({ address }));
  };
  const make = new Function("binaLookup", "binaInterfaces", "process", "console", "Date", "setInterval", `${code}\nreturn binaEdgeOnly;`);
  const pass = make(lookup, () => ({ eth0: [{ address: "10.0.0.9" }] }),
    { env: { DSH_TRUST_PROXY_AUTH_HEADER: "X-authentik-username", DSH_TRUST_PROXY_AUTH_PEERS: peers } },
    { warn: (s) => warned.push(s) }, { now: () => clock.now }, () => ({ unref() {} }));
  const kept = (ip, headers = { [HEADER]: "dana" }) => { const h = { ...headers }; pass({ headers: h, socket: { remoteAddress: ip } }); return h[HEADER]; };
  return { kept, clock, warned, table };
}
const settle = () => new Promise((r) => setImmediate(r));

{
  const g = gate(); await settle();
  assert.equal(g.kept("10.0.0.2"), "dana", "the edge says who is signed in");
  assert.equal(g.kept("::ffff:10.0.0.2"), "dana", "…over an IPv6 socket too");
  assert.equal(g.kept("127.0.0.1"), "dana", "the container itself does");
  assert.equal(g.kept("10.0.0.9"), "dana", "…by its own address too");
  assert.equal(g.kept("10.0.0.7"), undefined, "a neighbour container does not");
  assert.equal(g.kept(undefined), undefined, "nor does a peer with no address");
  assert.equal(g.warned.length, 1, "it is said, and a flood is said once");
  assert.ok(g.warned[0].includes("10.0.0.7") && !g.warned[0].includes("dana"), "by its address, never by the name it sent");
}
{
  const g = gate(); await settle();
  g.table.edge = ["10.0.0.7"]; g.clock.now += 4000;
  assert.equal(g.kept("10.0.0.7"), undefined, "a recreated edge is a stranger once…");
  await settle();
  assert.equal(g.kept("10.0.0.7"), "dana", "…and known at its next request");
  assert.equal(g.kept("10.0.0.2"), undefined, "its old address is nobody's");
  delete g.table.edge; g.clock.now += 4000; g.kept("10.0.0.3"); await settle();
  assert.equal(g.kept("10.0.0.7"), undefined, "a name DNS dropped is a stranger");
}
{
  const g = gate({ peers: "" }); await settle();
  assert.equal(g.kept("10.0.0.7"), "dana", "with no peers declared (a stand-alone run) it is as it was");
  assert.ok(g.warned[0].includes("believed from anyone"), "…and says so");
}
const compose = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "docker-compose.yml"), "utf8");
assert.match(compose, /DSH_TRUST_PROXY_AUTH_PEERS\S*traefik/, "in the DGO the peers are declared, so that run is never this one");
console.log("test_identity_source: ok");
