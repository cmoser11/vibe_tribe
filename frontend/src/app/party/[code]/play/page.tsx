import { Suspense } from "react";

import { PlayerView } from "@/components/party/PlayerView";

export default function PartyPlayerPage() {
  return (
    <main className="mx-auto w-full max-w-6xl px-5 py-8">
      <Suspense fallback={<p className="py-16 text-center text-sm opacity-60">Loading player…</p>}>
        <PlayerView />
      </Suspense>
    </main>
  );
}
