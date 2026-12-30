# Security review follow-up

The earlier review below describes an older revision. The current code requires verified
Google email addresses or a production password invitation and checks the allowlist again
when reading sessions. See [the web setup guide](../web/README.md#production-password-invitations)
before upgrading existing password accounts.

The web routes cap streamed input, restrict backend forwarding to loopback, reject redirects
and limit account actions. Page scripts use per-request CSP nonces. The API bounds idle
workspaces, separates replay caches by account and avoids recording topics and draft text in
routine logs. The editorial pipeline refuses output when its release gate fails.

Run the offline Python suite with `python -m pytest`. Run the web checks in `web/`, including
`npm run build` followed by `npm run test:production`. The production test uses a temporary
loopback server and synthetic settings. It checks HTTP responses and inline script nonces.
It does not complete Google OAuth, exercise MongoDB or render pages in a browser.

Operators still need to protect saved files and secrets, set their own retention policy,
and provide shared limits for multi-instance deployments. Keep development servers private.

## Historical security audit, 2026-12-19

Scope: the whole repository (Python backend, JSON API, Next.js app). Meridian has its own agent
pipeline; it does **not** use LangGraph. No source was changed during the audit phase.

## Method
Static: bandit, ruff `S` rules, mypy, `tsc`, `next lint`. Dependencies: pip-audit, npm audit.
Secrets: pattern scan of the working tree and the whole git history. Manual review of the fetch
gateway and SSRF policy, every prompt template and what is placed in it, the API and proxy, auth,
file writes, SQL, templating. Dynamic: a local instance attacked with a canary server, forged
session cookies, encoded loopback addresses, oversized and stalled requests.

## Findings

| # | Severity | Where | Problem and evidence | Status |
|---|---|---|---|---|
| 1 | Medium | `web/next.config.mjs` | No Content-Security-Policy or HSTS header (response headers listed only 4 headers). | Fixed: CSP + HSTS; verified headers over HTTP. Not run in a real browser. |
| 2 | Medium | `web/src/lib/auth.ts` | With no allowlist set, any Google account was accepted (test cookie for an unlisted email got 200). | Fixed: closed in production; open only under `npm run dev`. Test + live check (401). |
| 3 | Low | `cli/api.py` | A client that stalls mid-request held a thread: connection still open after 8 s. | Fixed: 30 s socket timeout; live: cut after 30 s. |
| 4 | Low | `cli/web.py` `discover` | A 100,000-character topic was accepted (HTTP 202) and sent on. | Fixed: 200-character cap; live and unit test. |
| 5 | Low | `web/.../api/backend` | A 6 MB body was buffered, then answered with a misleading 502. | Fixed: early 413; live check; unit test. |
| 6 | Low | `agents/a18_pitcher/schemas.py` | Custom outlet email accepted `?bcc=` and CRLF (mailto parameter injection); `javascript:` accepted as a link. | Fixed: strict email pattern, http(s)-only links; 20+ unit cases. |
| 7 | Low | `web/package.json` | Next.js bundled PostCSS 8.4.31 (npm audit: 1 high, 1 moderate, build-time). | Fixed: override to 8.5.35; `npm audit` reports 0. |

False positives: bandit/ruff S105 (`robots_token` is a user-agent name), S311 (retry jitter).

## Checked and not vulnerable
- SSRF: 11 attempts through the fact-check endpoint (127.0.0.1, localhost, `[::1]`, `2130706433`, `0x7f.1`, `127.1`, IPv4-mapped IPv6, credentials in URL, 169.254.169.254, `file:`, `gopher:`): all refused, 0 hits on the canary. The gateway resolves once, validates every answer, connects to that address, follows redirects by hand, caps bytes including after decompression.
- Authentication: signed-out, forged-secret, garbage and unlisted-account cookies are all refused; the Python API refuses a missing or wrong key (constant-time compare) before reading a body.
- Authorization and isolation: one studio per account; a second account saw an empty state; ids are looked up only in the caller's own session.
- CSRF: cross-site POST refused (403); session cookie is SameSite=Lax.
- Injection: all SQL is parameterized; no eval, exec, pickle or subprocess; Jinja runs sandboxed; fact-check values are bound to flags, so they cannot become options.
- Secrets: none in the tree or git history; `.env`, `.env.local` are git-ignored; provider keys go only in headers and are redacted from errors.
- Agents: every agent that reads raw web text is quarantined and has no tools; privileged agents receive claim text through `data_text()`; model output is schema-checked, quotes are verified against the stored page, and citations are re-verified. There is no agent-to-agent free text channel and no graph, so no recursion; calls, tokens, depth and wall-clock time are capped by the budget governor.

## Remaining risks
- Indirect prompt injection into a quarantined model is limited by design but cannot be tested without a live model.
- No per-account rate limit, and each account's saved files and in-memory session are never cleaned up.
- The `.env` loader reads the current folder's `.env`; do not start the app from an untrusted folder.
- The CSP has not been exercised in a browser.
- Real Google sign-in was not exercised (it needs your keys).
