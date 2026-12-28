"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { api, errorMessage, partySocketUrl, type Party } from "@/lib/api/client";

/**
 * Party state that stays live: fetches GET /parties/{code}, then refetches whenever
 * the party WebSocket pings. Reconnects with backoff if the socket drops.
 */
export function useParty(code: string) {
  const [party, setParty] = useState<Party | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);
  const inFlight = useRef<Promise<void> | null>(null);

  const refresh = useCallback(async () => {
    // Coalesce bursts of pings into one request at a time.
    if (inFlight.current) return inFlight.current;
    inFlight.current = (async () => {
      const { data, error: err } = await api.GET("/parties/{code}", { params: { path: { code } } });
      if (data) {
        setParty(data);
        setError(null);
      } else {
        setError(errorMessage(err));
      }
    })().finally(() => {
      inFlight.current = null;
    });
    return inFlight.current;
  }, [code]);

  useEffect(() => {
    void refresh();
    let socket: WebSocket | null = null;
    let retry = 0;
    let closed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let ping: ReturnType<typeof setInterval> | undefined;

    const open = () => {
      socket = new WebSocket(partySocketUrl(code));
      socket.onopen = () => {
        retry = 0;
        setConnected(true);
        ping = setInterval(() => socket?.readyState === WebSocket.OPEN && socket.send("ping"), 25_000);
      };
      socket.onmessage = () => void refresh();
      socket.onclose = () => {
        setConnected(false);
        clearInterval(ping);
        if (closed) return;
        timer = setTimeout(open, Math.min(1000 * 2 ** retry++, 15_000));
      };
    };
    open();
    return () => {
      closed = true;
      clearTimeout(timer);
      clearInterval(ping);
      socket?.close();
    };
  }, [code, refresh]);

  return { party, setParty, error, connected, refresh };
}
