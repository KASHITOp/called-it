// Full-page screenshots of every page at a real mobile viewport (390px, mobile emulation) and a
// desktop viewport (1440px), via Chrome DevTools. Usage: node screenshots.mjs <site-dir> <out-dir>
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { extname, join, normalize, sep } from "node:path";

const [siteDir, outDir] = process.argv.slice(2);
mkdirSync(outDir, { recursive: true });
const chromePath = [process.env.CHROME_BIN, "C:/Program Files/Google/Chrome/Application/chrome.exe", "/usr/bin/google-chrome"].filter(Boolean).find(existsSync);
const MIME = { ".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml", ".json": "application/json" };
const root = normalize(siteDir);
const server = createServer((req, res) => {
  const rel = decodeURIComponent(new URL(req.url, "http://x").pathname).replace(/^\/+/, "") || "index.html";
  const file = normalize(join(root, rel));
  if (!file.startsWith(root + sep) || !existsSync(file)) { res.writeHead(404).end(); return; }
  res.writeHead(200, { "content-type": MIME[extname(file)] || "application/octet-stream" });
  res.end(readFileSync(file));
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${server.address().port}`;
const profile = mkdtempSync(join(tmpdir(), "shots-"));
const chrome = spawn(chromePath, ["--headless=new", "--disable-gpu", "--no-sandbox", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--hide-scrollbars", "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
const wsUrl = await new Promise((resolve) => { let b = ""; chrome.stderr.on("data", (d) => { b += d; const m = b.match(/listening on (ws:\/\/\S+)/); if (m) resolve(m[1]); }); });
const ws = new WebSocket(wsUrl);
await new Promise((r) => (ws.onopen = r));
let id = 1; const pend = new Map(); const ls = [];
ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id && pend.has(m.id)) { pend.get(m.id)(m.result ?? m.error); pend.delete(m.id); } else ls.forEach((l) => l(m)); };
const send = (method, params = {}, sessionId) => new Promise((r) => { const i = id++; pend.set(i, r); ws.send(JSON.stringify({ id: i, method, params, sessionId })); });
const { targetId } = await send("Target.createTarget", { url: "about:blank" });
const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
await send("Page.enable", {}, sessionId);
const names = readdirSync(siteDir).filter((f) => f.endsWith(".html"));
for (const [tag, width, mobile] of [["mobile", 390, true], ["desktop", 1440, false]]) {
  await send("Emulation.setDeviceMetricsOverride", { width, height: 900, deviceScaleFactor: mobile ? 2 : 1, mobile }, sessionId);
  for (const name of names) {
    const loaded = new Promise((r) => { const l = (m) => { if (m.method === "Page.loadEventFired") { ls.splice(ls.indexOf(l), 1); r(); } }; ls.push(l); });
    await send("Page.navigate", { url: `${base}/${name}` }, sessionId);
    await loaded;
    await new Promise((r) => setTimeout(r, 300));
    const { result } = await send("Runtime.evaluate", { expression: "Math.max(document.documentElement.scrollHeight, document.body.scrollHeight)", returnByValue: true }, sessionId);
    const height = Math.min(result.value, 12000);
    const shot = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true, clip: { x: 0, y: 0, width, height, scale: 1 } }, sessionId);
    const stem = name.replace(".html", "");
    writeFileSync(join(outDir, `${stem}-${tag}.png`), Buffer.from(shot.data, "base64"));
    console.log(`${stem}-${tag}.png ${width}x${height}`);
  }
}
chrome.kill(); server.close();
setTimeout(() => { try { rmSync(profile, { recursive: true, force: true }); } catch {} process.exit(0); }, 500);
