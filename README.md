# Vibe Tribe

Blend everyone's music into one party playlist, then play it through **each guest's own
streaming service**. A Spotify song plays on someone's Spotify Premium, a YouTube song on
someone's YouTube Premium, and so on.

- **Party Blend (v1):** guests add their library, a chosen playlist or a pasted list from
  Spotify, YouTube Music or Apple Music. The app dedupes songs across services and builds a
  fair, least-misery playlist with a flow-aware order.
- **Matchmaking (later):** the same taste profiles power "find people with your taste" parties.

## Layout

| Path | What |
| --- | --- |
| `backend/` | Python 3.12 · FastAPI · SQLAlchemy/Alembic. Blend engine, service adapters, API |
| `backend/app/core/` | Pure domain logic: `normalize.py` (cross-service dedupe), `blend.py` |
| `backend/app/adapters/` | `base.py` adapter contract, `manual.py` paste/CSV parser (Spotify/YouTube/Apple next) |
| `frontend/` | Next.js (TypeScript). UI and the multi-service Party Player (`src/player/`) |
| `scripts/gen-api.sh` | Regenerates the typed TS API client from FastAPI's OpenAPI schema |

## Run it locally

Prereqs: [uv](https://docs.astral.sh/uv/), Node 20+, and Docker (for Postgres/Redis, which the
blend preview doesn't need yet).

```bash
cd backend && uv sync && uv run uvicorn app.main:app --reload --port 8000
```

```bash
cd frontend && npm install && npm run dev
```

Open **http://127.0.0.1:3000** (not `localhost`: the session cookie and Spotify's redirect
rules both need `127.0.0.1`). Host a party, share the code or QR, and have everyone add music:
connect Spotify/YouTube, pick playlists, or paste songs. The host generates and edits the blend.
`/lab` is a no-login playground for the blend engine. If the API runs on a port other than 8000,
set `NEXT_PUBLIC_API_URL` in `frontend/.env.local`.

## Connect Spotify (local dev)

1. Create an app at https://developer.spotify.com/dashboard (your account needs **Premium**;
   Personal-tier apps allow you plus up to 5 users you add under *User Management*).
2. Add the redirect URI `http://127.0.0.1:8000/auth/spotify/callback` (Spotify rejects `localhost`).
3. `cp backend/.env.example backend/.env` and fill in `VT_SPOTIFY_CLIENT_ID` / `VT_SPOTIFY_CLIENT_SECRET`.
4. Open http://127.0.0.1:8000/auth/spotify/login. After sign-in you can call
   `/services/spotify/playlists`, `/services/spotify/library`, and `/services/spotify/export`
   (see http://127.0.0.1:8000/docs).

## Connect YouTube / YouTube Music (local dev)

1. In https://console.cloud.google.com create a project and enable **YouTube Data API v3**.
2. Set up the OAuth consent screen (External, Testing) and add yourself as a test user.
3. Create an OAuth client of type *Web application* with redirect URI
   `http://127.0.0.1:8000/auth/youtube/callback`.
4. Put the ID/secret in `VT_GOOGLE_CLIENT_ID` / `VT_GOOGLE_CLIENT_SECRET`, then open
   http://127.0.0.1:8000/auth/youtube/login.

There is no official YouTube Music API. YouTube Music playlists you own appear as normal
playlists, and songs you like land in "Liked videos", which `/services/youtube/library`
reads (music only). **Quota:** the default is 10,000 units/day. A song lookup costs ~101 units
and each exported song 50, so exports are capped at 150 songs and lookups are cached.

## Checks

```bash
cd backend && uv run pytest && uv run ruff check . && uv run mypy app
```

```bash
cd frontend && npx tsc --noEmit && npm run lint
```

## Roadmap

1. ~~Scaffold~~ · 2. ~~Core blend engine~~ · 3. ~~Spotify adapter~~ · 4. ~~YouTube adapter~~ ·
5. ~~Manual input~~ · 6. ~~Party flow (join codes, QR, live lobby, blend editing, export)~~ ·
7. Party Player (multi-service playback) · 8. Apple Music (needs Apple Developer account) ·
9. Launch prep (privacy, quotas, provider ToS review)

**Platform caveats:**
- Spotify playback needs Premium. Apps in dev mode are limited to an allowlist of test users, and public launch requires Spotify's extended-quota approval.
- YouTube Music has no official API, so the app uses the YouTube Data API and the IFrame player.
- Apple Music needs a paid developer account.
