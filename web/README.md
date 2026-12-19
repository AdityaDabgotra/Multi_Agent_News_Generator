# Meridian web (Next.js)

A signed-in web app for the Meridian news studio and fact-checker. Sign-in is Google OAuth through
NextAuth. The Python backend never faces the internet: only this app can call it.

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

## 2. Configure

```powershell
cd web
copy .env.example .env.local
```

Fill `.env.local`:

| Variable | What to put |
| --- | --- |
| `NEXTAUTH_SECRET` | any 32+ random characters (generator in `.env.example`) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | from step 1 |
| `ALLOWED_EMAILS` | your Google email (comma-separated for several) |
| `MERIDIAN_API_KEY` | 32+ random characters; the **same** value the Python API gets |

Set `ALLOWED_EMAILS` or `ALLOWED_DOMAIN`. With both empty, `npm run dev` lets any Google account in
(so it can spend your model quota) and `npm run start` / production lets nobody in.

## 3. Run (two terminals)

First, in the project root (not in `web/`), copy `.env.example` to `.env` and fill it in:

```
GEMINI_API_KEY=your gemini key
TAVILY_API_KEY=your tavily key
MERIDIAN_API_KEY=same value as in web/.env.local
```

The Python commands read this file by themselves, so nothing needs setting in the terminal.

Terminal 1, the Python API, from the project root:

```powershell
python -m meridian.cli.api --config config/models.gemini.yaml --provider tavily --tavily-topic news --cache data/webcache
```

Terminal 2, the web app:

```powershell
cd web
npm install
npm run dev
```

Open <http://localhost:3000>.

## Checks

```powershell
npm run typecheck
npm run lint
npm test
npm run build
```

## Notes

- Do not expose port 8001. It trusts anyone who has the key.
- Generating an article can take a few minutes; the page shows progress and can stay open.
- Fact-check reports are shown in a sandboxed frame without scripts.
- For production, set `NEXTAUTH_URL` to your https address and add that address and its
  `/api/auth/callback/google` to the OAuth client.
