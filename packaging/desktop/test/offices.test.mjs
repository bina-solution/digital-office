// node --test packaging/desktop/test/*.test.mjs (or `npm test` there) — the desktop app's pure rules (src/offices.js), no Electron needed.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const o = createRequire(import.meta.url)('../src/offices.js');
const HP = o.scopeOf('http://console.localhost');
const VPS = o.scopeOf('https://console.staging.digital-office.co.il');
const LAN = o.scopeOf('http://console.192-168-16-100.sslip.io:8081');

test('an address as a person types it becomes the console to try', () => {
  assert.deepEqual(o.candidates('console.staging.digital-office.co.il'), ['https://console.staging.digital-office.co.il']);
  assert.deepEqual(o.candidates('https://console.staging.digital-office.co.il/#/m/indox'), ['https://console.staging.digital-office.co.il']);
  // the office's domain may be its website: its console first
  assert.deepEqual(o.candidates('staging.digital-office.co.il'),
    ['https://console.staging.digital-office.co.il', 'https://staging.digital-office.co.il']);
  assert.deepEqual(o.candidates('localhost'), ['http://console.localhost']);
  assert.deepEqual(o.candidates('console.localhost'), ['http://console.localhost']);
  assert.deepEqual(o.candidates('console.192-168-16-100.sslip.io:8081'), ['http://console.192-168-16-100.sslip.io:8081']);
});

test('a public office is https only, and an address never carries a password', () => {
  assert.throws(() => o.candidates('http://console.example.co.il'), /https-only/);
  assert.throws(() => o.candidates('http://console.8-8-8-8.sslip.io'), /https-only/);
  assert.throws(() => o.candidates('https://me:secret@console.example.co.il'), /credentials/);
  assert.throws(() => o.candidates('   '), /empty/);
  assert.throws(() => o.candidates('office'), /not-an-address/);
});

test('the office is its console and every app under its domain, on its own scheme', () => {
  assert.ok(o.inScope('https://console.staging.digital-office.co.il/#/m/mail', VPS));
  assert.ok(o.inScope('https://meet.staging.digital-office.co.il/room', VPS));
  assert.ok(o.inScope('https://auth.staging.digital-office.co.il/login?rd=x', VPS));
  assert.ok(!o.inScope('http://meet.staging.digital-office.co.il/', VPS));             // scheme downgrade
  assert.ok(!o.inScope('https://staging.digital-office.co.il.evil.com/', VPS));
  assert.ok(!o.inScope('https://evilstaging.digital-office.co.il/', VPS));
  assert.ok(!o.inScope('https://accounts.google.com/o/oauth2/auth', VPS));
  assert.ok(o.inScope('http://mail.localhost/', HP) && !o.inScope('http://localhost.evil.com/', HP));
  assert.ok(o.inScope('http://auth.192-168-16-100.sslip.io:8081/login', LAN));
  assert.ok(!o.inScope('file:///etc/passwd', HP) && !o.inScope('not a url', HP));
  // another port is another program, never the office's (DGO-2843 M2): any program of this computer may listen there
  assert.ok(!o.inScope('http://evil.localhost:3000/login', HP) && !o.inScope('http://mail.localhost:8080/', HP));
  assert.ok(!o.inScope('https://meet.staging.digital-office.co.il:8443/room', VPS));
  assert.ok(!o.inScope('http://auth.192-168-16-100.sslip.io:8082/login', LAN));
  const MAC = o.scopeOf('http://console.localhost:8080');
  assert.ok(o.inScope('http://auth.localhost:8080/login', MAC) && !o.inScope('http://auth.localhost/login', MAC));
});

test('camera, microphone and the screen go to the office\'s meetings only', () => {
  assert.ok(o.mayGrant('media', 'https://meet.staging.digital-office.co.il/x', VPS));
  assert.ok(o.mayGrant('display-capture', 'https://meet.staging.digital-office.co.il/x', VPS));
  assert.ok(!o.mayGrant('media', 'https://console.staging.digital-office.co.il/', VPS));
  assert.ok(!o.mayGrant('media', 'https://meet.example.com/', VPS));
  assert.ok(o.mayGrant('notifications', 'https://console.staging.digital-office.co.il/', VPS));
  assert.ok(!o.mayGrant('notifications', 'https://example.com/', VPS));
  for (const p of ['geolocation', 'midi', 'hid', 'serial', 'usb', 'window-management', 'openExternal', 'unknown']) {
    assert.ok(!o.mayGrant(p, 'https://console.staging.digital-office.co.il/', VPS), p);
  }
});

