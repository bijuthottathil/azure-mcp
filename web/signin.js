// Sign-in with Microsoft Entra ID: the authorization code flow with PKCE, which needs no secret.
// The browser only gets a random session ID. The person's token stays in this server's memory.
import { createHash, randomBytes } from "node:crypto";

const LOGIN_MINUTES = 10;
const MAX_WAITING = 1000;
const random = () => randomBytes(32).toString("base64url");

const cookies = (request) =>
  Object.fromEntries((request.headers.cookie ?? "").split(";").map((one) => one.trim().split("=", 2)));

export function createSignIn({ tenantId, clientId, pageUrl, authority = "https://login.microsoftonline.com", now = Date.now }) {
  const endpoint = `${authority}/${tenantId}/oauth2/v2.0`;
  const callback = `${pageUrl}/auth/callback`;
  const secure = pageUrl.startsWith("https:") ? "; Secure" : "";
  const waiting = new Map(); // state -> { verifier, expires }
  const sessions = new Map(); // session ID -> { token, name, expires }

  const cookie = (name, value, seconds, path) =>
    `${name}=${value}; Path=${path}; Max-Age=${seconds}; HttpOnly; SameSite=Lax${secure}`;
  const redirect = (response, to, ...set) =>
    response.writeHead(302, { Location: to, "Set-Cookie": set, "Cache-Control": "no-store", "Referrer-Policy": "no-referrer" }).end();
  const tidy = (map) => {
    for (const [key, value] of map) if (value.expires <= now()) map.delete(key);
  };

  function start(response) {
    tidy(waiting);
    if (waiting.size >= MAX_WAITING) waiting.delete(waiting.keys().next().value);
    const state = random();
    const verifier = random();
    waiting.set(state, { verifier, expires: now() + LOGIN_MINUTES * 60_000 });
    const query = new URLSearchParams({
      client_id: clientId,
      response_type: "code",
      response_mode: "query",
      redirect_uri: callback,
      scope: `openid profile api://${clientId}/ask`,
      state,
      code_challenge: createHash("sha256").update(verifier).digest("base64url"),
      code_challenge_method: "S256",
      prompt: "select_account", // So that you can switch between people.
    });
    redirect(response, `${endpoint}/authorize?${query}`, cookie("twin_login", state, LOGIN_MINUTES * 60, "/auth"));
  }

  async function finish(request, response, query) {
    const forget = cookie("twin_login", "", 0, "/auth");
    const failed = (why) => {
      console.error("Sign-in failed:", why);
      redirect(response, "/?signin=failed", forget);
    };
    const state = query.get("state");
    const login = waiting.get(state);
    waiting.delete(state); // Each sign-in can be finished once.
    // The cookie proves that this browser started the sign-in, and not a link from somebody else.
    if (!login || login.expires <= now() || cookies(request).twin_login !== state) return failed("unknown or old state");
    if (!query.get("code")) return failed(String(query.get("error")).replace(/[^a-z_]/g, "").slice(0, 40));
    let tokens;
    try {
      const reply = await fetch(`${endpoint}/token`, {
        method: "POST",
        body: new URLSearchParams({
          client_id: clientId,
          grant_type: "authorization_code",
          code: query.get("code"),
          redirect_uri: callback,
          code_verifier: login.verifier,
        }),
        signal: AbortSignal.timeout(20_000),
      });
      tokens = await reply.json();
      if (!reply.ok) return failed(`Microsoft answered ${tokens.error} ${tokens.error_codes ?? ""}`);
    } catch (error) {
      return failed(error.name);
    }
    if (!tokens.access_token || !tokens.id_token) return failed("no token");
    // Only for showing the name. The agents check the access token's signature and roles themselves.
    const { name, preferred_username } = JSON.parse(Buffer.from(tokens.id_token.split(".")[1], "base64url"));
    tidy(sessions);
    const id = random();
    sessions.set(id, { token: tokens.access_token, name: name || preferred_username || "Signed in", expires: now() + tokens.expires_in * 1000 });
    redirect(response, "/", forget, cookie("twin_session", id, tokens.expires_in, "/"));
  }

  return {
    start,
    finish,
    /** The signed-in person, or undefined. */
    person(request) {
      const session = sessions.get(cookies(request).twin_session);
      return session && session.expires > now() ? session : undefined;
    },
    end(request) {
      sessions.delete(cookies(request).twin_session);
      return cookie("twin_session", "", 0, "/");
    },
  };
}
