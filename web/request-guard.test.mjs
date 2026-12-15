import { test } from "node:test";
import assert from "node:assert/strict";
import { clientLimiter, clientAddress } from "./request-guard.mjs";

test("idle and LRU eviction admits new clients within bounded capacity", () => {
  let now = 0;
  const allow = clientLimiter({ capacity: 1, rate: 0, maxClients: 2, clock: () => now });
  assert.equal(allow("a"), true);
  assert.equal(allow("b"), true);
  assert.equal(allow("a"), false);
  assert.equal(allow("c"), true);
  assert.equal(allow("a"), false); // a was recently touched; b was evicted
  assert.equal(allow("b"), true);
  now = 301;
  assert.equal(allow("a"), true);
});
test("bucket refills and ignores forwarded addresses unless explicitly trusted", () => {
  let now = 0;
  const allow = clientLimiter({ capacity: 1, rate: 1, clock: () => now });
  assert.equal(allow("a"), true);
  assert.equal(allow("a"), false);
  now = 1;
  assert.equal(allow("a"), true);
  const req = { headers: { "x-forwarded-for": "198.51.100.1, 192.0.2.1" }, socket: { remoteAddress: "127.0.0.1" } };
  assert.equal(clientAddress(req), "127.0.0.1");
  assert.equal(clientAddress(req, true), "192.0.2.1");
  // Prepended entries cannot change the bucket; a bad last hop falls back to the peer.
  req.headers["x-forwarded-for"] = "203.0.113.5, 198.51.100.1, 192.0.2.1";
  assert.equal(clientAddress(req, true), "192.0.2.1");
  req.headers["x-forwarded-for"] = "192.0.2.1, bad";
  assert.equal(clientAddress(req, true), "127.0.0.1");
  req.headers["x-forwarded-for"] = "invalid";
  assert.equal(clientAddress(req, true), "127.0.0.1");
  assert.equal(clientAddress({ headers: {}, socket: {} }), "unknown");
});

test("equivalent IPv6 addresses share one limiter bucket", () => {
  const allow = clientLimiter({ capacity: 1, rate: 0 });
  const address = (ip, forwarded = false) => clientAddress({
    headers: { "x-forwarded-for": ip }, socket: { remoteAddress: ip },
  }, forwarded);
  assert.equal(address("0:0:0:0:0:0:0:1"), "::1");
  assert.equal(address("0::1", true), "::1");
  assert.equal(allow(address("::1")), true);
  assert.equal(allow(address("0::1", true)), false);
  assert.equal(address("2001:0DB8:0000:0:0:0:0:1"), "2001:db8::1");
  assert.equal(address("fe80:0:0:0:0:0:0:1%en0"), "fe80::1");
});
