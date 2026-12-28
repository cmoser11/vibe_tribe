/* Minimal typings for the two third-party player SDKs we load at runtime. */

declare namespace Spotify {
  interface Track {
    uri: string;
    id: string | null;
    name: string;
    duration_ms: number;
  }
  interface PlaybackState {
    paused: boolean;
    position: number;
    duration?: number;
    track_window: { current_track: Track | null; previous_tracks: Track[]; next_tracks: Track[] };
  }
  interface PlayerOptions {
    name: string;
    getOAuthToken: (cb: (token: string) => void) => void;
    volume?: number;
  }
  type ErrorListener = (e: { message: string }) => void;
  class Player {
    constructor(options: PlayerOptions);
    connect(): Promise<boolean>;
    disconnect(): void;
    addListener(event: "ready" | "not_ready", cb: (e: { device_id: string }) => void): boolean;
    addListener(event: "player_state_changed", cb: (state: PlaybackState | null) => void): boolean;
    addListener(event: "autoplay_failed", cb: () => void): boolean;
    addListener(
      event: "initialization_error" | "authentication_error" | "account_error" | "playback_error",
      cb: ErrorListener,
    ): boolean;
    getCurrentState(): Promise<PlaybackState | null>;
    pause(): Promise<void>;
    resume(): Promise<void>;
    seek(positionMs: number): Promise<void>;
    setVolume(volume: number): Promise<void>;
    activateElement(): Promise<void>;
  }
}

declare namespace YT {
  const PlayerState: { UNSTARTED: -1; ENDED: 0; PLAYING: 1; PAUSED: 2; BUFFERING: 3; CUED: 5 };
  interface PlayerEvent {
    target: Player;
    data: number;
  }
  interface PlayerOptions {
    width?: number | string;
    height?: number | string;
    videoId?: string;
    playerVars?: Record<string, string | number>;
    events?: {
      onReady?: (e: PlayerEvent) => void;
      onStateChange?: (e: PlayerEvent) => void;
      onError?: (e: PlayerEvent) => void;
      onAutoplayBlocked?: (e: PlayerEvent) => void;
    };
  }
  class Player {
    constructor(element: HTMLElement | string, options: PlayerOptions);
    loadVideoById(videoId: string, startSeconds?: number): void;
    cueVideoById(videoId: string, startSeconds?: number): void;
    playVideo(): void;
    pauseVideo(): void;
    stopVideo(): void;
    seekTo(seconds: number, allowSeekAhead: boolean): void;
    setVolume(volume: number): void;
    getCurrentTime(): number;
    getDuration(): number;
    getPlayerState(): number;
    destroy(): void;
  }
}

interface Window {
  onSpotifyWebPlaybackSDKReady?: () => void;
  onYouTubeIframeAPIReady?: () => void;
  Spotify?: typeof Spotify;
  YT?: typeof YT;
}
