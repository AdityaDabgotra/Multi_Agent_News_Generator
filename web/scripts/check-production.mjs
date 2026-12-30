// Run after next build. Keep the test local and independent of production credentials.
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { once } from "node:events";
import { createServer } from "node:http";

const server = createServer();
server.listen(0, "127.0.0.1");
await once(server, "listening");
const { port } = server.address();
const base = "http://127.0.0.1:" + port;
Object.assign(process.env, {
  NEXT_TELEMETRY_DISABLED: "1",
  NODE_ENV: "production",
  NEXTAUTH_URL: base,
  NEXTAUTH_SECRET: randomBytes(32).toString("hex"),
  MONGODB_URI: "",
  GOOGLE_CLIENT_ID: "",
  GOOGLE_CLIENT_SECRET: "",
  MERIDIAN_API_KEY: "",
  ALLOWED_EMAILS: "demo@example.org",
  ALLOWED_DOMAIN: "",
});

const { default: next } = await import("next");
const app = next({ dev: false, hostname: "127.0.0.1", port });
const get = (path) => fetch(base + path, { redirect: "manual" });
const post = (path, body, origin = base) => fetch(base + path, {
  method: "POST", headers: { "Content-Type": "application/json", Origin: origin },
  body, redirect: "manual",
});

try {
  await app.prepare();
  server.on("request", app.getRequestHandler());
  const nonces = new Set();
  for (const path of ["/", "/login", "/signup"]) {
    const response = await get(path);
    assert.equal(response.status, 200);
    const csp = response.headers.get("content-security-policy");
    const scriptsPolicy = csp?.split(";").find((part) => part.trim().startsWith("script-src"));
    const nonce = scriptsPolicy?.match(/'nonce-([^']+)'/)?.[1];
    assert.ok(nonce && !nonces.has(nonce), "Expected a fresh nonce for " + path);
    assert.doesNotMatch(scriptsPolicy, /'unsafe-(inline|eval)'/);
    nonces.add(nonce);
    const html = await response.text();
    const scripts = [...html.matchAll(/<script([^>]*)>/g)];
    assert.ok(scripts.length > 0);
    for (const [, attrs] of scripts) {
      if (!attrs.includes("src=")) assert.ok(attrs.includes('nonce="' + nonce + '"'), "Missing script nonce");
    }
  }

  assert.equal((await get("/studio")).status, 307);
  assert.equal((await get("/api/backend/state")).status, 401);
  const signup = JSON.stringify({ email: "demo@example.org", username: "Demo", password: "placeholder_123" });
  assert.equal((await post("/api/register", signup)).status, 403);
  assert.equal((await post("/api/register", "{}", "https://other.example")).status, 403);
  assert.equal((await post("/api/register", " ".repeat(4001))).status, 413);
  assert.equal((await post("/api/auth/signin", " ".repeat(16385))).status, 413);

  // Exercise a real form POST through NextAuth without Google or a database.
  const csrf = await get("/api/auth/csrf");
  const { csrfToken } = await csrf.json();
  assert.ok(csrfToken);
  const cookie = csrf.headers.getSetCookie().map((s) => s.split(";")[0]).join("; ");
  const response = await fetch(base + "/api/auth/signout", {
    method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded", Origin: base, cookie },
    body: new URLSearchParams({ csrfToken, json: "true", callbackUrl: base }), redirect: "manual",
  });
  assert.equal(response.status, 200);
  assert.equal(new URL((await response.json()).url).origin, base);
  console.log("Production route checks passed.");
} finally {
  server.closeAllConnections();
  server.close();
  await app.close();
}
