FROM node:22-bookworm-slim

WORKDIR /app
COPY --chown=node:node feynman/package.json feynman/package-lock.json ./
RUN npm ci --omit=dev
COPY --chown=node:node feynman/server.js .

# Copy feynman source and install dependencies
COPY --chown=node:node feynman-src /app/feynman-src
WORKDIR /app/feynman-src
RUN npm ci

WORKDIR /app
RUN mkdir -p /home/node/.feynman \
    && chown -R node:node /app /home/node/.feynman
USER node
EXPOSE 8000
CMD ["node", "server.js"]
