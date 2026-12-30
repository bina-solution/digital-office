FROM node:24-bookworm-slim@sha256:873f586f3794f52281bd039bf02c048a0be08fde619338f9941bad1eb6b34530
WORKDIR /app
COPY server.mjs cli.mjs reader.json models.json ./
COPY brain/ ./brain/
EXPOSE 8994
CMD ["node", "--max-old-space-size=128", "server.mjs"]
