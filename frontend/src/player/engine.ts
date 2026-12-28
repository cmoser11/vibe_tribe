/**
 * Party Player engines.
 *
 * Each music service's browser player is wrapped behind one interface so the queue
 * controller can hand off between Spotify and YouTube track by track.
 *
 *   spotify → Spotify Web Playback SDK (needs a lender's Premium token)
 *   youtube → YouTube IFrame Player API (no token; ad-free if the host browser has Premium)
 *   audius  → <audio> on Audius's open streams (no account; free for everyone)
 *   apple   → MusicKit JS (later, behind FEATURE_APPLE)
 */

export type Provider = "spotify" | "youtube" | "audius";

export type EngineErrorKind =
  | "unplayable" // this track can't play here (removed, embedding blocked, region)
  | "account_error" // e.g. Spotify account without Premium: the whole engine is unusable
  | "auth_error" // token rejected
  | "autoplay" // browser blocked playback until a user gesture
  | "unknown";

/** Thrown by play() so the controller knows whether to try another service or engine. */
export class EngineError extends Error {
  constructor(
    readonly kind: EngineErrorKind,
    message: string,
  ) {
    super(message);
    this.name = "EngineError";
  }
}

export function errorKind(e: unknown): EngineErrorKind {
  return e instanceof EngineError ? e.kind : "unplayable";
}

export type EngineEvent =
  | { type: "ended" }
  | { type: "progress"; positionMs: number; durationMs: number; paused: boolean }
  | { type: "error"; kind: EngineErrorKind; message: string };

export interface PlaybackEngine {
  readonly provider: Provider;
  /** Load the SDK and get ready to play. Rejects if this engine can't work here. */
  init(): Promise<void>;
  /** Call synchronously inside a click handler so browsers allow audio later. */
  unlock?(): void;
  /** Start a track from the beginning. Rejects if it can't start. */
  play(providerTrackId: string): Promise<void>;
  pause(): Promise<void>;
  resume(): Promise<void>;
  seek(positionMs: number): Promise<void>;
  /** 0..1, used for fades across engine handoffs. */
  setVolume(volume: number): Promise<void>;
  /** Pause without forgetting the engine (used when another engine takes over). */
  stop(): Promise<void>;
  subscribe(listener: (event: EngineEvent) => void): () => void;
  destroy(): Promise<void>;
}

export interface QueueItem {
  entry_id: string;
  position: number;
  title: string;
  artists: string[];
  duration_ms?: number | null;
  provider?: string | null;
  provider_track_id?: string | null;
  lender_member_id?: string | null;
  /** Every service id known for this song, e.g. {spotify: "4uLU…", youtube: "dQw4…"}. */
  alternates: Record<string, string>;
}

/** Tiny event emitter shared by engine implementations. */
export class Emitter {
  private listeners = new Set<(e: EngineEvent) => void>();

  subscribe(listener: (e: EngineEvent) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  emit(event: EngineEvent): void {
    for (const l of this.listeners) l(event);
  }
}

const loading = new Map<string, Promise<void>>();

/** Load a third-party script once. */
export function loadScript(src: string): Promise<void> {
  const existing = loading.get(src);
  if (existing) return existing;
  const p = new Promise<void>((resolve, reject) => {
    const el = document.createElement("script");
    el.src = src;
    el.async = true;
    el.onload = () => resolve();
    el.onerror = () => {
      loading.delete(src);
      reject(new Error(`Couldn't load ${src} (blocked by an extension or offline?)`));
    };
    document.head.appendChild(el);
  });
  loading.set(src, p);
  return p;
}

export function withTimeout<T>(p: Promise<T>, ms: number, message: string): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const t = setTimeout(() => reject(new Error(message)), ms);
    p.then(
      (v) => {
        clearTimeout(t);
        resolve(v);
      },
      (e: unknown) => {
        clearTimeout(t);
        reject(e);
      },
    );
  });
}
