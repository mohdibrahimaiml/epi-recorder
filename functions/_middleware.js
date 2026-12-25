/**
 * One address for the website: https://epilabs.org
 *
 * Cloudflare Pages serves the same pages on www.epilabs.org and on
 * epi-recorder.pages.dev. Search engines then keep several copies and can show
 * an old address, so pages asked for there get a permanent redirect.
 *
 * Everything else passes through: epilabs.org itself, previews
 * (<name>.epi-recorder.pages.dev), and the addresses that programs call.
 * API proxying is handled by the functions under functions/api and so on.
 */
const COPIES = new Set(["www.epilabs.org", "epi-recorder.pages.dev"]);
const PROGRAMS = /^\/(api|v1|scitt|csp-report|\.well-known)(\/|$)/;

export async function onRequest(context) {
  const { method, url } = context.request;
  const asked = new URL(url);
  const reads = method === "GET" || method === "HEAD";
  if (!reads || !COPIES.has(asked.hostname) || PROGRAMS.test(asked.pathname)) {
    return context.next();
  }
  // Put together as text: with new URL(path, base), a path like "//evil.example"
  // would lead to another website.
  return new Response(null, {
    status: 301,
    headers: { location: `https://epilabs.org${asked.pathname}${asked.search}` },
  });
}
