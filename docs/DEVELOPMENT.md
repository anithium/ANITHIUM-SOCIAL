# Local development

## Requirements

- Docker Engine
- Docker Compose plugin
- Git

## Setup

```bash
git clone https://github.com/anithium/ANITHIUM-SOCIAL.git
cd ANITHIUM-SOCIAL
cp .env.example .env
```

Edit `.env` and replace all local secret/password placeholders. Never commit `.env`.

## Start the application

```bash
docker compose up --build -d
docker compose ps
docker compose exec api alembic upgrade head
```

## Local endpoints

- Web: http://localhost:3001
- API docs: http://localhost:8001/docs
- API liveness: http://localhost:8001/health
- API readiness (PostgreSQL + Redis): http://localhost:8001/ready
- PostgreSQL host port: 5436
- Redis host port: 6380

These host ports avoid conflicts with common local development services. Inside Docker, services communicate using their Compose service names and internal ports.

## Validation

```bash
docker compose exec api pytest -q
docker compose exec web npm run typecheck
docker compose exec web npm run lint
docker compose exec web npm run build
```

## Useful commands

```bash
docker compose logs -f api
docker compose logs -f worker
docker compose logs -f postgres
docker compose logs -f redis
docker compose down
```

To delete local database and Redis data (destructive), use `docker compose down -v` only when you intentionally want to erase local data.

## Git policy

Changes are committed directly to `main`, as requested. Pull before local validation. Never force-push or overwrite unreviewed work.
