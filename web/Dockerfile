# FlyScout - frontend image. Static SPA (Vite build), served by nginx.
#
# The API base URL is baked in at BUILD time (Vite inlines env vars into the
# JS bundle - there's no server-side process to read them at container
# start). Defaults to the same http://127.0.0.1:8000 the dev server uses
# (see src/lib/api.ts) - fine for local/docker-compose use, where the
# backend's port is published straight to the host. Override for a real
# deployment:
#   docker build --build-arg VITE_API_BASE_URL=https://api.example.com -t flyscout-web .
#
# VITE_SITE_URL (the public https://... address of this site) is baked in the
# same way: it turns on the og:image / og:url / canonical link-preview tags,
# which need an absolute URL. Leave it unset and they're simply omitted.

FROM node:24-alpine AS build
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
ARG VITE_API_BASE_URL
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
ARG VITE_SITE_URL
ENV VITE_SITE_URL=${VITE_SITE_URL}
RUN npm run build

FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80
