"use client";

import { useState } from "react";

import { Badge, Button, ErrorNote, inputClass } from "@/components/ui";
import { api, errorMessage, type Schemas } from "@/lib/api/client";

type AudiusUser = Schemas["AudiusUserOut"];

/**
 * Add music from Audius, the open indie network. No sign-in: profiles are public,
 * so you (or an artist bringing their own tracks) just type a handle.
 */
export function AudiusPicker({ code, onChange }: { code: string; onChange: () => void }) {
  const [handle, setHandle] = useState("");
  const [user, setUser] = useState<AudiusUser | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [added, setAdded] = useState<Set<string>>(new Set());

  async function lookup(e: React.FormEvent) {
    e.preventDefault();
    setBusy("lookup");
    setError(null);
    const { data, error: err } = await api.GET("/audius/users/{handle}", {
      params: { path: { handle: handle.trim().replace(/^@/, "") } },
    });
    setBusy(null);
    setUser(data ?? null);
    if (!data) setError(errorMessage(err));
  }

  async function add(key: string, body: Schemas["ContributeIn"]) {
    setBusy(key);
    setError(null);
    const { error: err } = await api.POST("/parties/{code}/contributions", { params: { path: { code } }, body });
    setBusy(null);
    if (err) return setError(errorMessage(err));
    setAdded((s) => new Set(s).add(key));
    onChange();
  }

  return (
    <div className="rounded-xl border border-black/10 p-4 dark:border-white/15">
      <div className="mb-1 flex items-center gap-2">
        <Badge tone="audius">Audius</Badge>
        <span className="text-xs opacity-60">Open indie music · no account needed · plays free for everyone</span>
      </div>
      <form onSubmit={lookup} className="mt-3 flex gap-2">
        <input
          className={inputClass}
          placeholder="@handle (yours, or an artist you love)"
          value={handle}
          onChange={(e) => setHandle(e.target.value)}
          aria-label="Audius handle"
        />
        <Button type="submit" disabled={!handle.trim() || !!busy}>
          {busy === "lookup" ? "Looking…" : "Find"}
        </Button>
      </form>
      {user && (
        <div className="mt-3 space-y-2">
          <p className="text-sm">
            <a href={user.profile_url} target="_blank" rel="noreferrer" className="font-medium underline">
              {user.name}
            </a>{" "}
            <span className="opacity-60">@{user.handle}</span>
          </p>
          <Button
            disabled={!!busy}
            onClick={() =>
              add(`lib-${user.id}`, {
                source: "library",
                provider: "audius",
                audius_user_id: user.id,
                audius_handle: user.handle,
              })
            }
          >
            {busy === `lib-${user.id}` ? "Adding…" : added.has(`lib-${user.id}`) ? "Added ✓" : "Add favorites & uploads"}
          </Button>
          {user.playlists.length > 0 && (
            <ul className="max-h-48 divide-y divide-black/5 overflow-y-auto dark:divide-white/10">
              {user.playlists.map((p) => (
                <li key={p.id} className="flex items-center gap-3 py-2 text-sm">
                  <span className="min-w-0 flex-1 truncate">{p.name}</span>
                  <span className="text-xs opacity-60">{p.track_count} songs</span>
                  <Button
                    disabled={!!busy}
                    onClick={() =>
                      add(`pl-${p.id}`, {
                        source: "playlist",
                        provider: "audius",
                        playlist_id: p.id,
                        playlist_name: p.name,
                        audius_handle: user.handle,
                      })
                    }
                  >
                    {busy === `pl-${p.id}` ? "Adding…" : added.has(`pl-${p.id}`) ? "Added ✓" : "Add"}
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <div className="mt-2">
        <ErrorNote message={error} />
      </div>
    </div>
  );
}
