"use client";

import QRCode from "qrcode";
import { useEffect, useState } from "react";

import { Button, Card } from "@/components/ui";

export function ShareCard({ code, listeners, connected }: { code: string; listeners: number; connected: boolean }) {
  const [qr, setQr] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const inviteLink = () => `${window.location.origin}/party/${code}`;

  useEffect(() => {
    QRCode.toDataURL(inviteLink(), { margin: 1, width: 320 }).then(setQr, () => setQr(null));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- inviteLink only depends on code
  }, [code]);

  return (
    <Card
      title="Invite"
      action={
        <span className="flex items-center gap-1.5 text-xs opacity-60">
          <span className={`h-2 w-2 rounded-full ${connected ? "bg-green-500" : "bg-amber-500"}`} />
          {connected ? `${listeners} here now` : "reconnecting…"}
        </span>
      }
    >
      <div className="flex items-center gap-5">
        {qr && (
          // eslint-disable-next-line @next/next/no-img-element -- data URL, nothing to optimise
          <img src={qr} alt={`QR code to join party ${code}`} className="h-28 w-28 rounded-lg bg-white p-1" />
        )}
        <div className="min-w-0 flex-1">
          <div className="text-xs opacity-60">Party code</div>
          <div className="font-mono text-3xl font-semibold tracking-[0.25em]">{code}</div>
          <Button
            className="mt-3"
            onClick={async () => {
              await navigator.clipboard.writeText(inviteLink());
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            }}
          >
            {copied ? "Link copied" : "Copy invite link"}
          </Button>
        </div>
      </div>
    </Card>
  );
}
