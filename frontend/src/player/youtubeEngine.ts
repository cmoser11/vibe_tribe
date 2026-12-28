import { Emitter, EngineError, loadScript, withTimeout, type EngineEvent, type PlaybackEngine } from "./engine";

const API_URL = "https://www.youtube.com/iframe_api";
const POLL_MS = 1000;
// onError codes: 2 bad id, 5 HTML5 error, 100 removed/private, 101/150 embedding disabled.
const UNPLAYABLE = new Set([2, 5, 100, 101, 150]);
const PLAYING = 1;
const ENDED = 0;
const BUFFERING = 3;

let apiReady: Promise<void> | null = null;

function loadApi(): Promise<void> {
  if (window.YT?.Player) return Promise.resolve();
  apiReady ??= new Promise<void>((resolve, reject) => {
    const previous = window.onYouTubeIframeAPIReady;
    window.onYouTubeIframeAPIReady = () => {
      previous?.();
      resolve();
    };
    loadScript(API_URL).catch(reject);
  });
  return apiReady;
}

/**
 * YouTube refuses to play embeds on raw-IP origins (http://127.0.0.1:3000 shows "This
 * video is unavailable"), and local dev has to use 127.0.0.1 for Spotify's redirect
 * rules. On such origins we run the player inside /yt-relay.html loaded from localhost
 * and drive it over postMessage. Real domains embed directly.
 */
export function youtubeRelayUrl(loc: Pick<Location, "hostname" | "port" | "protocol"> = window.location): string | null {
  const ip = /^\d{1,3}(\.\d{1,3}){3}$/.test(loc.hostname) || loc.hostname === "[::1]";
  if (!ip) return null;
  return `${loc.protocol}//localhost${loc.port ? `:${loc.port}` : ""}/yt-relay.html`;
}

interface Callbacks {
  onState(state: number): void;
  onError(code: number): void;
  onAutoplayBlocked(): void;
}

/** The handful of player calls the engine needs, whichever way the player is hosted. */
interface YtBackend {
  load(videoId: string): void;
  play(): void;
  pause(): void;
  seek(seconds: number): void;
  setVolume(percent: number): void;
  time(): { pos: number; dur: number; state: number };
  destroy(): void;
}

const PLAYER_VARS = { playsinline: 1, controls: 0, rel: 0, modestbranding: 1, disablekb: 1 };

async function directBackend(container: HTMLElement, cb: Callbacks): Promise<YtBackend> {
  await withTimeout(loadApi(), 15_000, "YouTube player didn't load");
  const Yt = window.YT;
  if (!Yt) throw new Error("YouTube API unavailable");
  const mount = document.createElement("div");
  container.replaceChildren(mount);
  const player = await withTimeout(
    new Promise<YT.Player>((resolve) => {
      const p: YT.Player = new Yt.Player(mount, {
        width: "100%",
        height: "100%",
        playerVars: PLAYER_VARS,
        events: {
          onReady: () => resolve(p),
          onStateChange: (e) => cb.onState(e.data),
          onError: (e) => cb.onError(e.data),
          onAutoplayBlocked: () => cb.onAutoplayBlocked(),
        },
      });
    }),
    15_000,
    "YouTube player never became ready",
  );
  return {
    load: (id) => player.loadVideoById(id),
    play: () => player.playVideo(),
    pause: () => player.pauseVideo(),
    seek: (s) => player.seekTo(s, true),
    setVolume: (v) => player.setVolume(v),
    time: () => ({ pos: player.getCurrentTime(), dur: player.getDuration(), state: player.getPlayerState() }),
    destroy: () => player.destroy(),
  };
}

type RelayMessage =
  | { vt: "yt"; ev: "ready" | "autoplay" }
  | { vt: "yt"; ev: "state" | "error"; data: number }
  | { vt: "yt"; ev: "time"; pos: number; dur: number; state: number };

