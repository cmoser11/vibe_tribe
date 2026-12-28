import { Suspense } from "react";

import { PartyView } from "@/components/party/PartyView";

export default function PartyPage() {
  return (
    <main className="mx-auto w-full max-w-6xl px-5 py-8">
      {/* The party code is runtime data, so the live view renders inside Suspense. */}
      <Suspense fallback={<p className="py-16 text-center text-sm opacity-60">Loading party…</p>}>
        <PartyView />
      </Suspense>
    </main>
  );
}
