# Builds on your own kind of computer, because the built page is the same on all of them.
FROM --platform=$BUILDPLATFORM node:24-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY . .
RUN npm test && npm run build

# The server needs no packages, so only the built page is copied.
FROM node:24-alpine
WORKDIR /web
COPY package.json server.js signin.js ./
COPY --from=build /web/dist ./dist
USER node
CMD ["node", "server.js"]
