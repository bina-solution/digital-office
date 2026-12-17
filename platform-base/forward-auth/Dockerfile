# syntax=docker/dockerfile:1
#
# forward-auth — two stages, and the second one is EMPTY except for the binary.
#
# There is no `go mod download` step on purpose: the module is stdlib-only, so there is no go.sum
# and nothing to fetch. That is not a style choice — it is what makes the build work on a machine
# with no registry credentials, and what makes `GOOS=darwin go build` possible at all (see below).
# The build stage runs on the BUILDING machine's own platform and cross-compiles to the image's
# (TARGETOS/TARGETARCH, BuildKit's): an arm64 image made on an x86 machine — the Android guest,
# android-engine.yml — compiles and tests natively, not under QEMU, where PBKDF2's 210 000 rounds a
# sign-in ran the tests past go test's 10 minutes (run 41404405121). Built for its own platform, the same.
# Go 1.27.5, pinned by digest: on 1.22/1.23 (out of support) govulncheck finds 47 advisories this service reaches (DGO-2520);
# 1.27.4's http2 (GO-2026-7052) is fixed in 1.27.5
FROM --platform=$BUILDPLATFORM golang:1.27.5-alpine@sha256:116c17d8c68fa18fe4d06e6701246279c4640780f2b45d91282fa33b3bc8e3b1 AS build
ARG TARGETOS TARGETARCH
WORKDIR /src
# go.mod first, sources second: an edit to a .go file does not invalidate the module layer.
COPY go.mod ./
COPY *.go ./
# the pages' look and the logo wall, embedded by ui.go (go:embed): kept copies, stamped by gate G27
COPY ui ./ui
# CGO_ENABLED=0 is what lets the runtime stage be `scratch` AND what lets this same source
# cross-compile to any OS from one host:
#     GOOS=darwin  GOARCH=arm64 CGO_ENABLED=0 go build -o forward-auth .
#     GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -o forward-auth.exe .
# -trimpath keeps build-host paths out of a binary that is copied into a production image.
RUN CGO_ENABLED=0 GOOS="${TARGETOS}" GOARCH="${TARGETARCH}" go build -trimpath -ldflags "-s -w" -o /out/forward-auth . \
 && CGO_ENABLED=0 go test ./... \
 && mkdir -m 700 /out/state

FROM scratch
COPY --from=build /out/forward-auth /forward-auth
# The service's own directory, 700 and owned by the uid it runs as: a NEW store mounted here
# (data/forward-auth/state, which `dgo run` seeds from the image, DGO-2019) starts as a copy of it —
# ownership included — so the service can write the users file at first-run setup and nobody else can
# list it (DGO-1090).
COPY --from=build --chown=65534:65534 /out/state /etc/forward-auth
# By NUMBER, not by name: scratch has no /etc/passwd to name a user in, and a service whose whole
# job is deciding who may enter must not run as root. 65534 is `nobody`, the uid the kernel reserves.
USER 65534:65534
EXPOSE 9000
# A scratch image has no shell and no wget, so the healthcheck is the binary asking itself. This is
# why `-health` exists at all rather than a `wget -qO-` line.
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD ["/forward-auth", "-health", "http://127.0.0.1:9000/healthz"]
ENTRYPOINT ["/forward-auth"]
