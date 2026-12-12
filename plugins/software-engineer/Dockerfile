FROM ghcr.io/kagent-dev/kagent/golang-adk@sha256:d3b1151d39c529a6f921a58a995ff699963012001d2e5075f69bf613abebc24d

USER root

RUN apk add --no-cache \
    nodejs \
    npm \
    python3 \
    make \
    g++ \
    openssh-client \
    && npm install --global pnpm@10.19.0 \
    && mkdir -p /data \
    && chown -R 65532:65532 /data

USER 65532:65532
WORKDIR /data
ENTRYPOINT ["/app"]
