import assert from "node:assert/strict";
import test from "node:test";
import { exportJWK, generateKeyPair, SignJWT } from "jose";
import worker from "./site.js";

const siteOrigin = "https://edhrec-affinity.example.workers.dev";
const email = "owner@example.com";
const issuer = "https://edhrec-test.cloudflareaccess.com";
const audience = "edhrec-access-application";

test("every asset requires a signed Access application token for the allowed email", async (t) => {
  const { publicKey, privateKey } = await generateKeyPair("RS256");
  const jwk = { ...await exportJWK(publicKey), alg: "RS256", kid: "test-key" };
  t.mock.method(globalThis, "fetch", async (url) => {
    assert.equal(String(url), issuer + "/cdn-cgi/access/certs");
    return Response.json({ keys: [jwk] });
  });

  const sign = (claims = {}, key = privateKey) => new SignJWT({
    iss: issuer, aud: [audience], exp: Math.floor(Date.now() / 1000) + 60,
    type: "app", email, ...claims,
  }).setProtectedHeader({ alg: "RS256", kid: jwk.kid }).sign(key);

  const env = {
    CF_ACCESS_TEAM_DOMAIN: issuer,
    CF_ACCESS_AUD: audience,
    CF_ACCESS_ALLOWED_EMAIL: email,
    ASSETS: { fetch: async () => new Response("app content") },
    DATA: { fetch: async () => new Response("data content") },
  };
  const get = (path, token, bindings = env) => worker.fetch(new Request(siteOrigin + path, {
    headers: token ? { "Cf-Access-Jwt-Assertion": token } : {},
  }), bindings);

  const valid = await sign();
  const { privateKey: untrustedKey } = await generateKeyPair("RS256");
  const rejected = [
    undefined, "invalid", await sign({}, untrustedKey),
    await sign({ email: "someone-else@example.com" }),
    await sign({ aud: ["different-app"] }),
    await sign({ iss: "https://different-team.cloudflareaccess.com" }),
    await sign({ type: "org" }), await sign({ exp: 1 }), await sign({ exp: undefined }),
  ];
  for (const path of ["/", "/assets/app.js", "/data/latest/site_manifest.json.br"]) {
    for (const token of rejected) {
      const response = await get(path, token);
      assert.equal(response.status, 403);
      assert.equal(await response.text(), "Access denied");
    }
    for (const missing of ["CF_ACCESS_TEAM_DOMAIN", "CF_ACCESS_AUD", "CF_ACCESS_ALLOWED_EMAIL"]) {
      assert.equal((await get(path, valid, { ...env, [missing]: undefined })).status, 403);
    }
  }
  const page = await get("/", valid);
  assert.equal(await page.text(), "app content");
  assert.equal(page.headers.get("cache-control"), "private, no-store");
  const data = await get("/data/latest/site_manifest.json.br", valid);
  assert.equal(await data.text(), "data content");
  assert.equal(data.headers.get("cache-control"), "private, no-store");
});