test('a paste reaches an app the office streams — text and images — inside the console alone', () => {
  // DGO-3149: Selkies (Claude Desktop, the office's browser) reads the clipboard on Ctrl+V; denied, the paste was empty.
  // Granted on the console's own address, and only while the window's page is the console: there its frames' `allow`
  // decides which app may ask (app.js frameAllow). A page under /a/ shown on its own never reads it (second reader).
  const LOCAL = o.scopeOf('http://console.localhost');
  const VTOP = 'https://console.staging.digital-office.co.il/#/m/bina-claude', LTOP = 'http://console.localhost/';
  assert.ok(o.mayGrant('clipboard-read', 'https://console.staging.digital-office.co.il/a/bina-claude/', VPS, VTOP));
  assert.ok(o.mayGrant('clipboard-read', 'http://console.localhost/a/browser42/', LOCAL, LTOP));
  assert.ok(o.mayGrant('clipboard-read', 'http://console.localhost', LOCAL, LTOP));         // the check handler's origin
  // the same address with no console around it: a published site, a linked office's app, a window of its own
  const SITE = 'http://console.localhost/a/sites/public/x/';
  assert.ok(!o.mayGrant('clipboard-read', SITE, LOCAL, SITE));
  assert.ok(!o.mayGrant('clipboard-read', 'http://console.localhost/a/browser42/', LOCAL));  // no window's page named
  assert.ok(!o.mayGrant('clipboard-read', 'http://browser42.localhost/', LOCAL, LTOP));     // in the office, not the console
  assert.ok(!o.mayGrant('clipboard-read', 'https://www.staging.digital-office.co.il/', VPS, VTOP));
  assert.ok(!o.mayGrant('clipboard-read', 'https://example.com/', VPS, VTOP));
  assert.ok(!o.mayGrant('clipboard-read', 'http://evil.localhost:3000/', LOCAL, LTOP));
  assert.ok(o.mayGrant('clipboard-sanitized-write', 'http://browser42.localhost/', LOCAL));   // writing it, as before
});

test('the console\'s own pages are its origin but an app\'s /a/<alias>/ (DGO-3149)', () => {
  const C = 'http://console.localhost';
  assert.ok(o.isConsoleOwn('http://console.localhost/', C) && o.isConsoleOwn('http://console.localhost/#/m/browser42', C));
  assert.ok(o.isConsoleOwn('http://console.localhost/?bare=1#/m/x', C));
  assert.ok(o.isConsoleOwn('http://console.localhost/api/signout', C));
  assert.ok(!o.isConsoleOwn('http://console.localhost/a/browser42/', C));
  assert.ok(!o.isConsoleOwn('http://domain-internic.localhost/', C));
  assert.ok(!o.isConsoleOwn('http://domain-internic.localhost/a/browser42/', C));
  assert.ok(!o.isConsoleOwn('http://console.localhost:8080/', C) && !o.isConsoleOwn('not a url', C));
});

test('a link that leaves the office goes to the system browser or mail, never to a file or a program', () => {
  for (const u of ['https://example.com', 'http://example.com', 'mailto:person7@example.com', 'tel:+972500000000']) assert.ok(o.mayOpenOutside(u), u);
  for (const u of ['file:///C:/Windows/System32/calc.exe', 'smb://host/share', 'ms-msdt:/id', 'javascript:alert(1)', 'x']) {
    assert.ok(!o.mayOpenOutside(u), u);
  }
});

test('the rail names an office by the first word of its domain, and this computer\'s as local', () => {
  assert.deepEqual(o.labelOf('https://console.staging.digital-office.co.il'), { local: false, label: 'staging' });
  assert.deepEqual(o.labelOf('http://console.localhost'), { local: true, label: 'localhost' });
  assert.deepEqual(o.labelOf('https://192.168.1.5:8443'), { local: false, label: '192.168.1.5' });
});

