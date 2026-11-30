import { strict as assert } from "node:assert";
import { createServer, request } from "node:http";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { test } from "node:test";
import { WorkbenchServer } from "../dist/server.js";

async function fixture(t) {
  const root = await mkdtemp(join(tmpdir(), "flux-http-"));
  const renderer = join(root, "renderer");
  await mkdir(renderer);
  await writeFile(join(renderer, "index.html"), "<!doctype html><title>Flux test workbench</title>");
  await writeFile(join(root, "outside.txt"), "private data");
  await writeFile(join(root, "chrome.js"), "/* shared window chrome */");
  await writeFile(join(root, "chrome.css"), "flux-window-bar { height: 40px }");
  const api = createServer((req, res) => {
    if (req.url === "/api/stream") {
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      res.write("data: first\n\n");
      setTimeout(() => res.end("data: second\n\n"), 150);
      return;
    }
    res.setHeader("Content-Type", "application/json");
    res.end(JSON.stringify({ host: req.headers.host, origin: req.headers.origin, path: req.url }));
  });
  api.on("upgrade", (req, socket, head) => {
    socket.write("HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n");
    if (head.length) socket.write(head);
    socket.on("data", (chunk) => socket.write(chunk));
  });
  const apiSockets = new Set();
  api.on("connection", (socket) => { apiSockets.add(socket); socket.once("close", () => apiSockets.delete(socket)); });
  await new Promise((resolve) => api.listen(0, "127.0.0.1", resolve));
  const codes = [];
  const server = new WorkbenchServer({ rendererDir: renderer, resourcesDir: root, backendOrigin: `http://127.0.0.1:${api.address().port}`, onLogin: (code) => codes.push(code) });
  await server.start();
  t.after(async () => {
    await server.close();
    for (const socket of apiSockets) socket.destroy();
    await new Promise((resolve) => api.close(resolve));
    await rm(root, { recursive: true, force: true });
  });
  return { server, codes, headers: { Cookie: `${server.cookie.name}=${server.cookie.value}` } };
}

test("workbench requires its session cookie and a same-origin request", async (t) => {
  const { server, headers } = await fixture(t);
  assert.equal((await fetch(server.origin)).status, 403);
  assert.equal((await fetch(server.origin, { headers: { Cookie: "flux_desktop_session=wrong" } })).status, 403);
  assert.equal((await fetch(server.origin, { headers: { Cookie: `flux_desktop_session=${"z".repeat(64)}` } })).status, 403);
  assert.equal((await fetch(server.origin, { headers: { ...headers, Origin: "https://untrusted.example" } })).status, 403);
  const response = await fetch(`${server.origin}/solo`, { headers });
  assert.equal(response.status, 200);
  assert.match(await response.text(), /Flux test workbench/);
  assert.match(response.headers.get("content-security-policy"), /frame-ancestors 'none'/);
  assert.equal((await fetch(server.origin, { headers })).status, 200);
});

test("static server preserves SPA deep links and rejects escaped filesystem paths", async (t) => {
  const { server, headers } = await fixture(t);
  assert.equal((await fetch(`${server.origin}/ide`, { headers })).status, 200);
  assert.equal((await fetch(`${server.origin}/missing.js`, { headers })).status, 404);
  assert.equal((await fetch(`${server.origin}/%2e%2e%2foutside.txt`, { headers })).status, 404);
  assert.equal((await fetch(`${server.origin}/%5c..%5coutside.txt`, { headers })).status, 404);
});

test("shared window chrome requires the desktop session and serves correct types", async (t) => {
  const { server, headers } = await fixture(t);
  for (const [file, type] of [["chrome.js", "text/javascript"], ["chrome.css", "text/css"]]) {
    assert.equal((await fetch(`${server.origin}/_desktop/${file}`)).status, 403);
    const response = await fetch(`${server.origin}/_desktop/${file}`, { headers });
    assert.equal(response.status, 200);
    assert.match(response.headers.get("content-type"), new RegExp(type));
    assert.equal(response.headers.get("cache-control"), "no-store");
  }
  assert.equal((await fetch(`${server.origin}/_desktop/../outside.txt`, { headers })).status, 404);
});

test("API forwarding preserves Host/Origin and streams the first SSE event immediately", async (t) => {
  const { server, headers } = await fixture(t);
  const response = await fetch(`${server.origin}/api/v1/health`, { headers: { ...headers, Origin: server.origin } });
  const body = await response.json();
  assert.equal(body.host, new URL(server.origin).host);
  assert.equal(body.origin, server.origin);
  assert.equal(body.path, "/api/v1/health");
  const stream = await fetch(`${server.origin}/api/stream`, { headers });
  assert.equal(stream.headers.get("content-type"), "text/event-stream");
  const reader = stream.body.getReader();
  const first = await reader.read();
  assert.equal(new TextDecoder().decode(first.value), "data: first\n\n");
  const second = await reader.read();
  assert.equal(new TextDecoder().decode(second.value), "data: second\n\n");
});

test("login callback needs matching state, accepts no session cookie, and is single-use", async (t) => {
  const { server, codes } = await fixture(t);
  const callback = server.loginCallback();
  assert.equal((await fetch(`${server.origin}/_desktop/auth/callback?code=valid-code`)).status, 400);
  assert.equal((await fetch(`${callback}&code=valid-code`)).status, 200);
  assert.deepEqual(codes, ["valid-code"]);
  assert.equal((await fetch(`${callback}&code=valid-code`)).status, 400);
});

test("authenticated WebSocket upgrades preserve the first frame and duplex traffic", async (t) => {
  const { server, headers } = await fixture(t);
  await new Promise((resolve, reject) => {
    const req = request(`${server.origin}/api/socket`, { headers: { ...headers, Origin: server.origin, Connection: "Upgrade", Upgrade: "websocket" } });
    req.once("error", reject);
    req.once("upgrade", (_response, socket, head) => {
      let received = head.toString();
      const timer = setTimeout(() => { socket.destroy(); reject(new Error("WebSocket echo timed out")); }, 3000);
      socket.on("data", (chunk) => {
        received += chunk;
        if (received.includes("test-frame")) { clearTimeout(timer); socket.destroy(); resolve(); }
      });
      socket.write("test-frame");
    });
    req.end();
  });
});
