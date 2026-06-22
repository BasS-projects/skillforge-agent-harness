FROM node:22-bookworm-slim

WORKDIR /app
COPY feynman/server.js .
RUN npm install express body-parser

# Copy feynman source and install dependencies
COPY feynman-src /app/feynman-src
WORKDIR /app/feynman-src
RUN npm install

WORKDIR /app
EXPOSE 8000
CMD ["node", "server.js"]
