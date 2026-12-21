# Anithium Social

A free-first, self-hostable social media management platform. It starts as a personal publishing workspace and is designed to evolve into a multi-workspace SaaS.

## Initial scope

- Local-first development with Docker Compose
- Next.js frontend
- FastAPI backend
- PostgreSQL database
- Redis-backed background jobs
- Instagram as the first official social publishing integration

## Status

Repository foundation initialized. Instagram publishing is not active until Meta developer credentials, permissions, and an eligible professional account are configured and verified.

## Quick start

```bash
cp .env.example .env
docker compose up --build
```

- Web: http://localhost:3000
- API docs: http://localhost:8000/docs
- Health: http://localhost:8000/health

See [Development](docs/DEVELOPMENT.md) and [Architecture](docs/ARCHITECTURE.md).

## Security

Never commit real credentials or access tokens. Use official platform APIs only. Do not expose local development services directly to the public internet.