# syntax=docker/dockerfile:1
#
# dgo-carry — WireGuard's TCP path (main.go). Two stages, and the second one is EMPTY except for the
# binary, like platform-base/forward-auth: the module is stdlib-only, so there is no go.sum and
# nothing to fetch, and CGO_ENABLED=0 is what lets the runtime be `scratch` and lets the same source
# build for any OS (`GOOS=darwin|windows go build .`).
# The build stage runs on the BUILDING machine's own platform and cross-compiles to the image's
# (TARGETOS/TARGETARCH, BuildKit's), as forward-auth's does: an arm64 image made on an x86 machine (the
# Android guest) compiles natively, not under QEMU. Built for its own platform, the same.
# Go 1.27.5, pinned by digest: on 1.22/1.23 (out of support) govulncheck finds 39 advisories the carrier reaches (DGO-2520);
# 1.27.4's http2 (GO-2026-7052) is fixed in 1.27.5
FROM --platform=$BUILDPLATFORM golang:1.27.5-alpine@sha256:116c17d8c68fa18fe4d06e6701246279c4640780f2b45d91282fa33b3bc8e3b1 AS build
ARG TARGETOS TARGETARCH
WORKDIR /src
# go.mod first, sources second: an edit to a .go file does not invalidate the module layer.
COPY go.mod ./
COPY *.go ./
# the wire itself (handshake, frames, websocket), a package of its own: the phone's core speaks it too (DGO-2687)
COPY wire/ ./wire/
# The tests do NOT run here: they drive real sockets against the clock, and a new DGO on a busy server failed its whole
# first install on them (34 s of tests, one timing failure at load 30, DGO-3804). They are the gates' `carrier` job
# (.github/workflows/gates-hosted.yml), before any version goes out.
RUN CGO_ENABLED=0 GOOS="${TARGETOS}" GOARCH="${TARGETARCH}" go build -trimpath -ldflags "-s -w" -o /out/dgo-carry .

FROM scratch
COPY --from=build /out/dgo-carry /dgo-carry
# The roots a pair that rides another office's HTTPS door verifies that door's TLS with (wire/ws.go). From
# the build stage's own bundle — which, built in a cloud sandbox, already holds the sandbox proxy's CA
# (scripts/lib.sh shadows every base with it); DGO_CARRY_CA adds one at run time anywhere else.
COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
# ROOT on purpose, with every capability dropped in compose: the one secret it reads is the office's
# WireGuard key in the tunnel volume (`wg-private.key`, root's, 600), and the one file it writes sits
# next to it. A scratch image has no shell and no other binary to hand anybody.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 CMD ["/dgo-carry", "-health"]
ENTRYPOINT ["/dgo-carry"]
