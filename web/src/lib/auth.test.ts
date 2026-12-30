import assert from "node:assert/strict";
import { test } from "node:test";
import { comparePassword, hashPassword } from "./password.ts";
import { clientIp, rateLimit } from "./rateLimit.ts";
import {
  normalizeEmail,
  passwordStrength,
  validateEmail,
  validatePassword,
  validateSignup,
  validateUsername,
} from "./validation.ts";

test("emails are trimmed and lower-cased before they are compared or stored", () => {
  assert.equal(normalizeEmail("  Aditya@Example.COM "), "aditya@example.com");
  assert.equal(normalizeEmail(undefined), "");
  assert.equal(validateEmail("a@b.co"), null);
  assert.notEqual(validateEmail("not-an-email"), null);
  assert.notEqual(validateEmail("a b@c.com"), null);
  assert.notEqual(validateEmail("a\u0000@b.com"), null);
  assert.notEqual(validateEmail("a@b.com\r\n"), null);
  assert.notEqual(validateEmail(""), null);
});

test("usernames: length and characters", () => {
  assert.equal(validateUsername("Aditya D."), null);
  assert.equal(validateUsername("आदित्य"), null);
  assert.notEqual(validateUsername("a"), null);
  assert.notEqual(validateUsername("x".repeat(41)), null);
  assert.notEqual(validateUsername("<script>"), null);
});

test("passwords: at least 8 characters and at most 72 bytes", () => {
  assert.equal(validatePassword("correct horse"), null);
  assert.notEqual(validatePassword("short"), null);
  assert.notEqual(validatePassword("        "), null);
  assert.notEqual(validatePassword("a".repeat(73)), null);
  assert.notEqual(validatePassword("é".repeat(40)), null); // 80 bytes
});

test("strength meter only goes up with length and variety", () => {
  assert.equal(passwordStrength(""), 0);
  assert.equal(passwordStrength("abc"), 1);
  assert.ok(passwordStrength("Tr0ub4dor&3-long-enough") >= passwordStrength("abcdefgh"));
  assert.equal(passwordStrength("Tr0ub4dor&3-long-enough"), 4);
});

test("signup input is normalised and every bad field is reported", () => {
  const good = validateSignup({ username: "  Ada   L ", email: " ADA@X.ORG ", password: "analytical-engine" });
  assert.deepEqual(good.ok && good.value, { username: "Ada L", email: "ada@x.org", password: "analytical-engine" });
  const bad = validateSignup({ username: "", email: "nope", password: "1" });
  assert.equal(bad.ok, false);
  assert.deepEqual(!bad.ok && Object.keys(bad.errors).sort(), ["email", "password", "username"]);
});

test("a stored password is a bcrypt hash, never the plain text", async () => {
  const hash = await hashPassword("analytical-engine");
  assert.match(hash, /^\$2[aby]\$12\$/);
  assert.ok(!hash.includes("analytical-engine"));
  assert.equal(await comparePassword("analytical-engine", hash), true);
  assert.equal(await comparePassword("wrong password", hash), false);
  assert.notEqual(hash, await hashPassword("analytical-engine")); // salted
});

test("rate limiter blocks after the limit and recovers after the window", () => {
  const t = 1_000_000;
  for (let i = 0; i < 3; i++) assert.equal(rateLimit("k1", 3, 60_000, t).ok, true);
  const blocked = rateLimit("k1", 3, 60_000, t + 1000);
  assert.equal(blocked.ok, false);
  assert.ok(blocked.retryAfterSeconds > 0);
  assert.equal(rateLimit("k1", 3, 60_000, t + 61_000).ok, true);
  assert.equal(rateLimit("k2", 3, 60_000, t).ok, true); // other keys are separate
});

test("client headers require an explicitly trusted proxy and a valid address", () => {
  const headers = new Headers({ "x-forwarded-for": "203.0.113.9, 10.0.0.1", "x-real-ip": "198.51.100.4" });
  assert.equal(clientIp(headers, false), "unknown");
  assert.equal(clientIp(headers, true), "198.51.100.4");
  assert.equal(clientIp({ "x-real-ip": "invalid" }, true), "unknown");
  assert.equal(clientIp(undefined), "unknown");
});
