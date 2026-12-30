# Meridian web (Next.js)

A signed-in web app for the Meridian news studio and fact-checker. People can sign in with Google
or with an email and password, both through NextAuth. Email accounts live in MongoDB and their passwords
are hashed with bcrypt before they are stored. The Python backend never faces the internet: only this app
can call it.

```
browser --(Google sign-in, session cookie)--> Next.js :3000 --(shared key + your email)--> Python API :8001
```

Each signed-in person gets a separate studio, fact-check and saved-files folder.

## 1. Google OAuth keys (one time, about 5 minutes)

1. Open <https://console.cloud.google.com/> and create or pick a project.
2. **APIs & Services > OAuth consent screen**: choose *External*, fill the app name and your email,
   then under *Test users* add the Google accounts that should be able to sign in.
3. **APIs & Services > Credentials > Create credentials > OAuth client ID > Web application**.
   - Authorized JavaScript origins: `http://localhost:3000`
   - Authorized redirect URIs: `http://localhost:3000/api/auth/callback/google`
4. Copy the client ID and client secret.

## 2. MongoDB (for email and password accounts)

Use a local server (`mongodb://127.0.0.1:27017`) or a free MongoDB Atlas cluster
(<https://www.mongodb.com/atlas>: create a cluster, add a database user, allow your IP, copy the
connection string). The app creates the `users` collection and a unique index on `email` by itself.

Each account stores a username, the lower-cased email, a bcrypt hash of the password (cost 12),
the creation time and an email verification flag. Google sign-in requires a verified email and
does not use the database. Use separate databases and secrets for development and production.

## 3. Configure

```powershell
cd web
copy .env.example .env.local
```

Fill `.env.local`:

| Variable | What to put |
| --- | --- |
| `NEXTAUTH_SECRET` | 32+ random characters, unique to this deployment (generator in `.env.example`) |
| `MONGODB_URI`, `MONGODB_DB` | your connection string and a database name (default `meridian`) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | from step 1 |
| `ALLOWED_EMAILS` | your Google email (comma-separated for several) |
| `MERIDIAN_API_KEY` | 32+ random printable ASCII characters without spaces, shared only with the Python API |
| `TRUST_PROXY` | Leave false unless the only path to Next.js is a reverse proxy that overwrites `X-Real-IP` with the client IP |

Set `ALLOWED_EMAILS` or `ALLOWED_DOMAIN`. With both empty, development accepts all accounts
and production denies access. Only use development mode on a trusted machine. Email addresses
must be ASCII because the local API receives them in an HTTP header.

### Production password invitations

Production password registration requires an invitation for that exact allowlisted address.
From the `web` directory on a trusted machine with Node.js 22.13+ or 24, run the following
with the production allowlist and `NEXTAUTH_SECRET`. Omit `--env-file=.env.local` when these
variables are already set in your shell.

```powershell
node --env-file=.env.local --experimental-strip-types scripts/invite.mjs reader@example.org
```

Send the printed code privately to that email address. The recipient enters it on **Create account**
within 24 hours. The app does not send email automatically. A code cannot change a verified account's
password. Google sign-in does not require a code.

After upgrading, sign in again. Existing production password users must enter their original
email and password plus a fresh invitation on **Create account** once. Supply a valid username
on the form. The existing username and password are preserved. If the original password is
unknown, use verified Google sign-in for that address or contact the operator.

## 4. Run (two terminals)

First, in the project root (not in `web/`), copy `.env.example` to `.env` and fill it in:

```
OPENAI_API_KEY=your OpenAI project key
MERIDIAN_MODEL_CONFIG=config/models.openai.yaml
TAVILY_API_KEY=your tavily key
MERIDIAN_API_KEY=same value as in web/.env.local
```

The Python commands read this file by themselves, so nothing needs setting in the terminal.

Terminal 1, the Python API, from the project root:

```powershell
python -m meridian.cli.api --provider tavily --tavily-topic news --cache data/webcache
```

Terminal 2, the web app:

```powershell
cd web
npm ci
npm run dev
```

Open <http://localhost:3000>.

The backend reads the root `.env` at startup. Keep the OpenAI key out of the frontend.
Save an active draft before restarting the Python API because studio state lives in memory.
An explicit `--config` overrides `MERIDIAN_MODEL_CONFIG`, including in older Gemini launch commands.
See the [OpenAI model setup](../readme.md#openai-model-setup) for a two-role connection test.

## Checks

```powershell
npm run typecheck
npm run lint
npm test
npm run build
npm run test:production
```

## Notes

- `ALLOWED_EMAILS` / `ALLOWED_DOMAIN` apply to both ways of signing in. Someone who is not on the list
  cannot create an email account either, so a new account is never refused at the next step.
- Rate limits apply per process. Each account gets 30 studio or fact-check submissions per
  10 minutes. Sign-in allows eight attempts per email and 40 per source per 10 minutes.
  Registration allows 10 attempts per source per hour. With `TRUST_PROXY=false` the source
  bucket is shared. For multiple instances use a shared limiter and configure proxy limits.
- The API keeps up to 128 workspaces in memory. On subsequent requests it reclaims workspaces
  idle for eight hours, skipping active tasks. Save drafts before leaving the app.
  Reports, pasted article files, pitches and per-user caches remain on disk. Restrict access
  to `data/` and schedule retention and backups appropriate for your newsroom.
- Model clients ignore environment proxy and certificate overrides. Use the configured provider
  endpoints and keep the Python API on loopback. Set `MERIDIAN_API_URL` to a loopback URL.
- Do not expose port 8001. It trusts anyone who has the key.
- Generating an article can take a few minutes; the page shows progress and can stay open.
- Fact-check reports are shown in a sandboxed frame without scripts.
- For production, set `NEXTAUTH_URL` to your https address and add that address and its
  `/api/auth/callback/google` to the OAuth client.
