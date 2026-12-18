"""Two offices on one server (DGO-3588): the edge can be scoped to its own office, and can pass a neighbour's names on.

The edge reads the whole docker daemon. Beside a second office on the same server, it would take that office's
labelled containers too, and the same router names from both offices would be refused on both sides. So
TRAEFIK_DOCKER_CONSTRAINTS scopes it, and its empty default is exactly "no constraint". Only one office can hold the
server's 80/443, so that office's edge passes every name under a neighbour's domain on untouched. config/neighbours.yaml
renders this from EDGE_NEIGHBOURS ("<domain>=<host>:<https port>:<http port> …"): TLS goes by SNI, passed through to
the neighbour's own edge, and HTTP (the neighbour's redirect) goes by Host. Empty, it renders nothing.

This holds the wiring: the flag and the variable reach the edge with empty defaults, and the template sits in the
directory the file provider reads. With EDGE_TEMPLATE_IMAGE_TEST=1 and docker present, it also renders the template on
the edge's own image, empty and with two neighbours, and reads the routers back from traefik's API. That is the
measurement of 2026-12-17 on traefik:v3.3: empty gives no neighbour routers and a sibling file's route still loads;
two neighbours give two TCP passthrough routers and two HTTP routers.
"""
import json
import os
import pathlib
import shutil
import subprocess
import time
import unittest

import yaml

HERE = pathlib.Path(__file__).parent
COMPOSE = HERE / "docker-compose.yml"
TEMPLATE = HERE / "config" / "neighbours.yaml"


def edge():
    return yaml.safe_load(COMPOSE.read_text())["services"]["traefik-deployment"]


class Wiring(unittest.TestCase):
    def test_the_scope_flag_is_there_and_empty_by_default(self):
        self.assertIn("--providers.docker.constraints=${TRAEFIK_DOCKER_CONSTRAINTS:-}", edge()["command"])

    def test_the_neighbours_reach_the_edge_empty_by_default(self):
        self.assertIn("EDGE_NEIGHBOURS=${EDGE_NEIGHBOURS:-}", edge()["environment"])

    def test_the_proxy_protocol_list_is_never_empty(self):
        """traefik refuses to start with an empty proxyProtocol.trustedIPs (measured 2026-12-17): the default is
        loopback, so an office with no front starts — and serves plain TLS — as before."""
        flags = [f for f in edge()["command"] if f.startswith("--entrypoints.websecure.proxyProtocol.trustedIPs=")]
        self.assertEqual(flags, ["--entrypoints.websecure.proxyProtocol.trustedIPs="
                                 "${EDGE_PROXY_PROTOCOL_FROM:-127.0.0.1/32}"])

    def test_tls_alpn_is_the_neighbours_and_off_by_default(self):
        """A neighbour takes its certificates by TLS-ALPN-01 through the front's passthrough; a FRONT with it on would
        answer acme-tls/1 itself and every neighbour's challenge would fail with no error on the front (measured
        2026-12-17: TLSV1_UNRECOGNIZED_NAME). So the default is false, and only a neighbour's .env says true."""
        flags = [f for f in edge()["command"] if f.startswith("--certificatesresolvers.myresolver.acme.tlschallenge=")]
        self.assertEqual(flags, ["--certificatesresolvers.myresolver.acme.tlschallenge=${EDGE_ACME_TLSALPN:-false}"])

    def test_the_front_sends_the_real_client_to_its_neighbour(self):
        self.assertIn("proxyProtocol:\n          version: 2", TEMPLATE.read_text())

    def test_the_template_is_in_the_directory_the_file_provider_reads(self):
        self.assertIn("--providers.file.directory=/etc/traefik/", edge()["command"])
        self.assertIn("./config:/etc/traefik", edge()["volumes"])
        text = TEMPLATE.read_text()
        self.assertIn('env "EDGE_NEIGHBOURS"', text)
        self.assertIn("passthrough: true", text)


@unittest.skipUnless(os.environ.get("EDGE_TEMPLATE_IMAGE_TEST") == "1" and shutil.which("docker"),
                     "the render on the edge's image runs with EDGE_TEMPLATE_IMAGE_TEST=1 and docker")