test('each office has its own session, and two offices never share one', () => {
  assert.equal(o.partitionFor('https://console.staging.digital-office.co.il'), 'persist:office-https-console-staging-digital--office-co-il');
  assert.notEqual(o.partitionFor('http://console.localhost'), o.partitionFor('https://console.localhost'));
  // the second reader's case: a hyphen and a dot once gave the same name
  assert.notEqual(o.partitionFor('https://console.a-b.co.il'), o.partitionFor('https://console.a.b.co.il'));
});

test('what a probe answers is an origin the app keeps — the console tried first, or the address as typed', () => {
  // only the typed host answered: it must still be addable (the second reader's first finding)
  for (const origin of o.candidates('office.example.co.il')) assert.ok(o.isOfficeOrigin(origin), origin);
  assert.ok(o.isOfficeOrigin('http://console.localhost'));
  assert.ok(!o.isOfficeOrigin('http://console.example.co.il'));     // public office over http
  assert.ok(!o.isOfficeOrigin('https://console.example.co.il/x'));  // a page, not an origin
  assert.deepEqual(o.candidates('console.example.co.il.'), ['https://console.example.co.il']);   // a trailing dot
  assert.deepEqual(o.candidates('localhost.'), ['http://console.localhost']);                    // …which keeps http
});

test('a probe tells an office from anything else', () => {
  const vps = 'https://console.staging.digital-office.co.il';
  assert.equal(o.PROBE_PATH, '/api/office');
  // what vps1 and the HP answered to /api/office with no cookies, 2026-11-18
  assert.deepEqual(o.readProbe(vps, { status: 302, location: 'https://auth.staging.digital-office.co.il/login?rd=https%3A%2F%2Fconsole.staging.digital-office.co.il%2Fapi%2Foffice&st=1' }),
    { kind: 'signin', origin: vps });
  assert.deepEqual(o.readProbe(HP.origin, { status: 302, location: 'http://auth.localhost/login?rd=http%3A%2F%2Fconsole.localhost%2Fapi%2Foffice&st=1' }),
    { kind: 'signin', origin: HP.origin });
  // a console with no sign-in in front answers its office's record (platform-base/console/app.py api_office)
  assert.deepEqual(o.readProbe(vps, { status: 200, json: { office: { name: 'הלשכה בחיפה' }, installed: true } }),
    { kind: 'office', origin: vps, name: 'הלשכה בחיפה' });
  assert.deepEqual(o.readProbe(vps, { status: 200, json: { office: {}, installed: null } }),   // its plane can't be asked
    { kind: 'office', origin: vps, name: 'staging' });
  assert.equal(o.readProbe(vps, { status: 302, location: 'https://evil.example/login?rd=https://other.example/' }).kind, 'not-office');
  assert.equal(o.readProbe(vps, { status: 404 }).kind, 'not-office');
  assert.equal(o.readProbe(vps, { status: 200, json: null }).kind, 'not-office');            // a page, not the record
  assert.equal(o.readProbe(vps, { status: 200, json: { hello: 1 } }).kind, 'not-office');
});

test("a sign-in's way back is this origin, compared whole — never a longer name or another port that starts the same", () => {
  const at = (rd) => ({ status: 302, location: `http://auth.localhost/login?rd=${encodeURIComponent(rd)}` });
  assert.equal(o.readProbe('http://console.localhost', at('http://console.localhost/api/office')).kind, 'signin');
  assert.equal(o.readProbe('http://console.localhost:8080', at('http://console.localhost:8080/api/office')).kind, 'signin');
  assert.equal(o.readProbe('http://console.localhost', at('http://console.localhost:8080/api/office')).kind, 'not-office');
  assert.equal(o.readProbe('http://console.localhost', at('http://console.localhost.example.com/')).kind, 'not-office');
  assert.equal(o.readProbe('https://console.example.co.il', at('https://console.example.co.il.evil.example/x')).kind, 'not-office');
  assert.equal(o.readProbe('http://console.localhost', at('/api/office')).kind, 'not-office');   // no origin of its own
});

