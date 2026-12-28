"use client";

import { useEffect, useState } from "react";

import { Button, Card, ErrorNote, inputClass } from "@/components/ui";
import { api, errorMessage, type Me, type Party } from "@/lib/api/client";

export function JoinForm({ party, onJoined }: { party: Party; onJoined: (p: Party) => void }) {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.GET("/auth/me").then(({ data }) => setMe(data ?? null));
  }, []);

  async function join() {
    setBusy(true);
    setError(null);
    const { data, error: err } = await api.POST("/parties/{code}/join", {
      params: { path: { code: party.code } },
      body: { display_name: me ? null : name },
    });
    setBusy(false);
    if (data) onJoined(data);
    else setError(errorMessage(err));
  }

  const host = party.members.find((m) => m.is_host);
  return (
    <div className="mx-auto max-w-md py-16">
      <Card>
        <p className="text-sm opacity-60">{host?.display_name ?? "Someone"} invited you to</p>
        <h1 className="mt-1 text-3xl font-semibold tracking-tight">{party.name}</h1>
        <p className="mt-2 text-sm opacity-60">
          {party.members.length} {party.members.length === 1 ? "person" : "people"} in so far:{" "}
          {party.members.map((m) => m.display_name).join(", ")}
        </p>
        <form
          className="mt-6 space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            void join();
          }}
        >
          {me === null && (
            <input
              className={inputClass}
              placeholder="Your name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={100}
              autoFocus
            />
          )}
          <Button variant="primary" className="w-full" disabled={busy || me === undefined || (me === null && !name.trim())}>
            {me ? `Join as ${me.display_name}` : "Join the party"}
          </Button>
          <ErrorNote message={error} />
        </form>
      </Card>
    </div>
  );
}
