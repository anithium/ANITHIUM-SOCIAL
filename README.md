# Anithium Social

A free-first, self-hostable social media management platform. It starts as a personal publishing workspace and is designed to evolve into a multi-workspace SaaS.

## Initial scope

- Local-first development with Docker Compose
- Next.js frontend
- FastAPI backend
- PostgreSQL database with SQLAlchemy and Alembic
- Redis-backed ARQ background jobs
- Instagram and Facebook Pages as the first official social publishing integrations; LinkedIn and X are planned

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
- Instagram Unified Login foundation with signed state validation, Meta Graph token exchange, assigned-account discovery, encrypted system-user token storage and workspace-scoped account records
- Social account connection settings page and workspace-scoped account listing API
- Facebook Pages OAuth with one-time signed state, verified Page permissions, `CREATE_CONTENT` task filtering and encrypted Page token storage
- Facebook Page publishing for text-only posts, JPEG/PNG images and MP4 videos, including scheduled publishing and retry support
- Async SQLAlchemy session management
- Initial Alembic schema migration
- ARQ worker with a registered baseline task

Instagram publishing is not active until Meta Unified Login credentials, redirect URI, permissions, App Review requirements, and an eligible professional account are configured and verified. Configure `META_APP_ID`, `META_APP_SECRET`, `META_LOGIN_CONFIG_ID`, `META_REDIRECT_URI`, `META_GRAPH_API_VERSION`, and a valid `APP_ENCRYPTION_KEY` in `.env`. In the Meta Developer dashboard, select the intended Unified Login configuration and register the exact redirect URI. Unified Login uses a Facebook Login for Business configuration and a business integration system-user token; the backend discovers Instagram assets through `/me/assigned_instagram_accounts` on `graph.facebook.com`.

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
- `GET /api/v1/integrations/instagram/connect?workspace_id=...` — begin Meta Unified Login for a workspace
- `GET /api/v1/integrations/instagram/callback` — validate signed OAuth state, exchange the authorization code, discover shared Instagram assets, encrypt and save account tokens
- `GET /api/v1/integrations/facebook/connect?workspace_id=...` — begin Facebook Login for Page access
- `GET /api/v1/integrations/facebook/callback` — verify Facebook permissions, discover Pages with publishing and analytics tasks, and encrypt/save Page tokens
- `GET /api/v1/integrations/linkedin/connect?workspace_id=...` — begin LinkedIn OAuth with member and organization publishing scopes (requires the appropriate LinkedIn Developer product access)
- `GET /api/v1/integrations/linkedin/callback` — validate one-time OAuth state, exchange the authorization code, verify the member through LinkedIn UserInfo, discover approved administrator organization Page ACLs, verify organization profiles, and encrypt/save separate member and organization account records
- `GET /api/v1/workspaces/{workspace_id}/analytics/linkedin/{account_id}` — fetch organic organization Page share statistics (impressions, unique impressions, clicks, likes, comments, shares and engagement) for approved administrator accounts; supports a rolling 12-month date window. Requires Community Management API product access and `rw_organization_admin`; personal member analytics and sponsored metrics are not included.
- `GET /api/v1/platforms` — return platform capability and rollout status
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

For local Instagram Unified Login testing, also generate a Fernet key and put it in your local `.env` as `APP_ENCRYPTION_KEY` (do not commit `.env`):

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Copy the generated value into `.env`. In the Meta Developer dashboard, open Instagram → API setup with Unified Login, select the configuration you created, and register the exact value of `META_REDIRECT_URI`. The Unified Login configuration controls the permissions; the backend intentionally does not send a legacy `scope` parameter. For publishing, configure the `instagram_content_publish` permission and the account-read permission required by the selected Meta configuration. Meta may require Business Verification, App Review and Advanced Access before users outside app roles can authorize.

- Web: http://localhost:3001
- API docs: http://localhost:8001/docs
- Liveness: http://localhost:8001/health
- Readiness (PostgreSQL + Redis): http://localhost:8001/ready

See [Development](docs/DEVELOPMENT.md) and [Architecture](docs/ARCHITECTURE.md).

## Security

Never commit real credentials or access tokens. Use official platform APIs only. Do not expose local development services directly to the public internet.


### Facebook Pages setup

Facebook Page connection and publishing use the existing Meta app credentials plus a separate callback URL. Set `META_FACEBOOK_REDIRECT_URI` in `.env` to the exact public HTTPS callback URL used by your Meta app (for local testing, use your active HTTPS tunnel hostname):

```env
META_FACEBOOK_REDIRECT_URI=https://YOUR_PUBLIC_API_HOST/api/v1/integrations/facebook/callback
```

