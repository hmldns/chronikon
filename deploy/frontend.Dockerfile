# Frontend container (production mode): build the SPA with Vite, then serve
# the built artifact via `vite preview` (a tiny static-file server). Single
# image, two stages — only `dist/` ends up in the final layer.
#
# No nginx; minimal moving parts for standalone container hosting.

FROM node:25-alpine AS build
WORKDIR /app

# Compose passes VITE_BACKEND_URL as a build arg; Vite picks it up from
# the build environment and bakes it into the bundle (`import.meta.env`).
# Default = http://localhost:8765 matches our compose port-binding.
ARG VITE_BACKEND_URL=http://localhost:8765
ENV VITE_BACKEND_URL=${VITE_BACKEND_URL}

COPY package.json package-lock.json* ./
RUN npm install --no-audit --no-fund
COPY . .
RUN npm run build

FROM node:25-alpine AS serve
WORKDIR /app
# Copy package.json so `npm exec vite` finds the project layout.
COPY --from=build /app/package.json /app/package-lock.json* ./
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/dist ./dist

EXPOSE 4321

# vite preview serves dist/ on $VITE_DEV_PORT. --host 0.0.0.0 makes it
# reachable from outside the container; compose binds to 127.0.0.1.
CMD ["npx", "vite", "preview", "--host", "0.0.0.0", "--port", "4321", "--strictPort"]
