# Vibe Tribe

Blend everyone's music into one party playlist, then play it through **each guest's own
streaming service**. A Spotify song plays on someone's Spotify Premium, a YouTube song on
someone's YouTube Premium, and so on.

- **Party Blend (v1):** guests add their library, a chosen playlist or a pasted list from
  Spotify, YouTube Music or Apple Music. The app dedupes songs across services and builds a
  fair, least-misery playlist with a flow-aware order.
- **Matchmaking:** opt-in taste profiles match you with people and listed parties that fit (`/tribe`).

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

## Party Player

The host opens **Open the player** in the lobby (`/party/{code}/play`) on the device connected
to the speakers. Each song plays through the service the blend picked, falling back to any
other service that has it; songs nothing can play are skipped.

- **Spotify** uses the Web Playback SDK with a lender's token (guests tick "play party music
  through my Spotify"). It needs **Premium** and a browser with DRM support (desktop Chrome,
  Edge, Firefox). If a lender's account fails, the next lender takes over. Spotify's SDK terms
  forbid commercial use without its written approval, so clear this before launch.
  Accounts linked before this milestone must sign in again (new `user-read-email` scope).
- **YouTube** plays in a visible embedded player; no token needed, and it's ad-free if the
  host's browser is signed in to Premium. YouTube refuses embeds on raw-IP origins, so on
  `http://127.0.0.1` the player runs inside `public/yt-relay.html` loaded from `localhost`.
  Real domains embed directly.

## Indie music and Discover

**Audius** (on by default, no setup). Audius is an open, artist-first network with a free
public API. Anyone can add an Audius profile's favorites, uploads or playlists by typing a
handle, with no sign-in. Audius songs play for everyone with no account or lending, so a
party with no Spotify or YouTube lender can still play them. When the blend matches a
pasted or other-service song across services, it also checks the artist's own Audius
upload. Uploads by anyone else are ignored, so the party is never routed to a re-upload.
Requests send `VT_AUDIUS_APP_NAME`. Audius's API terms allow only session-based caching,
so Audius data is removed when a party ends or turns 24 hours old
(`app/services/retention.py`), and it is never put in the shared `track_refs` cache.

**Discover** (`/party/{code}/discover`) suggests music that fits the whole group. Every
member counts equally, and artists several members share weigh more. Sources:

- Audius tracks related to songs the group brought.
- Group artists who are on Audius.
- Last.fm similar artists, if `VT_LASTFM_API_KEY` is set.
- Searches for the group's top tags.
- Trending tracks in the group's genres.

No single source can fill more than half the list. Tracks Audius labels AI-generated
are left out. Audius suggestions can be previewed and added to the party.

**SoundCloud** is discovery only. Its
[API terms](https://developers.soundcloud.com/docs/api/terms-of-use) forbid playback that
mixes SoundCloud with other services, and forbid storing its content. So SoundCloud results
appear on their own Discover tab and play in SoundCloud's embedded player, crediting the
uploader and linking back. They never join the party mix and are never saved; results live
in memory for 10 minutes. To turn it on, set `VT_SOUNDCLOUD_CLIENT_ID` /
`VT_SOUNDCLOUD_CLIENT_SECRET`. SoundCloud currently issues API keys through Artist Pro
accounts. Fuller SoundCloud support would need SoundCloud's written permission.

## Matchmaking (Find your tribe)

`/tribe` matches people by taste. It's opt-in and mutual:

- **Profile.** Turn on "Let people with similar taste find me" and add a name, a rough
  area and a line about yourself if you like. Your taste summary (weighted artists and
  tags, `app/core/taste.py`) is built from the songs you've added to parties, and it
  updates when you add or remove music. Audius songs are left out because Audius allows
  only session storage. Deleting the profile deletes the summary.
- **People like you.** Only people who are discoverable can browse, and they only see
  others who are discoverable. The score is 75% artist cosine similarity and 25% tag
  cosine similarity, and each match explains itself ("You both like…"). Hiding someone
  works both ways.
- **Parties for you.** A host can list a party from its lobby, with a "when & where"
  note. Listed parties are ranked by how well your taste fits the room, with every
  member counting equally. Anyone they're shown to can join directly. Listings expire
  when the party ends or after 14 days.
- **Invites.** A host can invite a matched person to a party. The invitee accepts or
  declines on `/tribe`. Nobody is invited twice to the same party, and a party can have
  at most 30 open invites.

People matching scans every profile, which is fine at launch. Add an artist inverted
index when it grows.

## Deploying

See [LAUNCH.md](LAUNCH.md) for hosting, secrets, provider approvals and the legal
checklist. Production runs migrations with `alembic upgrade head`; local SQLite still
creates tables on startup.

## Checks

```bash
cd backend && uv run pytest && uv run ruff check . && uv run mypy app
```

```bash
cd frontend && npx tsc --noEmit && npm run lint && npm test
```

## Roadmap

1. ~~Scaffold~~ · 2. ~~Core blend engine~~ · 3. ~~Spotify adapter~~ · 4. ~~YouTube adapter~~ ·
5. ~~Manual input~~ · 6. ~~Party flow (join codes, QR, live lobby, blend editing, export)~~ ·
7. ~~Party Player (multi-service playback)~~ · 7b. ~~Audius + Discover (+ SoundCloud discovery)~~ ·
8. Apple Music (needs Apple Developer account) · 9. ~~Launch prep (privacy, rate limits,
migrations, deploy; see [LAUNCH.md](LAUNCH.md))~~ · 10. ~~Matchmaking (taste profiles, people/party matches, invites)~~

**Platform caveats:**
- Spotify playback needs Premium. Apps in dev mode are limited to an allowlist of test users, and public launch requires Spotify's extended-quota approval.
- YouTube Music has no official API, so the app uses the YouTube Data API and the IFrame player.
- Apple Music needs a paid developer account.
- Audius allows only session-based caching, and its free plan is 10 requests/second and
  500k/month.
- SoundCloud forbids mixing with other services and storing content, so it's limited to
  the Discover tab.
- Matchmaking profiles are built from data that comes from providers. Before launch,
  confirm that each provider's developer terms allow an opt-in social feature like this.
  Spotify's terms restrict building user profiles from its data.
