FROM node:22-alpine AS build

WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . ./
ARG VITE_MAX_UPLOAD_BYTES=10485760
ENV VITE_MAX_UPLOAD_BYTES=${VITE_MAX_UPLOAD_BYTES}
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
