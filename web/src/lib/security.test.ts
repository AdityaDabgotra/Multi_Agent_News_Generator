import assert from "node:assert/strict";
import { test } from "node:test";
import { isAllowed, missingProductionAllowlist } from "./allowlist.ts";
import { bodyTooLarge, MAX_BODY_BYTES, readJsonBody, sameOrigin } from "./limits.ts";
import { createInvitation, validInvitation } from "./invitation.ts";

test("invitations expire and are bound to a specific address and server", () => {
  const key = "k".repeat(32);
  const email = "a@example.org";
  const now = 1800000000000;
  const code = createInvitation(key, email, now);
  assert.equal(validInvitation(key, email, code, now), true);
  assert.equal(validInvitation(key, email, code, now + 86_400_000), false);
  assert.equal(validInvitation(key, "b@example.org", code, now), false);
  assert.equal(validInvitation("x".repeat(32), email, code, now), false);
  assert.equal(validInvitation(key, email, undefined, now), false);
  assert.equal(validInvitation(undefined, email, code, now), false);
});

test("body limits count UTF-8 bytes without relying on Content-Length", async () => {
  const body = JSON.stringify({ text: "é" });
  const req = () => new Request("https://example.org", {
    method: "POST", body, headers: { "Content-Type": "application/json" },
  });
  assert.equal((await readJsonBody(req(), body.length)).status, 413);
  assert.equal((await readJsonBody(req(), body.length + 1)).status, 200);
  assert.equal((await readJsonBody(new Request("https://example.org", { method: "POST", body }))).status, 415);
  assert.equal(sameOrigin(new Request("https://example.org", { headers: { "sec-fetch-site": "cross-site" } })), false);
});

test("a streamed request stops at the byte cap, even midway through a JSON value", async () => {
  let cancelled = false;
  const stream = new ReadableStream({
    pull(controller) { controller.enqueue(new TextEncoder().encode("1234")); },
    cancel() { cancelled = true; },
  });
  const init = {
    method: "POST", body: stream, duplex: "half", headers: { "Content-Type": "application/json" },
  };
  const request = new Request("https://example.org", init);
  assert.equal((await readJsonBody(request, 6)).status, 413);
  assert.equal(cancelled, true);
});

test("with a list set, only listed emails or the domain get in", () => {
  const env = { ALLOWED_EMAILS: "Boss@Example.com, b@x.org", ALLOWED_DOMAIN: "@school.edu" };
  assert.equal(isAllowed("boss@example.com", env), true);
  assert.equal(isAllowed("kid@school.edu", env), true);
  assert.equal(isAllowed("kid@evilschool.edu", env), false);
  assert.equal(isAllowed("someone@gmail.com", env), false);
  assert.equal(isAllowed(null, env), false);
});

test("with no list, development is open but production is closed", () => {
  assert.equal(isAllowed("a@b.com", { NODE_ENV: "development" }), true);
  assert.equal(isAllowed("a@b.com", {}), true);
  assert.equal(isAllowed("a@b.com", { NODE_ENV: "production" }), false);
  assert.equal(isAllowed("a@b.com", { NODE_ENV: "production", ALLOWED_EMAILS: "a@b.com" }), true);
});

test("production setup errors are distinct from an individual account denial", () => {
  const empty = { NODE_ENV: "production", ALLOWED_EMAILS: " , ", ALLOWED_DOMAIN: " " };
  assert.equal(missingProductionAllowlist(empty), true);
  assert.equal(missingProductionAllowlist({ ...empty, NODE_ENV: "development" }), false);
  const configured = { ...empty, ALLOWED_DOMAIN: "example.org" };
  assert.equal(missingProductionAllowlist(configured), false);
  assert.equal(isAllowed("reader@example.com", configured), false);
  assert.equal(isAllowed("reader@example.org", configured), true);
  assert.equal(missingProductionAllowlist({ ...empty, ALLOWED_EMAILS: "reader@example.org" }), false);
});

test("oversized or nonsense Content-Length is refused", () => {
  assert.equal(bodyTooLarge(String(MAX_BODY_BYTES)), false);
  assert.equal(bodyTooLarge(String(MAX_BODY_BYTES + 1)), true);
  assert.equal(bodyTooLarge("-5"), true);
  assert.equal(bodyTooLarge("abc"), true);
  assert.equal(bodyTooLarge(null), false);
});
