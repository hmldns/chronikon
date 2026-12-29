# Frontend container (dev mode): run Vite dev server with hot reload.
# Source is volume-mounted at runtime (see compose.yaml) — no COPY needed.
FROM node:25-alpine
WORKDIR /app

COPY package.json package-lock.json* ./
RUN npm install --no-audit --no-fund

# `npm install` may have placed node_modules; src/ etc. come in via volume mount.
EXPOSE 4321

CMD ["npx", "vite", "--host", "0.0.0.0", "--port", "4321", "--strictPort"]
