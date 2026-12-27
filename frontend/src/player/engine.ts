/**
 * Party Player engines (milestone 7).
 *
 * Each music service's browser SDK is wrapped behind one interface so the queue
 * controller can hand off between Spotify, YouTube and Apple Music track by track.
 *
 *   spotify → Spotify Web Playback SDK (needs the lending guest's Premium token)
 *   youtube → YouTube IFrame Player API (ad-free if the host browser has Premium)
 *   apple   → MusicKit JS (behind FEATURE_APPLE until a developer token exists)
 */

export type Provider = "spotify" | "youtube" | "apple";

export interface PlaybackEngine {
  readonly provider: Provider;
  /** Load SDK script + authorise. Resolves once the engine can accept `load`. */
  init(accessToken?: string): Promise<void>;
  /** Cue a track without starting it, so handoffs between services are fast. */
  load(providerTrackId: string): Promise<void>;
  play(): Promise<void>;
  pause(): Promise<void>;
  seek(positionMs: number): Promise<void>;
  /** 0..1, used for fade-out/fade-in across engine handoffs. */
  setVolume(volume: number): Promise<void>;
  onEnded(cb: () => void): () => void;
  onError(cb: (err: Error) => void): () => void;
  destroy(): Promise<void>;
}

export interface QueueItem {
  position: number;
  title: string;
  artists: string[];
  provider: Provider;
  providerTrackId: string;
  /** Fallback services that can also play this track, in preference order. */
  alternates: { provider: Provider; providerTrackId: string }[];
}
