# Architecture

## Product direction

Anithium Social starts as a local personal publishing tool and evolves into a multi-workspace SaaS. User-owned resources are workspace-scoped from the beginning.

## Architecture style

Use a modular monolith for the API and a separate background worker. This keeps local operation simple while preserving clear domain boundaries.

## Components

- **Web:** Next.js dashboard, calendar, composer, media library and settings.
- **API:** FastAPI authentication, workspace management, social accounts, posts, schedules and analytics.
- **Database:** PostgreSQL is the durable source of truth.
- **Queue and abuse controls:** Redis coordinates background work and atomic authentication rate limits.
- **Worker:** ARQ executes scheduled publishing and retry jobs.
- **Adapters:** Isolated official API integrations for each social platform.

## Publishing lifecycle

A master post can have platform-specific variants and one publishing record per target account. Suggested states:

`draft -> scheduled -> queued -> publishing -> published`

Failure states include `failed` and `needs_attention`. Mark a post as published only after provider confirmation. Use idempotency keys, persist provider IDs, and reconcile ambiguous outcomes before retrying.

## Instagram integration boundary

The Instagram adapter owns OAuth authorization, callback validation, token exchange and refresh, account discovery, media container creation, publishing, status polling and provider error normalization.

Use official Meta APIs. Verify eligible account type, current API version, scopes and app permissions during implementation. Encrypt tokens at rest and never log tokens or authorization codes.

## Data tenancy

Workspace-owned tables carry `workspace_id`. Every API query must enforce workspace membership and scope. Workspace reads are membership-checked and workspace updates are owner-only. Secrets must never appear in normal API serializers. Browser authentication uses an HttpOnly, SameSite=Lax cookie; unsafe cookie-authenticated requests validate the configured frontend Origin.

## Time and scheduling

Persist scheduled timestamps in UTC and retain the user's IANA timezone for display and recurrence. Workers must safely claim due jobs and use bounded exponential retry.

## Media

Start with local storage behind a storage interface. Validate MIME type and file signature, enforce upload limits, generate safe filenames, and store metadata in PostgreSQL. Add object storage later without changing the media domain.

## SaaS readiness

Future capabilities include richer workspace roles, entitlements, audit events, retention policies and usage quotas. Login and registration are already protected by Redis-backed per-IP rate limits. Production startup rejects weak JWT secrets and insecure auth cookies.