class OnTheImage(unittest.TestCase):
    SIBLING = "http:\n  routers:\n    keep-me:\n      rule: \"Host(`keep.example`)\"\n      service: noop@internal\n"

    def render(self, neighbours):
        work = pathlib.Path(os.environ.get("EDGE_TEMPLATE_WORKDIR") or HERE / ".test-neighbours")
        conf = work / "config"
        conf.mkdir(parents=True, exist_ok=True)
        shutil.copy(TEMPLATE, conf / "neighbours.yaml")
        (conf / "keep.yaml").write_text(self.SIBLING)
        name = "edge-test-neighbours-%d" % os.getpid()
        try:
            subprocess.run(["docker", "run", "-d", "--name", name, "--memory", "200m", "-e",
                            "EDGE_NEIGHBOURS=" + neighbours, "-v", "%s:/etc/traefik:ro" % conf.resolve(), edge()["image"],
                            "--providers.file.directory=/etc/traefik/", "--entrypoints.web.address=:80",
                            "--entrypoints.websecure.address=:443", "--api.insecure=true"],
                           check=True, capture_output=True)
            for _ in range(30):
                time.sleep(1)
                r = subprocess.run(["docker", "exec", name, "wget", "-qO-", "http://127.0.0.1:8080/api/rawdata"],
                                   capture_output=True, text=True)
                if r.returncode == 0 and "keep-me@file" in r.stdout:
                    return json.loads(r.stdout)
            self.fail("the edge did not load its files in 30 s")
        finally:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
            shutil.rmtree(work, ignore_errors=True)

    def test_empty_renders_nothing_and_the_sibling_file_still_loads(self):
        d = self.render("")
        self.assertEqual(d.get("tcpRouters") or {}, {})
        self.assertNotIn("neighbour-0@file", d.get("routers") or {})
        self.assertIn("keep-me@file", d["routers"])

    def test_two_neighbours_pass_tls_through_and_http_on(self):
        d = self.render("kol-barama.digital-office.co.il=172.17.0.1:18443:18080 other.example.com=10.0.0.5:9443:9080")
        tcp = d["tcpRouters"]["neighbour-0@file"]
        self.assertEqual(tcp["rule"], r"HostSNI(`kol-barama.digital-office.co.il`) || "
                                      r"HostSNIRegexp(`^.+\.kol-barama\.digital-office\.co\.il$`)")
        self.assertTrue(tcp["tls"]["passthrough"])
        self.assertEqual(d["tcpServices"]["neighbour-1@file"]["loadBalancer"]["servers"], [{"address": "10.0.0.5:9443"}])
        self.assertEqual(d["services"]["neighbour-0@file"]["loadBalancer"]["servers"],
                         [{"url": "http://172.17.0.1:18080"}])
        self.assertEqual(d["routers"]["neighbour-1@file"]["entryPoints"], ["web"])
        self.assertIn("keep-me@file", d["routers"])

    def test_a_malformed_entry_is_skipped_and_never_takes_the_directory_down(self):
        """An entry without its ports failed the template at `index`, and traefik then dropped EVERY file of the
        directory: forward-auth and the redirect with it (measured 2026-12-17). Skipped now; the good ones stay, and a
        domain written in capitals is matched in lowercase (SNI and Host rules are case-sensitive regexps)."""
        d = self.render("broken.example.com=10.0.0.1  d = h:1:2 Upper.Example=93.184.216.4:1:2 kol-barama.digital-office.co.il="
                        "172.17.0.1:18443:18080 ")
        self.assertIn("keep-me@file", d["routers"])
        rules = sorted(r["rule"] for r in d["tcpRouters"].values())
        self.assertEqual(len(rules), 2)
        self.assertTrue(rules[0].startswith("HostSNI(`kol-barama.digital-office.co.il`)"), rules)
        self.assertTrue(rules[1].startswith("HostSNI(`upper.example`)"), rules)


if __name__ == "__main__":
    unittest.main(verbosity=1)
