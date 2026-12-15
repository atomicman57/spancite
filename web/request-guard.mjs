import { isIP } from "node:net";

// Bound memory while allowing new clients after idle expiration or LRU eviction.
export function clientLimiter({ capacity = 20, rate = 0.5, maxClients = 4096,
  idleSeconds = 300, clock = () => performance.now() / 1000 } = {}) {
  const clients = new Map();
  return (ip) => {
    const now = clock();
    for (const [host, bucket] of clients) {
      if (now - bucket.last < idleSeconds) break;
      clients.delete(host);
    }
    let bucket = clients.get(ip);
    if (!bucket) {
      if (clients.size >= maxClients) clients.delete(clients.keys().next().value);
      bucket = { tokens: capacity, last: now };
    }
    clients.delete(ip);
    clients.set(ip, bucket);
    bucket.tokens = Math.min(capacity, bucket.tokens + Math.max(0, now - bucket.last) * rate);
    bucket.last = now;
    if (bucket.tokens < 1) return false;
    bucket.tokens -= 1;
    return true;
  };
}

// URL serializes equivalent IPv6 spellings to one bucket. Interface zone IDs
// identify a local interface, not a distinct client address.
function normalizeAddress(value) {
  if (isIP(value) !== 6) return value;
  return new URL(`http://[${value.split("%", 1)[0]}]/`).hostname.slice(1, -1);
}

// Behind one trusted proxy, only the hop it appended (the last entry) is not
// client-controlled. Node joins repeated X-Forwarded-For fields with ", ".
export function clientAddress(req, trustForwardedFor = false) {
  const header = req.headers["x-forwarded-for"];
  const last = typeof header === "string" ? header.slice(header.lastIndexOf(",") + 1).trim() : "";
  return normalizeAddress(trustForwardedFor && isIP(last) ? last : req.socket.remoteAddress || "unknown");
}
