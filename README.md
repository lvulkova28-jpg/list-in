# List-In

Paste a property listing link, get a polished PDF brochure with **your** contacts, photo and logo.

## Start it

**Windows:** double-click `Start List-In (Windows).bat`
**Mac:** right-click `Start List-In (Mac).command` → Open (the first time macOS asks you to confirm)

List-In opens in your browser at http://127.0.0.1:5077. Keep the black window open while you work; close it to stop List-In.

The first start installs what List-In needs and takes a few minutes (it downloads about 150 MB). After that it starts in seconds.
You need **Python 3.10 or newer** (https://www.python.org/downloads/). On Windows, tick **"Add python.exe to PATH"** in the installer.

## How it works

1. **My profile** (once): name, agency, phone, e-mail, address, your photo and agency logo.
2. **New brochure**: paste the listing link, pick design, colour palette, portrait or landscape, language (BG, RU, EN, DE, ES) and press **Create brochure**.
3. Check the preview, change any text, choose photos and the main photo, then **Download PDF**.
4. Copy the ready **message for your client** under the photos.

What List-In does with the listing:
- Removes the listing agency's phones, e-mails, links, reference numbers, name and "call us" lines. Your contacts replace them.
- Finds the portal watermark by comparing all photos. Marks near an edge are cropped off, marks in the middle are covered with a soft frosted patch (no AI erasing). You can change this per photo, or choose "Leave as is".
- Adds a small "Photo: <agency>" credit under every picture.
- Translates the text into the language you pick (Google Translate, needs internet). Check translated text before sending.

If a site won't open, use **"Page won't open? Paste its source instead"** on the start page.

Before you send: confirm availability and price with the listing agency, and check your co-brokerage agreement covers reusing their photos and text.

## Where things are kept

Everything stays on your computer in the `data` folder: your profile in `data/profile`, every brochure in `data/jobs`.

## Online version (Render)

The repo also runs as a web service (`Dockerfile` + `render.yaml`). Set the `LISTIN_PASSWORD` environment variable in Render: a login page then asks for that password once (remembered for 30 days). On Render's free plan the server sleeps after 15 minutes without visits (the first page then takes about a minute) and its files are wiped on every restart or redeploy, so the profile goes back to the demo broker and old brochures disappear. A paid plan with a disk keeps them.

## Online service for many brokers (accounts + subscription)

Turned on by setting `DATABASE_URL` (Postgres) on the server. Without it, List-In stays the
single-user app (locally) or the one-password app (`LISTIN_PASSWORD`).

- Sign-up with a **company e-mail only** (gmail, abv.bg, mail.bg, yahoo, outlook, disposable
  inboxes ... are refused, and the domain must accept mail), confirmed with a 6-digit code.
- Each broker has their own profile, photo, logo and brochures. Photo and logo are kept in the
  database, so they survive server restarts.
- `LISTIN_FREE_BROCHURES` free brochures per broker (default 3), then the subscription page.

| Setting | What it is |
|---|---|
| `DATABASE_URL` | Postgres connection string (Supabase, Render Postgres, Neon ...) |
| `LISTIN_SECRET` | long random text, keeps brokers logged in across restarts |
| `LISTIN_ADMIN_USER` + `LISTIN_ADMIN_PASSWORD_HASH` | the owner login (a username, not an e-mail): unlimited brochures and the /admin list of brokers. Only the hash of the password is stored. |
| `LISTIN_ADMIN_EMAILS` | comma-separated e-mails with free unlimited use and the /admin list |
| `LISTIN_FREE_BROCHURES` | free brochures per broker, default 3 |
| `LISTIN_FREE_SCOPE` | `user` (default) or `domain` (whole company shares the free ones) |
| `LISTIN_PRICE_TEXT` | price shown on the pages, e.g. `9,90 €` |
| `RESEND_API_KEY` + `MAIL_FROM` | sending the e-mail codes (or `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`) |
| `STRIPE_SECRET_KEY`, `STRIPE_PRICE_ID`, `STRIPE_WEBHOOK_SECRET` | card payments; webhook URL is `https://<site>/stripe/webhook` with events `checkout.session.completed` and `customer.subscription.*` |
| `LISTIN_BASE_URL` | optional public address, e.g. `https://list-in.onrender.com/` |

Local test with SQLite instead of Postgres: `LISTIN_ACCOUNTS=1 python app.py` (codes are printed in the terminal when no mail service is set).
