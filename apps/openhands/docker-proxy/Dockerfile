# Docker Socket Proxy - exposes /var/run/docker.sock over TCP
# This allows agent-server containers to use Docker without direct socket mount
FROM alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc
RUN apk add --no-cache socat
EXPOSE 2375
ENTRYPOINT ["socat", "TCP-LISTEN:2375,reuseaddr,fork", "UNIX-CONNECT:/var/run/docker.sock"]
