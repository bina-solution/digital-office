FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a
RUN apk add --no-cache docker-cli
WORKDIR /app
COPY server.js .
COPY lib/ ./lib/
ENV DISPATCHER_PORT=8800
EXPOSE 8800
CMD ["node", "server.js"]
