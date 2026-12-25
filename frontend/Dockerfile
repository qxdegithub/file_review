ARG NODE_IMAGE=node:22-alpine
ARG NGINX_IMAGE=nginx:1.27-alpine

FROM ${NODE_IMAGE} AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM ${NGINX_IMAGE}
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=16s --timeout=5s --retries=5 \
  CMD-SHELL if command -v curl >/dev/null 2>&1; then curl -fsS http://127.0.0.1/ >/dev/null; else wget -qO- http://127.0.0.1/ >/dev/null; fi
