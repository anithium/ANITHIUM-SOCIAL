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

Edit `.env` and replace local secret/password placeholders. Never commit it.

## Start infrastructure

```bash
docker compose up -d
docker compose ps
```

## Local endpoints

- PostgreSQL: localhost:5433
- Redis: localhost:6380

The API and frontend containers will be added in the next foundation milestone.

## Useful commands

```bash
docker compose logs -f postgres
docker compose logs -f redis
docker compose down
```

To delete local database and Redis data (destructive):

```bash
docker compose down -v
```

## Git policy

Changes are committed directly to `main`, as requested. Inspect status and diffs before each push. Never force-push or overwrite unreviewed work.
