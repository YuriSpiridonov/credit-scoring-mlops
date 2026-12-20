# syntax=docker/dockerfile:1.7
# Стадия build сжимает статику заранее, чтобы nginx не тратил на это
# CPU при каждом запросе. В итоговый образ попадают только готовые файлы.

FROM alpine:3.20 AS build
WORKDIR /site
COPY static/ .
RUN apk add --no-cache gzip \
    && find . -type f \( -name "*.html" -o -name "*.js" -o -name "*.css" \) \
       -exec gzip -9 --keep {} \;

# Образ nginx-unprivileged работает не от root и слушает порт 8080.
FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime
ENV API_URL=http://credit-api
COPY --from=build /site /usr/share/nginx/html
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1:8080/healthz || exit 1
