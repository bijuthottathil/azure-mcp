import assert from "node:assert/strict";
import { mkdtemp, writeFile } from "node:fs/promises";
import { createServer, request } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, beforeEach, test } from "node:test";
import { createApp } from "../server.js";

const KEY = "secret-key-of-the-agents";
let agents, web, port, status;
let received = [];
const listen = (server) => new Promise((done) => server.listen(0, "127.0.0.1", () => done(server.address().port)));

// node:http and not fetch, because fetch doesn't let a test choose the Host header.
const call = (path, { method = "GET", headers = {}, body } = {}) =>
  new Promise((done, fail) => {
    const sent = request({ port, path, method, headers: { Host: "localhost:8400", ...headers } }, (reply) => {
      let text = "";
      reply.on("data", (part) => (text += part)).on("end", () => done({ status: reply.statusCode, text, headers: reply.headers }));
    });
    sent.on("error", fail).end(body);
  });
const ask = (value, headers = {}) =>
  call("/api/ask", { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(value) });

before(async () => {
  agents = createServer(async (request, response) => {
    let body = "";
    for await (const part of request) body += part;
    received.push({ path: request.url, key: request.headers["x-api-key"], body: body && JSON.parse(body) });
    response.writeHead(status, { "Content-Type": "application/json" }).end(JSON.stringify({ answer: "ok", detail: KEY.slice(0, 3) }));
  });
  const dist = await mkdtemp(join(tmpdir(), "web-"));
  await writeFile(join(dist, "index.html"), "<p>page</p>");
  web = createApp({ agentsUrl: `http://127.0.0.1:${await listen(agents)}`, apiKey: KEY, pageUrl: "http://localhost:8400", dist: dist + "/" });
  port = await listen(web);
});
beforeEach(() => ((received = []), (status = 200)));
after(() => (web.close(), agents.close()));

test("passes on the question with exactly the selected agents, and the key", async () => {
  assert.equal((await ask({ question: "Who is on call?", agents: ["hr"], extra: 1 })).status, 200);
  assert.deepEqual(received, [{ path: "/ask", key: KEY, body: { question: "Who is on call?", agents: ["hr"] } }]);
});

test("never asks when no agent is selected", async () => {
  for (const agents of [[], undefined, null, "hr"]) assert.equal((await ask({ question: "Who is on call?", agents })).status, 400);
  assert.equal(received.length, 0);
});

test("refuses other websites, unknown hosts and other content types", async () => {
  const good = { question: "Who is on call?", agents: ["hr"] };
  assert.equal((await ask(good, { Origin: "https://evil.example" })).status, 403);
  assert.equal((await ask(good, { Host: "evil.example" })).status, 403);
  assert.equal((await ask(good, { "Content-Type": "text/plain" })).status, 415);
  assert.equal(received.length, 0);
  assert.equal((await ask(good, { Origin: "http://localhost:8400" })).status, 200);
});

test("the browser never gets the key or the agents' error text", async () => {
  status = 500;
  const reply = await ask({ question: "Who is on call?", agents: ["hr"] });
  assert.equal(reply.status, 502);
  assert.ok(!reply.text.includes("detail") && !reply.text.includes(KEY));
});

test("serves the page, and nothing outside its folder", async () => {
  const page = await call("/");
  assert.equal(page.text, "<p>page</p>");
  assert.match(page.headers["content-security-policy"], /default-src 'none'/);
  for (const path of ["/..%2f..%2fpackage.json", "/..%2fserver.js", "/%zz", "/api/other"]) assert.ok((await call(path)).status >= 400, path);
});

test("refuses a body that is too large", async () => {
  assert.equal((await ask({ question: "x".repeat(30_000), agents: ["hr"] })).status, 400);
  assert.equal(received.length, 0);
});