test('where an office is, as a person reads it: its domain without «console.», with its port when it has one', () => {
  assert.equal(o.whereOf('https://console.acme.digital-office.co.il'), 'acme.digital-office.co.il');
  assert.equal(o.whereOf('http://console.localhost'), 'localhost');
  assert.equal(o.whereOf('http://console.localhost:8080'), 'localhost:8080');
  assert.equal(o.whereOf('https://192.168.1.5:8443'), '192.168.1.5:8443');
});

test("a page is the office's sign-in on a host of the office that is not its console, at one of the sign-in's own pages", () => {
  const here = o.scopeOf('http://console.localhost');
  for (const p of ['login', 'login/', 'code', 'second', 'setup', 'invite', 'logout', 'door', 'enter', 'access/request']) {
    assert.equal(o.isSignIn(`http://signin.localhost/${p}?rd=http%3A%2F%2Fconsole.localhost%2F`, here), true, p);
  }
  assert.equal(o.isSignIn('http://auth.localhost/login', here), true);                     // the sign-in's older name
  assert.equal(o.isSignIn('http://localhost/login', here), true);                          // any host of the office but its console
  assert.equal(o.isSignIn('http://console.localhost/login', here), false);                 // the console is the office
  assert.equal(o.isSignIn('http://signin.localhost/', here), false);
  assert.equal(o.isSignIn('http://signin.localhost/login/more', here), false);
  assert.equal(o.isSignIn('http://mail.localhost/api/login', here), false);                // an app's own path that ends the same
  assert.equal(o.isSignIn('http://signin.localhost:8080/login', here), false);             // another port is another office
  const mac = o.scopeOf('http://console.localhost:8080');                                  // a Mac's office: its edge is on :8080
  assert.equal(o.isSignIn('http://signin.localhost:8080/login', mac), true);
  assert.equal(o.isSignIn('http://signin.localhost/login', mac), false);
  assert.equal(o.isSignIn('http://192.168.1.5/login', o.scopeOf('http://192.168.1.5')), false);   // an address has no other host
  assert.equal(o.isSignIn('https://signin.localhost/login', here), false);                 // another scheme is
  assert.equal(o.isSignIn('http://signin.localhost.example.com/login', here), false);      // nor a longer name
  assert.equal(o.isSignIn('not an address', here), false);
  const acme = o.scopeOf('https://console.acme.digital-office.co.il');
  assert.equal(o.isSignIn('https://signin.acme.digital-office.co.il/login?rd=x', acme), true);
  assert.equal(o.isSignIn('https://signin.other.digital-office.co.il/login', acme), false);
});

test('a dgo:// link opens only a screen of the console itself — never another host, a whole address or «//host» (DGO-2843 M1)', () => {
  const c = 'https://console.acme.digital-office.co.il';
  assert.equal(o.consoleScreen('/#/m/indox', c), `${c}/#/m/indox`);
  assert.equal(o.consoleScreen('', c), `${c}/`);
  assert.equal(o.consoleScreen(null, c), `${c}/`);
  for (const bad of ['https://meet.acme.digital-office.co.il/room', 'https://evil.example/', '//evil.example/x', String.raw`/\evil.example`,
    String.raw`\\evil.example`, 'javascript:alert(1)', '#/m/indox', 'm/indox', '/a\u0000b', `/${'x'.repeat(2001)}`]) {
    assert.equal(o.consoleScreen(bad, c), null, bad);
  }
  assert.equal(o.consoleScreen('/#/m/mail', 'http://console.localhost:8080'), 'http://console.localhost:8080/#/m/mail');
});

test('what is typed travels in clear: plain http to anything but this computer — a LAN office (DGO-2843 M3)', () => {
  assert.equal(o.insecureOrigin('http://console.192-168-16-100.sslip.io:8081'), true);
  assert.equal(o.insecureOrigin('http://192.168.1.5'), true);
  assert.equal(o.insecureOrigin('http://console.localhost'), false);
  assert.equal(o.insecureOrigin('http://console.localhost:8080'), false);
  assert.equal(o.insecureOrigin('http://127.0.0.1:8200'), false);
  assert.equal(o.insecureOrigin('https://console.acme.digital-office.co.il'), false);
  assert.equal(o.insecureOrigin('not an address'), false);
});
