import type { Metadata } from "next";
import Link from "next/link";

import { CONTACT_EMAIL, LegalPage } from "@/components/legal";

export const metadata: Metadata = { title: "Terms · Vibe Tribe" };

export default function TermsPage() {
  return (
    <LegalPage title="Terms of use" updated="28 December 2026">
      <section>
        <p>
          By using Vibe Tribe you agree to these terms and to our{" "}
          <Link href="/privacy">privacy policy</Link>. If you don&apos;t agree,
          please don&apos;t use the app.
        </p>
      </section>

      <section>
        <h2>Using Vibe Tribe</h2>
        <ul>
          <li>
            You must be at least 13 (16 in the EU and UK) to use Vibe Tribe.
          </li>
          <li>
            You&apos;re responsible for the music services you connect, and you
            must follow their terms, including the{" "}
            <a href="https://www.youtube.com/t/terms">
              YouTube Terms of Service
            </a>{" "}
            and the{" "}
            <a href="https://www.spotify.com/legal/end-user-agreement/">
              Spotify Terms of Use
            </a>
            . Playback through Spotify requires Spotify Premium.
          </li>
          <li>
            When you lend a service to a party, the party&apos;s player uses
            your account to play the party&apos;s music until the party ends or
            you stop lending.
          </li>
        </ul>
      </section>

      <section>
        <h2>Be good to each other</h2>
        <p>
          Don&apos;t use Vibe Tribe to harass people, send unwanted invites,
          impersonate anyone, or misuse the app or the services it connects to.
        </p>
        <p className="mt-2">
          Meeting people from the internet carries risk. Meet in public places,
          tell a friend where you&apos;re going, and use the Hide button if
          someone makes you uncomfortable. Report abuse to{" "}
          <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>.
        </p>
      </section>

      <section>
        <h2>Music and content</h2>
        <p>
          Music, artwork and metadata belong to their owners and are provided by
          the music services; Vibe Tribe doesn&apos;t host or sell music.
          Service names and logos are trademarks of their owners.
        </p>
      </section>

      <section>
        <h2>Our service</h2>
        <ul>
          <li>
            We may change or stop features, especially when music services
            change their rules.
          </li>
          <li>We may suspend accounts that break these terms.</li>
          <li>
            Vibe Tribe is provided as is, without warranties. To the extent the
            law allows, we aren&apos;t liable for indirect losses, or for
            parties, meetups or services outside our control.
          </li>
        </ul>
      </section>

      <section>
        <h2>Contact</h2>
        <p>
          <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>
        </p>
      </section>
    </LegalPage>
  );
}