async function relayBackend(container: HTMLElement, url: string, cb: Callbacks): Promise<YtBackend> {
  const origin = new URL(url).origin;
  const frame = document.createElement("iframe");
  frame.src = url;
  frame.allow = "autoplay; encrypted-media";
  frame.title = "YouTube player";
  frame.style.cssText = "width:100%;height:100%;border:0;display:block";
  container.replaceChildren(frame);

  let last = { pos: 0, dur: 0, state: -1 };
  let markReady: () => void = () => {};
  const ready = new Promise<void>((r) => (markReady = r));
  const send = (cmd: string, arg?: unknown) => frame.contentWindow?.postMessage({ vt: "yt", cmd, arg }, origin);

  const onMessage = (e: MessageEvent) => {
    if (e.source !== frame.contentWindow || e.origin !== origin) return;
    const m = e.data as RelayMessage;
    if (!m || m.vt !== "yt") return;
    if (m.ev === "ready") markReady();
    else if (m.ev === "state") {
      last = { ...last, state: m.data };
      cb.onState(m.data);
    } else if (m.ev === "error") cb.onError(m.data);
    else if (m.ev === "autoplay") cb.onAutoplayBlocked();
    else if (m.ev === "time") last = { pos: m.pos, dur: m.dur, state: m.state };
  };
  window.addEventListener("message", onMessage);
  // The relay learns who its parent is from our first message, so knock until it answers.
  const hello = setInterval(() => send("hello"), 250);
  try {
    await withTimeout(ready, 15_000, "YouTube player never became ready");
  } catch (e) {
    window.removeEventListener("message", onMessage);
    throw e;
  } finally {
    clearInterval(hello);
  }
  return {
    load: (id) => send("load", id),
    play: () => send("play"),
    pause: () => send("pause"),
    seek: (s) => send("seek", s),
    setVolume: (v) => send("volume", v),
    time: () => last,
    destroy: () => {
      window.removeEventListener("message", onMessage);
      frame.remove();
    },
  };
}

/**
 * Plays YouTube videos in a visible embedded player. YouTube requires the embed to be
 * at least 200x200 and visible, so the player page shows it as the "video" panel.
 * No account is needed; it's ad-free if the host's browser is signed in to Premium.
 */
export class YouTubeEngine implements PlaybackEngine {
  readonly provider = "youtube" as const;
  private backend: YtBackend | null = null;
  private events = new Emitter();
  private poll: ReturnType<typeof setInterval> | null = null;
  private pendingStart: { resolve: () => void; reject: (e: Error) => void } | null = null;
  private active = false;

  constructor(
    private readonly container: HTMLElement,
    private readonly relayUrl: string | null = youtubeRelayUrl(),
  ) {}

  subscribe(listener: (e: EngineEvent) => void) {
    return this.events.subscribe(listener);
  }

  async init(): Promise<void> {
    const cb: Callbacks = {
      onState: (s) => this.onState(s),
      onError: (c) => this.onError(c),
      onAutoplayBlocked: () => this.onAutoplayBlocked(),
    };
    this.backend = this.relayUrl
      ? await relayBackend(this.container, this.relayUrl, cb)
      : await directBackend(this.container, cb);
    this.poll = setInterval(() => this.tick(), POLL_MS);
  }

  private tick() {
    if (!this.backend || !this.active) return;
    const { pos, dur, state } = this.backend.time();
    this.events.emit({
      type: "progress",
      positionMs: Math.round(pos * 1000),
      durationMs: Math.round(dur * 1000),
      paused: state !== PLAYING && state !== BUFFERING,
    });
  }

  private onState(state: number) {
    if (state === PLAYING) {
      this.pendingStart?.resolve();
      this.pendingStart = null;
    }
    if (state === ENDED && this.active) this.events.emit({ type: "ended" });
  }

  private onAutoplayBlocked() {
    const message = "Browser blocked autoplay";
    if (this.pendingStart) {
      this.pendingStart.reject(new EngineError("autoplay", message));
      this.pendingStart = null;
      return;
    }
    this.events.emit({ type: "error", kind: "autoplay", message });
  }

  private onError(code: number) {
    const message = code === 101 || code === 150 ? "Owner doesn't allow embedding" : `YouTube error ${code}`;
    const kind = UNPLAYABLE.has(code) ? "unplayable" : "unknown";
    if (this.pendingStart) {
      this.pendingStart.reject(new EngineError(kind, message));
      this.pendingStart = null;
      return;
    }
    if (this.active) this.events.emit({ type: "error", kind, message });
  }

  play(videoId: string): Promise<void> {
    const backend = this.backend;
    if (!backend) return Promise.reject(new EngineError("unknown", "YouTube player isn't ready"));
    this.active = true;
    // Resolve once it's actually playing; reject on onError (e.g. embedding disabled).
    const started = new Promise<void>((resolve, reject) => {
      this.pendingStart = { resolve, reject };
    });
    backend.load(videoId);
    return withTimeout(started, 12_000, "YouTube video didn't start").catch((e: unknown) => {
      this.pendingStart = null;
      throw e;
    });
  }

  async pause() {
    this.backend?.pause();
  }

  async resume() {
    this.backend?.play();
  }

  async seek(positionMs: number) {
    this.backend?.seek(positionMs / 1000);
  }

  async setVolume(volume: number) {
    this.backend?.setVolume(Math.round(Math.max(0, Math.min(1, volume)) * 100));
  }

  async stop() {
    this.active = false;
    this.backend?.pause();
  }

  async destroy() {
    if (this.poll) clearInterval(this.poll);
    this.backend?.destroy();
    this.backend = null;
  }
}
