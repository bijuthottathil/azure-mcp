// Serves the web page and passes questions on to the agents, in the name of the person who signed in.
// Without sign-in it uses the agents' key instead. The browser never has either.
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createSignIn } from "./signin.js";

const DIST = fileURLToPath(new URL("./dist/", import.meta.url));
const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
};
const MAX_BODY = 20_000;
const HEADERS = {
  "Content-Security-Policy":
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "no-referrer",
};

/** Give it either signIn, or the apiKey that opens every agent. */
export function createApp({ agentsUrl, apiKey, signIn, pageUrl, dist = DIST, timeout = 180_000 }) {
  const { host: pageHost, origin: pageOrigin } = new URL(pageUrl);
  const send = (response, status, body, type = TYPES[".html"], more = {}) => {
    response.writeHead(status, { ...HEADERS, "Content-Type": type, ...more });
    response.end(body);
  };
  const json = (response, status, value, more = {}) =>
    send(response, status, JSON.stringify(value), "application/json", { "Cache-Control": "no-store", ...more });

  async function readBody(request) {
    const parts = [];
    let size = 0;
    for await (const part of request) {
      size += part.length;
      if (size > MAX_BODY) return null;
      parts.push(part);
    }
    try {
      return JSON.parse(Buffer.concat(parts).toString("utf8"));
    } catch {
      return null;
    }
  }

  async function askAgents(request, response, path, body) {
    const person = signIn?.person(request);
    if (signIn && !person) return json(response, 401, { error: "Please sign in again." });
    const who = person ? { Authorization: `Bearer ${person.token}` } : { "X-API-Key": apiKey };
    let reply;
    try {
      reply = await fetch(agentsUrl + path, {
        method: body ? "POST" : "GET",
        headers: { ...who, "Content-Type": "application/json" },
        body: body && JSON.stringify(body),
        signal: AbortSignal.timeout(timeout),
      });
      if (reply.ok) return json(response, 200, await reply.json());
    } catch (error) {
      console.error("The agents didn't answer:", error.name, error.cause?.code ?? "");
      return json(response, 502, { error: "The agents didn't answer. Please try again." });
    }
    console.error("The agents answered with status", reply.status);
    if (signIn && reply.status === 401) {
      return json(response, 401, { error: "Please sign in again." }, { "Set-Cookie": signIn.end(request) });
    }
    if (reply.status === 403) return json(response, 403, { error: "You don't have access to all of these agents." });
    if (reply.status === 422)
      return json(response, 400, { error: "Select at least one agent, and ask a question of 3 to 2,000 characters." });
    return json(response, 502, { error: "The agents couldn't answer. Please try again." });
  }

  async function serveFile(response, path) {
    const file = normalize(join(dist, path === "/" ? "index.html" : path));
    const type = TYPES[extname(file)];
    if (!file.startsWith(normalize(dist)) || !type) return send(response, 404, "Not found");
    try {
      const cache = path.startsWith("/assets/") ? "public, max-age=31536000, immutable" : "no-cache";
      send(response, 200, await readFile(file), type, { "Cache-Control": cache });
    } catch {
      send(response, 404, "Not found");
    }
  }

  return createServer(async (request, response) => {
    try {
      const url = new URL(request.url, "http://web");
      const path = decodeURIComponent(url.pathname);
      if (path === "/healthz") return send(response, 200, "ok");
      // Another website, open in the same browser, must not be able to ask questions here.
      const { host, origin } = request.headers;
      if (host !== pageHost || (origin && origin !== pageOrigin))
        return json(response, 403, { error: `Open ${pageOrigin} instead of this address.` });

      if (signIn && path === "/auth/login" && request.method === "GET") return signIn.start(response);
      if (signIn && path === "/auth/callback" && request.method === "GET")
        return await signIn.finish(request, response, url.searchParams);
      if (signIn && path === "/auth/logout" && request.method === "POST")
        return json(response, 200, {}, { "Set-Cookie": signIn.end(request) });
      if (path === "/api/me" && request.method === "GET")
        return json(response, 200, { signIn: Boolean(signIn), name: signIn?.person(request)?.name ?? null });

      if (path === "/api/agents" && request.method === "GET") return await askAgents(request, response, "/agents");
      if (path === "/api/ask" && request.method === "POST") {
        if (!request.headers["content-type"]?.startsWith("application/json"))
          return json(response, 415, { error: "Send JSON." });
        const body = await readBody(request);
        // Without this check, a missing list would mean all agents.
        if (typeof body?.question !== "string" || !Array.isArray(body.agents) || body.agents.length === 0)
          return json(response, 400, { error: "Select at least one agent and type a question." });
        return await askAgents(request, response, "/ask", { question: body.question, agents: body.agents });
      }
      if (request.method !== "GET" || path.startsWith("/api/")) return send(response, 404, "Not found");
      return await serveFile(response, path);
    } catch (error) {
      console.error("Request failed:", error.name);
      if (!response.headersSent) send(response, 400, "Bad request");
    }
  });
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const { AGENTS_URL, AGENTS_API_KEY, PAGE_URL, SIGN_IN, SIGN_IN_TENANT_ID, SIGN_IN_CLIENT_ID, PORT = "8400" } = process.env;
  if (!AGENTS_URL || !PAGE_URL) throw new Error("Set AGENTS_URL and PAGE_URL.");
  const options = { agentsUrl: AGENTS_URL, pageUrl: PAGE_URL };
  if (SIGN_IN === "entra") {
    if (!SIGN_IN_TENANT_ID || !SIGN_IN_CLIENT_ID) throw new Error("Set SIGN_IN_TENANT_ID and SIGN_IN_CLIENT_ID.");
    options.signIn = createSignIn({ tenantId: SIGN_IN_TENANT_ID, clientId: SIGN_IN_CLIENT_ID, pageUrl: PAGE_URL });
  } else if (SIGN_IN === "off" && new URL(PAGE_URL).hostname === "localhost") {
    if (!AGENTS_API_KEY) throw new Error("Set AGENTS_API_KEY.");
    options.apiKey = AGENTS_API_KEY;
  } else throw new Error("Set SIGN_IN to entra. It can be off only on localhost.");
  const app = createApp(options);
  app.listen(Number(PORT), () => console.log(`Web page: ${PAGE_URL}, sign-in: ${SIGN_IN}`));
  for (const signal of ["SIGTERM", "SIGINT"]) process.on(signal, () => process.exit(0));
}
