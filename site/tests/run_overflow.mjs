// Render every page of a built site at phone widths in a real (headless) Chrome and report any
// page whose document is wider than the viewport. Usage: node run_overflow.mjs <site-dir> [widths]
// Exit 0 = no overflow, 1 = overflow found, 2 = no browser available, 3 = harness error.
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { extname, join, normalize, sep } from "node:path";

const siteDir = process.argv[2];
const widths = (process.argv[3] || "360,390").split(",").map(Number);
if (!siteDir || !existsSync(siteDir)) {
  console.error("usage: run_overflow.mjs <site-dir> [360,390]");
  process.exit(3);
}

function findChrome() {
  const candidates = [
    process.env.CHROME_BIN,
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ].filter(Boolean);
  return candidates.find((c) => existsSync(c));
}

const chromePath = findChrome();
if (!chromePath) {
  console.error("no Chrome found (set CHROME_BIN)");
  process.exit(2);
}

const MIME = { ".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml", ".json": "application/json" };
const root = normalize(siteDir);
const server = createServer((req, res) => {
  const rel = decodeURIComponent(new URL(req.url, "http://x").pathname).replace(/^\/+/, "") || "index.html";
  const file = normalize(join(root, rel));
  if (!file.startsWith(root + sep) && file !== root) { res.writeHead(403).end(); return; }
  if (!existsSync(file)) { res.writeHead(404).end(); return; }
  res.writeHead(200, { "content-type": MIME[extname(file)] || "application/octet-stream" });
  res.end(readFileSync(file));
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${server.address().port}`;

// A busy CI runner sometimes needs longer than 20 s to start Chrome, or drops the first start.
// That once blocked a deploy with nothing wrong in the pages, so wait longer and try three times.
const START_MS = 45000;
const STARTS = 3;
let chrome, profile;

function stopChrome() {
  const [proc, dir] = [chrome, profile];
  try { proc.kill(); } catch {}
  setTimeout(() => { try { rmSync(dir, { recursive: true, force: true }); } catch {} }, 500).unref();
}

function cleanup() {
  stopChrome();
  server.close();
}

function startChrome() {
  profile = mkdtempSync(join(tmpdir(), "overflow-"));
  chrome = spawn(chromePath, [
    "--headless=new", "--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage",
    "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run",
    "--hide-scrollbars", "about:blank",
  ], { stdio: ["ignore", "ignore", "pipe"] });
  return new Promise((resolve, reject) => {
    let buf = "";
    const t = setTimeout(() => reject(new Error("Chrome did not start")), START_MS);
    const fail = (why) => { clearTimeout(t); reject(new Error(why)); };
    chrome.stderr.on("data", (d) => {
      buf += d;
      const m = buf.match(/DevTools listening on (ws:\/\/\S+)/);
      if (m) { clearTimeout(t); resolve(m[1]); }
    });
    chrome.on("error", (e) => fail(String(e)));
    chrome.on("exit", () => fail("Chrome exited early"));
  });
}

let wsUrl;
for (let attempt = 1; !wsUrl; attempt++) {
  try {
    wsUrl = await startChrome();
  } catch (e) {
    console.error(`start ${attempt} of ${STARTS}: ${e.message}`);
    stopChrome();
    if (attempt === STARTS) { server.close(); process.exit(3); }
  }
}

// Minimal CDP client over the browser websocket.
const ws = new WebSocket(wsUrl);
await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
let nextId = 1;
const pending = new Map();
const listeners = [];
ws.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    msg.error ? reject(new Error(msg.error.message)) : resolve(msg.result);
  } else if (msg.method) listeners.forEach((l) => l(msg));
};
const send = (method, params = {}, sessionId) =>
  new Promise((resolve, reject) => {
    const id = nextId++;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
  });

// Mobile emulation grows the layout viewport to fit overflowing content, so compare against the
// width we asked for, never window.innerWidth.
const measure = (vw) => `(() => {
  const vw = ${vw};
  const doc = document.documentElement;
  const offenders = [];
  for (const el of document.querySelectorAll("body *")) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    if (r.right > vw + 0.5) {
      // an element inside a scroll container that scrolls on its own is fine
      let p = el.parentElement, clipped = false;
      while (p && p !== document.body) {
        const ox = getComputedStyle(p).overflowX;
        if ((ox === "auto" || ox === "scroll" || ox === "hidden") && p.getBoundingClientRect().right <= vw + 0.5) { clipped = true; break; }
        p = p.parentElement;
      }
      if (!clipped) offenders.push(el.tagName.toLowerCase() + (el.className ? "." + String(el.className).split(" ")[0] : "") + " right=" + Math.round(r.right));
    }
  }
  return { vw, scrollWidth: doc.scrollWidth, bodyScrollWidth: document.body.scrollWidth, offenders: offenders.slice(0, 8) };
})()`;

const pages = readdirSync(siteDir).filter((f) => f.endsWith(".html")).sort();
const { targetId } = await send("Target.createTarget", { url: "about:blank" });
const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
await send("Page.enable", {}, sessionId);

let failed = 0;
for (const width of widths) {
  await send("Emulation.setDeviceMetricsOverride", { width, height: 800, deviceScaleFactor: 1, mobile: true }, sessionId);
  for (const page of pages) {
    const loaded = new Promise((resolve) => {
      const l = (m) => { if (m.method === "Page.loadEventFired" && m.sessionId === sessionId) { listeners.splice(listeners.indexOf(l), 1); resolve(); } };
      listeners.push(l);
    });
    await send("Page.navigate", { url: `${base}/${page}` }, sessionId);
    await loaded;
    await new Promise((r) => setTimeout(r, 150));
    const { result } = await send("Runtime.evaluate", { expression: measure(width), returnByValue: true }, sessionId);
    const m = result.value;
    const wide = Math.max(m.scrollWidth, m.bodyScrollWidth) > m.vw;
    const line = `${wide ? "OVERFLOW" : "ok"} ${page} @${width}px: viewport ${m.vw}, scrollWidth ${m.scrollWidth}` + (m.offenders.length ? ` offenders: ${m.offenders.join(", ")}` : "");
    console.log(line);
    if (wide) failed++;
  }
}
cleanup();
process.exit(failed ? 1 : 0);
