import { createRemoteJWKSet, jwtVerify } from "jose";

let keySet;
let keySetIssuer;

async function hasAccess(request, env) {
  const token = request.headers.get("Cf-Access-Jwt-Assertion");
  const issuer = env.CF_ACCESS_TEAM_DOMAIN;
  const audience = env.CF_ACCESS_AUD;
  const email = env.CF_ACCESS_ALLOWED_EMAIL?.trim().toLowerCase();

  if (!token || !audience || !email || !/^https:\/\/[a-z0-9-]+\.cloudflareaccess\.com$/.test(issuer)) {
    return false;
  }

  try {
    if (keySetIssuer !== issuer) {
      keySet = createRemoteJWKSet(new URL("/cdn-cgi/access/certs", issuer));
      keySetIssuer = issuer;
    }
    const { payload } = await jwtVerify(token, keySet, {
      issuer,
      audience,
      algorithms: ["RS256"],
      requiredClaims: ["exp", "email", "type"],
    });
    return payload.type === "app" && typeof payload.email === "string" && payload.email.toLowerCase() === email;
  } catch {
    return false;
  }
}

export default {
  async fetch(request, env) {
    if (!await hasAccess(request, env)) {
      return new Response("Access denied", {
        status: 403,
        headers: { "Cache-Control": "no-store" },
      });
    }

    const url = new URL(request.url);
    const assets = url.pathname.startsWith("/data/latest/") ? env.DATA : env.ASSETS;
    const response = await assets.fetch(request);
    const headers = new Headers(response.headers);
    headers.set("Cache-Control", "private, no-store");
    return new Response(response.body, { status: response.status, headers });
  },
};