In the Meta Developer dashboard, enable Facebook Login for the app and add that exact URL under the valid OAuth redirect URIs. Request `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, and `read_insights`; Meta must grant these permissions to the app. The authorizing Facebook user must have both `CREATE_CONTENT` and `ANALYZE` Page tasks. Only eligible Pages are saved. Facebook publishing currently supports text-only posts, one JPEG/PNG image, or one MP4 video per post. Page Insights are available through `GET /api/v1/workspaces/{workspace_id}/analytics/facebook/{account_id}` for connected Pages with the `ANALYZE` task and at least 100 Page likes. Insights require the `read_insights` permission in addition to `pages_show_list`, `pages_read_engagement`, and `pages_manage_posts`. The endpoint requests current Page-level metrics and limits date ranges to 90 days. Facebook remains in the publishing beta stage while live OAuth and publishing are verified against your Meta app.


### LinkedIn member connection setup

Configure `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET`, and the exact `LINKEDIN_REDIRECT_URI` in `.env` and in your LinkedIn Developer app's Auth tab. The integration requests only `openid`, `profile`, `email`, and `w_member_social`. It connects a member identity and stores access and optional refresh credentials encrypted. Personal text, single JPEG/PNG/GIF image, and MP4 video posts can be published immediately or scheduled through Anithium Social. Video uploads use LinkedIn's multipart Videos API, finalize uploaded parts using returned ETags, and wait for the video status to become AVAILABLE before creating the post. Organization Page publishing is not enabled by this member-only flow and requires the appropriate LinkedIn Community Management API product access, organization permissions, and an eligible Page role. LinkedIn API products and permissions are subject to LinkedIn approval. The Posts, Images, and Videos API version is configured through `LINKEDIN_API_VERSION` (currently `202611`); update it when LinkedIn releases and supports a newer monthly version. See [LinkedIn API access](https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access), [OAuth authorization code flow](https://learn.microsoft.com/en-us/linkedin/shared/authentication/authorization-code-flow), [Posts API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api), and [Videos API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/videos-api).


### X account connection setup

Configure `X_CLIENT_ID` and the exact `X_REDIRECT_URI` in `.env` and in your X Developer Portal OAuth 2.0 app settings. Set `X_CLIENT_SECRET` only when using a confidential web app client; public clients use PKCE without a client secret. The integration uses OAuth 2.0 Authorization Code with PKCE (S256), one-time Redis-backed state, and the minimum requested scopes `tweet.read`, `tweet.write`, `users.read`, and `offline.access`. Access and refresh tokens are encrypted before persistence.

The X integration supports user-account connection and text, image, GIF, and MP4 video publishing through X API v2. Publishing is disabled by default through `X_PUBLISHING_ENABLED=false`; enable it only after adding X API credits and accepting per-post charges. URL-containing posts are separately blocked by `X_ALLOW_URL_POSTS=false` because X currently lists a higher charge for posts containing URLs. Text and media publishing are integrated with immediate and scheduled publishing. Images are limited to 5 MiB each (up to four); one GIF is limited to 5 MiB (simple-upload limit); one MP4 video is limited to 512 MiB for default/non-Premium accounts. Video uses X's chunked upload API and waits for processing to succeed before creating the Post. OAuth requests `media` in addition to `tweet.read`, `tweet.write`, `users.read`, and `offline.access`; existing X connections must reconnect to grant the media permission. On-demand metrics for a successfully published X post are available at `GET /api/v1/workspaces/{workspace_id}/analytics/x/publishing-jobs/{job_id}`. This fetches public, organic, and non-public metrics when X makes them available to the authorized user context. It is intentionally not polled or synchronized in the background: X API reads are pay-per-use, and owned-post reads have a separate reduced rate in X's current pricing documentation. Review the Developer Console for actual account charges before enabling routine use. See [Get Posts](https://docs.x.com/x-api/users/get-posts) and [X API pay-per-use pricing](https://docs.x.com/x-api/getting-started/pricing). X currently lists $0.015 per standard post and $0.20 per post containing a URL. Its published pricing table does not list a separate media-upload line item; verify current rates in the Developer Console before activation. See [X OAuth 2.0 Authorization Code Flow with PKCE](https://docs.x.com/fundamentals/authentication/oauth-2-0/authorization-code), [Create a Post](https://docs.x.com/x-api/posts/manage-tweets/introduction), [Media upload](https://docs.x.com/xdks/python/reference/clients/media), [Video upload status](https://docs.x.com/x-api/media/get-media-upload-status), and [X API pay-per-use pricing](https://docs.x.com/x-api/getting-started/pricing).
