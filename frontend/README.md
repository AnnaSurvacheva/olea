# Olea Mini App

Olea’s reflection journal uses Next.js App Router, TypeScript, React, Tailwind, TanStack Query, React Hook Form, Zod, Framer Motion, and Telegram’s official Web App SDK.

## Run locally

1. Start the FastAPI service and its PostgreSQL and Redis dependencies using the root README. Run `alembic upgrade head`.
2. In this directory, copy `.env.example` to `.env.local`. Set `OLEA_API_URL` to the FastAPI origin reachable from Next.js.
3. Run `npm ci`, then `npm run dev`. Open [Olea locally](http://localhost:3000).
4. Run `npm run typecheck` after installing dependencies. Run `npm run build` and `npm start` for production-mode verification.

FastAPI serves the scheduled question for the account’s time zone. Schedule a question through the existing admin interface before testing account-based reflection creation. A guest without a session can use the built-in daily questions, journal, and mood check-ins on their device. The browser stores guest entries without encryption in its local storage. Signing in opens the account journal. The guest journal remains available after signing out and can be cleared from account settings.

Unsubmitted reflections are saved in the current browser tab and restored after a reload when session storage is available. Olea clears an account’s drafts on sign-out. If a save response is interrupted, retries use the same idempotency key before applying any later edits.

## Configure Telegram

- Deploy the frontend over HTTPS to a Node.js host. The Next.js server needs access to FastAPI. Use `OLEA_APP_ORIGIN` for the ordinary website and `OLEA_TELEGRAM_ORIGIN` for a separate HTTPS hostname registered with BotFather. Both can run the same standalone build. Serve the two hostnames with host-scoped cookies and preserve the original Host header at ingress.
- In BotFather, configure the bot’s Mini App or menu button to open the dedicated hostname. Set `TELEGRAM_BOT_TOKEN` on FastAPI and apply the migrations with `alembic upgrade head`. Ordinary website pages do not request the Telegram SDK. Document responses set a per-request CSP nonce and apply the expected frame policy for each origin. Do not share rendered HTML caches across requests.
- In Telegram, users sign in with their Olea email or create an account, then enter their current password under **Connect Telegram**. A later Telegram launch can sign in to that account.
- Disconnecting Telegram revokes sessions opened through Telegram, including refreshed sessions. Password sessions stay active. After upgrading from a release that did not record how sessions started, users with a linked Telegram account sign in again. Roll back with Telegram sign-in disabled if the older release predates launch digest checks.
- The official SDK provides the client theme, stable viewport, safe areas, Back button, close confirmation, and haptics. Browsers that block third-party cookies without supporting partitioned cookies may require opening Olea in the Telegram app or as a top-level browser page.
- Set `PASSWORD_RESET_URL` on FastAPI to the frontend’s HTTPS `/reset-password` route. Use the existing email configuration for password recovery and reflection reminders.
- When forwarding real client IPs to FastAPI, set `OLEA_TRUSTED_CLIENT_IP_HEADER` only behind ingress that strips and overwrites that header and prevents direct access to Next.js. Configure Uvicorn to trust only the Next.js proxy peer. Otherwise FastAPI rate limits see the Next.js proxy as the source.
- Set `OLEA_REFRESH_TTL_SECONDS` to the FastAPI refresh TTL in seconds. Use `OLEA_ALLOW_HTTP=1` only for isolated localhost testing in production mode.

## Application structure

- `src/app` contains the App Router routes, shell integration, and same-origin API gateway.
- `src/features` contains Today, journal, mood, progress, authentication, and settings screens.
- `src/components` contains shared controls, status states, navigation, and dialogs.
- `src/lib` handles typed API access, session state, local date calculations, guest storage, and Telegram integration.

The gateway keeps credentials in HttpOnly cookies and checks the origin of mutations. Progress and achievements are derived from journal activity. Achievements cover a rolling year. The plan page shows the included features. Billing and entitlements can be wired in when those backend capabilities become available.

The CI artifact contains the standalone Node.js server, static files and built library database. Extract it to a release directory and run `node server.js` with that release's environment. Supply the same Node.js version used in CI when deploying the artifact.

## Artwork

The Today hero uses [olive-branches.jpg](public/olive-branches.jpg), created with the built-in ImageGen tool.

> Wide landscape editorial photograph for the hero background of Olea, a premium private reflection journal. A small number of gracefully curving real olive branches and narrow leaves fill the right half, extending diagonally from bottom right toward upper middle, side-lit by warm quiet sunlight, lifelike subtle veins, delicate shadows. Matte deep muted olive green wall and understated analog film grain. The left 55% is uninterrupted dark olive negative space for white web typography. Right side also deep and restrained, with olive leaf tips catching muted gold, no broad bright areas and no objects except the branch. Luxury Italian botanical skincare campaign photography, cinematic, quiet contemporary art direction, tactile, realistic. No writing, text, letters, framing, borders, people, olives, pot, gradient effects or logos. Landscape ratio 3:2.

## Library

Guests and account holders can read the library in English or Russian at `/library`. The language selector saves the choice in the browser, and a cookie lets Next.js render the same language on the server. Category URLs, section URLs and question anchors use their original English slugs. Library search and alphabetical sorting use the selected language.

Each category has one JSON file in `content/library/`. Categories and sections contain a stable `slug`, a localized `title` and a localized `description`. Questions contain a stable `slug` and maps for `title`, `explanation`, `causes`, `daily`, `action` and `reflection`. Each map has one value per supported locale. Keep the slug when editing a title so existing links continue to work.

To add a language, register its code and display name in `src/lib/i18n/locales.json`, then add the translation to each message, plural template and catalog field. Notification email copy lives in `../templates/email/copy.json`. A scheduled question can include a `translations` map keyed by language code. Previously scheduled questions remain available through their existing source text.

Use Node.js 22.13 or newer. Both `npm run dev` and `npm run build` regenerate `.olea/library.sqlite` and check that every supported language has complete library fields. Restart the development server after editing the catalog. Production deployments include the generated SQLite file with the Next.js server. The catalog stores published reading material only. Personal journals continue to use the existing account or guest storage.

Apply the backend migration with `alembic upgrade head` when deploying account language preferences and scheduled question translations.
