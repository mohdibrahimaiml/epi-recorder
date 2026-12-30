/* Decisions that people signed on their own device (Face ID, fingerprint, PIN).
 *
 * Reads them from the sealed steps and checks them here, in the browser, with
 * nothing uploaded: each signature, the company's own review rules, and that
 * what ran is what was approved. The rules are those of epi_core/passkey.py and
 * epi_core/pre_action.py; tests/test_decisions_js.py holds the two together.
 *
 * A matching signature does not say WHOSE device it was. Comparing the company's
 * approvals fingerprint does, and that needs the free epi tool.
 */
(function (global) {
  'use strict';

  var utf8 = new TextEncoder();
  // A person allows the AI to do one kind of action alone, inside written limits.
  var PERMISSION_TOOL = 'epi.permission';
  var REQUEST_FIELDS = ['version', 'request_id', 'nonce', 'workflow_id', 'agent_host', 'tool', 'args_digest',
    'args_display', 'redacted_fields', 'context_digest', 'vendor_description', 'release_ref', 'requested_at',
    'expires_at', 'producer_public_key'];
  var KEY_FILE_FIELDS = ['version', 'request_id', 'request_digest', 'decision', 'approver', 'key_fingerprint',
    'public_key', 'signed_on_host', 'reason', 'signed_at', 'auto'];

  /** RFC 8785 canonical JSON. Refuses numbers this browser cannot hold exactly. */
  function jcs(v) {
    if (v === null || typeof v === 'boolean' || typeof v === 'string') return JSON.stringify(v);
    if (typeof v === 'number') {
      if (!Number.isFinite(v) || (Number.isInteger(v) && !Number.isSafeInteger(v))) throw new Error('number too large');
      return JSON.stringify(v);
    }
    if (Array.isArray(v)) return '[' + v.map(jcs).join(',') + ']';
    return '{' + Object.keys(v).sort().map(function (k) { return JSON.stringify(k) + ':' + jcs(v[k]); }).join(',') + '}';
  }

  function has(object, name) { return Object.prototype.hasOwnProperty.call(object || {}, name); }
  function filled(v) { return !!v && typeof v === 'object' && Object.keys(v).length > 0; }
  function list(v) { return Array.isArray(v) ? v : []; }
  function pick(from, fields) {
    var out = {};
    fields.forEach(function (f) { out[f] = has(from, f) ? from[f] : null; });
    return out;
  }

  async function sha256(bytes) { return new Uint8Array(await global.crypto.subtle.digest('SHA-256', bytes)); }
  function hex(bytes) { return Array.from(bytes, function (b) { return b.toString(16).padStart(2, '0'); }).join(''); }
  function unhex(text) {
    if (!/^([0-9a-f]{2})+$/i.test(text)) throw new Error('not hex');
    return Uint8Array.from(String(text).match(/../g), function (b) { return parseInt(b, 16); });
  }
  async function hashText(text) { return hex(await sha256(utf8.encode(text))); }
  function digest(v) { return hashText(jcs(v)); }

  function b64u(bytes) {
    return btoa(String.fromCharCode.apply(null, bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }
  function unb64u(text) {
    var bytes = Uint8Array.from(atob(String(text).replace(/-/g, '+').replace(/_/g, '/')), function (c) { return c.charCodeAt(0); });
    if (b64u(bytes) !== text) throw new Error('not base64url');
    return bytes;
  }
  function joined(a, b) {
    var out = new Uint8Array(a.length + b.length);
    out.set(a); out.set(b, a.length);
    return out;
  }

  async function ed25519(publicHex, signatureHex, message) {
    var key = await global.crypto.subtle.importKey('raw', unhex(publicHex), { name: 'Ed25519' }, false, ['verify']);
    return global.crypto.subtle.verify({ name: 'Ed25519' }, key, unhex(signatureHex), message);
  }

  /** ECDSA signatures arrive as DER; the browser wants r and s side by side. */
  function sideBySide(der) {
    var out = new Uint8Array(64), at = 2;
    if (der[0] !== 0x30 || der[1] !== der.length - 2) throw new Error('bad signature');
    for (var half = 1; half <= 2; half++) {
      var size = der[at + 1], part = der.slice(at + 2, at + 2 + size);
      if (der[at] !== 0x02 || !size || part.length !== size) throw new Error('bad signature');
      if (part[0] === 0) part = part.slice(1);
      if (part.length > 32) throw new Error('bad signature');
      out.set(part, 32 * half - part.length);
      at += 2 + size;
    }
    if (at !== der.length) throw new Error('bad signature');
    return out;
  }

  /** The two kinds of key that phones and laptops make. Returns its full id, or null. */
  async function deviceKeyId(jwk, kind) {
    var fields = Object.keys(jwk || {}).sort().join();
    if (kind === 'webauthn-es256' && jwk.kty === 'EC' && jwk.crv === 'P-256' && fields === 'crv,kty,x,y') {
      var x = unb64u(jwk.x), y = unb64u(jwk.y);
      return x.length === 32 && y.length === 32 ? hex(await sha256(joined(Uint8Array.of(4), joined(x, y)))) : null;
    }
    if (kind === 'webauthn-rs256' && jwk.kty === 'RSA' && jwk.e === 'AQAB' && fields === 'e,kty,n') {
      var n = unb64u(jwk.n);
      return n.length >= 256 && n.length <= 512 && n[0] >= (n.length === 256 ? 128 : 1) && n[n.length - 1] % 2 ? digest(jwk) : null;
    }
    return null;
  }

  async function deviceSignatureHolds(jwk, signature, message) {
    var how = jwk.kty === 'EC' ? { name: 'ECDSA', namedCurve: 'P-256', hash: 'SHA-256' } : { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' };
    var key = await global.crypto.subtle.importKey('jwk', jwk, how, false, ['verify']);
    return global.crypto.subtle.verify(how, key, jwk.kty === 'EC' ? sideBySide(signature) : signature, message);
  }

  /** The fingerprint of what a request asks. The request also names one itself, and that may be wrong. */
  async function questionDigest(request) {
    return digest(pick(request, request.version === '1.1.0' ? REQUEST_FIELDS.concat('review') : REQUEST_FIELDS));
  }

  /** Is this still the request the person was asked about? */
  async function requestProblem(request) {
    if (!filled(request)) return 'the request itself is not in the file';
    var shown = request.review;
    if (request.version !== '1.0.0' && request.version !== '1.1.0') return 'the request has an unknown version';
    if ((request.version === '1.1.0') !== filled(shown)) return 'the request was changed after it was signed';
    if (await questionDigest(request) !== request.request_digest) return 'the request was changed after it was signed';
    if (!list(request.redacted_fields).length &&
        await digest({ tool: request.tool, args: request.args_display || {} }) !== request.args_digest) return 'the values shown are not the values signed';
    return null;
  }

  function changesProblem(request, answer) {
    var names = Object.keys(answer.changes || {}), shown = request.review || {};
    if ((answer.decision === 'change') !== names.length > 0) return 'the decision is unclear';
    if (names.length && (list(request.redacted_fields).length || shown.approvals_needed > 1)) return 'values could not be changed here';
    return names.some(function (n) { return list(shown.editable).indexOf(n) < 0 || !has(request.args_display, n); })
      ? 'a value was changed that was not open to change' : null;
  }

  /** Signed with a key file, on a machine that has no phone or browser. */
  async function keyFileProblem(answer) {
    var parts = String(answer.signature || '').split(':');
    if (answer.auto) return 'nobody was asked: auto-approve was on';
    if (answer.version !== '1.0.0' || parts.length !== 3 || parts[0] !== 'ed25519' || parts[1] !== answer.public_key) return 'it is not signed by the key it names';
    return await ed25519(parts[1], parts[2], unhex(await digest(pick(answer, KEY_FILE_FIELDS)))) ? null : 'the signature does not match';
  }

  async function deviceProblem(request, answer) {
    var kind = answer.approval_type, jwk = answer.credential_public_key_jwk, keyId = await deviceKeyId(jwk, kind);
    if (answer.version !== '1.1.0' || !keyId || keyId !== answer.public_key) return 'the key is not one a phone or laptop makes';
    var signed = {
      epi_approval: '1', request_id: request.request_id, request_digest: request.request_digest, args_digest: request.args_digest,
      nonce: request.nonce, tool: request.tool, expires_at: request.expires_at, decision: answer.decision, reason: answer.reason || '',
      changes_digest: filled(answer.changes) ? await digest(answer.changes) : '',
      review_digest: filled(answer.review) ? await digest(answer.review) : '',
      approver: answer.approver, origin: answer.origin, rp_id: answer.rp_id
    };
    var clientBytes = unb64u(answer.client_data_json), client = JSON.parse(new TextDecoder().decode(clientBytes));
    var device = unb64u(answer.authenticator_data), host = new URL(answer.origin).hostname;
    if (client.type !== 'webauthn.get' || client.challenge !== b64u(await sha256(utf8.encode(jcs(signed))))) return 'the device signed something else';
    if (client.origin !== answer.origin || client.crossOrigin || 'topOrigin' in client ||
        (host !== answer.rp_id && !host.endsWith('.' + answer.rp_id)) ||
        device.length < 37 || hex(device.slice(0, 32)) !== await hashText(answer.rp_id)) return 'it was signed on another site';
    if ((device[32] & 5) !== 5) return 'the device did not check who was holding it';
    var parts = String(answer.signature || '').split(':');
    if (parts.length !== 3 || parts[0] !== kind || parts[1] !== answer.credential_id) return 'it is not signed';
    return await deviceSignatureHolds(jwk, unb64u(parts[2]), joined(device, await sha256(clientBytes))) ? null : 'the signature does not match';
  }

  /** Why this answer is not a valid signature over this request, or null. */
  async function signatureProblem(request, answer) {
    if (['approve', 'change', 'deny'].indexOf(answer.decision) < 0) return 'the decision is unclear';
    if (answer.request_id !== request.request_id || answer.request_digest !== request.request_digest) return 'it is for another request';
    var problem = await requestProblem(request) || changesProblem(request, answer);
    if (problem) return problem;
    var onDevice = has(answer, 'approval_type'), at = Date.parse(onDevice ? (answer.review || {}).decided_at : answer.signed_at);
    if (at > Date.parse(request.expires_at)) return 'it was signed after the request had expired';
    return onDevice ? deviceProblem(request, answer) : keyFileProblem(answer);
  }

  /** The approvals server's own signature over its clock. */
  async function receiptHolds(answer) {
    var receipt = answer.receipt;
    if (!filled(receipt) || receipt.response_signature_hash !== await hashText(answer.signature)) return false;
    if (receipt.review_digest !== (filled(answer.review) ? await digest(answer.review) : '')) return false;
    var body = pick(receipt, Object.keys(receipt).filter(function (k) { return k !== 'signature'; }));
    return ed25519(receipt.server_public_key, receipt.signature, utf8.encode('EPI-APPROVAL-RECEIPT-V1\n' + jcs(body)));
  }

  /** Did this approval meet the review rules written in its own request? */
  async function rulesProblem(request, answer) {
    var shown = request.review || {}, rules = shown.rules || {}, facts = answer.review || {}, opened = list(facts.opened);
    var documents = list(shown.documents).map(function (d) { return d.sha256; });
    if (opened.some(function (d) { return documents.indexOf(d) < 0; })) return 'it names documents that were not part of the request';
    if ((rules.open_all_documents || rules.min_seconds) && !await receiptHolds(answer)) return 'its times are not confirmed by the approvals server';
    if (rules.open_all_documents && documents.some(function (d) { return opened.indexOf(d) < 0; })) return 'the rule was to open every document, and not all were opened';
    if ((facts.seconds || 0) < (rules.min_seconds || 0)) return 'the rule was at least ' + time(rules.min_seconds) + ', and it was ' + time(facts.seconds);
    if (list(rules.reason_required).indexOf(answer.decision) >= 0 && !String(answer.reason || '').trim()) return 'the rule was to give a reason, and there is none';
    return null;
  }

  /** Why this permission does not cover this request, or null. */
  function permissionProblem(permission, request) {
    var terms = permission.args_display || {}, shown = request.args_display || {}, review = request.review || {};
    var atMost = terms.at_most || {}, only = terms.only || {};
    if (permission.tool !== PERMISSION_TOOL || list(permission.redacted_fields).length) return 'it cannot be read';
    if ((review.rules || {}).always_a_person) return 'a person always has to decide this one';
    if ((review.approvals_needed || 1) > ((permission.review || {}).approvals_needed || 1)) return review.approvals_needed + ' people decide each of these, and fewer had to sign it';
    if (request.tool !== terms.action) return 'it is for another action';
    if (terms.ai_version && review.model !== terms.ai_version) return 'it is for another version of the AI';
    if (list(request.redacted_fields).length) return 'there are hidden values, so nobody can check the limits';
    var named = new Set(Object.keys(atMost).concat(Object.keys(only), list(terms.any_value))), names = Object.keys(shown);
    if (named.size !== names.length || names.some(function (n) { return !named.has(n); })) return 'there are other values than it names';
    var over = Object.keys(atMost).find(function (n) {
      return typeof shown[n] !== 'number' || typeof atMost[n] !== 'number' || !(shown[n] >= 0 && shown[n] <= atMost[n]);
    });
    if (over !== undefined) return over + ' is outside its limit';
    var other = Object.keys(only).find(function (n) {
      return ['string', 'boolean'].indexOf(typeof shown[n]) < 0 || list(only[n]).indexOf(shown[n]) < 0;
    });
    if (other !== undefined) return other + ' is not one it allows';
    return Date.parse(request.requested_at) <= Date.parse(permission.expires_at) ? null : 'it had ended';
  }

  /** It ran and no person answered, but it names the signed permission it ran under. */
  function aloneProblem(item, run, permissions) {
    var permission = permissions.get(run.permission);
    if (!permission) return 'it ran without a person, and the file holds no valid signed permission for it';
    if (permission.answers.some(function (a) { return a.at > run.at; })) return 'the permission was signed after it ran';
    if (permission.ended && permission.ended.at < run.at) return 'the permission had already been stopped';
    var outside = permissionProblem(permission.request, item.request);
    if (outside) return 'the signed permission does not cover it: ' + outside;
    return run.args_digest !== item.request.args_digest ? 'it ran with other values than the permission was checked against' : null;
  }

  /** What is wrong with how the decision was used, or null. */
  async function useProblem(item, permissions) {
    var request = item.request, shown = request.review || {}, needed = shown.approvals_needed || 1;
    var answers = item.answers.map(function (a) { return a.body; }), run = item.runs[0] || item.call;
    if (item.repeated || item.runs.length > 1 || (needed === 1 && answers.length > 1)) return 'this request was used more than once';
    if (item.test) {
      var note = { kind: String(item.test.kind), expected: String(item.test.expected), salt: String(item.test.salt) };
      if (note.kind !== 'check' || await hashText('EPI-REVIEW-KIND-V1\n' + jcs(note)) !== shown.seal) return 'it was not sealed as a test when the person was asked';
      return run ? 'something ran on a planted test' : null;
    }
    if (answers.some(function (a) { return a.decision === 'deny'; })) return run ? 'a person said no and it ran anyway' : null;
    var people = Math.min(
      new Set(answers.map(function (a) { return a.credential_id || a.public_key; })).size,
      new Set(answers.map(function (a) { return a.approver; })).size);
    var few = people < needed ? needed + ' people had to approve, and ' + people + ' did' : null;
    if (request.tool === PERMISSION_TOOL && !run && !item.stopped) return few;
    if (!run) return item.stopped ? null : 'the file does not say what happened next';
    if (!answers.length) return run.permission ? aloneProblem(item, run, permissions) : 'it ran and nobody had answered';
    if (few) return few;
    if (item.answers.some(function (a) { return a.at > run.at; })) return 'it ran before it was approved';
    var changes = Object.assign.apply(null, [{}].concat(answers.map(function (a) { return a.changes || {}; })));
    var approved = filled(changes) ? await digest({ tool: request.tool, args: Object.assign({}, request.args_display, changes) }) : request.args_digest;
    if (!run.args_digest) return 'the file does not say which values it ran with';
    return run.args_digest !== approved ? 'it ran with other values than the approved ones' : null;
  }

  function time(seconds) {
    var s = Math.max(0, Math.floor(Number(seconds) || 0));
    return s < 60 ? s + 's' : Math.floor(s / 60) + 'm ' + String(s % 60).padStart(2, '0') + 's';
  }

  async function checked(check) {
    try { return await check(); } catch (e) {
      return e && e.name === 'NotSupportedError' ? 'this browser cannot check it. Run epi verify' : 'it cannot be read';
    }
  }

  function collect(text) {
    var steps = String(text || '').split('\n').map(function (line) {
      try { return JSON.parse(line); } catch (e) { return null; }
    }).map(function (step, at) { return { at: at, kind: step && step.kind, c: (step && step.content) || {} }; });
    var found = new Map();
    function add(id, at, request) {
      found.set(id, { id: id, at: at, request: request, answers: [], runs: [], call: null, stopped: false, test: null, repeated: false, ended: null });
    }
    /** The software writes a permission next to every action it covers. That is one permission. */
    function again(item, first, second) {
      try { return (item.request || {}).tool === PERMISSION_TOOL && jcs(first) === jcs(second); } catch (e) { return false; }
    }
    steps.forEach(function (s) {
      var id = String(s.c.request_id || ''), known = found.get(id);
      if (s.kind !== 'approval.request') return;
      if (!known) add(id, s.at, s.c); else if (!again(known, known.request, s.c)) known.repeated = true;
    });
    steps.forEach(function (s) {
      var id = String((s.kind === 'tool.call' ? s.c.approval_request_id : s.c.request_id) || '');
      // An answer or an action whose request is missing.
      if ((s.kind === 'approval.response' || s.kind === 'approval.executed') && id && !found.has(id)) add(id, -1, null);
      var item = found.get(id);
      if (!item) return;
      var run = { at: s.at, args_digest: s.c.args_digest, permission: String(s.c.permission || ''), when: s.c.executed_at || null };
      if (s.kind === 'approval.response' && s.c.response) {
        if (!item.answers.some(function (a) { return again(item, a.body, s.c.response); })) item.answers.push({ at: s.at, body: s.c.response });
      } else if (s.kind === 'approval.executed') item.runs.push(run);
      else if (s.kind === 'approval.ended') item.ended = item.ended || { at: s.at, why: String(s.c.reason || 'no reason given') };
      else if (s.kind === 'approval.blocked' || s.kind === 'approval.args_mismatch') item.stopped = true;
      else if (s.kind === 'approval.check') item.test = item.test || s.c;
      else if (s.kind === 'tool.call' && s.at > item.at && !item.call) item.call = run;
    });
    return Array.from(found.values());
  }

  var WORDS = { approve: 'approved', change: 'approved with changes', deny: 'said no' };

  /** What the two buttons said, by decision, when the software that asked gave both a name.
   *  "Approved" next to "Decline Ana's loan?" can be read as: she gets it. The company chose these words:
   *  they stand next to a yes or a no of our own, never instead of it. There are none for a change:
   *  whoever sets "decision" to approve did not press "Decline the loan". */
  function buttonWords(shown) {
    var fit = [shown.yes, shown.no].every(function (text) { return typeof text === 'string' && text.trim() && Array.from(text).length <= 60; });
    return fit ? { approve: shown.yes, deny: shown.no } : null;
  }

  /** What a person changed, "amount 480 → 320", or nothing when that is too long for one line. */
  function changeWords(values, changes) {
    function text(v) { return v === true ? 'yes' : v === false ? 'no' : v !== null && typeof v === 'object' ? JSON.stringify(v) : String(v); }
    var each = Object.keys(changes).map(function (n) { return n + ' ' + text(values[n]) + ' → ' + text(changes[n]); }).join(', ');
    return Array.from(each).length <= 60 ? each : '';
  }

  function sentence(answer, buttons, changed) {
    var facts = answer.review, line = (answer.approver || 'Someone') + ' ' + (WORDS[answer.decision] || 'answered');
    if (has(buttons, answer.decision)) line += ' (“' + buttons[answer.decision] + '”)';
    if (buttons && changed && answer.decision === 'change') line += ' (' + changed + ')';
    if (facts) line += ' after ' + time(facts.seconds);
    if (facts && facts.documents_total) line += ', opened ' + list(facts.opened).length + ' of ' + facts.documents_total + ' documents';
    return line + (answer.reason ? ': ' + answer.reason : '');
  }

  /** What a permission allows, in plain lines. The words of epi verify. */
  function permissionLines(item) {
    var request = item.request, terms = request.args_display || {}, atMost = terms.at_most || {}, only = terms.only || {};
    var limits = Object.keys(atMost).map(function (n) { return n + ' up to ' + atMost[n]; })
      .concat(Object.keys(only).map(function (n) {
        return n + ' is ' + list(only[n]).map(function (v) { return v === true ? 'yes' : v === false ? 'no' : v; }).join(' or ');
      }));
    var mistakes = terms.stop_after_mistakes;
    return [
      (terms.software || 'The AI') + ' may do ' + (terms.action || 'this') + ' alone until ' + String(request.expires_at || '').slice(0, 10),
      limits.length ? 'only when ' + limits.join(' and ') : 'whatever the values are',
      limits.length && list(terms.any_value).length ? 'not limited: ' + terms.any_value.join(', ') : '',
      terms.ai_version ? 'only this version of the AI: ' + terms.ai_version : 'the version of the AI is not checked',
      terms.most_per_day ? 'at most ' + terms.most_per_day + ' a day' : '',
      terms.spot_check_one_in ? '1 in ' + terms.spot_check_one_in + ', picked at random, still goes to a person' : '',
      mistakes ? 'it ends after ' + mistakes + (mistakes === 1 ? ' mistake' : ' mistakes') + ' found that way' : '',
      item.ended ? 'it was stopped: ' + item.ended.why : ''
    ].filter(Boolean);
  }

  function saidNo(item) { return item.answers.some(function (a) { return a.body.decision === 'deny'; }); }

  function saidAt(answer) { return (answer.review || {}).decided_at || answer.signed_at || null; }

  async function judged(item, permissions) {
    var request = item.request || {}, shown = request.review || {}, bodies = item.answers.map(function (a) { return a.body; });
    var counts = !item.test && !saidNo(item), run = item.runs[0], permission = run && permissions.get(run.permission);
    var ran = run || item.call, buttons = buttonWords(shown), values = request.args_display || {};
    var changes = Object.assign.apply(null, [{}].concat(bodies.map(function (a) { return a.changes || {}; })));
    var changed = changeWords(values, changes);
    var facts = list(shown.facts).map(String), own = new Set(facts);
    return {
      // What it says, for a page that shows it or compares it with a witness.
      id: item.id,
      digest: await questionDigest(request).catch(function () { return null; }),
      args_digest: request.args_digest || null,
      action: String(request.tool || '').replace(/_/g, ' '),
      values: values,
      hidden: list(request.redacted_fields),
      changes: changes,
      changed: changed,
      says: String(shown.ai_says || ''),
      // The AI's own reasons. `because` holds the company's facts too, for pages that do not know them.
      because: list(shown.because).map(String).filter(function (line) { return !own.has(line); }),
      facts: facts,
      asked: request.requested_at || null,
      needed: shown.approvals_needed || 1,
      stopped: item.stopped,
      done: ran ? { when: ran.when || null, args_digest: ran.args_digest || null } : null,
      allowed: !bodies.length && permission
        ? { from: permission.answers.map(function (a) { return saidAt(a.body); }).sort().pop() || null, until: permission.request.expires_at || null } : null,
      buttons: buttons,
      question: String(shown.question || (request.tool ? 'Allow ' + String(request.tool).replace(/_/g, ' ') + '?' : 'Unknown request')),
      ran: item.runs.length > 0 || !!item.call,
      test: item.test ? (!bodies.length ? 'nobody answered' : bodies[0].decision === 'approve' ? 'missed' : 'caught') : null,
      // Done by the AI alone: who allowed that. Never shown as if a person had looked.
      alone: !bodies.length && permission ? permission.answers.map(function (a) { return a.body.approver; }).join(' and ') : null,
      permission: request.tool === PERMISSION_TOOL ? permissionLines(item) : null,
      problem: await checked(async function () { return await requestProblem(request) || useProblem(item, permissions); }),
      answers: await Promise.all(bodies.map(async function (answer) {
        var facts = answer.review || {};
        return {
          who: String(answer.approver || 'Someone'),
          role: String(facts.role || ''),
          decision: answer.decision,
          reason: String(answer.reason || ''),
          when: saidAt(answer),
          took: has(facts, 'seconds') ? time(facts.seconds) : '',
          opened: list(facts.opened).length,
          documents: facts.documents_total || 0,
          device: has(answer, 'approval_type'),
          signature: await hashText(String(answer.signature || '')),
          line: sentence(answer, buttons, changed),
          problem: await checked(async function () {
            return await signatureProblem(request, answer) || (counts ? rulesProblem(request, answer) : null);
          })
        };
      }))
    };
  }

  /** Every decision in steps.jsonl: what was asked, who answered, and anything wrong. */
  async function read(text) {
    var items = collect(text), permissions = new Map(), results = new Map();
    // Permissions first: the actions done under one lean on what is found here.
    var signed = items.filter(function (item) { return (item.request || {}).tool === PERMISSION_TOOL; });
    var others = items.filter(function (item) { return signed.indexOf(item) < 0; });
    async function judge(some) {
      var found = await Promise.all(some.map(function (item) { return judged(item, permissions); }));
      some.forEach(function (item, n) { results.set(item, found[n]); });
    }
    await judge(signed);
    signed.forEach(function (item) {
      var result = results.get(item);
      var holds = !result.problem && result.answers.length && result.answers.every(function (a) { return !a.problem; });
      if (holds && !saidNo(item) && !item.stopped && !item.runs.length) permissions.set(item.id, item);
    });
    await judge(others);
    return items.map(function (item) { return results.get(item); });
  }

  // Two companies' clocks never agree to the second.
  var CLOCKS_DIFFER = 5 * 60 * 1000;

  /** One decision from read(), next to what an outside witness heard about it. The rules of
   *  epi_core/pre_action.py. `lines` are the witness's reports, each with its received_at.
   *
   *  state: 'same'; 'different' (do not rely on it) or 'missing' (never reported, or in part), with
   *  the reason in `why`; or null: the witness is never told about this kind. A planted test comes
   *  from the approvals server, and so does the signing of a permission; neither is an action of the AI. */
  function heard(decision, lines) {
    function told(type) {
      var known = new Set();
      return lines.filter(function (l) {
        if (l.type !== type || l.request_id !== decision.id) return false;
        // The same report can arrive twice when the network drops. That is one report.
        var report = JSON.stringify(Object.keys(l).filter(function (k) { return k !== 'received_at'; }).sort().map(function (k) { return [k, l[k]]; }));
        return !known.has(report) && known.add(report);
      }).sort(function (a, b) { return Date.parse(a.received_at) - Date.parse(b.received_at); });
    }
    var asked = told('epi.approval_request'), said = told('epi.approval_response'), ran = told('epi.approval_executed');
    var enough = said[Math.min(decision.needed, said.length) - 1], done = decision.done;
    var at = { asked: asked.length ? asked[0].received_at : null, ran: ran.length ? ran[0].received_at : null };
    at.said = decision.answers.map(function (a) {
      var line = said.find(function (l) { return l.signature_hash === a.signature; });
      return line ? line.received_at : null;
    });
    var signed = decision.answers.map(function (a) { return a.signature; });
    function result(state, why) { return { state: state, why: why || null, at: at }; }
    function before(a, b) { return Date.parse(a.received_at) < Date.parse(b.received_at); }
    function says(l, field) { return l[field] !== undefined && l[field] !== null && l[field] !== ''; }
    function other(l, field, known) { return says(l, field) && known.indexOf(l[field]) < 0; }

    if (decision.test || decision.permission) return result(null);
    if (!asked.length && !said.length && !ran.length) return result('missing', 'the witness never heard of this decision');
    if (!decision.digest) return result('missing', 'what the witness heard does not say enough to compare it');
    if (asked.concat(said, ran).some(function (l) { return other(l, 'request_digest', [decision.digest]); })) return result('different', 'the witness heard another question');
    if (said.some(function (l) { return other(l, 'signature_hash', signed); })) return result('different', 'the witness heard an answer that is not in this file');
    if (ran.length > 1) return result('different', 'the witness heard that it ran more than once');
    if (ran.length && !done) return result('different', 'the witness heard that it ran, and the file does not say so');
    // Older software reports the values that were asked for, also when the person changed one. The
    // answer it names is what fixes the values: it signs every change.
    if (ran.length && other(ran[0], 'args_digest', [done.args_digest, decision.args_digest])) return result('different', 'the witness heard that it ran with other values');
    if (ran.length && signed.length && other(ran[0], 'response_signature_hash', signed)) return result('different', 'the witness heard that it ran under another answer');
    if (ran.length && signed.length && !said.length) return result('different', 'the witness heard that it ran, but never heard an answer');
    if (ran.length && enough && before(ran[0], enough)) return result('different', 'the witness heard that it ran before it heard the answer');
    if (said.length && asked.length && before(said[0], asked[0])) return result('different', 'the witness heard the answer before the question');
    if (ran.length && decision.allowed) {
      var first = Date.parse(asked.concat(ran).map(function (l) { return l.received_at; }).sort()[0]);
      if (first > Date.parse(decision.allowed.until) + CLOCKS_DIFFER) return result('different', 'the witness first heard of it after the permission had ended');
      if (first < Date.parse(decision.allowed.from) - CLOCKS_DIFFER) return result('different', 'the witness heard of it before the permission was signed');
    }
    if (!asked.length) return result('missing', 'the witness never heard the question');
    if (said.length < signed.length) return result('missing', 'the witness never heard the answer');
    if (done && !ran.length) return result('missing', 'the witness never heard that it ran');
    // A report that does not say what it is about, or a log without times, proves nothing.
    var names = [[asked.concat(said, ran), 'request_digest'], [said, 'signature_hash'], [ran, 'args_digest'], [asked.concat(said, ran), 'received_at']];
    if (signed.length) names.push([ran, 'response_signature_hash']);
    if (names.some(function (n) { return n[0].some(function (l) { return !says(l, n[1]); }); })) return result('missing', 'what the witness heard does not say enough to compare it');
    return result('same');
  }

  global.epiDecisions = { read: read, heard: heard };
})(typeof window !== 'undefined' ? window : globalThis);
