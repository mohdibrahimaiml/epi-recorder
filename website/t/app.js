/* The page behind an EPI Cloud link: records that a company shares with a customer or an auditor.
 *
 * Green is only what this browser checked itself, or what the outside witness (EPI Labs) heard.
 * Everything that comes out of a file is the company's word and is shown as that.
 *
 * - The token lives in the URL fragment (#k=): never sent to servers or proxies. It is stripped from
 *   the address bar on load and sent only as a header. A copy is kept in sessionStorage (this tab
 *   only, keyed by slug) so a refresh still works; it is never written to a URL, cookie or log.
 * - Nothing is fetched and nothing is reported before a person clicks.
 * - ?api= exists for local Playwright tests only (same-origin default).
 * - /t/acme-demo/ is this same page with files of a made-up company next to it (data-example).
 */
(function () {
  'use strict';

  function $(id) { return document.getElementById(id); }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  /* ---- the link ------------------------------------------------------------------------------ */

  // Set in the example's own HTML, never by anything in the address.
  var EXAMPLE = document.documentElement.getAttribute('data-example') || '';

  function params() { return new URLSearchParams(window.location.search || ''); }

  function slug() {
    if (EXAMPLE) return 'example';
    var m = (window.location.pathname || '').match(/^\/t\/([^/]+)\/?$/);
    if (m && m[1] !== 'app' && m[1] !== 'acme-demo' && m[1].slice(-5) !== '.html') return m[1];
    return params().get('s') || '';
  }

  function token() {
    var m = (window.location.hash || '').match(/(?:^#|[&?])k=([^&]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function apiBase() {
    var override = params().get('api');
    // The ?api= override exists for local Playwright tests only.
    //
    // It must NEVER be honoured on a public deployment: every request this
    // page makes carries the reviewer share token in the X-EPI-Share-Token
    // header, so an attacker-supplied ?api=https://evil.example would
    // forward the victim's reviewer credential to the attacker (and let the
    // attacker serve arbitrary content back as the trust page).
    //
    // The host guard below is the primary defence (red-team W-01). The CSP
    // allowlist is now enforcing and would also block the foreign origin, but
    // a policy that is expected to grow must not be the only thing standing
    // between a reviewer and a stolen share token.
    if (!override) return '';
    var host = (window.location.hostname || '').toLowerCase();
    var isLocal = host === 'localhost' || host === '127.0.0.1' || host === '::1' ||
                  host === '0.0.0.0' || /\.localhost$/.test(host);
    return isLocal ? String(override).replace(/\/$/, '') : '';
  }

  var SLUG = slug();
  var TOKEN_STORE = 'epi-trust-k:' + SLUG;

  function storedToken() {
    try { return (SLUG && window.sessionStorage.getItem(TOKEN_STORE)) || ''; } catch (e) { return ''; }
  }
  function storeToken(v) {
    try { if (SLUG) window.sessionStorage.setItem(TOKEN_STORE, v); } catch (e) { /* storage blocked: refresh will need the link again */ }
  }
  function forgetToken() {
    try { if (SLUG) window.sessionStorage.removeItem(TOKEN_STORE); } catch (e) { /* ignore */ }
  }

  var TOKEN = token();
  if (TOKEN) storeToken(TOKEN); else TOKEN = storedToken();
  var API = apiBase();
  var opened = false;

  // Strip the fragment immediately so the token never lingers in the URL
  // (address bar, bookmarks, screenshots). The sessionStorage copy above
  // keeps a refresh of this tab working.
  try {
    if (window.location.hash) history.replaceState(null, '', window.location.pathname + window.location.search);
  } catch (e) { /* ignore */ }
  // The whole link pasted into a tab that already shows this page changes only the part after
  // the #, and a browser does not load a page again for that.
  window.addEventListener('hashchange', function () { if (token()) window.location.reload(); });

  function api(part, opts) {
    if (EXAMPLE) return fetch(EXAMPLE + (part ? 'witness.json' : 'trust.json'));
    opts = opts || {};
    opts.headers = Object.assign({ 'X-EPI-Share-Token': TOKEN }, opts.headers);
    return fetch(API + '/v1/trust/' + encodeURIComponent(SLUG) + part, opts);
  }
  function post(part, body, more) {
    return api(part, Object.assign({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }, more));
  }

  function sendEvent(kind, detail) {
    if (!opened || EXAMPLE) return;
    post('/events', detail ? { kind: kind, detail: detail } : { kind: kind }, { keepalive: true })
      .catch(function () { /* events are best-effort */ });
  }

  function fetchBytes(url) {
    var origin = new URL(url, window.location.href).origin;
    // The token goes to our own addresses only, wherever a file may be kept.
    var ours = !EXAMPLE && (origin === window.location.origin || (API && origin === new URL(API).origin));
    function once() {
      return fetch(url, { credentials: 'same-origin', headers: ours ? { 'X-EPI-Share-Token': TOKEN } : {} });
    }
    // A dropped connection can surface as status 0. One quiet retry covers a blip.
    return once().then(function (res) {
      if (res.status === 0) return once();
      return res;
    }).catch(function () {
      return once();
    }).then(function (res) {
      if (!res.ok) throw new Error(res.status ? 'HTTP ' + res.status : 'network error');
      return res.arrayBuffer();
    });
  }

  /* ---- words --------------------------------------------------------------------------------- */

  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

  function two(n) { return String(n).padStart(2, '0'); }
  function when(iso) { var t = new Date(iso || NaN); return isNaN(t) ? null : t; }
  // One clock for every reader, wherever they are: UTC, and the month as a word.
  function day(iso) {
    var t = when(iso);
    return t ? t.getUTCDate() + ' ' + MONTHS[t.getUTCMonth()] + ' ' + t.getUTCFullYear() : '';
  }
  function clock(iso) {
    var t = when(iso);
    return t ? two(t.getUTCHours()) + ':' + two(t.getUTCMinutes()) + ':' + two(t.getUTCSeconds()) : '';
  }
  function dayAndTime(iso) { return when(iso) ? day(iso) + ', ' + clock(iso).slice(0, 5) + ' UTC' : ''; }

  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
  function joined(names) { return names.length < 2 ? names.join('') : names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1]; }
  function sentence(s) { return s.charAt(0).toUpperCase() + s.slice(1); }
  function spaced(name) { return String(name).replace(/_/g, ' '); }
  function shown(v) { return v === true ? 'yes' : v === false ? 'no' : v !== null && typeof v === 'object' ? JSON.stringify(v) : String(v); }

  function normFp(fp) { return String(fp || '').replace(/[^0-9a-f]/gi, '').toLowerCase().slice(0, 16); }
  function groupFp(fp) { return normFp(fp).replace(/(.{4})(?=.)/g, '$1 '); }
  function safeSlug(s) {
    return String(s == null ? '' : s).toLowerCase()
      .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'records';
  }

  var MARKS = { ok: ['\u2713', 'Fine'], warn: ['!', 'Ask about it'], bad: ['\u2715', 'Do not rely on it'], info: ['\u2013', 'For your information'], wait: ['\u2026', 'Checking'] };
  function mark(state) { return '<span class="rx-mark ' + state + '" role="img" aria-label="' + MARKS[state][1] + '">' + MARKS[state][0] + '</span>'; }
  function told(state, html) { return '<p class="rx-told ' + state + '">' + mark(state) + '<span>' + html + '</span></p>'; }

  /* ---- one file, checked here ----------------------------------------------------------------- */

  function hexOf(buf) { return Array.from(new Uint8Array(buf), function (b) { return two(b.toString(16)); }).join(''); }
  async function sha256(data) { return hexOf(await crypto.subtle.digest('SHA-256', data)); }

  /** What this browser finds in these bytes. `expected` is the hash the link gave for the file. */
  async function inspect(buffer, expected) {
    var found = { sha: await sha256(buffer), problems: [], decisions: [], manifest: {}, signer: '', steps: 0 };
    function problem(state, text) { found.problems.push({ state: state, text: text }); }
    if (expected && found.sha !== String(expected).toLowerCase()) problem('bad', 'This is not the file that was shared: its bytes do not match the record of this link.');
    if (!window.verifyEPI || !window.JSZip || !window.epiDecisions) {
      problem('warn', 'This browser could not load the checker. Download the file and run epi verify.');
      return found;
    }
    var seal;
    try { seal = await window.verifyEPI(new Blob([buffer])); } catch (e) { seal = { structure: false, message: e && e.message }; }
    if (!seal.structure || !seal.manifest) {
      var other = !window.epiDetectContainer(new Uint8Array(buffer)) || seal.message === 'manifest.json missing';
      problem('bad', other ? 'This is not an EPI file.' : 'This file is damaged or was changed after it was signed. Ask the sender for the original.');
    }
    else if (!seal.integrity || seal.signature === false) {
      problem('bad', (seal.steps_problem && seal.signature !== false ? seal.steps_problem + '. ' : 'It was changed after it was signed. ') +
        (seal.viewer === false ? 'The page that opens with it is not the one that was signed. ' : '') + 'Ask the sender for the original.');
    }
    if (found.problems.length) return found;

    var zip = await window.JSZip.loadAsync(window.epiExtractZipBytes(new Uint8Array(buffer)));
    var steps = zip.file('steps.jsonl') ? await zip.file('steps.jsonl').async('string') : '';
    found.manifest = JSON.parse(await zip.file('manifest.json').async('string'));
    found.steps = steps.split('\n').filter(function (l) { return l.trim(); }).length;
    found.oldNoLinks = seal.integrity === true && seal.hashChain === null;
    if (seal.signature === true) found.signer = (await sha256(new TextEncoder().encode(String(found.manifest.public_key).trim().toLowerCase()))).slice(0, 16);
    else if (!found.manifest.signature) problem('warn', 'It is not signed. Anyone could have made it.');
    else problem('warn', 'This browser cannot check the signature. Use a current browser, or run epi verify.');
    if (found.manifest.content_truncated === true) problem('warn', 'The file itself says that part of its content was cut off.');
    found.decisions = await window.epiDecisions.read(steps);
    found.decisions.forEach(function (d) {
      [d.problem].concat(d.answers.map(function (a) { return a.problem; })).filter(Boolean).forEach(function (why) {
        problem('bad', (found.decisions.length > 1 ? '“' + d.question + '”: ' : '') + sentence(why) + '.');
      });
    });
    return found;
  }

  /* ---- the outside witness -------------------------------------------------------------------- */

  // The witness hears of what an AI does or asks, not of planted tests or of the signing of a permission.
  function witnessed(d) { return !d.test && !d.permission; }

  /** Asks what it heard about these files and the decisions in them, 50 at a time. */
  async function askWitness(found) {
    var asked = [];
    found.forEach(function (f) {
      f.decisions.filter(witnessed).forEach(function (d) { asked.push(['requests', d.id]); });
      if (!f.decisions.length) asked.push(['files', f.sha]);
    });
    var answer = { complete: true, lines: [], pubkey: null };
    for (var at = 0; at < asked.length; at += 50) {
      var body = { requests: [], files: [] };
      asked.slice(at, at + 50).forEach(function (a) { body[a[0]].push(a[1]); });
      var res = await post('/heard', body);
      if (!res.ok) throw new Error('HTTP ' + res.status);
      var part = await res.json();
      answer.complete = answer.complete && part.complete !== false;
      answer.pubkey = part.witness_pubkey || answer.pubkey;
      answer.lines = answer.lines.concat(part.lines || []);
      if (EXAMPLE) break;
    }
    answer.reports = answer.lines.map(function (l) {
      try { return Object.assign(JSON.parse(l.payload_raw), { received_at: l.received_at }); } catch (e) { return {}; }
    });
    return answer;
  }

  /** Per decision (or for the file, when it holds none): {state, why, at}. */
  function compare(f, witness) {
    if (f.decisions.length) {
      return f.decisions.map(function (d) { return window.epiDecisions.heard(d, witness.reports); });
    }
    var line = witness.reports.find(function (r) { return r.type === 'epi.sealed' && r.file_sha256 === f.sha; });
    if (line) return [{ state: 'same', why: null, at: { sealed: line.received_at } }];
    if (f.art && f.art.witness_status === 'different_version') return [{ state: 'different', why: 'the witness heard of another version of this record', at: {} }];
    return [{ state: 'missing', why: 'the witness never heard of this record', at: {} }];
  }

  /* ---- what is known so far ------------------------------------------------------------------- */

  var doc = null;       // the trust record of this link
  var files = [];       // one entry per shared file: {art, step: waiting|checking|unread|done, found, heard}
  var witness = null;   // null: not asked yet; {failed: true}; or what it heard
  var checkedAt = '';
  // At most this much is read without being asked again. An auditor may be on a phone.
  var AT_ONCE = 25, BYTES_AT_ONCE = 60e6;

  function hasWitness() { return (doc.inboxes || []).length > 0; }

  /** What a file says counts only when it is the file that was shared and nothing in it was changed. */
  function counts(f) { return Boolean(f.found.signer) || !f.found.problems.some(function (x) { return x.state === 'bad'; }); }

  /**
   * Signed with a key that the company withdrew later? What the witness had heard before that day
   * still counts, because whoever has the key now cannot change that. The company's own clock proves
   * nothing here, and a file signed after that day is not theirs any more.
   */
  function withdrawn(f) {
    var key = f.found && f.found.signer && registeredKey(f.found.signer);
    if (!key || !key.revoked_at) return null;
    var end = when(key.revoked_at), about = day(key.revoked_at) + (key.revoke_reason ? ' (' + key.revoke_reason + ')' : '');
    var before = f.heard && f.heard.length && f.heard.every(function (h) {
      return h.state === 'same' && [h.at.asked, h.at.ran, h.at.sealed].concat(h.at.said || []).every(function (t) { return !t || when(t) < end; });
    });
    if (before) return { state: 'info', text: 'Its key was withdrawn on ' + about + '. The witness had heard of this before that, so it still counts.' };
    var made = when(f.found.manifest.created_at);
    return made && made < end
      ? { state: 'warn', text: 'Its key was withdrawn on ' + about + '. Only their own clock says that this was signed before. Ask ' + doc.vendor + ' about it.' }
      : { state: 'bad', text: 'It was signed with a key that ' + doc.vendor + ' withdrew on ' + about + '.' };
  }

  /** Everything to say about one file, worst first. */
  function problemsOf(f) {
    var all = f.found ? f.found.problems.slice() : [];
    (f.heard || []).forEach(function (h, n) {
      if (h.state !== 'different' && h.state !== 'missing') return;
      var d = f.found.decisions[n], where = f.found.decisions.length > 1 ? '“' + d.question + '”: ' : '';
      all.push({ state: h.state === 'different' ? 'bad' : 'warn', text: where + sentence(h.why) + '.', witness: true });
    });
    var gone = withdrawn(f);
    if (gone && gone.state !== 'info') all.push(gone);
    return all.sort(function (a, b) { return (b.state === 'bad') - (a.state === 'bad'); });
  }
  function stateOf(f) {
    var all = problemsOf(f);
    return all.length ? (all[0].state) : 'ok';
  }
  function registeredKey(fp) { return (doc.keys || []).find(function (k) { return normFp(k.fingerprint) === fp; }); }

  /* The reader compares a key once, by phone. This browser remembers it, so that the next link of the
     same company does not ask again, and says so when the company suddenly signs with another key. */
  var KEYS_STORE = 'epi-confirmed-keys', inMemory = {};
  function confirmedKeys() {
    if (EXAMPLE) return inMemory;
    try { return JSON.parse(window.localStorage.getItem(KEYS_STORE)) || {}; } catch (e) { return inMemory; }
  }
  function confirmKey(fp, yes) {
    var keys = confirmedKeys();
    if (yes) keys[fp] = { company: doc.vendor, at: new Date().toISOString() }; else delete keys[fp];
    inMemory = keys;
    if (!EXAMPLE) try { window.localStorage.setItem(KEYS_STORE, JSON.stringify(keys)); } catch (e) { /* kept for this visit only */ }
  }

  /** The keys that signed the files here, the most used first. */
  function signers() {
    var count = {};
    files.forEach(function (f) { var fp = f.found && f.found.signer; if (fp) count[fp] = (count[fp] || 0) + 1; });
    return Object.keys(count).sort(function (a, b) { return count[b] - count[a]; }).map(function (fp) { return { fp: fp, files: count[fp] }; });
  }

  /* ---- the first answer ------------------------------------------------------------------------ */

  function row(state, title, html) {
    return '<div class="rx-check">' + mark(state) + '<div><h3>' + esc(title) + '</h3>' + html + '</div></div>';
  }
  function p(text) { return '<p>' + esc(text) + '</p>'; }

  function unchangedRow(done) {
    var changed = done.filter(function (f) { return !counts(f); }).length;
    var unsigned = done.filter(function (f) { return !f.found.signer; }).length - changed;
    if (!done.length) return row('wait', 'Nothing was changed', p('Reading the files…'));
    if (changed) return row('bad', 'Something was changed', p(plural(changed, 'file is', 'files are') + ' not as signed, or not the file that was shared. What ' + (changed === 1 ? 'it says is' : 'they say is') + ' not shown.'));
    if (unsigned) return row('warn', 'Not everything is signed', p(plural(unsigned, 'file carries', 'files carry') + ' no signature that could be checked here.'));
    return row('ok', 'Nothing was changed', p(done.length < files.length ? 'The ' + done.length + ' of ' + files.length + ' files read so far are exactly as they were signed.'
      : done.length === 1 ? 'The file is exactly as it was signed.' : 'All ' + done.length + ' files are exactly as they were signed.'));
  }

  function outcome(d) {
    if (d.permission) return 'permission';
    if (d.test) return 'test';
    if (d.answers.some(function (a) { return a.decision === 'deny'; })) return 'refused';
    if (d.answers.some(function (a) { return a.decision === 'change'; })) return 'changed';
    return d.answers.length ? 'approved' : d.allowed ? 'alone' : 'unanswered';
  }

  /**
   * Every decision once: one can be in a file of its own and in the file of the month. What is wrong
   * in either file stays wrong.
   */
  function decisionsIn(done) {
    var all = new Map();
    done.forEach(function (f) {
      f.found.decisions.forEach(function (d, n) {
        var key = JSON.stringify([d.id, d.digest]), one = all.get(key), h = f.heard && f.heard[n];
        if (!one) all.set(key, one = { d: d, wrong: false, states: [] });
        one.wrong = one.wrong || Boolean(d.problem) || d.answers.some(function (a) { return a.problem; });
        if (h && h.state) one.states.push(h.state);
      });
    });
    return Array.from(all.values());
  }

  function peopleRow(done) {
    var all = decisionsIn(done), people = new Set(), n = {}, wrong = 0, flips = {};
    all.forEach(function (one) {
      n[outcome(one.d)] = (n[outcome(one.d)] || 0) + 1;
      if (outcome(one.d) === 'changed' && reversed(one.d)) {
        var flip = shown(one.d.values.decision) + ' \u2192 ' + shown(one.d.changes.decision);
        flips[flip] = (flips[flip] || 0) + 1;
      }
      if (one.wrong) wrong += 1;
      if (witnessed(one.d)) one.d.answers.forEach(function (a) { people.add(a.who); });
    });
    var who = Array.from(people), byPeople = (n.approved || 0) + (n.changed || 0) + (n.refused || 0);
    var names = Object.keys(flips), flipped = names.reduce(function (sum, k) { return sum + flips[k]; }, 0);
    var kinds = [[n.approved, 'approved'], [(n.changed || 0) - flipped, 'approved with changes'], [flipped, names.length === 1 ? 'changed ' + names[0] : 'changed the AI\u2019s decision'], [n.refused, 'refused']]
      .filter(function (k) { return k[0]; }).map(function (k) { return k[0] + ' ' + k[1]; });
    var more = [];
    if (n.alone) more.push(plural(n.alone, 'was', 'were') + ' done by the AI alone, inside limits that people had signed.');
    if (n.unanswered) more.push(plural(n.unanswered, 'was', 'were') + ' never answered.');
    if (n.test) more.push(plural(n.test, 'is a planted test', 'are planted tests') + ', to see whether people really look; ' + (n.test === 1 ? 'it is not a real decision' : 'they are not real decisions') + '.');
    if (!all.length) return row('info', 'People decided', p(!done.length ? 'Reading the files…' : done.length === 1 ? 'This file holds no decision by a person. It shows what the software did.' : 'These files hold no decision by a person. They show what the software did.'));
    var line = !byPeople ? '' : who.length === 1
      ? who[0] + ' decided ' + (byPeople === 1 ? 'once' : byPeople + ' times') + ': ' + joined(kinds) + '.'
      : who.length + ' people decided ' + byPeople + ' times: ' + joined(kinds) + '.';
    if (wrong) return row('bad', 'A decision does not hold', p(plural(wrong, 'decision has', 'decisions have') + ' a problem. It is written at the record below.') + p([line].concat(more).join(' ')));
    return row('ok', byPeople ? 'People decided, and signed it themselves' : 'The rules were kept', p([line].concat(more).join(' ')));
  }

  function witnessRow(done) {
    if (!hasWitness()) return row('warn', 'No outside witness', p('Nobody outside wrote these down when they happened, so every time here comes from the company’s own clock. Ask them why.'));
    if (!done.length || witness === null) return row('wait', 'An outside witness', p('Asking what EPI Labs heard when it happened…'));
    if (witness.failed) return row('warn', 'The witness could not be asked', p('EPI Labs did not answer just now. This says nothing about the files.') + '<button type="button" class="btn btn-sec" data-do="ask-again">Ask again</button>');
    var states = [], decisions = 0, plain = 0;
    decisionsIn(done).forEach(function (one) {
      if (witnessed(one.d)) decisions += 1;
      // The worst that was found about it, in whichever file.
      if (one.states.length) states.push(['different', 'missing', 'same'].find(function (s) { return one.states.indexOf(s) >= 0; }));
    });
    done.forEach(function (f) {
      if (f.found.decisions.length) return;
      plain += 1;
      (f.heard || []).forEach(function (h) { if (h.state) states.push(h.state); });
    });
    if (!states.length) return row('info', 'An outside witness', p('Nothing here is of the kind that the witness hears about.'));
    var thing = !plain ? 'decision' : !decisions ? 'record' : 'item';
    var same = states.filter(function (s) { return s === 'same'; }).length;
    var other = states.filter(function (s) { return s === 'different'; }).length, missing = states.length - same - other;
    var planted = decisionsIn(done).filter(function (one) { return one.d.test; }).length;
    var real = planted ? 'real ' : '';
    var plantedNote = !planted ? '' : p(planted + (planted === 1 ? ' planted test is' : ' planted tests are') + ' not ' + (planted === 1 ? 'a real decision' : 'real decisions') + ' and ' + (planted === 1 ? 'is' : 'are') + ' not reported to the witness, so ' + (planted === 1 ? 'it is' : 'they are') + ' not in this count.');
    // How many it heard of in all, so that nobody has to be content with a selection.
    var inAll = (doc.inboxes || []).reduce(function (sum, b) { return b[decisions ? 'decisions' : 'records'] == null ? NaN : sum + b[decisions ? 'decisions' : 'records']; }, 0);
    var here = decisions || plain, about = decisions ? 'decision' : 'record';
    var total = inAll > here ? 'It heard of ' + plural(inAll, about, about + 's') + ' in all, and you see ' + here + ' here. Ask for others if you want to choose yourself.' : '';
    if (other) return row('bad', 'The witness heard something else', p('What EPI Labs heard does not fit ' + plural(other, thing, thing + 's') + '. It is written at the record below.') + (total ? p(total) : ''));
    if (missing) return row('warn', 'The witness did not hear of everything', p(states.length === 1 ? 'EPI Labs never heard of this ' + thing + '. Ask why it was not reported.'
      : 'EPI Labs heard of ' + (same || 'none') + ' of ' + states.length + ' ' + thing + 's when they happened. Ask why ' + (missing === 1 ? 'one was' : missing + ' were') + ' not reported.') + (total ? p(total) : ''));
    return row('ok', 'An outside witness heard the same', p('EPI Labs heard of ' + (same === 1 ? 'this ' + real + thing + ' when it' : 'all ' + same + ' ' + real + thing + 's when they') + ' happened, and wrote down the time by its own clock.') + (plantedNote) + (total ? p(total) : ''));
  }

  function keyRow(done) {
    var keys = signers(), confirmed = confirmedKeys();
    if (!keys.length) return row(done.length ? 'warn' : 'wait', 'Is the key really theirs?', p(done.length ? 'No file here carries a signature that could be checked, so there is no key to compare.' : 'Reading the files…'));
    var open = keys.filter(function (k) { return !confirmed[k.fp]; });
    var before = open.length && Object.keys(confirmed).filter(function (fp) { return confirmed[fp].company === doc.vendor; });
    var intro = !open.length ? '' : p('Anyone can make a key and call it ' + doc.vendor + '. So call them, on a number you already know, and ask for their fingerprint. It must be:');
    var change = before && before.length ? told('warn', 'You confirmed another key for ' + esc(doc.vendor) + ' before (' + esc(groupFp(before[0])) + ', on ' + esc(day(confirmed[before[0]].at)) + '). Ask them why it changed.') : '';
    var list = keys.map(function (k) {
      var yes = confirmed[k.fp], reg = registeredKey(k.fp);
      return '<div class="rx-key"><span class="rx-print">' + esc(groupFp(k.fp)) + '</span>' +
        (keys.length > 1 ? '<span class="rx-small">signed ' + esc(plural(k.files, 'file', 'files')) + '</span>' : '') +
        (yes ? '<span class="rx-small">You confirmed it on ' + esc(day(yes.at)) + '. This browser remembers it.</span><button type="button" class="rx-link" data-do="unconfirm" data-key="' + esc(k.fp) + '">Undo</button>'
          : '<button type="button" class="btn btn-sec" data-do="confirm" data-key="' + esc(k.fp) + '">It is the same</button>') +
        (reg && reg.revoked_at ? '<span class="rx-small">They withdrew this one on ' + esc(day(reg.revoked_at)) + ', so ask for the one they had before.</span>'
          : reg && !yes ? '<span class="rx-small">They registered this key with EPI on ' + esc(day(reg.valid_from)) + '. That alone does not show that it is theirs.</span>' : '') +
        '</div>';
    }).join('');
    var where = !open.length ? '' : '<p class="rx-small">They find it in EPI Approvals under People, or with <code class="k">epi keys list</code>. If theirs is different, do not rely on these files.</p>' +
      (EXAMPLE ? '<p class="rx-small">In this example nobody answers the phone. They would read out: <span class="rx-one">' + esc(doc.example_fingerprint) + '</span></p>' : '');
    return row(open.length ? 'warn' : 'ok', open.length ? 'Left for you: is the key really theirs?' : 'You confirmed that the key is theirs', intro + change + list + where);
  }

  function headline(done, waiting) {
    var bad = done.filter(function (f) { return stateOf(f) === 'bad'; }).length;
    var ask = done.filter(function (f) { return stateOf(f) === 'warn'; }).length + files.filter(function (f) { return f.step === 'unread'; }).length;
    var n = files.length, open = signers().some(function (k) { return !confirmedKeys()[k.fp]; });
    if (!n) return ['info', 'Nothing is shared here yet', 'When ' + doc.vendor + ' adds records to this link, you see them on this page.'];
    if (bad) return ['bad', n === 1 ? 'Do not rely on this file' : 'Do not rely on ' + bad + ' of these ' + n + ' files', 'What is wrong stands at the ' + (bad === 1 ? 'record' : 'records') + ' below. Ask ' + doc.vendor + ' about it.'];
    if (waiting) return ['wait', 'Checking ' + plural(n, 'file', 'files') + ' in your browser…', done.length + ' of ' + n + ' done.'];
    if (done.length < n && !ask) return ['warn', done.length + ' of ' + n + ' files checked', 'The others wait until you ask for them, to spare your connection.'];
    if (ask) return ['warn', n === 1 ? 'Ask about one thing' : 'Ask about ' + ask + ' of these ' + n + ' files', 'It stands at the ' + (ask === 1 ? 'record' : 'records') + ' below. Nothing was found changed.'];
    if (!hasWitness()) return ['warn', n === 1 ? 'The file is as it was signed' : 'All ' + n + ' files are as they were signed', 'Two things are left for you: the times and the key.'];
    return open ? ['warn', n === 1 ? 'The file checks out. One thing is left for you' : 'All ' + n + ' files check out. One thing is left for you', 'Compare the key by phone. Nobody can do that for you.']
      : ['ok', n === 1 ? 'The file checks out' : 'All ' + n + ' files check out', 'Unchanged, signed with the key you confirmed' + (witness && !witness.failed ? ', and the outside witness heard the same.' : '.')];
  }

  function paintSummary() {
    var done = files.filter(function (f) { return f.step === 'done'; });
    var waiting = files.some(function (f) { return f.step === 'checking'; }) || (done.some(counts) && hasWitness() && witness === null);
    var head = headline(done, waiting);
    $('summaryBox').setAttribute('data-state', head[0]);
    $('verdict').textContent = head[1];
    $('verdictSub').textContent = head[2] + (checkedAt && !waiting ? ' Checked in this browser on ' + dayAndTime(checkedAt) + '.' : '');
    // Of a changed file nothing is told but that, so nothing here is said about people, witness and key.
    var good = done.filter(counts);
    paint($('trustSummary'), !files.length ? '' : unchangedRow(done) + (done.length && !good.length ? '' : peopleRow(good) + witnessRow(good) + keyRow(good)));
  }

  /* ---- the records ------------------------------------------------------------------------------ */

  /** Replaces what is shown, and leaves open what the reader had opened. */
  function paint(el, html) {
    var open = Array.from(el.querySelectorAll('details[open][id]'), function (d) { return d.id; });
    el.innerHTML = html; // esc-built-html: every value went through esc()
    open.forEach(function (id) { if ($(id)) $(id).open = true; });
  }

  var SAYS = { approved: 'Approved', changed: 'Approved with changes', refused: 'Refused', alone: 'Done by the AI alone', unanswered: 'Nobody answered', permission: 'Permission for the AI', test: 'Planted test' };
  /** The person changed the AI's own decision (for example deny -> approve), not just a value. */
  function reversed(d) {
    var was = d.values && d.values.decision, now = d.changes && d.changes.decision;
    return was != null && now != null && String(was) !== String(now);
  }
  /** "Approved" next to "Decline Ana's loan?" can be read as: she gets it. Say what was on the button. */
  function outcomeLabel(d) {
    var kind = outcome(d);
    if (kind === 'changed' && reversed(d)) return 'Changed: ' + shown(d.values.decision) + ' \u2192 ' + shown(d.changes.decision);
    if (d.buttons && kind === 'approved') return 'Yes: ' + d.buttons.approve;
    if (d.buttons && kind === 'refused') return 'No: ' + d.buttons.deny;
    return d.buttons && kind === 'changed' ? 'Yes, with changes' + (d.changed ? ': ' + d.changed : '') : SAYS[kind];
  }
  function chip(d) { return '<span class="rx-chip">' + esc(outcomeLabel(d) + (d.test ? ': ' + d.test : '')) + '</span>'; }

  function valuesHtml(d) {
    var names = Object.keys(d.values).concat(d.hidden.filter(function (h) { return !(h in d.values); }));
    if (!names.length || d.permission) return '';
    return '<dl class="rx-values">' + names.map(function (n) {
      var value = d.hidden.indexOf(n) >= 0 ? '<em>hidden by the company</em>'
        : Object.prototype.hasOwnProperty.call(d.changes, n) ? '<s>' + esc(shown(d.values[n])) + '</s> <strong>' + esc(shown(d.changes[n])) + '</strong>' : esc(shown(d.values[n]));
      return '<div><dt>' + esc(spaced(n)) + '</dt><dd>' + value + '</dd></div>';
    }).join('') + '</dl>';
  }

  var DID = { approve: 'approved', change: 'approved with changes', deny: 'said no' };

  function answerSentence(a, d) {
    return a.decision === 'change' && d && reversed(d)
      ? 'changed the decision from ' + shown(d.values.decision) + ' to ' + shown(d.changes.decision)
      : (DID[a.decision] || 'answered') + (d && d.buttons && Object.prototype.hasOwnProperty.call(d.buttons, a.decision) ? ' (“' + d.buttons[a.decision] + '”)' : '');
  }

  function answerHtml(a, d) {
    var facts = [a.took ? 'took ' + a.took : '', a.documents ? 'opened ' + a.opened + ' of ' + plural(a.documents, 'document', 'documents') : '',
      a.problem ? '' : a.device ? 'signed with their own device' : 'signed with a key file'].filter(Boolean);
    return '<div class="rx-answer"><p><strong>' + esc(a.who) + '</strong>' + (a.role ? ', ' + esc(a.role) + ',' : '') + ' ' + esc(answerSentence(a, d)) + '.</p>' +
      (a.reason ? '<blockquote>' + esc(a.reason) + '</blockquote>' : '') +
      (facts.length ? '<p class="rx-small">' + esc(sentence(facts.join(', '))) + '.</p>' : '') + '</div>';
  }

  /** Every step with the company's clock next to the witness's clock. */
  function timesHtml(steps, h, both) {
    var days = {};
    steps.forEach(function (s) { [s.theirs, both ? s.heard : null].forEach(function (t) { if (when(t)) days[day(t)] = true; }); });
    var one = Object.keys(days).length === 1;
    function cell(t, none, label) {
      return '<td data-label="' + label + '">' + (when(t) ? (one ? '' : esc(day(t)) + '<br>') + esc(clock(t)) : '<span class="rx-none">' + esc(none) + '</span>') + '</td>';
    }
    return '<table class="rx-times"><caption>' + (one ? esc(Object.keys(days)[0]) + ', times' : 'Times') + ' in UTC</caption><thead><tr><th scope="col">What happened</th><th scope="col">Their clock</th>' + (both ? '<th scope="col">The witness’s clock</th>' : '') + '</tr></thead><tbody>' +
      steps.map(function (s) {
        return '<tr><th scope="row">' + esc(s.what) + '</th>' + cell(s.theirs, s.none || 'not in the file', 'Their clock') +
          (both ? cell(s.heard, h.asked === false ? '…' : s.silent || 'never heard', 'The witness’s clock') : '') + '</tr>';
      }).join('') + '</tbody></table>';
  }

  /** What the witness said about this one, before it was asked and when it could not be. */
  function heardOf(f, n) {
    if (f.heard && f.heard[n]) return f.heard[n];
    return { state: null, at: { said: [] }, asked: false };
  }

  function decisionHtml(f, n) {
    var d = f.found.decisions[n], h = heardOf(f, n), kind = outcome(d), both = hasWitness() && witnessed(d) && !(witness && witness.failed);
    var facts = valuesHtml(d) +
      (d.says ? '<p class="rx-small">The AI’s proposal: ' + esc(d.says) + '</p>' : '') +
      (d.because.length ? '<p class="rx-small">' + (d.permission ? 'What the numbers said: ' : d.because.length === 1 ? 'The AI’s reason: ' : 'The AI’s reasons: ') + esc(d.because.join('; ')) + '</p>' : '') +
      (d.facts.length ? '<p class="rx-small">The company’s own system said: ' + esc(d.facts.join('; ')) + '</p>' : '') +
      (d.permission ? '<ul class="rx-plain">' + d.permission.map(function (l, i) { return '<li>' + esc(i ? sentence(l) : l) + '</li>'; }).join('') + '</ul>' : '') +
      (d.alone ? '<p>Nobody looked at this one. ' + esc(d.alone) + ' had signed on ' + esc(day(d.allowed.from)) + ' that the AI may do this alone, inside written limits.</p>' : '') +
      (d.test ? '<p class="rx-small">The right answer was known beforehand. Nothing ran.</p>' : '') +
      (d.needed > 1 ? '<p class="rx-small">' + esc(d.needed + ' people had to approve this one.') + '</p>' : '') +
      d.answers.map(function (a) { return answerHtml(a, d); }).join('');
    var steps = [{ what: kind === 'permission' ? 'It was asked for' : 'The AI asked', theirs: d.asked, heard: h.at.asked }].concat(d.answers.map(function (a, i) {
      return { what: a.who + ' ' + answerSentence(a, d), theirs: a.when, heard: (h.at.said || [])[i] };
    }));
    if (d.done) steps.push({ what: 'It ran', theirs: d.done.when, heard: h.at.ran });
    else if (kind !== 'permission' && kind !== 'test') steps.push({ what: 'It did not run', theirs: null, none: '\u2013', heard: h.at.ran, silent: 'heard of no run' });
    return '<div class="rx-body"><div>' + facts + '</div><div>' + timesHtml(steps, h, both) + '</div></div>';
  }

  /** The first line under a record: does it hold, and what did the witness hear? */
  function standing(f) {
    var problems = problemsOf(f), gone = withdrawn(f);
    if (problems.length) return problems.map(function (x) { return told(x.state, esc(x.text)); }).join('');
    var knows = (f.heard || []).some(function (h) { return h.state === 'same'; });
    return told('ok', 'Exactly as it was signed' + (f.found.decisions.some(function (d) { return d.done && d.answers.length; }) ? ', and what ran is what was approved' : '') + '.' + (knows ? ' The witness heard the same.' : '') + (f.found.oldNoLinks ? ' The steps of this older file carry no links.' : '')) + (gone ? told(gone.state, esc(gone.text)) : '');
  }

  function plainHtml(f) {
    var h = heardOf(f, 0), both = hasWitness() && !(witness && witness.failed);
    return '<div class="rx-body"><div><p>This record holds ' + esc(plural(f.found.steps, 'step', 'steps')) + ' of what the software did, and no decision by a person.</p><p class="rx-small">To read it step by step, download it and run <code class="k">epi view FILE.epi</code>.</p></div><div>' +
      timesHtml([{ what: 'It was signed', theirs: f.found.manifest.created_at, heard: h.at.sealed }], h, both) + '</div></div>';
  }

  var LIST_FIRST = 20;
  function listHtml(f, id) {
    var all = f.found.decisions, first = f.all ? all.length : LIST_FIRST;
    return '<div class="rx-list">' + all.slice(0, first).map(function (d, n) {
      var h = heardOf(f, n), wrong = d.problem || d.answers.some(function (a) { return a.problem; }) || h.state === 'different' ? 'bad' : h.state === 'missing' ? 'warn' : 'ok';
      return '<details id="' + id + '-d' + n + '"><summary>' + mark(wrong) + '<span>' + esc(d.question) + '</span>' + chip(d) + '<span class="rx-small">' + esc(day(d.asked)) + '</span></summary>' + decisionHtml(f, n) + '</details>';
    }).join('') + '</div>' + (all.length > first ? '<p class="rx-more"><button type="button" class="btn btn-sec" data-do="all" data-file="' + esc(id) + '">Show the other ' + (all.length - first) + '</button></p>' : '');
  }

  function titleOf(f) { return (f.found && f.found.manifest.goal) || f.art.goal || 'Record ' + String(f.art.claimed_sha256 || '').slice(0, 8); }

  function numbersHtml(f, id) {
    var found = f.found, rows = [['This file (SHA-256)', found.sha]];
    if (found.signer) rows.push(['Signed with the key', groupFp(found.signer)]);
    if (found.decisions.length === 1) rows.push(['Number of the decision', found.decisions[0].id]);
    if (found.manifest.created_at) rows.push(['The file was made', dayAndTime(found.manifest.created_at) + ', by their clock']);
    if (found.manifest.workflow_id) rows.push(['Number of the record', found.manifest.workflow_id]);
    return '<details id="' + id + '-numbers" class="rx-numbers"><summary>Numbers and fingerprints</summary><dl>' + rows.map(function (r) {
      return '<div><dt>' + esc(r[0]) + '</dt><dd>' + esc(r[1]) + '</dd></div>';
    }).join('') + '</dl></details>';
  }

  function cardHtml(f, id) {
    var one = f.step === 'done' && f.found.decisions.length === 1 ? f.found.decisions[0] : null;
    var html = '<header><h3>' + esc(titleOf(f)) + '</h3>' + (one ? chip(one) : '') + '</header>';
    if (f.step === 'checking') return html + told('wait', 'Checking this file in your browser…');
    if (f.step === 'waiting') return html + '<p class="rx-small">Not read yet.</p>' + buttons(id, 'Check this file');
    if (f.step === 'unread') return html + told('warn', 'This file could not be loaded (' + esc(f.why) + '). Try again in a moment.') + buttons(id, 'Try again');
    html += standing(f);
    // What a changed file says is worth nothing, so it is not shown.
    if (counts(f)) html += one ? decisionHtml(f, 0) : f.found.decisions.length ? listHtml(f, id) : f.found.manifest.goal === undefined ? '' : plainHtml(f);
    return html + buttons(id, 'Check again') + numbersHtml(f, id);
  }
  function buttons(id, check) {
    return !id || id === 'dropped' ? '' : '<p class="rx-do"><button type="button" class="btn btn-sec" data-do="download" data-file="' + id + '">Download this file</button> <button type="button" class="rx-link" data-do="check" data-file="' + id + '">' + check + '</button> <span class="rx-small" role="status"></span></p>';
  }

  function paintFile(n) { if ($('file-' + n)) paint($('file-' + n), cardHtml(files[n], 'file-' + n)); }

  function paintFiles() {
    var rest = files.filter(function (f) { return f.step === 'waiting'; }).length;
    var html = files.map(function (f, n) { return '<article class="rx-card" id="file-' + n + '"></article>'; }).join('');
    if (files.length >= 200) html = '<p class="rx-small">These are the 200 newest files. Older ones on this link are not listed.</p>' + html;
    html += '<p id="more"' + (rest ? '' : ' hidden') + '><button type="button" class="btn btn-pri" data-do="more">Check the next files</button></p>';
    $('trustFiles').innerHTML = html; // esc-built-html: numbers and fixed words only
    files.forEach(function (f, n) { paintFile(n); });
  }

  function render() {
    var n = files.length;
    $('vendorTitle').textContent = n ? doc.vendor + ' shares ' + plural(n, 'record', 'records') + ' with you' : doc.vendor;
    $('linkLabel').textContent = 'EPI Cloud';
    $('lede').textContent = doc.expires_at ? 'This link works until ' + day(doc.expires_at) + '.' : '';
    document.title = $('vendorTitle').textContent + ' | EPI Cloud';
    $('recordsTitle').textContent = n === 1 ? 'The record' : 'The records';
    $('gate').hidden = true;
    $('trustContent').hidden = false;
    paintFiles();
    paintSummary();
    $('vendorTitle').focus({ preventScroll: true });
  }

  /* ---- checking --------------------------------------------------------------------------------- */

  async function checkFile(n) {
    var f = files[n], url = f.art.content_url || f.art.download_url;
    f.step = 'checking'; f.heard = null; paintFile(n);
    try {
      if (!url) throw new Error('no download offered');
      f.found = await inspect(await fetchBytes(url), f.art.claimed_sha256 || 'missing');
      f.found.art = f.art;
      f.step = 'done';
    } catch (e) {
      f.step = 'unread'; f.found = null; f.why = (e && e.message) || String(e);
    }
    paintFile(n); paintSummary();
  }

  async function hearWitness() {
    var done = files.filter(function (f) { return f.step === 'done'; }), good = done.filter(counts);
    if (hasWitness() && good.length) {
      witness = null; paintSummary();
      try { witness = await askWitness(good.map(function (f) { return f.found; })); } catch (e) { witness = { failed: true }; }
      // Silence of a witness that could not be asked is not "never heard of it".
      if (!witness.complete) witness = { failed: true };
      good.forEach(function (f) { f.heard = witness.failed ? null : compare(f.found, witness); });
    }
    checkedAt = new Date().toISOString();
    done.forEach(function (f) { paintFile(files.indexOf(f)); });
    paintSummary();
  }

  var busy = false;
  /** Checks these files, three at a time, then asks the witness about all of them at once. */
  async function check(numbers) {
    if (busy || !numbers.length) return;
    busy = true;
    try {
      var queue = numbers.slice();
      queue.forEach(function (n) { files[n].step = 'checking'; paintFile(n); });
      paintSummary();
      await Promise.all([0, 1, 2].map(async function () { while (queue.length) await checkFile(queue.shift()); }));
      if ($('more')) $('more').hidden = !files.some(function (f) { return f.step === 'waiting'; });
      await hearWitness();
      var fine = files.filter(function (f) { return f.step === 'done' && stateOf(f) === 'ok'; }).length;
      sendEvent('verified_file', fine + ' of ' + files.length + ' files check out');
    } finally { busy = false; }
  }

  function nextFiles() {
    var bytes = 0, numbers = [];
    files.forEach(function (f, n) {
      if (f.step !== 'waiting' || numbers.length >= AT_ONCE) return;
      bytes += Number(f.art.size_bytes) || 0;
      if (numbers.length && bytes > BYTES_AT_ONCE) return;
      numbers.push(n);
    });
    return numbers;
  }

  async function open() {
    if (opened) return;
    opened = true;
    var status = $('gateStatus'), btn = $('gateBtn'), res;
    status.textContent = 'Opening…';
    try {
      res = await api('');
    } catch (e) {
      opened = false;
      status.textContent = 'EPI Cloud could not be reached. Check your connection and try again.';
      return;
    }
    if (!res.ok) {
      opened = false;
      if (res.status === 404) {
        // Final for this link: trying again cannot help, so it is not offered.
        forgetToken();
        btn.disabled = true;
        status.textContent = 'This link has ended, was withdrawn, or is not complete. Ask the company for a new one.';
      } else {
        status.textContent = 'The records did not load (HTTP ' + res.status + '). Try again in a moment.';
      }
      return;
    }
    doc = await res.json();
    status.textContent = '';
    files = (doc.artifacts || []).map(function (art) { return { art: art, step: 'waiting', found: null, heard: null }; });
    render();
    sendEvent('opened');
    await check(nextFiles());
  }

  /* ---- everything in one file --------------------------------------------------------------------- */

  function packFileName(f, idx, used) {
    var last = String(f.content_url || f.download_url || '').split('#')[0].split('?')[0].split('/').pop() || '';
    // Otherwise goal, date, time and a short hash, so that many records with one goal keep names of their own.
    var at = String(f.sealed_at || '').match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/);
    var base = /\.epi$/i.test(last) ? last :
      safeSlug(f.goal || f.workflow_id || ('file-' + (idx + 1))).slice(0, 48).replace(/-+$/, '') +
      (at ? '-' + at[1] + at[2] + at[3] + '-' + at[4] + at[5] : '') +
      (f.claimed_sha256 ? '-' + String(f.claimed_sha256).slice(0, 8) : '') + '.epi';
    var name = base, n = 1;
    while (used[name]) { n += 1; name = base.replace(/\.epi$/i, '') + '-' + n + '.epi'; }
    used[name] = 1;
    return name;
  }

  function save(blob, name) {
    var objUrl = URL.createObjectURL(blob), a = document.createElement('a');
    a.href = objUrl;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(function () { URL.revokeObjectURL(objUrl); a.remove(); }, 4000);
  }

  var VERIFY = 'epi verify FILE --policy strict --offline';
  var VERIFY_WITNESS = 'epi verify FILE --policy strict --witness-log witness.json --witness-pubkey <PASTE-KEY> --offline';

  function buildPackReadme(folder, packed) {
    var out = [], byKey = {}, keys = [], company = safeSlug(doc.vendor);
    packed.forEach(function (x) {
      var fp = x.found.signer;
      if (!fp) return;
      if (!byKey[fp]) { byKey[fp] = { fp: fp, files: 0, first: folder + '/' + x.name, people: x.found.decisions.length > 0 }; keys.push(byKey[fp]); }
      byKey[fp].files += 1;
    });
    keys.sort(function (a, b) { return b.files - a.files; });
    var people = packed.some(function (x) { return x.found.decisions.length; }), plain = packed.some(function (x) { return !x.found.decisions.length; });
    function say() { Array.prototype.push.apply(out, arguments); }
    say(doc.vendor + ': the records of this link', '='.repeat((doc.vendor + ': the records of this link').length),
      'Company: ' + doc.vendor, 'Downloaded: ' + dayAndTime(new Date().toISOString()), '',
      'Before packing, each file was compared with the record of the link (SHA-256).',
      'Do not take our word for it. Check everything again, offline, from this folder.', '',
      '1. Install the free checker (it needs Python 3.11 or newer)', '', '   pip install epi-recorder', '',
      '2. Make sure that the key is theirs (once)', '');
    if (keys.length) {
      say('   Call ' + doc.vendor + ' on a number you already know, NOT one from this',
        '   folder or from the message it came with. Ask for their fingerprint.', '   It must be:', '');
      keys.forEach(function (k) { say('     ' + groupFp(k.fp) + '   (' + plural(k.files, 'file', 'files') + ')'); });
      if (EXAMPLE) say('', '   This is an example, so there is nobody to call. They would say:', '   ' + doc.example_fingerprint);
      say('', '   If it is the same, tell the checker:', '');
      keys.forEach(function (k, n) {
        say(k.people ? '     epi approvers add "' + k.first + '" --fingerprint "<what they read to you>"'
          : '     epi keys trust "' + k.first + '" --name ' + company + (n ? '-' + (n + 1) : '') + ' --fingerprint "<what they read to you>"');
      });
      say('', '   The checker refuses when what you type is not the key in the file.');
    } else {
      say('   No file here carries a signature, so there is no key to compare, and', '   nobody can say who made them.');
    }
    say('', '3. Check each file', '', '     ' + VERIFY, '');
    if (plain) {
      say('   To compare records with what the outside witness heard as well:', '', '     ' + VERIFY_WITNESS, '',
        '   <PASTE-KEY> is the public key of the EPI witness:',
        '   https://cloud.epilabs.org/.well-known/epi-witness-key.json',
        '   Confirm it another way too, for example from your contract.',
        '   NEVER trust the witness_pubkey printed inside witness.json: it came in the',
        '   same folder as the stamps, so a forger would put in their own. Without the',
        '   right key the checker answers STAMP NOT CONFIRMED, never WITNESSED. If the',
        '   answer does not say "verified witness receipt", it proves nothing about the',
        '   witness.',
        '   Each line of witness.json carries a signed receipt of its own. That no line',
        '   is missing is shown by the signed daily checkpoints, not by this folder.', '');
    }
    if (people) {
      say('   For decisions of people, epi-recorder 4.13.1 and older cannot compare with',
        '   the witness yet. The page of this link does it in your browser.', '');
    }
    say('4. What to expect', '', '   Before step 2 the checker answers FAIL ("Identity unknown"). That means it',
      '   cannot say who signed, not that a file was changed.');
    if (plain) say('   A record can also get WARN, with the reason next to it, for example when it', '   does not say what it was meant to capture. That is not a changed file either.');
    say('');
    packed.forEach(function (x) {
      var f = x.art, broken = !x.found.signer && x.found.problems.some(function (q) { return q.state === 'bad'; });
      say('   ' + folder + '/' + x.name, '     sha256 ' + x.found.sha);
      var about = [x.found.manifest.goal || f.goal, x.found.manifest.created_at ? 'signed ' + dayAndTime(x.found.manifest.created_at) : ''].filter(Boolean).join(', ');
      if (about) say('     ' + about);
      if (x.found.signer) say('     signed with the key ' + groupFp(x.found.signer));
      say('     expect: ' + (broken ? 'FAIL. The file is not as it was signed. Do not rely on it.'
        : !x.found.signer ? 'FAIL. The file is not signed, so nobody can say who made it.'
        : x.found.problems.some(function (q) { return q.state === 'bad'; }) ? 'a problem with a decision: ' + x.found.problems[0].text
        : x.found.decisions.length ? 'PASS, after step 2.' : 'PASS or WARN, after step 2.') + (x.found.decisions.length || broken || !x.found.signer ? ''
        : f.witness_status === 'witnessed' ? ' With the witness: WITNESSED.'
        : f.witness_status === 'different_version' ? ' With the witness: FAIL, MISMATCH. It heard of another version. Ask them.'
        : ' With the witness: FAIL, "never reported to your witness log". Ask them why.'));
    });
    say('', 'What is in this folder',
      '   trust.json     what the link showed: company, files, registered keys',
      '   witness.json   what the witness heard, each line with its signed receipt',
      '   MANIFEST.json  name and SHA-256 of every file', '');
    return out.join('\n');
  }

  async function downloadPack() {
    var status = $('packStatus'), btn = $('packBtn');
    if (!doc) return;
    btn.disabled = true;
    status.className = 'status-line';
    status.textContent = 'Collecting the files…';
    try {
      if (typeof JSZip === 'undefined') throw new Error('the packer did not load; try again in a moment');
      var wres = await api('/witness-lines');
      if (!wres.ok) throw new Error('what the witness heard could not be loaded (HTTP ' + wres.status + ')');
      var heardLines = await wres.json(), folder = safeSlug(doc.vendor), used = {}, packed = [], arts = doc.artifacts || [];
      for (var i = 0; i < arts.length; i++) {
        var url = arts[i].content_url || arts[i].download_url;
        if (!url) throw new Error('one of the files cannot be downloaded');
        status.textContent = 'File ' + (i + 1) + ' of ' + arts.length + '…';
        var buf = await fetchBytes(url), actual = await sha256(buf), claimed = String(arts[i].claimed_sha256 || '').toLowerCase();
        if (!claimed || actual !== claimed) throw new Error('one of the files does not match its record (sha256 ' + (claimed || 'missing') + '), so nothing was packed');
        packed.push({ name: packFileName(arts[i], i, used), buf: buf, art: arts[i], found: await inspect(buf, claimed) });
      }
      // The records come from one question to the witness, the decisions in them from the other.
      if (packed.some(function (x) { return x.found.decisions.length; })) {
        var more = await askWitness(packed.map(function (x) { return x.found; }));
        if (!more.complete) throw new Error('the witness did not answer completely; try again in a moment');
        var have = new Set((heardLines.lines || []).map(function (l) { return l.inbox + '#' + l.seq; }));
        heardLines.lines = (heardLines.lines || []).concat(more.lines.filter(function (l) { return !have.has(l.inbox + '#' + l.seq); }));
      }
      var zip = new JSZip();
      packed.forEach(function (x) { zip.file(folder + '/' + x.name, x.buf); });
      var shownDoc = Object.assign({}, doc); delete shownDoc.link_label; // the sender's own name for the link stays private
      zip.file('trust.json', JSON.stringify(shownDoc, null, 2) + '\n');
      zip.file('witness.json', JSON.stringify(heardLines, null, 2) + '\n');
      zip.file('README.txt', buildPackReadme(folder, packed));
      zip.file('MANIFEST.json', JSON.stringify(packed.map(function (x) { return { name: folder + '/' + x.name, sha256: x.found.sha }; }), null, 2) + '\n');
      status.textContent = 'Packing…';
      save(await zip.generateAsync({ type: 'blob', compression: 'DEFLATE', streamFiles: true }), folder + '-records.zip');
      status.classList.add('ok');
      status.textContent = 'Downloaded: ' + plural(packed.length, 'file', 'files') + ', each compared with its record.';
      sendEvent('downloaded_pack');
      sendEvent('downloaded_witness');
    } catch (e) {
      status.classList.add('bad');
      status.textContent = 'Not downloaded: ' + (e && e.message ? e.message : e) + '.';
    } finally {
      btn.disabled = false;
    }
  }

  async function downloadOne(n, button) {
    var art = files[n].art, said = button.parentNode.querySelector('[role="status"]');
    said.textContent = '';
    try { save(new Blob([await fetchBytes(art.content_url || art.download_url)], { type: 'application/octet-stream' }), packFileName(art, n, {})); }
    catch (e) { said.textContent = 'It could not be loaded (' + e.message + ').'; }
  }

  /* ---- a file that came another way ----------------------------------------------------------------- */

  async function checkDropped(blob) {
    var box = $('dropResult');
    box.innerHTML = '<div class="rx-card">' + told('wait', 'Checking the file on this device…') + '</div>'; // static-html
    var found = await inspect(await blob.arrayBuffer(), null);
    var twin = files.find(function (f) { return String(f.art.claimed_sha256 || '').toLowerCase() === found.sha; });
    // Only what the link already asked about: nothing of a file from elsewhere is sent anywhere.
    var f = { art: { goal: blob.name }, step: 'done', found: found, heard: twin ? twin.heard : null };
    paint(box, '<div class="rx-card">' + told(twin ? 'ok' : 'info', twin ? 'This is a file of this link: “' + esc(titleOf(twin)) + '”.' : 'This file is not on this link, so the witness was not asked about it.') + cardHtml(f, 'dropped') + '</div>');
    sendEvent('verified_file', found.problems.some(function (x) { return x.state === 'bad'; }) ? 'a file does not check out' : 'a file checks out');
  }

  /* ---- buttons --------------------------------------------------------------------------------------- */

  $('trustContent').addEventListener('click', function (e) {
    var b = e.target.closest('[data-do]');
    if (!b) return;
    var what = b.getAttribute('data-do'), n = Number((b.getAttribute('data-file') || '').slice(5));
    if (what === 'confirm' || what === 'unconfirm') { confirmKey(b.getAttribute('data-key'), what === 'confirm'); paintSummary(); }
    else if (what === 'check') check([n]);
    else if (what === 'more') check(nextFiles());
    else if (what === 'ask-again') hearWitness();
    else if (what === 'all') { files[n].all = true; paintFile(n); }
    else if (what === 'download') downloadOne(n, b);
  });
  $('packBtn').addEventListener('click', downloadPack);
  $('printBtn').addEventListener('click', function () { window.print(); });
  // On paper nobody can ask for the rest of a long list, and the fingerprint ties the paper to the file.
  var unfolded = [];
  window.addEventListener('beforeprint', function () {
    files.forEach(function (f, n) { if (f.step === 'done' && f.found.decisions.length > LIST_FIRST && !f.all) { f.all = true; paintFile(n); } });
    unfolded = Array.from(document.querySelectorAll('.rx-numbers:not([open])'));
    unfolded.forEach(function (d) { d.open = true; });
  });
  window.addEventListener('afterprint', function () { unfolded.forEach(function (d) { d.open = false; }); });

  var zone = $('dropZoneEl'), input = $('fileInput');
  zone.addEventListener('click', function () { input.click(); });
  zone.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
  input.addEventListener('change', function () { if (input.files[0]) checkDropped(input.files[0]); });
  ['dragover', 'dragenter'].forEach(function (t) { zone.addEventListener(t, function (e) { e.preventDefault(); }); });
  zone.addEventListener('drop', function (e) {
    e.preventDefault();
    if (e.dataTransfer && e.dataTransfer.files[0]) checkDropped(e.dataTransfer.files[0]);
  });

  var gate = $('gateBtn');
  if (!SLUG) {
    $('gateStatus').textContent = 'This link is not complete. Ask the company for a new one.';
    gate.disabled = true;
  } else if (!TOKEN && !EXAMPLE) {
    $('gateStatus').textContent = 'The part of the link after the # is missing. Open the link from the message you received, all of it.';
    gate.disabled = true;
  } else {
    gate.addEventListener('click', function () {
      open().catch(function (e) {
        opened = false;
        $('gateStatus').textContent = 'The records could not be opened: ' + e.message;
      });
    });
  }
})();
