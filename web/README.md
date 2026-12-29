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

Each account stores a username, the lower-cased email, a bcrypt hash of the password (cost 12) and the
creation time. The plain password is never stored or logged. Google sign-in does not use the database.

## 3. Configure

```powershell
cd web
copy .env.example .env.local
```

Fill `.env.local`:

| Variable | What to put |
| --- | --- |
| `NEXTAUTH_SECRET` | any 32+ random characters (generator in `.env.example`) |
| `MONGODB_URI`, `MONGODB_DB` | your connection string and a database name (default `meridian`) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | from step 1 |
| `ALLOWED_EMAILS` | your Google email (comma-separated for several) |
| `MERIDIAN_API_KEY` | 32+ random characters; the **same** value the Python API gets |

Set `ALLOWED_EMAILS` or `ALLOWED_DOMAIN`. With both empty, `npm run dev` lets any Google account in
(so it can spend your model quota) and `npm run start` / production lets nobody in.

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
npm install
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
```

## Notes

- `ALLOWED_EMAILS` / `ALLOWED_DOMAIN` apply to both ways of signing in. Someone who is not on the list
  cannot create an email account either, so a new account is never refused at the next step.
- Email addresses are not verified and there is no password reset yet. Keep the allow-list on in
  production so nobody can register an address that is not theirs.
- Sign-in attempts and sign-ups are rate-limited in memory per server process. Behind several
  instances, move the limiter to a shared store such as Redis.
- Do not expose port 8001. It trusts anyone who has the key.
- Generating an article can take a few minutes; the page shows progress and can stay open.
- Fact-check reports are shown in a sandboxed frame without scripts.
- For production, set `NEXTAUTH_URL` to your https address and add that address and its
  `/api/auth/callback/google` to the OAuth client.
