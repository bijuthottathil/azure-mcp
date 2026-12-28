import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { createServer } from "node:http";
import { after, before, beforeEach, test } from "node:test";
import { createApp } from "../server.js";
import { createSignIn } from "../signin.js";

// A stand-in for Microsoft, and one for the agents, which only checks the token that it gets.
let microsoft, agents, web, page, clock, challenge, exchanges, asked, agentsStatus;
const listen = (server, port = 0) => new Promise((done) => server.listen(port, "127.0.0.1", () => done(server.address().port)));
const body = async (request) => {
  let text = "";
  for await (const part of request) text += part;
  return text;
};
const get = (path, cookie = "", more = {}) => fetch(page + path, { redirect: "manual", headers: { cookie }, ...more });
const setCookies = (reply) => reply.headers.getSetCookie();
const pair = (reply, name) => setCookies(reply).find((one) => one.startsWith(`${name}=`))?.split(";")[0];

before(async () => {
  microsoft = createServer(async (request, response) => {
    const form = new URLSearchParams(await body(request));
    exchanges.push(form);
    const good = createHash("sha256").update(form.get("code_verifier")).digest("base64url") === challenge && form.get("code") === "good";
    const idToken = `x.${Buffer.from(JSON.stringify({ name: "Test Person" })).toString("base64url")}.x`;
    response.writeHead(good ? 200 : 400, { "Content-Type": "application/json" });
    response.end(JSON.stringify(good ? { access_token: "the-token", id_token: idToken, expires_in: 3600 } : { error: "invalid_grant" }));
  });
  agents = createServer(async (request, response) => {
    asked.push({ auth: request.headers.authorization, key: request.headers["x-api-key"] });
    response.writeHead(agentsStatus, { "Content-Type": "application/json" }).end("[]");
  });
  const authority = `http://127.0.0.1:${await listen(microsoft)}`;
  const agentsUrl = `http://127.0.0.1:${await listen(agents)}`;
  const spare = createServer();
  const port = await listen(spare);
  await new Promise((done) => spare.close(done));
  page = `http://127.0.0.1:${port}`;
  const signIn = createSignIn({ tenantId: "tenant", clientId: "app", pageUrl: page, authority, now: () => clock });
  web = createApp({ agentsUrl, signIn, apiKey: "must-not-be-used", pageUrl: page });
  await listen(web, port);
});
beforeEach(() => ((clock = 1_000_000), (exchanges = []), (asked = []), (agentsStatus = 200)));
after(() => [microsoft, agents, web].forEach((one) => (one.close(), one.closeAllConnections())));

async function begin() {
  const reply = await get("/auth/login");
  const query = new URL(reply.headers.get("location")).searchParams;
  challenge = query.get("code_challenge");
  return { reply, query, state: query.get("state"), cookie: pair(reply, "twin_login") };
}
async function signedIn() {
  const { state, cookie } = await begin();
  return pair(await get(`/auth/callback?code=good&state=${state}`, cookie), "twin_session");
}

test("signs in, and asks the agents with the person's token and never the key", async () => {
  const { query, reply } = await begin();
  assert.equal(query.get("scope"), "openid profile api://app/ask");
  assert.equal(query.get("redirect_uri"), `${page}/auth/callback`);
  assert.match(setCookies(reply)[0], /HttpOnly; SameSite=Lax/);
  const session = await signedIn();
  assert.deepEqual(await (await get("/api/me", session)).json(), { signIn: true, name: "Test Person" });
  assert.equal((await get("/api/agents", session)).status, 200);
  assert.deepEqual(asked, [{ auth: "Bearer the-token", key: undefined }]);
});

test("without a session, nothing reaches the agents", async () => {
  for (const cookie of ["", "twin_session=guess", "twin_session=__proto__"]) {
    assert.equal((await get("/api/agents", cookie)).status, 401);
    const ask = { method: "POST", headers: { cookie, "Content-Type": "application/json" }, body: '{"question":"Who is on call?","agents":["hr"]}' };
    assert.equal((await fetch(`${page}/api/ask`, ask)).status, 401);
  }
  assert.equal((await (await get("/api/me")).json()).name, null);
  assert.equal(asked.length, 0);
});

test("refuses a sign-in that this browser didn't start, one used twice, and an old one", async () => {
  const one = await begin();
  const other = await begin();
  const refused = async (state, cookie) => {
    const reply = await get(`/auth/callback?code=good&state=${state}`, cookie);
    assert.equal(reply.headers.get("location"), "/?signin=failed");
    assert.equal(pair(reply, "twin_session"), undefined);
  };
  await refused(one.state, "");
  await refused(other.state, one.cookie);
  await refused("made-up", "twin_login=made-up");
  const again = await begin();
  await get(`/auth/callback?code=good&state=${again.state}`, again.cookie);
  await refused(again.state, again.cookie);
  const late = await begin();
  clock += 11 * 60_000;
  await refused(late.state, late.cookie);
  assert.equal(exchanges.length, 1);
});

test("a refusal by Microsoft doesn't sign in", async () => {
  const { state, cookie } = await begin();
  assert.equal(pair(await get(`/auth/callback?error=access_denied&state=${state}`, cookie), "twin_session"), undefined);
  const next = await begin();
  assert.equal(pair(await get(`/auth/callback?code=bad&state=${next.state}`, next.cookie), "twin_session"), undefined);
});

test("a session ends when its token does, on sign-out, and when the agents refuse the token", async () => {
  const old = await signedIn();
  clock += 3_600_000;
  assert.equal((await get("/api/agents", old)).status, 401);
  const session = await signedIn();
  assert.equal((await get("/auth/logout", session)).status, 404); // Not by a link.
  assert.equal((await get("/auth/logout", session, { method: "POST", headers: { cookie: session, origin: "https://evil.example" } })).status, 403);
  assert.equal((await get("/api/agents", session)).status, 200);
  await get("/auth/logout", session, { method: "POST" });
  assert.equal((await get("/api/agents", session)).status, 401);
  const refused = await signedIn();
  agentsStatus = 401;
  assert.equal((await get("/api/agents", refused)).status, 401);
  agentsStatus = 200;
  assert.equal((await get("/api/agents", refused)).status, 401);
});
