# Launch checklist

What's built, what to set up, and what needs approval from someone else before Vibe
Tribe goes public. Items marked **(you)** need an account, a decision or a signature
from you.

## 1. Hosting

The recommended setup keeps the session cookie first-party. The API must be on the same
site as the app; the backend refuses to start otherwise.

| Piece | Where | Notes |
| --- | --- | --- |
| Frontend | Vercel, at `vibetribe.app` | `NEXT_PUBLIC_API_URL=https://api.vibetribe.app` |
| API | Fly.io (`backend/Dockerfile`, `backend/fly.toml.example`), at `api.vibetribe.app` | Run exactly **one** machine. |
| Database | Postgres (Neon, Supabase or Fly Postgres) | Turn on daily backups. Point-in-time recovery is nice to have. |

The API runs as a single instance on purpose. Party lobbies (websockets), now-playing
state, rate-limit counters and the retention sweeper all live in process. To scale out,
move the hub and the counters to Redis first.

**Steps:**

1. **(you)** Buy the domain. Point the apex at Vercel and `api.` at Fly.
2. Create the database. Set `VT_DATABASE_URL=postgresql+asyncpg://…`.
3. Generate the secrets and set them with `fly secrets set`:
   - `VT_SESSION_SECRET`: 32 or more random characters.
   - `VT_TOKEN_ENCRYPTION_KEY`: a Fernet key. Keep a copy somewhere safe. If you lose
     it, everyone has to reconnect their services.
   - The provider client IDs and secrets.
4. `fly deploy`. The release step runs `alembic upgrade head`.
5. Deploy the frontend. Set:
   - `NEXT_PUBLIC_API_URL`
   - `NEXT_PUBLIC_CONTACT_EMAIL`
   - `NEXT_PUBLIC_LEGAL_REVIEWED=true`, once step 3 below is done.
6. Register the production redirect URIs with each provider:
   - `https://api.vibetribe.app/auth/spotify/callback`
   - `https://api.vibetribe.app/auth/youtube/callback`

On startup, production checks that:

- the secrets are set;
- both origins use https;
- the app and API share a domain;
- the database is Postgres.

## 2. Provider approvals (start early: these take weeks)

| Service | What's needed before the public can use it | Status in the app |
| --- | --- | --- |
| **Spotify** | Dev mode allows only allowlisted test users. Extended quota needs an approved application, and Spotify now expects an established business with significant usage. **This is the biggest risk.** **(you)** Apply once there's traction. Until then, add friends as test users. | Playback needs Premium, which users declare themselves (Spotify no longer exposes it). |
| **YouTube / Google** | `youtube.readonly` is a sensitive scope, so Google requires **OAuth verification**: a privacy policy URL, a verified domain, the scope justification, and possibly a demo video. The API's default quota is 10,000 units a day; ask for more through the YouTube API compliance audit. **(you)** Submit after deploying. | Unlinking revokes the grant with Google. YouTube terms are linked from the privacy and terms pages. |
| **Audius** | Nothing to apply for. Requests identify the app with `VT_AUDIUS_APP_NAME`; register an API key for higher limits if needed. The free plan allows 10 requests a second and 500k a month. | Session-only data (purged at 24 hours or when the party ends), as the Audius terms require. |
| **SoundCloud** | API keys come through an Artist Pro account. Anything beyond discovery needs written permission. | Discovery only, in SoundCloud's own widget, never stored. |
| **Last.fm** | A free API key, for similar-artist suggestions. | Optional. |
| **Apple Music** | **(you)** A paid Apple Developer account. | Behind `VT_FEATURE_APPLE`. |

**ToS points the code already follows:**

- No machine-learning training on provider data.
- Audius data is session-only.
- SoundCloud is never mixed with other services.
- SoundCloud and Audius credit the uploader and link back.
- Tokens are encrypted at rest.

**(you)** Re-read each provider's developer terms before launch, especially Spotify's
rules on combining its playback with other services, and on building user profiles
(which affects matchmaking).

## 3. Legal and safety

- **(you)** Have a lawyer review `/privacy` and `/terms`, which are drafts written for
  this app. Then set `NEXT_PUBLIC_LEGAL_REVIEWED=true`.
- **(you)** Set up a contact address (`NEXT_PUBLIC_CONTACT_EMAIL`) and answer privacy
  requests within 30 days.
- Matchmaking connects strangers. Make sure the terms' safety advice and the abuse
  contact are visible. Hiding someone works both ways. Consider a "report" button with
  a moderation queue once there are users.
- Age limit: 13, or 16 in the EU and UK. Neither terms nor sign-up checks age yet. Add
  an age confirmation if your lawyer advises it.

## 4. Built in this milestone

- **Security headers** on every API response: nosniff, `frame-ancestors 'none'`, a
  strict CSP for JSON, and HSTS in production. Next.js sends production headers too.
- **Request size limit**: 3 MB by default.
- **Rate limits** per client IP (`app/security/ratelimit.py`):

  | What | Limit |
  | --- | --- |
  | Sign-in | 20 a minute |
  | New parties | 15 per 10 minutes |
  | Discover | 20 a minute |
  | Invites | 40 an hour |
  | Writes | 120 a minute |
  | All requests | 600 a minute |

  Set `VT_CLIENT_IP_HEADER` behind a proxy.
- **API docs and schema hidden** in production.
- **Your data**: `/settings` lets people:
  - download everything held about them (`GET /auth/me/export`, tokens excluded);
  - disconnect services (Google grants are revoked);
  - delete their account (`DELETE /auth/me`). Hosting passes to another member, and
    empty parties are deleted.
- **Ending parties**: hosts can end a party. Lending stops, and changes are refused
  after that.
- **Retention**:
  - Parties end automatically after `VT_PARTY_MAX_DAYS` (14).
  - Parties are deleted after `VT_PARTY_RETENTION_DAYS` (90).
  - Audius data is purged at 24 hours or when the party ends.
- **Database migrations**: the initial Alembic migration is tested on SQLite and
  Postgres (upgrade, downgrade, re-upgrade). CI runs `alembic upgrade head && alembic
  check`.
- **Deploy files**: `backend/Dockerfile` (non-root user, one worker) and
  `backend/fly.toml.example`.

## 5. Before opening the doors

- [ ] Run end to end on the production domain with real Spotify and YouTube test
      accounts. Check that cross-service playback hands off correctly.
- [ ] Turn on error tracking (for example Sentry) and uptime checks on `/health`.
- [ ] Confirm that database backups restore.
- [ ] Load-test one party with about 30 guests, a long blend and the player running.
- [ ] Remove yourself from the Spotify test-user list and confirm the error a
      non-allowlisted user sees is clear.
