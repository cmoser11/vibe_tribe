import { Suspense } from "react";

import { DiscoverView } from "@/components/party/DiscoverView";

export default function PartyDiscoverPage() {
  return (
    <main className="mx-auto w-full max-w-6xl px-5 py-8">
      <Suspense fallback={<p className="py-16 text-center text-sm opacity-60">Loading…</p>}>
        <DiscoverView />
      </Suspense>
    </main>
  );
}
