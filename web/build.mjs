import { mkdir, readFile, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.dirname(fileURLToPath(import.meta.url));
const dist = path.join(root, "dist");
await mkdir(dist, { recursive: true });

for (const name of ["index.html", "demo.json"]) {
  const source = await readFile(path.join(root, name));
  if (source.includes("<script") || source.includes("javascript:")) {
    console.error(`${name} contains an unexpected script`);
    process.exit(1);
  }
  await writeFile(path.join(dist, name), source);
}

const index = await stat(path.join(dist, "index.html"));
const demoStat = await stat(path.join(dist, "demo.json"));
if (index.size < 200 || demoStat.size < 50 || demoStat.size > 256 * 1024) {
  console.error("demo output is an unexpected size");
  process.exit(1);
}

const demo = JSON.parse(await readFile(path.join(dist, "demo.json"), "utf8"));
if (
  demo.mode !== "offline-demo" ||
  demo.transcript !== "scripted-oracle" ||
  demo.provider !== "replay" ||
  typeof demo.scenario_id !== "string" ||
  !demo.report
) {
  console.error("demo.json is not an offline replay snapshot");
  process.exit(1);
}
