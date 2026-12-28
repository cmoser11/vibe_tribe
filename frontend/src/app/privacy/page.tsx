import type { Metadata } from "next";
import Link from "next/link";

import { CONTACT_EMAIL, LegalPage } from "@/components/legal";

export const metadata: Metadata = { title: "Privacy · Vibe Tribe" };

export default function PrivacyPage() {
  return (
    <LegalPage title="Privacy policy" updated="28 December 2026">
      <section>
        <p>
          Vibe Tribe blends the music a group of people bring into one party
          playlist, plays it through their own music services, and, if they
          choose, helps them find people and parties with similar taste. This
          page explains what we collect, why, how long we keep it, and how to
          get it or delete it.
        </p>
      </section>

      <section>
        <h2>What we collect</h2>
        <ul>
          <li>
            <strong>Your name</strong> as you enter it, and the email address
            from a music service you connect, if it provides one.
          </li>
          <li>
            <strong>Connected services.</strong> When you connect Spotify or
            YouTube we store your account id and access tokens, encrypted. We
            use them only to read the playlists and library you choose to add,
            to save a blend to your account when you ask, and to play party
            music through your account while you lend it to a party.
          </li>
          <li>
            <strong>Music you add to parties:</strong> song titles, artists and
            similar details from your library, playlists or pasted lists.
          </li>
          <li>
            <strong>Matchmaking profile</strong>, only if you turn it on: the
            name, area and description you write, and a summary of your taste
            (weighted artists and genres) built from the songs you&apos;ve added
            to parties.
          </li>
          <li>
            <strong>Invites</strong> you send or receive, and people you&apos;ve
            hidden.
          </li>
        </ul>
        <p className="mt-2">
          We use one cookie, which keeps you signed in. We don&apos;t use
          advertising or tracking cookies, we don&apos;t sell or share your data
          for advertising, and we don&apos;t use it to train machine-learning
          models.
        </p>
      </section>

      <section>
        <h2>Who can see what</h2>
        <ul>
          <li>
            People in a party see your name, the services you&apos;ve connected,
            and the music you added to it.
          </li>
          <li>
            If your matchmaking profile is on, other people with their profile
            on see your profile name, area, description, and the artists and
            genres you have in common. They don&apos;t see your library.
          </li>
          <li>
            We share data with music services only as needed to do what you ask
            (for example, saving a playlist).
          </li>
        </ul>
      </section>

      <section>
        <h2>Music services</h2>
        <ul>
          <li>
            <strong>YouTube.</strong> Vibe Tribe uses YouTube API Services. By
            connecting YouTube you agree to the{" "}
            <a href="https://www.youtube.com/t/terms">
              YouTube Terms of Service
            </a>
            , and Google&apos;s use of data is covered by the{" "}
            <a href="https://policies.google.com/privacy">
              Google Privacy Policy
            </a>
            . You can remove our access at any time in your{" "}
            <a href="https://myaccount.google.com/permissions">
              Google account settings
            </a>
            ; disconnecting in Vibe Tribe also revokes it.
          </li>
          <li>
            <strong>Spotify.</strong> You can remove our access at{" "}
            <a href="https://www.spotify.com/account/apps/">
              spotify.com/account/apps
            </a>
            . Disconnecting in Vibe Tribe deletes your tokens.
          </li>
          <li>
            <strong>Audius</strong> songs are kept only for the life of a party
            (at most 24 hours) and never added to your matchmaking profile.
          </li>
          <li>
            <strong>SoundCloud</strong> suggestions are shown in
            SoundCloud&apos;s own player and never stored.
          </li>
        </ul>
      </section>

      <section>
        <h2>How long we keep it</h2>
        <ul>
          <li>
            Parties end automatically after 14 days; lending your account to a
            party stops when it ends.
          </li>
          <li>
            Parties, including the music added to them, are deleted 90 days
            after they were created.
          </li>
          <li>
            Your account, connected services and matchmaking profile stay until
            you delete them.
          </li>
          <li>Backups are overwritten within 30 days.</li>
        </ul>
      </section>

      <section>
        <h2>Your choices and rights</h2>
        <ul>
          <li>
            In <Link href="/settings">Settings</Link> you can download
            everything we hold about you, disconnect services, and delete your
            account. Deleting is immediate and can&apos;t be undone.
          </li>
          <li>
            You can turn your matchmaking profile off or delete it on the Find
            your tribe page.
          </li>
          <li>
            Depending on where you live you may have further rights (for example
            under GDPR or CCPA). Email{" "}
            <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a> and
            we&apos;ll respond within 30 days.
          </li>
        </ul>
      </section>

      <section>
        <h2>Security</h2>
        <p>
          Connection tokens are encrypted at rest, all traffic uses HTTPS, and
          access to production data is restricted. No system is perfectly
          secure; if something goes wrong we&apos;ll tell affected people
          promptly.
        </p>
      </section>

      <section>
        <h2>Children</h2>
        <p>
          Vibe Tribe isn&apos;t for children under 13 (or under 16 in the EU and
          UK), and we don&apos;t knowingly collect their data.
        </p>
      </section>

      <section>
        <h2>Changes and contact</h2>
        <p>
          We&apos;ll post changes here and update the date above; for
          significant changes we&apos;ll tell you in the app. Questions:{" "}
          <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>.
        </p>
      </section>
    </LegalPage>
  );
}
