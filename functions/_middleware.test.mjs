// The website has one address. Copies of it redirect, and nothing else does.
// Run: node --test functions/*.test.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import { describe, it } from "node:test";
import vm from "node:vm";

const SRC = fs.readFileSync(new URL("./_middleware.js", import.meta.url), "utf8");

function load() {
  const sandbox = { Response, URL, Set };
  vm.createContext(sandbox);
  vm.runInContext(`${SRC.replace("export async function", "async function")}\nthis.__run = onRequest;`, sandbox);
  return sandbox.__run;
}

const PASSED = Symbol("passed on");
const ask = (url, method = "GET") => load()({ request: { url, method }, next: async () => PASSED });

describe("one address for the website", () => {
  it("sends the copies to epilabs.org, with path and question mark", async () => {
    for (const [asked, target] of [
      ["https://www.epilabs.org/", "https://epilabs.org/"],
      ["https://www.epilabs.org/plans?plan=startup&x=1", "https://epilabs.org/plans?plan=startup&x=1"],
      ["https://epi-recorder.pages.dev/guides/eu-ai-act/", "https://epilabs.org/guides/eu-ai-act/"],
      ["https://EPI-RECORDER.pages.dev/", "https://epilabs.org/"],
      ["https://www.epilabs.org/apiary", "https://epilabs.org/apiary"],
    ]) {
      const res = await ask(asked);
      assert.equal(res.status, 301, asked);
      assert.equal(res.headers.get("location"), target);
      assert.equal((await ask(asked, "HEAD")).status, 301);
    }
  });

  it("never leads to another website", async () => {
    for (const path of ["//evil.example/x", "/\\evil.example", "/@evil.example", "/.evil.example", "/%0d%0aset-cookie:x=1"]) {
      const res = await ask(`https://www.epilabs.org${path}`);
      assert.equal(new URL(res.headers.get("location")).host, "epilabs.org", path);
    }
  });

  it("leaves epilabs.org, previews and other names alone", async () => {
    for (const host of ["epilabs.org", "abc123.epi-recorder.pages.dev", "main.epi-recorder.pages.dev", "www.epilabs.org.evil.example", "verify.epilabs.org"]) {
      assert.equal(await ask(`https://${host}/plans`), PASSED, host);
    }
  });

  it("leaves what programs call alone", async () => {
    for (const path of ["/api", "/api/auth/status", "/v1/trust/x", "/scitt/entries", "/csp-report", "/.well-known/did.json"]) {
      assert.equal(await ask(`https://www.epilabs.org${path}`), PASSED, path);
    }
    for (const method of ["POST", "PUT", "OPTIONS", "DELETE"]) {
      assert.equal(await ask("https://www.epilabs.org/plans", method), PASSED, method);
    }
  });
});
