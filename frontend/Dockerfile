# Frontend Next.js (Compose AI) — mode dev pour tests d'intégration
FROM node:22-alpine

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .

ENV NEXT_PUBLIC_API_URL=http://localhost:8000
EXPOSE 3000

CMD ["npm", "run", "dev"]
