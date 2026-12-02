#!/usr/bin/env python3
"""The office's one wildcard certificate — DGO-2614.

Where the office declares a DNS-01 endpoint (`TRAEFIK_WILDCARD_ENDPOINT`), reconcile writes ONE router on the edge's
`wild` resolver that orders `<domain>` + `*.<domain>`; once it is stored, `myresolver` orders nothing for a name it
covers (measured on traefik:v3.3, 2026-11-26). Where it is not declared — every office today — the file does not
exist, so nothing changes. The router must never answer a request: its rule names a host under `.invalid`.

    python3 -m pytest platform/manager/test_wildcard.py -q
"""
import importlib.util
import pathlib

REPO = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("reconcile_wildcard", REPO / "platform/manager/reconcile.py")
rec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rec)

DEST = "platform-base/traefik/config/zz-wildcard.yaml"


def _render(tmp_path, monkeypatch, env, server=True):
    monkeypatch.setattr(rec, "REPO", tmp_path)
    monkeypatch.setattr(rec, "_SERVER_OFFICE", server)
    monkeypatch.setattr(rec, "_envfile_value", lambda var: env.get(var))
    (tmp_path / "platform-base/traefik/config").mkdir(parents=True, exist_ok=True)
    n = rec.render_wildcard_cert()
    f = tmp_path / DEST
    return n, (f.read_text(encoding="utf-8") if f.exists() else None)


def test_a_declared_endpoint_orders_the_domain_and_its_wildcard(tmp_path, monkeypatch):
    n, doc = _render(tmp_path, monkeypatch, {"DEPLOYMENT_DOMAIN": "exampleu.digital-office.co.il",
                                             "TRAEFIK_WILDCARD_ENDPOINT": "https://front.example/api/acme"})
    assert n == 1
    assert "certResolver: wild" in doc
    assert '- main: "exampleu.digital-office.co.il"' in doc
    assert 'sans: ["*.exampleu.digital-office.co.il"]' in doc


def test_the_router_never_answers_a_request(tmp_path, monkeypatch):
    _, doc = _render(tmp_path, monkeypatch, {"DEPLOYMENT_DOMAIN": "office.example.com",
                                             "TRAEFIK_WILDCARD_ENDPOINT": "https://front.example/api/acme"})
    assert "rule: Host(`dgo-wildcard-cert.invalid`)" in doc
    assert "service: noop@internal" in doc


def test_no_endpoint_means_no_file_and_nothing_changes(tmp_path, monkeypatch):
    n, doc = _render(tmp_path, monkeypatch, {"DEPLOYMENT_DOMAIN": "office.example.com"})
    assert n == 0 and doc is None


def test_an_empty_endpoint_is_no_endpoint(tmp_path, monkeypatch):
    n, doc = _render(tmp_path, monkeypatch, {"DEPLOYMENT_DOMAIN": "office.example.com",
                                             "TRAEFIK_WILDCARD_ENDPOINT": "  "})
    assert n == 0 and doc is None


def test_a_localhost_office_never_orders_one(tmp_path, monkeypatch):
    n, doc = _render(tmp_path, monkeypatch, {"DEPLOYMENT_DOMAIN": "localhost",
                                             "TRAEFIK_WILDCARD_ENDPOINT": "https://front.example/api/acme"},
                     server=False)
    assert n == 0 and doc is None


def test_un_declaring_the_endpoint_removes_the_router(tmp_path, monkeypatch):
    env = {"DEPLOYMENT_DOMAIN": "office.example.com", "TRAEFIK_WILDCARD_ENDPOINT": "https://front.example/api/acme"}
    _render(tmp_path, monkeypatch, env)
    assert (tmp_path / DEST).exists()
    env.pop("TRAEFIK_WILDCARD_ENDPOINT")
    n, doc = _render(tmp_path, monkeypatch, env)
    assert n == 0 and doc is None


def test_the_edge_defines_the_resolver_and_takes_its_credential_from_the_office():
    compose = (REPO / "platform-base/traefik/docker-compose.yml").read_text(encoding="utf-8")
    assert "--certificatesresolvers.wild.acme.dnschallenge.provider=httpreq" in compose
    assert "--certificatesresolvers.wild.acme.storage=/etc/traefik/acme.json" in compose
    for k, v in (("HTTPREQ_ENDPOINT", "TRAEFIK_WILDCARD_ENDPOINT"), ("HTTPREQ_USERNAME", "TRAEFIK_WILDCARD_USER"),
                 ("HTTPREQ_PASSWORD", "TRAEFIK_WILDCARD_SECRET")):
        assert f"- {k}=${{{v}:-}}" in compose
