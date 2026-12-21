# Anithium Social

A free-first, self-hostable social media management platform. It starts as a personal publishing workspace and is designed to evolve into a multi-workspace SaaS.

## Initial scope

- Local-first development with Docker Compose
- Next.js frontend
- FastAPI backend
- PostgreSQL database with SQLAlchemy and Alembic
- Redis-backed ARQ background jobs
- Instagram as the first official social publishing integration

## Current foundation

- Workspace-scoped data model for users, workspaces and memberships
- Social account, post, platform variant and publishing job tables
- Async SQLAlchemy session management
- Initial Alembic schema migration
- ARQ worker with a registered baseline task

Instagram publishing is not active until Meta developer credentials, permissions, and an eligible professional account are configured and verified.

## Quick start

```bash
cp .env.example .env
docker compose up --build -d
```

Apply database migrations:

```bash
docker compose exec api alembic upgrade head
```

- Web: http://localhost:3001
- API docs: http://localhost:8001/docs
- Health: http://localhost:8001/health

See [Development](docs/DEVELOPMENT.md) and [Architecture](docs/ARCHITECTURE.md).

## Security

Never commit real credentials or access tokens. Use official platform APIs only. Do not expose local development services directly to the public internet.
