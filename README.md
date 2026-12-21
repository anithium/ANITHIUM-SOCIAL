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

- Argon2 password hashing and HttpOnly JWT browser sessions
- Email/password registration and login endpoints
- Automatic owner workspace creation during registration
- Protected current-user and workspace listing, creation, retrieval and owner-only rename endpoints
- Workspace-scoped data model for users, workspaces and memberships
- Redis-backed login and registration rate limits
- Liveness and dependency-aware readiness probes
- GitHub Actions CI for backend tests and frontend type-check, lint and build
- Social account, post, platform variant and publishing job tables
- Instagram Login OAuth foundation with signed state validation, token exchange, encrypted token storage and workspace-scoped account discovery
- Social account connection settings page and workspace-scoped account listing API
- Async SQLAlchemy session management
- Initial Alembic schema migration
- ARQ worker with a registered baseline task

Instagram publishing is not active until Meta developer credentials, redirect URI, permissions, App Review requirements, and an eligible professional account are configured and verified. Configure `META_APP_ID`, `META_APP_SECRET`, `META_REDIRECT_URI`, and a valid `APP_ENCRYPTION_KEY` in `.env`. Register the exact redirect URI in the Instagram product OAuth settings in the Meta Developer dashboard. The current OAuth implementation uses Instagram Login and does not require a Facebook Page.

## Quick start

```bash
cp .env.example .env
docker compose up --build -d
```

Apply database migrations:

```bash
docker compose exec api alembic upgrade head
```

### Authentication API

- `POST /api/v1/auth/register` — create an account and its first owner workspace (limited to 5 attempts per IP per hour)
- `POST /api/v1/auth/login` — create an HttpOnly browser session cookie (limited to 10 attempts per IP per 15 minutes)
- `GET /api/v1/auth/me` — return the authenticated user
- `GET /api/v1/integrations/instagram/connect?workspace_id=...` — begin Instagram Login OAuth for a workspace
- `GET /api/v1/integrations/instagram/callback` — validate OAuth state, exchange tokens, encrypt and save the Instagram account
- `GET /api/v1/workspaces/{workspace_id}/social-accounts` — list connected accounts without exposing credentials
- `GET /api/v1/workspaces` — list only workspaces the user belongs to
- `POST /api/v1/workspaces` — create a workspace for the authenticated user
- `GET /api/v1/workspaces/{workspace_id}` — retrieve a workspace the user belongs to
- `PATCH /api/v1/workspaces/{workspace_id}` — rename a workspace (owner only)

Browser clients use the HttpOnly session cookie automatically; the access token is not returned in JSON. Protected requests require the configured frontend Origin when authenticated by cookie.
Passwords require at least 12 characters and are hashed with Argon2. Browser sessions use an HttpOnly, SameSite=Lax cookie; authentication tokens are not exposed in JSON responses. Cookie-authenticated requests validate the configured frontend Origin. Login and registration use Redis-backed atomic rate limits; authentication fails closed if Redis is unavailable. PostgreSQL pool size, overflow and timeout are configurable. Rate limiting uses the direct client IP; when deployed behind a reverse proxy, configure only its exact source IPs in `TRUSTED_PROXY_IPS` before trusting forwarded client addresses.

Production requires a valid Fernet encryption key for future social OAuth tokens. Generate one with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set `APP_ENV=production`, a unique `APP_SECRET_KEY` of at least 32 characters, `AUTH_COOKIE_SECURE=true`, the exact HTTPS `FRONTEND_URL`, matching `API_CORS_ORIGINS`, a unique database password and `APP_ENCRYPTION_KEY`. Production configuration rejects insecure or incomplete settings.

For local Instagram OAuth testing, also generate a Fernet key and put it in your local `.env` as `APP_ENCRYPTION_KEY` (do not commit `.env`):

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Copy the generated value into `.env`. In the Meta Developer dashboard, configure the Instagram Login product and register the exact value of `META_REDIRECT_URI` as the OAuth redirect URI. The current flow requests `instagram_business_basic` and `instagram_business_content_publish`; Meta may require App Review/Advanced Access before accounts outside the app roles can authorize.

- Web: http://localhost:3001
- API docs: http://localhost:8001/docs
- Liveness: http://localhost:8001/health
- Readiness (PostgreSQL + Redis): http://localhost:8001/ready

See [Development](docs/DEVELOPMENT.md) and [Architecture](docs/ARCHITECTURE.md).

## Security

Never commit real credentials or access tokens. Use official platform APIs only. Do not expose local development services directly to the public internet.
