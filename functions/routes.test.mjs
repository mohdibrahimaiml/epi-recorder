/**
 * Which requests reach the functions (site/_routes.json).
 *
 * Cloudflare counts every request that a function sees, and a daily limit can
 * apply. So the files that every page loads must not reach them, and the paths
 * that the functions serve must.
 */
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";

const root = new URL("../", import.meta.url);
const { include, exclude } = JSON.parse(readFileSync(new URL("site/_routes.json", root), "utf8"));
const matches = (rules, path) =>
  rules.some((rule) => (rule.endsWith("*") ? path.startsWith(rule.slice(0, -1)) : path === rule));
const reached = (path) => matches(include, path) && !matches(exclude, path);

test("the files that a page loads do not reach the functions", () => {
  const page = readFileSync(new URL("site/index.html", root), "utf8");
  const files = [...page.matchAll(/<(?:img|script|link)\b[^>]*?(?:src|href)="(\/[^"]+\.(?:webp|png|jpg|svg|js|css|ico|woff2))/g)];
  assert.ok(files.length > 5, "found the files of the homepage");
  for (const [, file] of files) {
    assert.ok(existsSync(new URL(`site${file}`, root)), `${file} exists`);
    assert.equal(reached(file), false, file);
  }
});

test("pages and everything that a function serves do reach them", () => {
  for (const page of ["/", "/plans", "/guides/eu-ai-act/", "/sitemap.xml"]) assert.equal(reached(page), true, page);
  const served = readdirSync(new URL("functions/", root)).filter((name) => !name.startsWith("_") && !name.endsWith(".test.mjs"));
  assert.ok(served.includes("api") && served.includes("csp-report.js"));
  for (const name of served) {
    assert.equal(reached(`/${name.replace(/\.js$/, "")}`), true, name);
    assert.equal(reached(`/${name.replace(/\.js$/, "")}/x`), true, name);
  }
});
