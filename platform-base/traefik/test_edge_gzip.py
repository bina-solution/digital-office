#!/usr/bin/env python3
"""What a screen is made of leaves the edge compressed, on the way through the office's sign-in (DGO-2989).

    python3 -m pytest platform-base/traefik/test_edge_gzip.py -q
"""
import pathlib
import re

import yaml

TEXT = (pathlib.Path(__file__).resolve().parent / "config/authentik-forwardauth.yaml").read_text(encoding="utf-8")


def _loaded(sso, identity):
    """The middlewares as traefik reads the template for one office: its `if`/`else if`/`else` by the two env names."""
    body = TEXT[TEXT.index("\nhttp:"):]
    head, loop = body.split('{{- range $mw := list "authentik" "authentik-admins" }}')
    loop = loop.rsplit("{{- end }}", 1)[0]
    first, off, forward, other = re.fullmatch(
        r'(.*)\{\{- if eq \(env "BBOX_SSO"\) "off" \}\}(.*)\{\{- else if eq \(env "DGO_IDENTITY"\) "forward-auth" \}\}(.*)'
        r'\{\{- else \}\}(.*)\{\{- end \}\}\s*', loop, re.S).groups()
    chosen = off if sso == "off" else forward if identity == "forward-auth" else other
    out = head
    for mw in ("authentik", "authentik-admins"):
        admins = "/admins" if mw == "authentik-admins" else ""
        one = re.sub(r'\{\{ if eq \$mw "authentik-admins" \}\}/admins\{\{ end \}\}', admins, first + chosen)
        out += one.replace("{{ $mw }}", mw)
    assert "{{" not in out, "a template word this test does not know"
    return yaml.safe_load(out)["http"]["middlewares"]


def test_both_sign_ins_compress_and_then_ask_whoever_the_office_asks():
    for sso, identity, kind in (("on", "forward-auth", "forwardAuth"), ("on", "authentik", "forwardAuth"), ("off", "", "headers")):
        made = _loaded(sso, identity)
        for name in ("authentik", "authentik-admins"):
            assert made[name] == {"chain": {"middlewares": ["edge-gzip", f"{name}-asks"]}}, (sso, identity, made[name])
            asks = made[f"{name}-asks"]
            assert list(asks) == [kind]                            # the sign-in is still there, behind the name,
            if kind == "forwardAuth":                              # and says who it is over whatever the browser sent
                assert {"X-authentik-username", "X-authentik-groups"} <= set(asks[kind]["authResponseHeaders"])
        if identity == "forward-auth":
            asks = [made[f"{n}-asks"]["forwardAuth"] for n in ("authentik", "authentik-admins")]
            assert [a["address"].endswith("/auth/traefik/admins") for a in asks] == [False, True]
            assert not any(a["trustForwardHeader"] for a in asks)


def test_only_what_every_reader_decodes_and_never_a_stream():
    compress = _loaded("on", "forward-auth")["edge-gzip"]["compress"]
    # a linked office reads another's app with python's requests: br or zstd reaches its person as garbage
    assert compress["encodings"] == ["gzip"]
    types = set(compress["includedContentTypes"])
    assert {"text/javascript", "text/css"} <= types
    assert not {"text/event-stream", "application/x-ndjson", "application/json", "application/octet-stream"} & types
