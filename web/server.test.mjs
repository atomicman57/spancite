import { test } from "node:test";
import assert from "node:assert/strict";
import { server } from "./server.mjs";

test("GET and HEAD serve the same offline routes without HEAD bodies", async () => {
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const base = `http://127.0.0.1:${server.address().port}`;
    for (const route of ["/", "/index.html", "/demo.json", "/api/demo", "/healthz", "/readyz", "/missing"]) {
      const get = await fetch(base + route);
      const head = await fetch(base + route, { method: "HEAD" });
      assert.equal(head.status, get.status);
      assert.equal(head.headers.get("content-type"), get.headers.get("content-type"));
      assert.equal(head.headers.get("content-length"), get.headers.get("content-length"));
      assert.equal(await head.text(), "");
      await get.text();
    }
    assert.equal((await fetch(base + "/api/demo", { method: "POST" })).status, 405);
  } finally {
    server.closeAllConnections();
    await new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
  }
});
