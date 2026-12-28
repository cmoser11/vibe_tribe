import { Emitter, EngineError, loadScript, withTimeout, type EngineEvent, type PlaybackEngine } from "./engine";

const SDK_URL = "https://sdk.scdn.co/spotify-player.js";
const API = "https://api.spotify.com/v1";
const POLL_MS = 1000;

let sdkReady: Promise<void> | null = null;

function loadSdk(): Promise<void> {
  if (window.Spotify) return Promise.resolve();
  sdkReady ??= new Promise<void>((resolve, reject) => {
    window.onSpotifyWebPlaybackSDKReady = () => resolve();
    loadScript(SDK_URL).catch(reject);
  });
  return sdkReady;
}

/**
 * Plays through a Spotify Web Playback SDK device in this tab, using a lender's
 * access token (fetched from our backend, which refreshes it).
 *
 * The SDK has no "ended" event. We start exactly one track URI per play() call, so
 * when Spotify finishes it the player pauses at position 0 with our track in
 * `previous_tracks` (or still current). Either means "ended".
 */
export class SpotifyEngine implements PlaybackEngine {
  readonly provider = "spotify" as const;
  private player: Spotify.Player | null = null;
  private deviceId: string | null = null;
  private events = new Emitter();
  private currentUri: string | null = null;
  private started = false; // saw it actually playing (position > 0)
  private endedSent = false;
  private poll: ReturnType<typeof setInterval> | null = null;

  constructor(
    private readonly getToken: () => Promise<string>,
    private readonly deviceName = "Vibe Tribe Party",
  ) {}

  subscribe(listener: (e: EngineEvent) => void) {
    return this.events.subscribe(listener);
  }

  unlock(): void {
    // Must run inside the user's click so later playback isn't blocked.
    void this.player?.activateElement().catch(() => undefined);
  }

  async init(): Promise<void> {
    await withTimeout(loadSdk(), 15_000, "Spotify player didn't load");
    const Sdk = window.Spotify;
    if (!Sdk) throw new Error("Spotify SDK unavailable");
    const player = new Sdk.Player({
      name: this.deviceName,
      getOAuthToken: (cb) => {
        this.getToken().then(cb, (e: unknown) =>
          this.events.emit({ type: "error", kind: "auth_error", message: String(e) }),
        );
      },
      volume: 1,
    });
    this.player = player;

    const ready = new Promise<string>((resolve, reject) => {
      player.addListener("ready", ({ device_id }) => resolve(device_id));
      player.addListener("initialization_error", ({ message }) =>
        reject(new EngineError("unknown", `This browser can't play Spotify: ${message}`)),
      );
      player.addListener("authentication_error", ({ message }) => {
        reject(new EngineError("auth_error", `Spotify sign-in problem: ${message}`));
        this.events.emit({ type: "error", kind: "auth_error", message });
      });
      player.addListener("account_error", ({ message }) => {
        reject(new EngineError("account_error", "Spotify Premium is required to play in the browser"));
        this.events.emit({ type: "error", kind: "account_error", message });
      });
    });
    player.addListener("playback_error", ({ message }) =>
      this.events.emit({ type: "error", kind: "unplayable", message }),
    );
    player.addListener("autoplay_failed", () =>
      this.events.emit({ type: "error", kind: "autoplay", message: "Browser blocked autoplay" }),
    );
    player.addListener("not_ready", () => {
      this.deviceId = null;
    });
    player.addListener("player_state_changed", (s) => this.onState(s));

    if (!(await player.connect())) throw new Error("Couldn't connect the Spotify player");
    this.deviceId = await withTimeout(ready, 15_000, "Spotify player never became ready");
    this.poll = setInterval(() => {
      void this.player?.getCurrentState().then((s) => this.onState(s));
    }, POLL_MS);
  }

  private onState(state: Spotify.PlaybackState | null): void {
    if (!state || !this.currentUri || this.endedSent) return;
    const current = state.track_window.current_track;
    const duration = current?.duration_ms ?? state.duration ?? 0;
    if (current?.uri === this.currentUri) {
      if (state.position > 0) this.started = true;
      this.events.emit({ type: "progress", positionMs: state.position, durationMs: duration, paused: state.paused });
    }
    const finishedHere =
      this.started &&
      state.paused &&
      state.position === 0 &&
      (current?.uri === this.currentUri ||
        state.track_window.previous_tracks.some((t) => t.uri === this.currentUri));
    if (finishedHere) {
      this.endedSent = true;
      this.events.emit({ type: "ended" });
    }
  }

  async play(trackId: string): Promise<void> {
    if (!this.deviceId) throw new EngineError("unknown", "Spotify player isn't ready");
    const uri = `spotify:track:${trackId}`;
    this.currentUri = uri;
    this.started = false;
    this.endedSent = false;
    const token = await this.getToken();
    const resp = await fetch(`${API}/me/player/play?device_id=${encodeURIComponent(this.deviceId)}`, {
      method: "PUT",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ uris: [uri] }),
    });
    if (resp.status === 401) throw new EngineError("auth_error", "Spotify token rejected");
    if (resp.status === 403)
      throw new EngineError("account_error", "Spotify refused playback (Premium required?)");
    if (resp.status === 404) throw new EngineError("unknown", "Spotify player device went away");
    if (!resp.ok && resp.status !== 202) throw new EngineError("unplayable", `Spotify play failed (${resp.status})`);
  }

  async pause() {
    await this.player?.pause();
  }

  async resume() {
    await this.player?.resume();
  }

  async seek(positionMs: number) {
    await this.player?.seek(positionMs);
  }

  async setVolume(volume: number) {
    await this.player?.setVolume(Math.max(0, Math.min(1, volume)));
  }

  async stop() {
    this.currentUri = null;
    await this.player?.pause().catch(() => undefined);
  }

  async destroy() {
    if (this.poll) clearInterval(this.poll);
    this.player?.disconnect();
    this.player = null;
  }
}
