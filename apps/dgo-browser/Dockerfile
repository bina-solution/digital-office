# dgo-browser — one process tree: node, and Chromium with no display. No X server, no window manager, no VNC.
#
# The three libraries are third-party code that runs on every start (and one of them in every page), so each is
# pinned to a version AND to the bytes the registry published for it: rrweb's recorder and replayer (MIT) and ws (MIT).
FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS libs
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl && rm -rf /var/lib/apt/lists/*
WORKDIR /lib3
RUN set -eu; \
  get() { \
    curl -fsSL --retry 3 -o p.tgz "https://registry.npmjs.org/$1/-/$2"; \
    test "$(sha512sum p.tgz | cut -c1-128)" = "$(echo "$3" | base64 -d | od -An -vtx1 | tr -d ' \n')" || { echo "$2: not the published bytes" >&2; exit 1; }; \
    mkdir -p "node_modules/$1"; tar xzf p.tgz --strip-components=1 -C "node_modules/$1"; rm p.tgz; \
  }; \
  get @rrweb/record record-2.4.2.tgz gjBlXcECChI8l4FIcBTQIElNdvrkWQbkgZ2R0K25ceqSnxFCN+WMwlWx2WcxJ07RTQQoq19sqD+r4OOywzVNxg==; \
  get @rrweb/replay replay-2.4.2.tgz mvpUBgB00GkFpdVenRDTVWyM39EcuMf/vCg+FZWMxzbbSGhngsPkCy0R2VzPVOo/vpzsLjwxKQgCp0vUH2wqTw==; \
  get ws ws-8.23.4.tgz fCvBW950sCPQdxt9hnxMvBNfEuoVX+yoX47AfFV1lrNkH2UVa51ek9M44MbNYqJ8yL6akB3JNdzSYGjeDv3DMw==; \
  find node_modules -name '*.map' -delete

FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979
RUN apt-get update && apt-get install -y --no-install-recommends \
      chromium chromium-sandbox nodejs ca-certificates fonts-noto-core fonts-noto-color-emoji fonts-liberation2 \
 && rm -rf /var/lib/apt/lists/* \
 && useradd -u 1000 -m browser && install -d -o browser -g browser /profile /data
COPY chromium-policy.json /etc/chromium/policies/managed/dgo-browser.json
WORKDIR /app
COPY --from=libs /lib3/node_modules ./node_modules
COPY *.mjs package.json start.sh ./
COPY page ./page
COPY static ./static
COPY test ./test
ENV HOME=/home/browser
EXPOSE 8790
# start.sh leaves root before anything else runs
CMD ["sh", "./start.sh"]
