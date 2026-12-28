import { Suspense } from "react";

import { TribeView } from "@/components/tribe/TribeView";

export default function TribePage() {
  return (
    <main className="mx-auto w-full max-w-5xl px-5 py-8">
      <Suspense fallback={<p className="py-16 text-center text-sm opacity-60">Loading…</p>}>
        <TribeView />
      </Suspense>
    </main>
  );
}
