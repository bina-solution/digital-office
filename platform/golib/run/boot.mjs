// boot.mjs — starts one app of the office with the JS engine (platform/golib/run, DGO-4049).
//
//     node boot.mjs <entry>      DGO_SOCKET, DGO_PORT
//
// The app is run exactly as its container runs it, and listens on its own port (DGO_PORT). Here that one listener is a
// Unix socket in the core's private directory, because every app on a phone may connect to a loopback port. Any other
// port the app opens is left alone.
import net from "node:net";
import path from "node:path";
import { chmodSync } from "node:fs";
import { pathToFileURL } from "node:url";

const SOCK = process.env.DGO_SOCKET, PORT = Number(process.env.DGO_PORT);
const listen = net.Server.prototype.listen;

net.Server.prototype.listen = function (...args) {
  const [a] = args;
  const port = a && typeof a === "object" ? a.port : a;
  if (Number(port) !== PORT || port === "" || port == null) return listen.apply(this, args);
  const done = args.find((x) => typeof x === "function");
  this.once("listening", () => chmodSync(SOCK, 0o600));
  return done ? listen.call(this, SOCK, done) : listen.call(this, SOCK);
};

const entry = path.resolve(process.argv[2]);
process.argv.splice(1, 2, entry);
await import(pathToFileURL(entry).href);
