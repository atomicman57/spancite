import http from "node:http";
import { clientLimiter, clientAddress } from "./request-guard.mjs";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.dirname(fileURLToPath(import.meta.url));
const host = process.env.HOST || "127.0.0.1";
const port = Number(process.env.PORT || "8080");
const maxBody = 4096;
const maxUrl = 2048;
const burst = 20;
const rate = 0.5;
const globalBurst = 60;
const globalRate = 5;
const maxClients = 4096;

const files = new Map([
  ["/", ["index.html", "text/html; charset=utf-8"]],
  ["/index.html", ["index.html", "text/html; charset=utf-8"]],
  ["/demo.json", ["demo.json", "application/json"]],
  ["/api/demo", ["demo.json", "application/json"]],
]);

const headers = {
  "x-content-type-options": "nosniff",
  "referrer-policy": "no-referrer",
  "content-security-policy":
    "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
  "cache-control": "public, max-age=60",
};

function limiter(capacity, refill) {
  return { tokens: capacity, capacity, refill, last: performance.now() / 1000 };
}

function allow(bucket) {
  const now = performance.now() / 1000;
  bucket.tokens = Math.min(bucket.capacity, bucket.tokens + (now - bucket.last) * bucket.refill);
  bucket.last = now;
  if (bucket.tokens < 1) return false;
  bucket.tokens -= 1;
  return true;
}

const shared = limiter(globalBurst, globalRate);
const allowClient = clientLimiter({ capacity: burst, rate, maxClients });
const trustForwardedFor = process.env.SPANCITE_DEMO_TRUST_FORWARDED_FOR === "1";

function send(res, status, body, type, method) {
  const payload = Buffer.from(body);
  res.writeHead(status, {
    ...headers,
    "content-type": type,
    "content-length": String(payload.length),
  });
  res.end(method === "HEAD" ? undefined : payload);
}

function sendJson(res, status, body, method) {
  send(res, status, body, "application/json", method);
}

async function onRequest(req, res) {
  const method = req.method || "GET";
  const url = req.url || "/";
  if (url.length > maxUrl || url.includes("..") || url.includes("\\") || url.includes("%")) {
    sendJson(res, 414, '{"error":"uri_too_long"}\n', method);
    return;
  }
  if (req.headers["transfer-encoding"]) {
    sendJson(res, 413, '{"error":"body exceeds cap"}\n', method);
    req.destroy();
    return;
  }
  const declared = Number(req.headers["content-length"] || 0);
  if (!Number.isFinite(declared) || declared < 0 || declared > maxBody) {
    sendJson(res, 413, '{"error":"body exceeds cap"}\n', method);
    req.destroy();
    return;
  }
  let received = 0;
  req.on("data", (chunk) => {
    received += chunk.length;
    if (received > maxBody) req.destroy();
  });
  const ip = clientAddress(req, trustForwardedFor);
  if (!allow(shared) || !allowClient(ip)) {
    sendJson(res, 429, '{"error":"rate_limited"}\n', method);
    return;
  }
  if (method !== "GET" && method !== "HEAD") {
    sendJson(res, 405, '{"error":"method_not_allowed"}\n', method);
    return;
  }
  const pathname = url.split("?", 1)[0];
  const query = url.includes("?") ? url.slice(url.indexOf("?") + 1) : "";
  if (query.length > 256) {
    sendJson(res, 414, '{"error":"uri_too_long"}\n', method);
    return;
  }
  if (pathname === "/healthz") {
    sendJson(res, 200, '{"status":"ok"}\n', method);
    return;
  }
  if (pathname === "/readyz") {
    try {
      await readFile(path.join(root, "demo.json"));
    } catch {
      sendJson(res, 503, '{"error":"not_ready"}\n', method);
      return;
    }
    sendJson(res, 200, '{"status":"ready"}\n', method);
    return;
  }
  const selected = files.get(pathname);
  if (!selected) {
    sendJson(res, 404, '{"error":"not_found"}\n', method);
    return;
  }
  try {
    const body = await readFile(path.join(root, selected[0]));
    send(res, 200, body, selected[1], method);
  } catch {
    sendJson(res, 500, '{"error":"demo_unavailable"}\n', method);
  }
}

export const server = http.createServer({ maxHeaderSize: 8192 }, (req, res) => {
  onRequest(req, res).catch(() => {
    if (!res.headersSent) sendJson(res, 500, '{"error":"internal"}\n', req.method);
    else res.destroy();
  });
});
server.requestTimeout = 5000;
server.headersTimeout = 2000;
server.maxHeadersCount = 50;
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) server.listen(port, host, () => {
  console.log(`listening on http://${host}:${port}`);
});
