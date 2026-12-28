import assert from "node:assert/strict";
import { test } from "node:test";
import { isAllowed, missingProductionAllowlist } from "./allowlist.ts";
import { bodyTooLarge, MAX_BODY_BYTES } from "./limits.ts";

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
