/**
 * Browser .epi verifier for epilabs.org/verify/ and homepage drop-zone.
 * Classic script (no ES modules). Exposes window.verifyEPI(File|Blob)
 * and window.epiExtractZipBytes / window.epiDetectContainer.
 *
 * Supports:
 *  - envelope-v2 polyglot (magic "<!--" + 128-byte header + optional HTML + ZIP)
 *  - legacy ZIP .epi (starts with PK)
 *  - UTF-8 BOM / small leading junk before magic
 *  - ZIP payload located via EPI_ZIP_PAYLOAD_START marker (never via naive first-PK scan;
 *    embedded JSZip source can contain a false PK\x03\x04 string)
 */
(function (global) {
  'use strict';

  var EPI_ZIP_MARKER = '\n<!-- EPI_ZIP_PAYLOAD_START -->\n';
  var HEADER_SIZE = 128;

  function requireJsZip() {
    if (!global.JSZip) {
      throw new Error('JSZip is required. Check that jszip.min.js loaded.');
    }
    return global.JSZip;
  }

  function toU8(input) {
    if (!input) return new Uint8Array(0);
    if (input instanceof Uint8Array) return input;
    if (input instanceof ArrayBuffer) return new Uint8Array(input);
    if (ArrayBuffer.isView(input)) {
      return new Uint8Array(input.buffer, input.byteOffset, input.byteLength);
    }
    return new Uint8Array(input);
  }

  function hexPreview(u8, n) {
    n = Math.min(n || 16, u8.length);
    var parts = [];
    for (var i = 0; i < n; i++) parts.push(u8[i].toString(16).padStart(2, '0'));
    return parts.join(' ');
  }

  function skipPreamble(u8) {
    var i = 0;
    // UTF-8 BOM
    if (u8.length >= 3 && u8[0] === 0xef && u8[1] === 0xbb && u8[2] === 0xbf) i = 3;
    // Leading CR/LF/TAB/SPACE only (never skip into binary header body)
    while (i < u8.length && (u8[i] === 0x09 || u8[i] === 0x0a || u8[i] === 0x0d || u8[i] === 0x20)) i++;
    return i;
  }

  function isEnvelopeMagicAt(u8, i) {
    return (
      i + 3 < u8.length &&
      u8[i] === 0x3c && // <
      u8[i + 1] === 0x21 && // !
      u8[i + 2] === 0x2d && // -
      u8[i + 3] === 0x2d // -
    );
  }

  function isZipMagicAt(u8, i) {
    // Local file header, empty archive, or spanning marker
    return (
      i + 1 < u8.length &&
      u8[i] === 0x50 &&
      u8[i + 1] === 0x4b &&
      (i + 3 >= u8.length ||
        u8[i + 2] === 0x03 ||
        u8[i + 2] === 0x05 ||
        u8[i + 2] === 0x07 ||
        u8[i + 2] === 0x00)
    );
  }

  function findBytes(u8, needle, from, to) {
    from = from || 0;
    to = to == null ? u8.length : to;
    if (typeof needle === 'string') needle = new TextEncoder().encode(needle);
    var end = Math.min(u8.length, to) - needle.length;
    outer: for (var i = from; i <= end; i++) {
      for (var j = 0; j < needle.length; j++) {
        if (u8[i + j] !== needle[j]) continue outer;
      }
      return i;
    }
    return -1;
  }

  /**
   * Detect container kind. Returns { format, offset } or null.
   * format: 'envelope-v2' | 'legacy-zip'
   */
  function detectContainer(input) {
    var u8 = toU8(input);
    if (u8.length < 4) return null;

    var pre = skipPreamble(u8);
    if (isEnvelopeMagicAt(u8, pre)) return { format: 'envelope-v2', offset: pre };
    if (isZipMagicAt(u8, pre)) return { format: 'legacy-zip', offset: pre };

    // Tolerate small leading junk (email/gateway wrappers, extra BOMs)
    var scanEnd = Math.min(u8.length - 4, pre + 512);
    for (var i = pre; i <= scanEnd; i++) {
      if (isEnvelopeMagicAt(u8, i)) return { format: 'envelope-v2', offset: i };
      if (isZipMagicAt(u8, i)) return { format: 'legacy-zip', offset: i };
    }

    // Marker present ⇒ envelope even if leading bytes were mangled
    var markerAt = findBytes(u8, EPI_ZIP_MARKER, 0, Math.min(u8.length, 8 * 1024 * 1024));
    if (markerAt >= 0) return { format: 'envelope-v2', offset: Math.max(0, markerAt - HEADER_SIZE) };

    return null;
  }

  function readPayloadLength(u8, headerOffset) {
    var view = new DataView(u8.buffer, u8.byteOffset + headerOffset, Math.min(HEADER_SIZE, u8.length - headerOffset));
    // uint64 LE at header offset + 8
    var lo = view.getUint32(8, true);
    var hi = view.getUint32(12, true);
    return lo + hi * 4294967296;
  }

  function extractEnvelopeZip(u8, headerOffset) {
    headerOffset = headerOffset || 0;
    if (u8.length < headerOffset + HEADER_SIZE) {
      throw new Error('EPI envelope header truncated');
    }

    var payloadLength = 0;
    try {
      payloadLength = readPayloadLength(u8, headerOffset);
    } catch (_e) {
      payloadLength = 0;
    }

    // Prefer the official payload sentinel (avoids false PK inside inlined JSZip).
    var scanFrom = headerOffset + HEADER_SIZE;
    var scanTo = Math.min(u8.length, scanFrom + 8 * 1024 * 1024);
    var markerAt = findBytes(u8, EPI_ZIP_MARKER, scanFrom, scanTo);
    var zipStart;
    if (markerAt >= 0) {
      zipStart = markerAt + EPI_ZIP_MARKER.length;
    } else {
      // No viewer shell — payload immediately after 128-byte header
      zipStart = headerOffset + HEADER_SIZE;
    }

    if (payloadLength > 0 && zipStart + payloadLength <= u8.length) {
      var slice = u8.slice(zipStart, zipStart + payloadLength);
      if (slice.length >= 2 && slice[0] === 0x50 && slice[1] === 0x4b) return slice;
    }

    // Length missing/wrong: take from zipStart if it looks like ZIP
    if (zipStart + 4 <= u8.length && u8[zipStart] === 0x50 && u8[zipStart + 1] === 0x4b) {
      return u8.slice(zipStart);
    }

    // Last resort after marker: search forward for a real local-file header,
    // but only after the marker (never in viewer HTML / JSZip source).
    var searchFrom = markerAt >= 0 ? markerAt + EPI_ZIP_MARKER.length : headerOffset + HEADER_SIZE;
    for (var i = searchFrom; i + 4 <= u8.length; i++) {
      if (u8[i] === 0x50 && u8[i + 1] === 0x4b && u8[i + 2] === 0x03 && u8[i + 3] === 0x04) {
        return u8.slice(i);
      }
    }

    throw new Error('EPI envelope ZIP payload not found after header/marker');
  }

  function extractZipBytes(input) {
    var u8 = toU8(input);
    if (!u8 || u8.length < 4) {
      throw new Error('File too small to be a valid .epi');
    }

    var det = detectContainer(u8);
    if (!det) {
      // Helpful diagnostics for HTML 404 pages, text files, etc.
      var pre = skipPreamble(u8);
      if (u8[pre] === 0x3c && u8[pre + 1] === 0x21 && u8[pre + 2] === 0x44) {
        throw new Error(
          'Not a valid .epi file — this looks like an HTML page (e.g. a broken download link), not a sealed artifact. First bytes: ' +
            hexPreview(u8, 16)
        );
      }
      throw new Error(
        'Not a valid .epi file (expected envelope-v2 magic "<!--" or ZIP "PK"). First bytes: ' +
          hexPreview(u8, 16)
      );
    }

    if (det.format === 'legacy-zip') {
      return det.offset === 0 ? u8 : u8.slice(det.offset);
    }

    return extractEnvelopeZip(u8, det.offset);
  }

  function normalizeDatetime(value) {
    if (typeof value !== 'string') return value;
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/.test(value)) return value;
    var normalized = value.replace(/\.\d+/, '');
    if (!normalized.endsWith('Z') && !/[+-]\d{2}:\d{2}$/.test(normalized)) normalized += 'Z';
    return normalized;
  }

  function canonicalJson(value) {
    if (value === null) return 'null';
    if (typeof value === 'string') return JSON.stringify(normalizeDatetime(value));
    if (typeof value !== 'object') return JSON.stringify(value);
    if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']';
    var keys = Object.keys(value).sort();
    return '{' + keys.map(function (k) {
      return JSON.stringify(k) + ':' + canonicalJson(value[k]);
    }).join(',') + '}';
  }

  function isPreJcsSpec(sv) {
    var s = String(sv || '').replace(/^v/i, '');
    var a = s.split(/[^\d]+/).map(function (x) { return parseInt(x, 10) || 0; });
    var maj = a[0] || 0, min = a[1] || 0, pat = a[2] || 0;
    if (maj <= 1) return false;
    if (maj !== 4) return maj < 4;
    if (min !== 4) return min < 4;
    return pat < 1;
  }

  function prepareManifestCopy(manifest) {
    var copy = JSON.parse(JSON.stringify(manifest));
    delete copy.signature;
    if (copy.content_truncated === null || copy.content_truncated === undefined) {
      delete copy.content_truncated;
    }
    if (copy.policy_load_status === null || copy.policy_load_status === undefined) {
      delete copy.policy_load_status;
    }
    if (copy.producer_version === null || copy.producer_version === undefined) {
      delete copy.producer_version;
    }
    delete copy.case_id;
    delete copy.seal_chain;
    delete copy.record_kind;
    delete copy.release;
    delete copy.release_ref;
    delete copy.runtime_components;
    return copy;
  }

  function hexToBytes(hex) {
    if (typeof hex !== 'string' || hex.length % 2 !== 0) throw new Error('Invalid hex');
    var bytes = new Uint8Array(hex.length / 2);
    for (var i = 0; i < hex.length; i += 2) {
      bytes[i / 2] = parseInt(hex.slice(i, i + 2), 16);
    }
    return bytes;
  }

  function base64ToBytes(value) {
    var binary = atob(String(value || '').replace(/\s+/g, ''));
    var bytes = new Uint8Array(binary.length);
    for (var i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    return bytes;
  }

  function decodeSig(value) {
    try {
      return hexToBytes(value);
    } catch (_e) {
      return base64ToBytes(value);
    }
  }

  async function sha256Hex(bufferLike) {
    var digest = await crypto.subtle.digest('SHA-256', bufferLike);
    return Array.from(new Uint8Array(digest)).map(function (b) {
      return b.toString(16).padStart(2, '0');
    }).join('');
  }

  /**
   * Outer polyglot viewer check (envelope-v2 only). Mirrors
   * EPIContainer.verify_polyglot_viewer: reserved_tail[0:32] (header bytes
   * 72..103) is the SHA-256 of the display-layer HTML between the 128-byte
   * header and EPI_ZIP_PAYLOAD_START. A flipped byte there must fail exactly
   * like the CLI (SEAL FAIL - FILE ALTERED). An all-zero hash means a legacy
   * seal whose display layer is not covered (informational note only).
   *
   * Returns { fail: bool, detail: string|null, note: string|null }.
   * detail/note are plain text: callers must escape before rendering.
   * This is the single implementation: home-verify.js and every page that
   * calls verifyEPI() use it (window.epiVerifyPolyglotViewer).
   */
  async function verifyPolyglotViewer(input, headerOffset) {
    try {
      var all = toU8(input);
      var off = headerOffset || 0;
      var u8 = off ? all.subarray(off) : all;
      if (u8.length < HEADER_SIZE || !isEnvelopeMagicAt(u8, 0)) {
        return { fail: false, detail: null, note: null };
      }
      var tail = u8.subarray(72, 128);
      var allZero = true, padZero = true, i;
      for (i = 0; i < 32; i++) { if (tail[i] !== 0) { allZero = false; break; } }
      for (i = 32; i < 56; i++) { if (tail[i] !== 0) { padZero = false; break; } }
      // Non-zero padding: not the reserved_tail layout this check covers.
      if (!padZero) return { fail: false, detail: null, note: null };
      var idx = findBytes(u8, EPI_ZIP_MARKER, HEADER_SIZE);
      var viewerBytes = idx === -1 ? null : u8.subarray(HEADER_SIZE, idx);
      // The header's HTML comment is closed by " -->\n" before the viewer.
      if (viewerBytes && viewerBytes.length >= 5 && viewerBytes[0] === 0x20 && viewerBytes[1] === 0x2d &&
          viewerBytes[2] === 0x2d && viewerBytes[3] === 0x3e && viewerBytes[4] === 0x0a) {
        viewerBytes = viewerBytes.subarray(5);
      }
      if (allZero) {
        if (viewerBytes && viewerBytes.length > 0) {
          return { fail: false, detail: null, note: 'Display layer (embedded viewer) not integrity-covered (legacy seal)' };
        }
        return { fail: false, detail: null, note: null };
      }
      if (!viewerBytes) {
        return { fail: true, detail: 'polyglot viewer hash present in envelope header but no outer viewer HTML found', note: null };
      }
      var actual = await sha256Hex(viewerBytes.slice());
      var claimed = '';
      for (var c = 0; c < 32; c++) claimed += tail[c].toString(16).padStart(2, '0');
      if (actual !== claimed) {
        return { fail: true, detail: 'polyglot viewer HTML hash mismatch (display layer may have been tampered)', note: null };
      }
      return { fail: false, detail: null, note: null };
    } catch (e) {
      // Fail closed: an unexpected error must never read as a pass.
      return { fail: true, detail: 'polyglot viewer check error: ' + (e && e.message ? e.message : e), note: null };
    }
  }

  // What is in the archive, or in manifest.json, although the seal does not cover it.
  // The same rule as EPIContainer.verify_integrity in epi_core/container.py. An unsigned
  // seal_chain at the top level is ignored there, so it is not reported here.
  var MEMBER_FIELDS = {
    case_id: 'artifacts/case_id.json',
    record_kind: 'artifacts/record_kind.json',
    release: 'release.json',
    release_ref: 'artifacts/release_ref.json',
    runtime_components: 'artifacts/release_ref.json',
    seal_chains: 'artifacts/seal_chains.json'
  };
  // Written after the seal on purpose, under exactly these names: reviews, their timestamps, the receipt.
  var ADDED_LATER = /^(review(_index)?\.json|reviews\/[^\/]+\.json|review_timestamps\/[^\/]+\.json|artifacts\/scitt\/(statement|receipt)\.cbor)$/;

  function sortedJson(value) {
    if (Array.isArray(value)) return '[' + value.map(sortedJson).join(',') + ']';
    if (value && typeof value === 'object') {
      return '{' + Object.keys(value).filter(function (key) { return value[key] !== null; }).sort().map(function (key) {
        return JSON.stringify(key) + ':' + sortedJson(value[key]);
      }).join(',') + '}';
    }
    return JSON.stringify(value);
  }

  // Since 4.2.0 every packer lists the viewer and VERIFY.txt too. The version is inside the signature.
  function listsEveryPart(manifest) {
    var spec = (String(manifest.spec_version || '').match(/\d+/g) || []).map(Number);
    return spec[0] > 4 || (spec[0] === 4 && spec[1] >= 2);
  }

  async function epiUnsignedEntries(zip, manifest) {
    var found = {};
    var listed = manifest.file_manifest || {};
    var has = function (name) { return Object.prototype.hasOwnProperty.call(listed, name); };
    var allowed = ['mimetype', 'manifest.json'];
    if (!listsEveryPart(manifest)) allowed = allowed.concat(['viewer.html', 'VERIFY.txt']);
    Object.keys(zip.files).forEach(function (name) {
      if (has(name) || zip.files[name].dir || allowed.indexOf(name) >= 0 || ADDED_LATER.test(name)) return;
      found[name] = 'Extra file not in manifest';
    });
    for (var field in MEMBER_FIELDS) {
      if (manifest[field] === undefined || manifest[field] === null) continue;
      var path = MEMBER_FIELDS[field];
      var member = has(path) ? zip.file(path) : null;
      var signed;
      try {
        signed = member ? JSON.parse(await member.async('string'))[field] : undefined;
      } catch (_e) {
        signed = undefined;
      }
      if (signed === undefined || sortedJson(signed) !== sortedJson(manifest[field])) {
        found['manifest.json: ' + field] = 'Not covered by the signature';
      }
    }
    return found;
  }

  function toHex(bytes) {
    return Array.from(bytes).map(function (b) { return b.toString(16).padStart(2, '0'); }).join('');
  }

  var CRC = null;
  function crc32(bytes) {
    var i, k, c;
    if (!CRC) {
      CRC = [];
      for (i = 0; i < 256; i++) { for (c = i, k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; CRC.push(c); }
    }
    for (c = -1, i = 0; i < bytes.length; i++) c = CRC[(c ^ bytes[i]) & 255] ^ (c >>> 8);
    return ~c >>> 0;
  }

  // The unpacked bytes, or null where the browser cannot unpack by itself. Unlike JSZip, it
  // refuses a packed part that is followed by something else.
  async function unpacked(part) {
    if (part.method === 0) return part.data;
    if (typeof DecompressionStream === 'undefined') return null;
    var stream;
    try { stream = new DecompressionStream('deflate-raw'); } catch (_e) { return null; }
    return new Uint8Array(await new Response(new Blob([part.data]).stream().pipeThrough(stream)).arrayBuffer());
  }

  /* Every byte of a file has an owner.
   * The header, the page in front and the archive's own bookkeeping are not signed, so each must say
   * what the signed part says, and nothing may stand between them. These are the rules of EPIContainer
   * in epi_core/container.py: no page may call a file unchanged that `epi verify` refuses.
   * Returns { what: why }, like epiUnsignedEntries. */
  async function epiForeignBytes(input, manifest) {
    var all = toU8(input), archive = all, page = null, found = {}, listed = manifest.file_manifest || {};
    var signed = function (name) { return Object.prototype.hasOwnProperty.call(listed, name); };
    var say = function (what, why) { if (!found[what]) found[what] = why; return found; };
    var envelope = isEnvelopeMagicAt(all, 0);

    if (envelope) {
      if (all.length < HEADER_SIZE) return say('header', 'Cut off');
      var head = all.subarray(0, HEADER_SIZE), h = new DataView(all.buffer, all.byteOffset, HEADER_SIZE);
      var marker = findBytes(all, EPI_ZIP_MARKER, HEADER_SIZE);
      archive = all.subarray(marker < 0 ? HEADER_SIZE : marker + EPI_ZIP_MARKER.length);
      var made = String(manifest.created_at || '');
      if (!/(Z|[+-]\d{2}:?\d{2})$/i.test(made)) made += 'Z';
      var seconds = (h.getUint32(32, true) + h.getUint32(36, true) * 4294967296) / 1e6;
      if ((head[4] !== 1 && head[4] !== 2) || head[5] !== 1 || head[6] || head[7] || /[^0]/.test(toHex(head.subarray(104))) ||
          toHex(head.subarray(16, 32)) !== String(manifest.workflow_id || '').replace(/-/g, '').toLowerCase() ||
          !(Math.abs(seconds - Date.parse(made) / 1000) <= 1.001)) {
        say('header', 'Not the header of this record');
      }
      if (readPayloadLength(all, 0) !== archive.length || toHex(head.subarray(40, 72)) !== await sha256Hex(archive)) {
        say('header', 'Names another archive');
      }
      var copy = toHex(head.subarray(72, 104)), noCopy = !/[^0]/.test(copy);
      if (marker >= 0) {
        page = all.subarray(HEADER_SIZE + (toHex(all.subarray(HEADER_SIZE, HEADER_SIZE + 5)) === '202d2d3e0a' ? 5 : 0), marker);
        var is = await sha256Hex(page);
        if (signed('viewer.html') ? is !== listed['viewer.html'] : listsEveryPart(manifest)) {
          say('page in front', 'Not the page that was signed');
        }
        if (!noCopy && is !== copy) say('page in front', 'Changed after the seal');
      } else if (!noCopy) {
        say('page in front', 'Taken out after the seal');
      }
    } else {
      // The oldest files start with EPI1 and a short header.
      var from = toHex(all.subarray(0, 4)) === '45504931' ? findBytes(all, 'PK\x03\x04', 0, 68) : 0;
      archive = all.subarray(Math.max(from, 0));
    }

    var size = archive.length, end = size - 22, v = new DataView(archive.buffer, archive.byteOffset, size);
    if (size < 22 || v.getUint32(0, true) !== 0x04034b50) return say('archive', 'Bytes in front of it');
    if (v.getUint32(end, true) !== 0x06054b50 || v.getUint16(end + 20, true)) return say('archive', 'Bytes after it');
    var u16 = function (i) { return v.getUint16(i, true); }, u32 = function (i) { return v.getUint32(i, true); };
    var count = u16(end + 10), directory = u32(end + 16);
    if (count === 0xffff || directory === 0xffffffff) return say('archive', 'Too large to be checked in a browser');
    if (u32(end + 4) || u16(end + 8) !== count || directory + u32(end + 12) !== end) return say('archive', 'Its end does not fit its directory');

    var parts = [], seen = {}, at = directory, i, part, words = new TextDecoder();
    for (i = 0; i < count; i++) {
      if (at + 46 > end || u32(at) !== 0x02014b50) return say('archive', 'Its directory is broken');
      var made = u16(at + 4), rights = u32(at + 38), next = at + 46 + u16(at + 28);
      part = {
        // What is said again in front of the part: flags, method and date, then check sum and sizes.
        again: toHex(archive.subarray(at + 8, at + 16)), numbers: toHex(archive.subarray(at + 16, at + 28)),
        flags: u16(at + 8), method: u16(at + 10), crc: u32(at + 16), packed: u32(at + 20), size: u32(at + 24), head: u32(at + 42),
        rawName: archive.subarray(at + 46, next)
      };
      part.name = words.decode(part.rawName);
      var path = part.name.replace(/\\/g, '/').normalize('NFC').toLowerCase().split('/').filter(function (x) { return x && x !== '.'; });
      var key = path.join('/');
      if (!part.name || /[\0\\]/.test(part.name) || /^([\/\\]|.:)/.test(part.name) || path.indexOf('..') >= 0) return say(part.name || 'archive', 'A name no .epi uses');
      if (seen[' ' + key]) return say(part.name, 'Twice in the archive');
      seen[' ' + key] = true;
      if ((made & 255) > 63 || (made >> 8 !== 0 && made >> 8 !== 3) || u16(at + 6) > 63 || part.flags & ~0x080e ||
          (part.method !== 0 && part.method !== 8) || (part.method === 0 && part.packed !== part.size) ||
          u16(at + 30) || u16(at + 32) || u16(at + 34) || u16(at + 36) > 1 ||
          (/\/$/.test(part.name) ? part.packed || part.size || rights & 0xffef || (rights >>> 28 && rights >>> 28 !== 4)
            : rights & 0xffff || (rights >>> 28 && rights >>> 28 !== 8))) {
        return say(part.name, 'The archive says more about it than any .epi does');
      }
      parts.push(part);
      at = next;
    }
    if (at !== end) return say('archive', 'Its directory is broken');
    // A browser that adds a review writes the folders as well. One with nothing in it says something.
    var names = parts.map(function (p) { return p.name; }).sort();
    for (i = 0; i < names.length; i++) {
      if (/\/$/.test(names[i]) && (names[i + 1] || '').indexOf(names[i]) !== 0) return say(names[i], 'A folder that holds no part of the archive');
    }
    part = parts[0];
    if (!part || part.name !== 'mimetype' || part.method !== 0 || part.flags & 8) return say('archive', 'Packed again after the seal');

    parts.sort(function (a, b) { return a.head - b.head; });
    at = 0;
    for (i = 0; i < parts.length; i++) {
      part = parts[i];
      if (part.head !== at) return say(part.name, 'Bytes in front of it that belong to nothing');
      var start = at + 30 + part.rawName.length, follows = part.flags & 8, numbers = toHex(archive.subarray(at + 14, at + 26));
      if (start > directory || u32(at) !== 0x04034b50 || u16(at + 4) > 63 || toHex(archive.subarray(at + 6, at + 14)) !== part.again ||
          !(numbers === part.numbers || (follows && !/[^0]/.test(numbers))) || u16(at + 28) ||
          u16(at + 26) !== part.rawName.length || toHex(archive.subarray(at + 30, start)) !== toHex(part.rawName)) {
        return say(part.name, 'Not what the directory says');
      }
      at = start + part.packed;
      part.data = archive.subarray(start, at);
      if (follows) { // written to a stream: these numbers stand behind the data
        if (toHex(archive.subarray(at, at + 16)) !== '504b0708' + part.numbers) return say(part.name, 'Not what the directory says');
        at += 16;
      }
    }
    if (at !== directory) return say('archive', 'Bytes in front of its directory that belong to nothing');
    if (words.decode(parts[0].data).trim() !== 'application/vnd.epi+zip') say('mimetype', 'Not an EPI record');

    // A browser reads on into the archive, unless the page in front ends with the guard. What is added
    // after the seal (a review, a receipt) is packed, so nothing of it can be read there.
    var text = new TextDecoder('latin1');
    var shown = envelope && !(page && /<plaintext hidden>\s*$/.test(text.decode(page.subarray(-64))));
    for (i = 0; i < parts.length; i++) {
      part = parts[i];
      var inside;
      try { inside = await unpacked(part); } catch (_e) { say(part.name, 'Bytes after the end of the packed part'); continue; }
      if (inside && (inside.length !== part.size || crc32(inside) !== part.crc)) say(part.name, 'Not the size and check sum it is listed with');
      if (shown && !signed(part.name) && part.name !== 'mimetype' && part.name !== 'manifest.json') {
        var name = text.decode(part.rawName), raw = name + text.decode(part.data);
        // The start of a tag, or the end of the comment that every envelope begins with.
        var asPage = (inside ? name + text.decode(inside) : raw).match(/(?:<[A-Za-z!\/]|--!?>)[\t\n\f\r\x20-\x7e]{10}/g) || [];
        if (asPage.some(function (words) { return raw.indexOf(words) >= 0; })) say(part.name, 'Added after the seal, and a browser would show it as a page');
      }
    }
    return found;
  }

  async function computeIntegrityMismatches(zip, manifest) {
    var unsigned = await epiUnsignedEntries(zip, manifest);
    var mismatches = Object.keys(unsigned).map(function (name) { return name + ': ' + unsigned[name]; });
    var fileManifest = (manifest && manifest.file_manifest) || {};
    var names = Object.keys(fileManifest);
    for (var n = 0; n < names.length; n++) {
      var filename = names[n];
      var expectedHash = fileManifest[filename];
      var fileInZip = zip.file(filename);
      if (!fileInZip) {
        mismatches.push(filename + ': file missing');
        continue;
      }
      var actualHash;
      try {
        var contentBuffer = await fileInZip.async('arraybuffer');
        actualHash = await sha256Hex(contentBuffer);
      } catch (e) {
        // Corrupt member (bad CRC / deflate stream): treat as mismatch,
        // never let the whole verification throw.
        mismatches.push(filename + ': unreadable/corrupt (' + (e && e.message ? e.message : 'decompression failed') + ')');
        continue;
      }
      if (actualHash !== expectedHash) {
        mismatches.push(filename + ': hash mismatch');
      }
    }
    return mismatches;
  }

  // Return the first key that appears twice in one JSON object of `text`, or
  // null. Call it only on text JSON.parse accepted. The manifest signature covers
  // the canonical form, where a duplicate key collapses (last value wins), so a
  // duplicate added after sealing leaves the signature valid while a first-wins
  // parser shows a different value. EPI never writes one, so refuse it, as
  // `epi verify` does (red-team F-07).
  function epiFindDuplicateJsonKey(text) {
    var stack = [];
    var i = 0, n = text.length;
    while (i < n) {
      var c = text.charAt(i);
      if (c === '"') {
        var j = i + 1;
        while (j < n) {
          var ch = text.charAt(j);
          if (ch === '\\') { j += 2; continue; }
          if (ch === '"') break;
          j++;
        }
        var top = stack.length ? stack[stack.length - 1] : null;
        if (top && top.isObject && top.expectKey) {
          var key = JSON.parse(text.slice(i, j + 1));
          if (Object.prototype.hasOwnProperty.call(top.keys, key)) return key;
          top.keys[key] = true;
          top.expectKey = false;
        }
        i = j + 1;
        continue;
      }
      if (c === '{') stack.push({ isObject: true, keys: Object.create(null), expectKey: true });
      else if (c === '[') stack.push({ isObject: false });
      else if (c === '}' || c === ']') stack.pop();
      else if (c === ',') {
        var cur = stack.length ? stack[stack.length - 1] : null;
        if (cur && cur.isObject) cur.expectKey = true;
      }
      i++;
    }
    return null;
  }

  async function verifyManifestSignature(manifest, rawText) {
    if (!manifest || !manifest.signature) {
      return { valid: null, reason: 'No signature present' };
    }
    if (!manifest.public_key) {
      return { valid: false, reason: 'Missing public_key' };
    }
    if (typeof global.epiComputeManifestHash !== 'function' || typeof global.epiVerifyEd25519 !== 'function') {
      return { valid: null, reason: 'epi-manifest-preimage.js not loaded' };
    }
    var hashHex = await global.epiComputeManifestHash(rawText || JSON.stringify(manifest));
    var r = await global.epiVerifyEd25519(manifest.signature, manifest.public_key, hashHex);
    return { valid: r.valid, reason: r.msg };
  }

  async function verifyEPI(file) {
    var JSZip = requireJsZip();
    var ab = await file.arrayBuffer();
    var u8 = new Uint8Array(ab);
    // Outer display layer (envelope-v2 polyglot viewer). Checked before the
    // ZIP so a tampered viewer can never read as SEAL VALID on any page.
    var viewer = { fail: false, detail: null, note: null };
    var det0 = detectContainer(u8);
    if (det0 && det0.format === 'envelope-v2') {
      viewer = await verifyPolyglotViewer(u8, det0.offset);
    }
    var zipBytes;
    try {
      zipBytes = extractZipBytes(u8);
    } catch (e) {
      return {
        structure: false, manifest: false, integrity: false, hashChain: false,
        signature: false, hash: null, trust_level: 'NONE', identity: 'UNKNOWN',
        message: e.message || 'Invalid container', mismatches: []
      };
    }

    var zip;
    try {
      zip = await JSZip.loadAsync(zipBytes, { checkCRC32: true });
    } catch (e) {
      return {
        structure: false, manifest: false, integrity: false, hashChain: false,
        signature: false, hash: null, trust_level: 'NONE', identity: 'UNKNOWN',
        message: 'ZIP payload unreadable: ' + (e.message || e), mismatches: []
      };
    }

    var mFile = zip.file('manifest.json');
    if (!mFile) {
      return {
        structure: true, manifest: false, integrity: false, hashChain: false,
        signature: false, hash: null, trust_level: 'NONE', identity: 'UNKNOWN',
        message: 'manifest.json missing', mismatches: []
      };
    }

    var rawManifest;
    var manifest;
    try {
      rawManifest = await mFile.async('string');
      manifest = JSON.parse(rawManifest);
    } catch (_e) {
      return {
        structure: true, manifest: false, integrity: false, hashChain: null,
        signature: false, hash: null, trust_level: 'NONE', identity: 'UNKNOWN',
        message: 'manifest.json is not valid JSON', mismatches: []
      };
    }
    var dupKey = epiFindDuplicateJsonKey(rawManifest);
    if (dupKey !== null) {
      return {
        structure: true, manifest: false, integrity: false, hashChain: null,
        signature: false, hash: null, trust_level: 'NONE', identity: 'UNKNOWN',
        message: "manifest.json contains a duplicate JSON key '" + dupKey + "' (edited after sealing)",
        mismatches: []
      };
    }
    if (!manifest || typeof manifest !== 'object' || Array.isArray(manifest)) {
      // Valid JSON but not an object (e.g. a bare string): nothing to verify.
      return {
        structure: true, manifest: false, integrity: false, hashChain: null,
        signature: false, hash: null, trust_level: 'NONE', identity: 'UNKNOWN',
        message: 'manifest.json is not a JSON object (invalid manifest)', mismatches: []
      };
    }

    var mismatches = await computeIntegrityMismatches(zip, manifest);
    // Zero files checked is not a pass: an empty file_manifest proves nothing.
    var listedFiles = (manifest.file_manifest && typeof manifest.file_manifest === 'object')
      ? Object.keys(manifest.file_manifest).length : 0;
    var foreign = await epiForeignBytes(u8, manifest);
    if (foreign['page in front'] && !viewer.fail) viewer = { fail: true, detail: foreign['page in front'], note: null };
    if (viewer.fail) mismatches.push('viewer (outer polyglot HTML): ' + viewer.detail);
    Object.keys(foreign).forEach(function (what) { if (what !== 'page in front') mismatches.push(what + ': ' + foreign[what]); });
    var steps = await globalThis.epiCheckSteps(zip, manifest);
    // Said by itself when nothing else is wrong: a file can be sealed with wrong steps, so "it was
    // changed" would not be true.
    var stepsProblem = mismatches.length ? '' : steps.problem;
    if (steps.problem) mismatches.push('steps.jsonl: ' + steps.problem);
    var integrity = mismatches.length === 0 && listedFiles > 0;
    var sigResult = await verifyManifestSignature(manifest, rawManifest);
    var fileHash = await sha256Hex(ab);

    var trust_level = 'NONE';
    var identity = 'UNKNOWN';
    var message = '';
    if (viewer.fail) {
      trust_level = 'NONE';
      message = 'This file was changed after it was sealed: its embedded viewer (display layer) no longer matches the seal';
    } else if (!integrity) {
      trust_level = 'NONE';
      message = (stepsProblem || 'Integrity failed') + ' - do not trust';
    } else if (sigResult.valid === false) {
      trust_level = 'NONE';
      message = 'Signature invalid - do not trust';
    } else if (sigResult.valid === true) {
      trust_level = 'LOW';
      identity = 'UNKNOWN';
      message = 'Seal valid · identity not pinned — not claim-ready. Use epi keys trust + epi verify --policy strict';
    } else if (!manifest.signature) {
      trust_level = 'LOW';
      identity = 'UNKNOWN';
      message = 'Unsigned - integrity intact only, no higher than signed-unknown';
    } else {
      trust_level = 'NONE';
      message = (sigResult.reason || 'Signature check incomplete in this browser') + ' — not verified';
    }

    return {
      structure: true,
      manifest: true,
      integrity: integrity,
      // null: the steps carry no links (an old file), so there was nothing to check.
      // It must never read as verified.
      hashChain: steps.links_ok && !steps.links_present ? null : steps.links_ok,
      steps_problem: stepsProblem,
      signature: sigResult.valid,
      hash: fileHash,
      trust_level: trust_level,
      identity: identity,
      message: message,
      mismatches: mismatches,
      // false = display layer altered after sealing; null = not an
      // envelope-v2 file or legacy seal (see viewer_note).
      viewer: det0 && det0.format === 'envelope-v2' ? !viewer.fail : null,
      viewer_note: viewer.note,
      signer: manifest.signature ? String(manifest.signature).split(':')[1] : null
    };
  }

  global.verifyEPI = verifyEPI;
  global.epiExtractZipBytes = extractZipBytes;
  global.epiDetectContainer = detectContainer;
  global.epiIsPreJcsSpec = isPreJcsSpec;
  global.epiUnsignedEntries = epiUnsignedEntries;
  global.epiForeignBytes = epiForeignBytes;
  global.epiVerifyPolyglotViewer = verifyPolyglotViewer;
  if (typeof window !== 'undefined') {
    window.verifyEPI = verifyEPI;
    window.epiExtractZipBytes = extractZipBytes;
    window.epiDetectContainer = detectContainer;
    window.epiVerifyPolyglotViewer = verifyPolyglotViewer;
  }
})(typeof window !== 'undefined' ? window : globalThis);

/* steps: begin
 * The steps of a file, against what was sealed about them. The same questions as in
 * epi_core/step_checks.py, which says why each of them is asked: do the links fit, are the steps
 * in order, are they the ones that were hashed, and are they all there?
 *
 * What cannot be read here the way Python reads it is a failed check, not a pass: no page may call
 * a file whole that `epi verify` refuses.
 *
 * This part needs nothing from the scripts around it. It lives in website/js/epi-verify-core.js,
 * and scripts/sync_viewer_mirrors.py copies it into epi_viewer_static/crypto.js, for the page
 * inside every .epi. Change it only there. */
(function () {
  'use strict';

  // In the content of a step whose time somebody else told: a sealed chat, an imported log.
  var TOLD_BY_OTHERS = ['_epi_provenance', '_epi_import'];

  // A number is read as { [NUMBER]: its text }, so that 900.0 and a counter of 19 digits stay what
  // they are. The name is new on every page, so nobody can write it into a file.
  var NUMBER = 'number ' + Math.random();
  var STRINGS_AND_NUMBERS = /"[^"\\]*(?:\\.[^"\\]*)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;

  // What str.strip() of Python takes off a line. The trim() of JavaScript takes a few others.
  var BLANKS = '[\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]+';
  BLANKS = new RegExp('^' + BLANKS + '|' + BLANKS + '$', 'g');

  function absent(value) { return value === undefined || value === null; }

  function isObject(value) {
    return !!value && typeof value === 'object' && !Array.isArray(value) && value[NUMBER] === undefined;
  }

  function isLink(hash) { return !absent(hash) && hash !== 'CHAIN_START'; }

  async function sha256(bytes) {
    var sum = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
    return Array.from(sum, function (b) { return b.toString(16).padStart(2, '0'); }).join('');
  }

  // Lines that are not JSON are left out, as Python leaves them out: the number of steps shows it.
  function readSteps(bytes) {
    var text, steps = [];
    try { text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes); } catch (_e) { return steps; }
    text.split('\n').forEach(function (line) {
      line = line.replace(BLANKS, '');
      try { JSON.parse(line); } catch (_e) {
        if (/NaN|Infinity/.test(line)) throw new Error('a browser cannot read one of them, run epi verify');
        return;
      }
      var step = JSON.parse(line.replace(STRINGS_AND_NUMBERS, function (part) {
        return part[0] === '"' ? part : '{"' + NUMBER + '":"' + part + '"}';
      }));
      if (isObject(step)) steps.push(step);
    });
    return steps;
  }

  // A time in microseconds since 1970. One without a zone is UTC, as the recorder writes it.
  function moment(stamp) {
    if (stamp === '') return -Infinity;
    var m = /^(\d{4}-\d\d-(\d\d))[T ]((?:[01]\d|2[0-3]):\d\d)(?::(\d\d)(?:\.(\d+))?)?(Z|[+-](?:[01]\d|2[0-3]):?[0-5]\d)?$/i.exec(stamp);
    var zone = m && m[6] ? m[6].toUpperCase().replace(/^(.\d\d)(\d\d)$/, '$1:$2') : 'Z';
    var ms = m && !/^0000/.test(m[1]) ? Date.parse(m[1] + 'T' + m[3] + ':' + (m[4] || '00') + zone) : NaN;
    // Years 1 to 9999, as in Python, and no 30 February, which Date.parse takes for 2 March.
    if (!(ms >= -62135596800000 && ms < 253402300800000) || new Date(m[1]).getUTCDate() !== Number(m[2])) {
      throw new Error('the time of a step cannot be read');
    }
    return ms * 1000 + Number(((m[5] || '') + '000000').slice(0, 6));
  }

  function isLess(a, b) {
    if (typeof a === 'string' && typeof b === 'string') return a < b;
    a = a[NUMBER]; b = b[NUMBER];
    if (absent(a) || absent(b)) throw new Error('two times cannot be compared');
    try { return BigInt(a) < BigInt(b); } catch (_e) { return Number(a) < Number(b); }
  }

  function orderProblem(steps) {
    var i, lastTime, lastCount, earlier;
    for (i = 0; i < steps.length; i++) {
      var index = steps[i].index;
      if (index === undefined ? i !== 0 : absent(index) || Number(index[NUMBER]) !== i) {
        return 'The steps are not numbered 0, 1, 2 and so on: a step is missing or in another place';
      }
    }
    for (i = 0; i < steps.length; i++) {
      var content = steps[i].content === undefined ? {} : steps[i].content;
      if (!isObject(content)) throw new Error('the content of a step is not an object');
      if (TOLD_BY_OTHERS.some(function (mark) { return content[mark] !== undefined; })) continue;
      var count = content.timestamp_ns, stamp = steps[i].timestamp || '';
      if (!absent(count)) {
        earlier = lastCount !== undefined && isLess(count, lastCount);
        lastCount = count;
      } else {
        earlier = lastTime !== undefined && isLess(stamp, lastTime) && moment(stamp) < moment(lastTime);
        lastTime = stamp;
      }
      if (earlier) return 'Step ' + i + ' has an earlier time than a step before it';
    }
    return '';
  }

  // Python reads every step as a StepModel before it looks at the links, and stops at a bad one.
  function assertReadable(step) {
    var texts = [step.trace_id, step.span_id, step.parent_span_id, step.prev_hash];
    if (step.index === undefined || !step.kind || typeof step.kind !== 'string' ||
        !texts.every(function (v) { return absent(v) || typeof v === 'string'; }) ||
        !(absent(step.governance) || isObject(step.governance)) ||
        !(absent(step.source_type) || ['user', 'tool', 'reasoning', 'system'].indexOf(step.source_type) >= 0) ||
        !(absent(step.verification_class) || ['recomputable', 'attested_only'].indexOf(step.verification_class) >= 0)) {
      throw new Error('a step is not what a step looks like');
    }
    if (step.timestamp !== undefined) moment(step.timestamp || 'no time');
  }

  // What the link of the next step was made of: hash_normalized_dict(model_dict_for_hash(step)).
  function stepHash(step, old) {
    var write = function (value) {
      if (Array.isArray(value)) return '[' + value.map(write).join(',') + ']';
      if (isObject(value)) {
        return '{' + Object.keys(value).sort(old ? byCodePoint : undefined).map(function (key) {
          return write(key) + ':' + write(value[key]);
        }).join(',') + '}';
      }
      if (typeof value === 'object' && value) return old ? pythonNumber(value[NUMBER]) : jcsNumber(value[NUMBER]);
      if (/[\ud800-\udfff]/u.test(value)) throw new Error('one of them holds half a character');
      return JSON.stringify(value);
    };
    var orNull = function (value) { return value === undefined ? null : value; };
    var second = new Date(Math.floor(moment(step.timestamp) / 1e6) * 1000).toISOString().slice(0, 19) + 'Z';
    return sha256(new TextEncoder().encode(write({
      index: Number(step.index[NUMBER]), timestamp: second, kind: step.kind,
      content: step.content === undefined ? {} : step.content, trace_id: orNull(step.trace_id),
      span_id: orNull(step.span_id), parent_span_id: orNull(step.parent_span_id),
      prev_hash: orNull(step.prev_hash), governance: orNull(step.governance)
    })));
  }

  // The order in which Python sorts names. JavaScript, and JCS with it, puts an emoji before U+E000.
  function byCodePoint(a, b) {
    var i = 0;
    while (i < a.length && a[i] === b[i]) i++;
    return (i < a.length ? a.codePointAt(i) : -1) - (i < b.length ? b.codePointAt(i) : -1);
  }

  // JCS, from 4.4.1: 900.0 is written 900. Whole numbers that a double cannot hold are refused.
  function jcsNumber(raw) {
    var n = Number(raw), whole = /^-?\d+$/.test(raw);
    if (!isFinite(n) || (whole && !Number.isSafeInteger(n))) throw new Error('a number is too large');
    return whole ? String(n) : JSON.stringify(n);
  }

  // Before that, the way Python prints it: 900.0 stays 900.0, and 1e-05 has two digits.
  function pythonNumber(raw) {
    if (/^-?\d+$/.test(raw)) return raw === '-0' ? '0' : raw;
    var n = Number(raw);
    if (!isFinite(n)) throw new Error('a number is too large');
    if (n === 0) return 1 / n < 0 ? '-0.0' : '0.0';
    var parts = Math.abs(n).toExponential().split('e'), digits = parts[0].replace('.', ''), power = Number(parts[1]);
    var sign = n < 0 ? '-' : '';
    if (power < -4 || power > 15) {
      return sign + digits[0] + (digits.length > 1 ? '.' + digits.slice(1) : '') +
        'e' + (power < 0 ? '-' : '+') + ('0' + Math.abs(power)).slice(Math.abs(power) > 99 ? 1 : -2);
    }
    if (power < 0) return sign + '0.' + '0'.repeat(-power - 1) + digits;
    digits += '0'.repeat(Math.max(0, power + 1 - digits.length));
    return sign + digits.slice(0, power + 1) + '.' + (digits.slice(power + 1) || '0');
  }

  // canonical_format_for in epi_core/serialize.py. Version 1 was not written as JSON.
  function writtenThePythonWay(spec) {
    var version = /^v?(\d+)\.(\d+)(?:\.(\d+)(?:-.*)?)?$/.exec(spec), jcs = [4, 4, 1];
    if (!version || Number(version[1]) < 2) throw new Error('a browser cannot check the links of this version, run epi verify');
    for (var i = 0; i < 3; i++) {
      var part = Number(version[i + 1] || 0);
      if (part !== jcs[i]) return part < jcs[i];
    }
    return false;
  }

  async function linkProblem(steps, spec) {
    if (steps.length && isLink(steps[0].prev_hash)) return 'step 0: invalid genesis marker (expected CHAIN_START)';
    if (steps.length < 2) return '';
    steps.forEach(assertReadable);
    if (steps.every(function (step) { return absent(step.prev_hash); })) return '';
    var old = writtenThePythonWay(spec);
    for (var i = 1; i < steps.length; i++) {
      var claimed = steps[i].prev_hash;
      if (!isLink(claimed)) return 'step ' + i + ': chain restarted with genesis marker (possible truncation)';
      if (claimed !== await stepHash(steps[i - 1], old)) return 'step ' + i + ': prev_hash mismatch';
    }
    return '';
  }

  /* `zip` is the opened archive of the file, `manifest` its manifest.json. Returns { links_ok,
   * links_present, in_order, hash_ok, number_ok, old_miscount, links, problem }: what StepCheck in
   * epi_core/step_checks.py says, and how many links fit. `problem` is one sentence, or ''. */
  globalThis.epiCheckSteps = async function (zip, manifest) {
    var found = {
      links_ok: false, links_present: true, in_order: true, hash_ok: false, number_ok: false, old_miscount: false,
      links: 0, problem: ''
    };
    try {
      var member = zip.file('steps.jsonl'), told = zip.file('execution.json'), execution = {};
      var bytes = member ? await member.async('uint8array') : null;
      if (told) { try { execution = JSON.parse(await told.async('string')); } catch (_e) { execution = {}; } }
      if (!isObject(execution)) throw new Error('execution.json is not an object');
      var steps = readSteps(bytes || new Uint8Array(0)), total = manifest.total_steps;
      var broken = await linkProblem(steps, manifest.spec_version), disorder = orderProblem(steps);

      var claimed = execution.steps_hash || (manifest.trust || {}).steps_hash;
      found.hash_ok = !claimed || (!!bytes && await sha256(bytes) === claimed);
      found.number_ok = absent(total) || steps.length === total;
      if (!found.number_ok && found.hash_ok && bytes) {
        // Until 4.9 the lines were counted with splitlines(), which also ends a line at these.
        var lines = new TextDecoder('utf-8', { ignoreBOM: true }).decode(bytes).split(/\r\n|[\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029]/);
        found.old_miscount = lines.filter(function (line) { return line.replace(BLANKS, ''); }).length === total;
        found.number_ok = found.old_miscount;
      }
      found.links_ok = !broken;
      found.links_present = steps.length < 2 || steps.some(function (step) { return isLink(step.prev_hash); });
      found.links = broken || !found.links_present ? 0 : Math.max(0, steps.length - 1);
      found.in_order = !disorder;
      if (!found.number_ok) found.problem = 'The seal counts ' + Number(total) + ' steps, and the file has ' + steps.length;
      else if (!found.hash_ok) found.problem = 'The steps are not the ones that were sealed: their hash is different';
      else if (broken) found.problem = 'The steps do not follow from each other (' + broken + ')';
      else found.problem = disorder;
    } catch (e) {
      found.links_ok = found.hash_ok = found.number_ok = false;
      found.problem = 'The steps could not be checked (' + (e && e.message ? e.message : e) + ')';
    }
    return found;
  };
})();
/* steps: end */
