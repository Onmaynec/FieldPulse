# Upstream postgres:16-alpine includes gosu built with Go 1.24.6, which the
# vulnerability scan identifies as affected by CVE-2025-68121. Rebuild the
# same privilege-drop utility from its pinned upstream commit with patched Go.
FROM golang:1.26-alpine AS gosu-build
RUN CGO_ENABLED=0 go install github.com/tianon/gosu@29b939aa5bd4dc588af765b8248f6e39150d2565 \
    && go version -m /go/bin/gosu
FROM postgres:16-alpine
COPY --from=gosu-build /go/bin/gosu /usr/local/bin/gosu
RUN gosu --version && gosu postgres true && apk upgrade --no-cache
