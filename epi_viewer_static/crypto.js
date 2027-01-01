/*! noble-ed25519 - MIT License (c) 2019 Paul Miller (paulmillr.com) */
// Bundled for EPI Viewer

const noble = (function () {
    const ed25519_CURVE = {
        p: 0x7fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffedn,
        n: 0x1000000000000000000000000000000014def9dea2f79cd65812631a5cf5d3edn,
        h: 8n,
        a: 0x7fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffecn,
        d: 0x52036cee2b6ffe738cc740797779e89800700a4d4141d8ab75eb4dca135978a3n,
        Gx: 0x216936d3cd6e53fec0a4e231fdd6dc5c692cc7609525a7b2c9562d608f25d51an,
        Gy: 0x6666666666666666666666666666666666666666666666666666666666666658n,
    };
    const { p: P, n: N, Gx, Gy, a: _a, d: _d, h } = ed25519_CURVE;
    const L = 32;
    const L2 = 64;

    const captureTrace = (...args) => {
        if ('captureStackTrace' in Error && typeof Error.captureStackTrace === 'function') {
            Error.captureStackTrace(...args);
        }
    };
    const err = (message = '') => {
        const e = new Error(message);
        captureTrace(e, err);
        throw e;
    };
    const isBig = (n) => typeof n === 'bigint';
    const isStr = (s) => typeof s === 'string';
    const isBytes = (a) => a instanceof Uint8Array || (ArrayBuffer.isView(a) && a.constructor.name === 'Uint8Array');
    const abytes = (value, length, title = '') => {
        const bytes = isBytes(value);
        const len = value?.length;
        const needsLen = length !== undefined;
        if (!bytes || (needsLen && len !== length)) {
            const prefix = title && `"${title}" `;
            const ofLen = needsLen ? ` of length ${length}` : '';
            const got = bytes ? `length=${len}` : `type=${typeof value}`;
            err(prefix + 'expected Uint8Array' + ofLen + ', got ' + got);
        }
        return value;
    };
    const u8n = (len) => new Uint8Array(len);
    const u8fr = (buf) => Uint8Array.from(buf);
    const padh = (n, pad) => n.toString(16).padStart(pad, '0');
    const bytesToHex = (b) => Array.from(abytes(b))
        .map((e) => padh(e, 2))
        .join('');
    const C = { _0: 48, _9: 57, A: 65, F: 70, a: 97, f: 102 };
    const _ch = (ch) => {
        if (ch >= C._0 && ch <= C._9) return ch - C._0;
        if (ch >= C.A && ch <= C.F) return ch - (C.A - 10);
        if (ch >= C.a && ch <= C.f) return ch - (C.a - 10);
        return;
    };
    const hexToBytes = (hex) => {
        const e = 'hex invalid';
        if (!isStr(hex)) return err(e);
        const hl = hex.length;
        const al = hl / 2;
        if (hl % 2) return err(e);
        const array = u8n(al);
        for (let ai = 0, hi = 0; ai < al; ai++, hi += 2) {
            const n1 = _ch(hex.charCodeAt(hi));
            const n2 = _ch(hex.charCodeAt(hi + 1));
            if (n1 === undefined || n2 === undefined) return err(e);
            array[ai] = n1 * 16 + n2;
        }
        return array;
    };
    const cr = () => globalThis?.crypto;
    const subtle = () => cr()?.subtle ?? err('crypto.subtle must be defined, consider polyfill');

    const concatBytes = (...arrs) => {
        const r = u8n(arrs.reduce((sum, a) => sum + abytes(a).length, 0));
        let pad = 0;
        arrs.forEach(a => { r.set(a, pad); pad += a.length; });
        return r;
    };

    const randomBytes = (len = L) => {
        const c = cr();
        return c.getRandomValues(u8n(len));
    };
    const big = BigInt;
    const assertRange = (n, min, max, msg = 'bad number: out of range') => (isBig(n) && min <= n && n < max ? n : err(msg));
    const M = (a, b = P) => {
        const r = a % b;
        return r >= 0n ? r : b + r;
    };
    const modN = (a) => M(a, N);

    const invert = (num, md) => {
        if (num === 0n || md <= 0n) err('no inverse n=' + num + ' mod=' + md);
        let a = M(num, md), b = md, x = 0n, y = 1n, u = 1n, v = 0n;
        while (a !== 0n) {
            const q = b / a, r = b % a;
            const m = x - u * q, n = y - v * q;
            b = a, a = r, x = u, y = v, u = m, v = n;
        }
        return b === 1n ? M(x, md) : err('no inverse');
    };

    const B256 = 2n ** 256n;

    class Point {
        static BASE;
        static ZERO;
        X; Y; Z; T;
        constructor(X, Y, Z, T) {
            const max = B256;
            this.X = assertRange(X, 0n, max);
            this.Y = assertRange(Y, 0n, max);
            this.Z = assertRange(Z, 1n, max);
            this.T = assertRange(T, 0n, max);
            Object.freeze(this);
        }
        static CURVE() { return ed25519_CURVE; }

        static fromAffine(p) { return new Point(p.x, p.y, 1n, M(p.x * p.y)); }

        static fromBytes(hex, zip215 = false) {
            const d = _d;
            const normed = u8fr(abytes(hex, L));
            const lastByte = hex[31];
            normed[31] = lastByte & ~0x80;
            const y = bytesToNumLE(normed);
            const max = zip215 ? B256 : P;
            assertRange(y, 0n, max);
            const y2 = M(y * y);
            const u = M(y2 - 1n);
            const v = M(d * y2 + 1n);
            let { isValid, value: x } = uvRatio(u, v);
            if (!isValid) err('bad point: y not sqrt');
            const isXOdd = (x & 1n) === 1n;
            const isLastByteOdd = (lastByte & 0x80) !== 0;
            if (!zip215 && x === 0n && isLastByteOdd) err('bad point: x==0, isLastByteOdd');
            if (isLastByteOdd !== isXOdd) x = M(-x);
            return new Point(x, y, 1n, M(x * y));
        }
        static fromHex(hex, zip215) { return Point.fromBytes(hexToBytes(hex), zip215); }
        get x() { return this.toAffine().x; }
        get y() { return this.toAffine().y; }

        assertValidity() {
            const a = _a;
            const d = _d;
            const p = this;
            if (p.is0()) return err('bad point: ZERO');
            const { X, Y, Z, T } = p;
            const X2 = M(X * X);
            const Y2 = M(Y * Y);
            const Z2 = M(Z * Z);
            const Z4 = M(Z2 * Z2);
            const aX2 = M(X2 * a);
            const left = M(Z2 * M(aX2 + Y2));
            const right = M(Z4 + M(d * M(X2 * Y2)));
            if (left !== right) return err('bad point: equation left != right (1)');
            const XY = M(X * Y);
            const ZT = M(Z * T);
            if (XY !== ZT) return err('bad point: equation left != right (2)');
            return this;
        }

        equals(other) {
            const { X: X1, Y: Y1, Z: Z1 } = this;
            const { X: X2, Y: Y2, Z: Z2 } = apoint(other);
            const X1Z2 = M(X1 * Z2);
            const X2Z1 = M(X2 * Z1);
            const Y1Z2 = M(Y1 * Z2);
            const Y2Z1 = M(Y2 * Z1);
            return X1Z2 === X2Z1 && Y1Z2 === Y2Z1;
        }
        is0() { return this.equals(I); }
        negate() { return new Point(M(-this.X), this.Y, this.Z, M(-this.T)); }

        double() {
            const { X: X1, Y: Y1, Z: Z1 } = this;
            const a = _a;
            const A = M(X1 * X1);
            const B = M(Y1 * Y1);
            const C = M(2n * M(Z1 * Z1));
            const D = M(a * A);
            const x1y1 = X1 + Y1;
            const E = M(M(x1y1 * x1y1) - A - B);
            const G = D + B;
            const F = G - C;
            const H = D - B;
            const X3 = M(E * F);
            const Y3 = M(G * H);
            const T3 = M(E * H);
            const Z3 = M(F * G);
            return new Point(X3, Y3, Z3, T3);
        }

        add(other) {
            const { X: X1, Y: Y1, Z: Z1, T: T1 } = this;
            const { X: X2, Y: Y2, Z: Z2, T: T2 } = apoint(other);
            const a = _a;
            const d = _d;
            const A = M(X1 * X2);
            const B = M(Y1 * Y2);
            const C = M(T1 * d * T2);
            const D = M(Z1 * Z2);
            const E = M((X1 + Y1) * (X2 + Y2) - A - B);
            const F = M(D - C);
            const G = M(D + C);
            const H = M(B - a * A);
            const X3 = M(E * F);
            const Y3 = M(G * H);
            const T3 = M(E * H);
            const Z3 = M(F * G);
            return new Point(X3, Y3, Z3, T3);
        }
        subtract(other) { return this.add(apoint(other).negate()); }

        multiply(n, safe = true) {
            if (!safe && (n === 0n || this.is0())) return I;
            assertRange(n, 1n, N);
            if (n === 1n) return this;
            if (this.equals(G)) return wNAF(n).p;
            let p = I;
            let f = G;
            for (let d = this; n > 0n; d = d.double(), n >>= 1n) {
                if (n & 1n) p = p.add(d);
                else if (safe) f = f.add(d);
            }
            return p;
        }
        multiplyUnsafe(scalar) { return this.multiply(scalar, false); }

        toAffine() {
            const { X, Y, Z } = this;
            if (this.equals(I)) return { x: 0n, y: 1n };
            const iz = invert(Z, P);
            if (M(Z * iz) !== 1n) err('invalid inverse');
            const x = M(X * iz);
            const y = M(Y * iz);
            return { x, y };
        }
        toBytes() {
            const { x, y } = this.assertValidity().toAffine();
            const b = numTo32bLE(y);
            b[31] |= x & 1n ? 0x80 : 0;
            return b;
        }
        toHex() { return bytesToHex(this.toBytes()); }
        clearCofactor() { return this.multiply(big(h), false); }
        isSmallOrder() { return this.clearCofactor().is0(); }
        isTorsionFree() {
            let p = this.multiply(N / 2n, false).double();
            if (N % 2n) p = p.add(this);
            return p.is0();
        }
    }

    const G = new Point(Gx, Gy, 1n, M(Gx * Gy));
    const I = new Point(0n, 1n, 1n, 0n);
    Point.BASE = G;
    Point.ZERO = I;

    const numTo32bLE = (num) => hexToBytes(padh(assertRange(num, 0n, B256), L2)).reverse();
    const bytesToNumLE = (b) => big('0x' + bytesToHex(u8fr(abytes(b)).reverse()));

    const pow2 = (x, power) => {
        let r = x;
        while (power-- > 0n) { r *= r; r %= P; }
        return r;
    };

    const pow_2_252_3 = (x) => {
        const x2 = (x * x) % P;
        const b2 = (x2 * x) % P;
        const b4 = (pow2(b2, 2n) * b2) % P;
        const b5 = (pow2(b4, 1n) * x) % P;
        const b10 = (pow2(b5, 5n) * b5) % P;
        const b20 = (pow2(b10, 10n) * b10) % P;
        const b40 = (pow2(b20, 20n) * b20) % P;
        const b80 = (pow2(b40, 40n) * b40) % P;
        const b160 = (pow2(b80, 80n) * b80) % P;
        const b240 = (pow2(b160, 80n) * b80) % P;
        const b250 = (pow2(b240, 10n) * b10) % P;
        const pow_p_5_8 = (pow2(b250, 2n) * x) % P;
        return { pow_p_5_8, b2 };
    };

    const RM1 = 0x2b8324804fc1df0b2b4d00993dfbd7a72f431806ad2fe478c4ee1b274a0ea0b0n;

    const uvRatio = (u, v) => {
        const v3 = M(v * v * v);
        const v7 = M(v3 * v3 * v);
        const pow = pow_2_252_3(u * v7).pow_p_5_8;
        let x = M(u * v3 * pow);
        const vx2 = M(v * x * x);
        const root1 = x;
        const root2 = M(x * RM1);
        const useRoot1 = vx2 === u;
        const useRoot2 = vx2 === M(-u);
        const noRoot = vx2 === M(-u * RM1);
        if (useRoot1) x = root1;
        if (useRoot2 || noRoot) x = root2;
        if ((M(x) & 1n) === 1n) x = M(-x);
        return { isValid: useRoot1 || useRoot2, value: x };
    };

    const modL_LE = (hash) => modN(bytesToNumLE(hash));

    const callHash = (name) => {
        const fn = hashes[name];
        if (typeof fn !== 'function') err('hashes.' + name + ' not set');
        return fn;
    };
    const sha512a = (...m) => hashes.sha512Async(concatBytes(...m));
    const sha512s = (...m) => callHash('sha512')(concatBytes(...m));

    const hash2extK = (hashed) => {
        const head = hashed.slice(0, L);
        head[0] &= 248;
        head[31] &= 127;
        head[31] |= 64;
        const prefix = hashed.slice(L, L2);
        const scalar = modL_LE(head);
        const point = G.multiply(scalar);
        const pointBytes = point.toBytes();
        return { head, prefix, scalar, point, pointBytes };
    };

    const apoint = (p) => (p instanceof Point ? p : err('Point expected'));

    const getExtendedPublicKeyAsync = (secretKey) => sha512a(abytes(secretKey, L)).then(hash2extK);
    const getExtendedPublicKey = (secretKey) => hash2extK(sha512s(abytes(secretKey, L)));
    const getPublicKeyAsync = (secretKey) => getExtendedPublicKeyAsync(secretKey).then((p) => p.pointBytes);
    const getPublicKey = (priv) => getExtendedPublicKey(priv).pointBytes;

    const hashFinishA = (res) => sha512a(res.hashable).then(res.finish);
    const hashFinishS = (res) => res.finish(sha512s(res.hashable));

    const defaultVerifyOpts = { zip215: true };
    const _verify = (sig, msg, pub, opts = defaultVerifyOpts) => {
        sig = abytes(sig, L2);
        msg = abytes(msg);
        pub = abytes(pub, L);
        const { zip215 } = opts;
        let A; let R; let s; let SB;
        let hashable = Uint8Array.of();
        try {
            A = Point.fromBytes(pub, zip215);
            R = Point.fromBytes(sig.slice(0, L), zip215);
            s = bytesToNumLE(sig.slice(L, L2));
            SB = G.multiply(s, false);
            hashable = concatBytes(R.toBytes(), A.toBytes(), msg);
        }
        catch (error) { }
        const finish = (hashed) => {
            if (SB == null) return false;
            if (!zip215 && A.isSmallOrder()) return false;
            const k = modL_LE(hashed);
            const RkA = R.add(A.multiply(k, false));
            return RkA.add(SB.negate()).clearCofactor().is0();
        };
        return { hashable, finish };
    };

    const verifyAsync = async (signature, message, publicKey, opts = defaultVerifyOpts) => hashFinishA(_verify(signature, message, publicKey, opts));

    // Ed25519 sign (message bytes → 64-byte signature). Used by browser Sign & Seal.
    const signAsync = async (message, secretKey) => {
        const { prefix, scalar, pointBytes } = await getExtendedPublicKeyAsync(secretKey);
        const r = modL_LE(await sha512a(prefix, message));
        const R = G.multiply(r).toBytes();
        const k = modL_LE(await sha512a(R, pointBytes, message));
        const s = modN(r + k * scalar);
        return concatBytes(R, numTo32bLE(s));
    };

    const etc = {
        bytesToHex: bytesToHex,
        hexToBytes: hexToBytes,
        concatBytes: concatBytes,
        mod: M,
        invert: invert,
        randomBytes: randomBytes,
    };

    const hashes = {
        sha512Async: async (message) => {
            const s = subtle();
            const m = concatBytes(message);
            return u8n(await s.digest('SHA-512', m.buffer));
        },
        sha512: undefined,
    };

    const W = 8;
    const scalarBits = 256;
    const pwindows = Math.ceil(scalarBits / W) + 1;
    const pwindowSize = 2 ** (W - 1);
    const precompute = () => {
        const points = [];
        let p = G;
        let b = p;
        for (let w = 0; w < pwindows; w++) {
            b = p;
            points.push(b);
            for (let i = 1; i < pwindowSize; i++) {
                b = b.add(p);
                points.push(b);
            }
            p = b.double();
        }
        return points;
    };
    let Gpows = undefined;
    const ctneg = (cnd, p) => {
        const n = p.negate();
        return cnd ? n : p;
    };
    const wNAF = (n) => {
        const comp = Gpows || (Gpows = precompute());
        let p = I;
        let f = G;
        const pow_2_w = 2 ** W;
        const maxNum = pow_2_w;
        const mask = big(pow_2_w - 1);
        const shiftBy = big(W);
        for (let w = 0; w < pwindows; w++) {
            let wbits = Number(n & mask);
            n >>= shiftBy;
            if (wbits > pwindowSize) {
                wbits -= maxNum;
                n += 1n;
            }
            const off = w * pwindowSize;
            const offF = off;
            const offP = off + Math.abs(wbits) - 1;
            const isEven = w % 2 !== 0;
            const isNeg = wbits < 0;
            if (wbits === 0) {
                f = f.add(ctneg(isEven, comp[offF]));
            }
            else {
                p = p.add(ctneg(isNeg, comp[offP]));
            }
        }
        return { p, f };
    };

    return { verifyAsync, signAsync, getPublicKey, getPublicKeyAsync, etc };
})();
globalThis.noble = noble;

// ==========================================
// Raw-text number-preserving JSON utilities
// (ported from home-verify.js to preserve Python's "900.0" float format
// that standard JSON.parse strips to 900 — critical for signature verification)
// ==========================================

function _tokenizeJSON(str) {
  var tokens = [], i = 0;
  while (i < str.length) {
    var c = str[i];
    if (c === ' ' || c === '\t' || c === '\n' || c === '\r') { i++; continue; }
    if (c === '"') {
      i++; var s = '';
      while (i < str.length) {
        var ch = str[i];
        if (ch === '\\') {
          i++;
          var esc = str[i];
          if (esc === 'u') {
            var hex = str.substr(i + 1, 4);
            if (!/^[0-9a-fA-F]{4}$/.test(hex)) throw new Error('Bad unicode escape at ' + i);
            s += String.fromCharCode(parseInt(hex, 16)); i += 5;
          } else {
            var _map = {n:'\n', t:'\t', r:'\r', b:'\b', f:'\f', '"':'"', '\\':'\\', '/':'/'};
            s += (esc in _map) ? _map[esc] : esc; i++;
          }
        }
        else if (ch === '"') { break; }
        else { s += ch; i++; }
      }
      tokens.push({type: 'string', value: s}); i++; continue;
    }
    if (c === '{' || c === '}' || c === '[' || c === ']' || c === ':' || c === ',') { tokens.push({type: c}); i++; continue; }
    if (str.substring(i, i+4) === 'true') { tokens.push({type: 'true', value: true}); i += 4; continue; }
    if (str.substring(i, i+5) === 'false') { tokens.push({type: 'false', value: false}); i += 5; continue; }
    if (str.substring(i, i+4) === 'null') { tokens.push({type: 'null', value: null}); i += 4; continue; }
    if (c === '-' || (c >= '0' && c <= '9')) {
      var start = i;
      if (str[i] === '-') i++;
      while (i < str.length && str[i] >= '0' && str[i] <= '9') i++;
      if (i < str.length && str[i] === '.') { i++; while (i < str.length && str[i] >= '0' && str[i] <= '9') i++; }
      if (i < str.length && (str[i] === 'e' || str[i] === 'E')) { i++; if (str[i] === '+' || str[i] === '-') i++; while (i < str.length && str[i] >= '0' && str[i] <= '9') i++; }
      tokens.push({type: 'number', raw: str.substring(start, i)}); continue;
    }
    throw new Error('Unexpected character ' + c + ' at ' + i);
  }
  return tokens;
}

function _normalizeDatetimeRec(obj) {
  if (obj && typeof obj === 'object' && obj.__num !== undefined) return;
  if (typeof obj === 'string') return; // normalization happens at serialization
  if (Array.isArray(obj)) { obj.forEach(_normalizeDatetimeRec); return; }
  if (obj && typeof obj === 'object') {
    for (var k in obj) {
      if (typeof obj[k] === 'string') {
        obj[k] = _epiUtcZ(obj[k]);
      } else {
        _normalizeDatetimeRec(obj[k]);
      }
    }
  }
}

// Era switch for number encoding: pre-JCS Python signed json.dumps output
// where 900.0 stays "900.0" (raw preservation is correct there); JCS-era
// Python signs rfc8785 output where 900.0 hashes as "900". Set per artifact
// from spec_version before canonicalizing; defaults to JCS.
var _epiJcsNumbers = true;

function _sortedJson(obj) {
  if (obj && typeof obj === 'object' && obj.__num !== undefined) {
    return _epiJcsNumbers ? _jcsNumberFromRaw(obj.__num) : obj.__num;
  }
  if (obj === null) return 'null';
  if (typeof obj === 'string') return _jcsString(obj);
  if (typeof obj === 'number') return String(Number.isFinite(obj) ? obj : 'null');
  if (typeof obj === 'boolean') return String(obj);
  if (Array.isArray(obj)) return '[' + obj.map(_sortedJson).join(',') + ']';
  var keys = Object.keys(obj).sort(), p = [];
  for (var i = 0; i < keys.length; i++) {
    var k = keys[i];
    if (obj[k] !== undefined) p.push(_jcsString(k) + ':' + _sortedJson(obj[k]));
  }
  return '{' + p.join(',') + '}';
}

// JCS (RFC 8785) primitives shared by every canonicalizer in this file.
// Must match Python rfc8785.dumps exactly: integers verbatim, 900.0 -> "900",
// non-ASCII and control chars \u-escaped, object keys sorted by UTF-16 units
// (Object.keys().sort() already does that).

// JCS string encoding: the Python rfc8785 implementation emits non-ASCII as
// raw UTF-8 and escapes only ", \ and control characters — exactly what
// JSON.stringify does. Do NOT \u-escape non-ASCII here: that was tried and
// diverges from the signer. This wrapper exists as a single choke point.
function _jcsString(s) {
  return JSON.stringify(s);
}

// JCS number encoding from raw JSON number text: integer literals round-trip
// verbatim (exact even beyond 2^53, matching Python ints); anything else goes
// through ES number-to-string, which is what JCS specifies (900.0 -> "900").
function _jcsNumberFromRaw(raw) {
  if (/^-?(0|[1-9][0-9]*)$/.test(raw)) return raw;
  var n = Number(raw);
  if (!isFinite(n)) return 'null';
  return String(n);
}

// Normalize an ISO-8601 datetime string the way Python serialize.normalize_value
// does: explicit numeric offsets convert to UTC, fractions are dropped (no
// rounding), output is always ...Z. Strings WITHOUT a tz marker are returned
// untouched: in raw manifest text those were plain strings, not datetimes
// (a real datetime object always serializes with Z or an offset).
function _epiUtcZ(s) {
  if (typeof s !== 'string') return s;
  var m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:?\d{2})?$/.exec(s);
  if (!m || !m[8]) return s;
  var ms = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]);
  var off = m[8];
  if (off !== 'Z') {
    var sign = off[0] === '+' ? 1 : -1;
    var parts = off.slice(1).split(':');
    var omin = (parseInt(parts[0], 10) * 60 + parseInt(parts[1] || '0', 10)) * sign;
    ms -= omin * 60000;
  }
  var d = new Date(ms);
  function p(n) { return (n < 10 ? '0' : '') + n; }
  return d.getUTCFullYear() + '-' + p(d.getUTCMonth() + 1) + '-' + p(d.getUTCDate()) +
    'T' + p(d.getUTCHours()) + ':' + p(d.getUTCMinutes()) + ':' + p(d.getUTCSeconds()) + 'Z';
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
    // Member-backed fields: always absent from the signed top level from 4.10.
    delete copy.case_id;
    delete copy.seal_chain;
  delete copy.seal_chains;
    delete copy.record_kind;
    delete copy.release;
    delete copy.release_ref;
    delete copy.runtime_components;
    return copy;
}

// ==========================================
// EPI Viewer Verification Logic
// ==========================================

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

async function verifyManifestSignature(manifest, rawManifestText) {
    console.log("Verifying manifest signature...", manifest);

    if (typeof rawManifestText === 'string') {
        var _dupKey = epiFindDuplicateJsonKey(rawManifestText);
        if (_dupKey !== null) {
            return { valid: false, reason: "manifest.json contains a duplicate JSON key '" + _dupKey + "' (edited after sealing)" };
        }
    }

    // 1. Check if signature exists
    if (!manifest.signature) {
        console.warn("No signature found");
        return { valid: false, reason: "No signature" };
    }

    // CBOR-sealed v1.x manifests cannot be verified in the browser (no CBOR
    // canonicalizer here). Fail with directions, not a tamper verdict.
    var _svMaj = parseInt(String((manifest && manifest.spec_version) || '').replace(/^v/i, '').split('.')[0], 10);
    if (_svMaj === 1) {
        return { valid: false, reason: "Legacy CBOR manifest (v1.x) — verify with epi verify on the CLI" };
    }

    // 2. Parse signature string "ed25519:<name>:<hex>"
    const parts = manifest.signature.split(':');
    if (parts.length !== 3 || parts[0] !== 'ed25519') {
        console.error("Invalid signature format");
        return { valid: false, reason: "Invalid format" };
    }

    const keyName = parts[1];
    const sigHex = parts[2];

    // 3. Get Public Key
    if (!manifest.public_key) {
        console.warn("Manifest missing public_key field for verification");
        return { valid: false, reason: "Missing Public Key" };
    }

    const pubKeyBytes = noble.etc.hexToBytes(manifest.public_key);

    // Bind key_name to the manifest public key (matches trust.py
    // verify_signature). Without this, a relabeled key id is accepted here
    // while the CLI rejects it.
    try {
        var _khBuf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(String(manifest.public_key).toLowerCase()));
        var _khHex = Array.from(new Uint8Array(_khBuf), function (b) { return (b < 16 ? '0' : '') + b.toString(16); }).join('');
        if (String(keyName).toLowerCase() !== _khHex.slice(0, 16)) {
            return { valid: false, reason: "Key name does not match public key" };
        }
    } catch (_kbErr) {
        return { valid: false, reason: "Key binding check failed" };
    }

    // 4. Compute Canonical JSON Hash of Manifest (excluding signature)
    //
    // JCS agreement notes (must match Python rfc8785.dumps byte-for-byte):
    // - Numbers: raw text is re-encoded, NOT preserved (900.0 -> "900",
    //   integers verbatim). Preserving "900.0" was a previous bug.
    // - Strings: decoded then re-encoded with JCS escapes (non-ASCII -> \uXXXX).
    // - Datetimes: numeric offsets convert to UTC, fractions dropped;
    //   tz-less strings are left untouched (they were plain strings, since a
    //   real datetime object always serializes with Z or an offset).

    // Normalize datetime strings to match Python's canonical form
    // (offset -> UTC, fractions dropped; tz-less strings untouched)
    const normalizeDatetime = (s) => _epiUtcZ(s);

    // Recursive canonical JSON stringify (RFC 8785 style, JCS string escapes)
    const canonicalJson = (obj) => {
        if (obj === null) return 'null';
        if (typeof obj === 'string') return _jcsString(normalizeDatetime(obj));
        if (typeof obj === 'number') return String(Number.isFinite(obj) ? obj : 'null');
        if (typeof obj === 'boolean') return String(obj);
        if (Array.isArray(obj)) return '[' + obj.map(canonicalJson).join(',') + ']';

        const keys = Object.keys(obj).sort();
        let result = '{';
        for (let i = 0; i < keys.length; i++) {
            const key = keys[i];
            if (i > 0) result += ',';
            result += _jcsString(key) + ':' + canonicalJson(obj[key]);
        }
        return result + '}';
    };

    // Use raw text when available to preserve exact number/escape spellings.
    // Number interpretation is era-dependent (see _epiJcsNumbers).
    let canonicalStr;
    _epiJcsNumbers = !isPreJcsSpec(manifest.spec_version);
    if (rawManifestText) {
        try {
            // Tokenize and parse preserving raw number text
            const tokens = _tokenizeJSON(rawManifestText);
            let pos = 0;
            function parseValue() {
                const tok = tokens[pos];
                if (tok.type === 'number') { pos++; return { __num: tok.raw }; }
                if (tok.type === 'string') { pos++; return tok.value; }
                if (tok.type === 'true' || tok.type === 'false' || tok.type === 'null') { pos++; return tok.value; }
                if (tok.type === '[') { pos++; const arr = []; while (tokens[pos] && tokens[pos].type !== ']') { arr.push(parseValue()); if (tokens[pos].type === ',') pos++; } pos++; return arr; }
                if (tok.type === '{') { pos++; const obj = {}; while (tokens[pos] && tokens[pos].type !== '}') { const key = tokens[pos].value; pos++; pos++; obj[key] = parseValue(); if (tokens[pos].type === ',') pos++; } pos++; return obj; }
                throw new Error('Unexpected token ' + tok.type);
            }
            const parsed = parseValue();
            delete parsed.signature;
            if (parsed.content_truncated === null || parsed.content_truncated === undefined) delete parsed.content_truncated;
            if (parsed.policy_load_status === null || parsed.policy_load_status === undefined) delete parsed.policy_load_status;
            if (parsed.producer_version === null || parsed.producer_version === undefined) delete parsed.producer_version;
            delete parsed.case_id;
            delete parsed.record_kind;
            delete parsed.release;
            delete parsed.release_ref;
            delete parsed.runtime_components;
            delete parsed.seal_chain;
            delete parsed.seal_chains;
            // normalize datetimes
            _normalizeDatetimeRec(parsed);
            // sorted JSON preserving __num raw text
            canonicalStr = _sortedJson(parsed);
        } catch (e) {
            // Fallback to standard approach
            const manifestCopy = prepareManifestCopy(manifest);
            canonicalStr = canonicalJson(manifestCopy);
        }
    } else {
        const manifestCopy = prepareManifestCopy(manifest);
        canonicalStr = canonicalJson(manifestCopy);
    }

    const msgBytes = new TextEncoder().encode(canonicalStr);

    try {
        // 5. Verify Hash
        // The backend signs the SHA-256 hash of the content.
        // So we must convert content -> SHA-256 hash -> verify against signature
        const hashBuffer = await crypto.subtle.digest('SHA-256', msgBytes);
        const hashArray = new Uint8Array(hashBuffer);

        // Decode signature — hex (current format) or base64 (legacy format)
        let sigBytes;
        try {
            sigBytes = noble.etc.hexToBytes(sigHex);
        } catch (_hexErr) {
            try {
                const binary = atob(sigHex);
                sigBytes = new Uint8Array(binary.length);
                for (let i = 0; i < binary.length; i++) sigBytes[i] = binary.charCodeAt(i);
            } catch (_b64Err) {
                return { valid: false, reason: "Invalid signature encoding (not hex or base64)" };
            }
        }

        const isValid = await noble.verifyAsync(sigBytes, hashArray, pubKeyBytes);

        if (isValid) {
            return { valid: true, reason: "Cryptographically verified, including Public Key integrity" };
        } else {
            return { valid: false, reason: "Signature mismatch" };
        }
    } catch (e) {
        return { valid: false, reason: e.message };
    }
}

// Expose for embedded forensic viewer self-check (web_viewer/app.js)
globalThis.verifyManifestSignature = verifyManifestSignature;
globalThis.epiFindDuplicateJsonKey = epiFindDuplicateJsonKey;

// ==========================================
// EPI Browser Sign & Seal (envelope-v2 + Ed25519)
// ==========================================
// Private keys never leave the browser except as a user-pasted PEM import.
// Default path: a session-only seed held in page memory (never stored, never
// embedded in the .epi).

const EPI_ENVELOPE_MAGIC = new Uint8Array([0x3c, 0x21, 0x2d, 0x2d]); // "<!--"
const EPI_ENVELOPE_VERSION = 2;
const EPI_PAYLOAD_FORMAT_ZIP_V1 = 0x01;
const EPI_ENVELOPE_HEADER_SIZE = 128;
const EPI_ZIP_MARKER_STR = '\n\x3c!-- EPI_ZI' + 'P_PAYLOAD_START --\x3e\n';
const EPI_LEGACY_MIMETYPE = 'application/vnd.epi+zip';
// Older viewers (before #153) persisted a plain-text signing seed in
// localStorage under this key. It is never read or written now; it is only
// removed, so a seed left behind by an old viewer does not linger on disk.
const EPI_LEGACY_BROWSER_SEED_STORAGE_KEY = 'epi.viewer.signingSeed.v1';

function epiForgetLegacyBrowserSeed() {
    try {
        if (globalThis.localStorage) {
            globalThis.localStorage.removeItem(EPI_LEGACY_BROWSER_SEED_STORAGE_KEY);
        }
    } catch (_e) {
        // file:// or privacy mode: storage unavailable, nothing to remove
    }
}
epiForgetLegacyBrowserSeed();

// Session-only signing seed: lives in this page's memory and is gone when the
// tab closes. Never persisted to localStorage, sessionStorage or IndexedDB.
let _epiSessionSigningSeed = null;

function epiNormalizeDatetimeForCanonical(s) {
    return _epiUtcZ(s);
}

function epiCanonicalJson(obj) {
    if (obj === null) return 'null';
    if (typeof obj === 'string') return _jcsString(_epiUtcZ(obj));
    if (typeof obj === 'number') return String(Number.isFinite(obj) ? obj : 'null');
    if (typeof obj === 'boolean') return String(obj);
    if (Array.isArray(obj)) return '[' + obj.map(epiCanonicalJson).join(',') + ']';
    const keys = Object.keys(obj).sort();
    let result = '{';
    for (let i = 0; i < keys.length; i++) {
        if (i > 0) result += ',';
        result += _jcsString(keys[i]) + ':' + epiCanonicalJson(obj[keys[i]]);
    }
    return result + '}';
}

async function epiSha256Bytes(data) {
    const buf = data instanceof ArrayBuffer ? data : data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength);
    return new Uint8Array(await crypto.subtle.digest('SHA-256', buf));
}

async function epiSha256Hex(data) {
    const bytes = await epiSha256Bytes(data);
    return noble.etc.bytesToHex(bytes);
}

function epiWriteU64LE(view, offset, value) {
    const big = typeof value === 'bigint' ? value : BigInt(value);
    view.setUint32(offset, Number(big & 0xffffffffn), true);
    view.setUint32(offset + 4, Number((big >> 32n) & 0xffffffffn), true);
}

function epiUuidToBytes(workflowId) {
    const out = new Uint8Array(16);
    if (!workflowId) return out;
    const hex = String(workflowId).replace(/-/g, '').toLowerCase();
    if (!/^[0-9a-f]{32}$/.test(hex)) return out;
    for (let i = 0; i < 16; i++) {
        out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
    }
    return out;
}

function epiCreatedAtMicros(createdAt) {
    if (!createdAt) return 0;
    const ms = Date.parse(createdAt);
    if (Number.isNaN(ms)) return 0;
    return Math.trunc(ms * 1000);
}

/**
 * Pack the 128-byte envelope-v2 header (matches epi_core/container.py
 * _EPI_ENVELOPE_HEADER_STRUCT = <4sBBHQ16sQ32s56s).
 */
function epiPackEnvelopeHeader({ payloadLength, uuidBytes, createdAtMicros, payloadSha256 }) {
    const buf = new ArrayBuffer(EPI_ENVELOPE_HEADER_SIZE);
    const view = new DataView(buf);
    const u8 = new Uint8Array(buf);
    // Layout matches _EPI_ENVELOPE_HEADER_STRUCT = <4sBBHQ16sQ32s56s
    // offsets: magic0, ver4, fmt5, flags6, len8, uuid16, created32, hash40, pad72
    u8.set(EPI_ENVELOPE_MAGIC, 0);
    view.setUint8(4, EPI_ENVELOPE_VERSION);
    view.setUint8(5, EPI_PAYLOAD_FORMAT_ZIP_V1);
    view.setUint16(6, 0, true);
    epiWriteU64LE(view, 8, payloadLength);
    u8.set(uuidBytes || new Uint8Array(16), 16);
    epiWriteU64LE(view, 32, createdAtMicros || 0);
    u8.set(payloadSha256 || new Uint8Array(32), 40);
    // reserved tail (bytes 72-127) already zero
    return u8;
}

/**
 * Wrap a ZIP payload as envelope-v2 (.epi), optionally with polyglot HTML.
 * payload_sha256 and payload_length cover the ZIP only (same as Python packer).
 */
async function epiWrapEnvelopeV2(zipBytes, manifest, polyglotHtml) {
    const zip = zipBytes instanceof Uint8Array ? zipBytes : new Uint8Array(zipBytes);
    const payloadHash = await epiSha256Bytes(zip);
    const uuidBytes = epiUuidToBytes(manifest && manifest.workflow_id);
    const createdAtMicros = epiCreatedAtMicros(manifest && manifest.created_at);
    const header = epiPackEnvelopeHeader({
        payloadLength: zip.length,
        uuidBytes,
        createdAtMicros,
        payloadSha256: payloadHash,
    });

    const parts = [header];
    if (polyglotHtml) {
        const encoder = new TextEncoder();
        const htmlBytes = encoder.encode(polyglotHtml);
        const marker = encoder.encode(EPI_ZIP_MARKER_STR);
        if (noble.etc.bytesToHex(htmlBytes).includes(noble.etc.bytesToHex(marker))) {
            // Marker substring check on bytes (avoid corrupting extraction)
            const htmlStr = polyglotHtml;
            if (htmlStr.includes(EPI_ZIP_MARKER_STR)) {
                throw new Error('Viewer HTML contains EPI_ZIP_MARKER sentinel; cannot pack polyglot envelope.');
            }
        }
        parts.push(encoder.encode(' -->\n'));
        parts.push(htmlBytes);
        parts.push(marker);
    }
    parts.push(zip);
    return noble.etc.concatBytes(...parts);
}

/**
 * Session-only signing seed. Never written into the .epi artifact and never
 * persisted in browser storage: a generated seed lasts only as long as this
 * page is open. A pasted PEM is used for this call only.
 * Returns { seed: Uint8Array, source: 'session'|'imported', fingerprint, publicKeyHex }
 */
async function epiResolveSigningSeed(optionalPemText) {
    epiForgetLegacyBrowserSeed();
    let seed;
    let source;
    if (optionalPemText && String(optionalPemText).trim()) {
        seed = epiExtractEd25519SeedFromPem(String(optionalPemText).trim());
        source = 'imported';
    } else {
        if (!_epiSessionSigningSeed) {
            _epiSessionSigningSeed = noble.etc.randomBytes(32);
        }
        seed = _epiSessionSigningSeed;
        source = 'session';
    }
    const pub = await noble.getPublicKeyAsync(seed);
    return {
        seed,
        source,
        fingerprint: noble.etc.bytesToHex(pub).slice(0, 16),
        publicKeyHex: noble.etc.bytesToHex(pub),
    };
}

function epiExtractEd25519SeedFromPem(pemText) {
    if (/BEGIN ENCRYPTED PRIVATE KEY/.test(pemText)) {
        throw new Error('Encrypted private keys are not supported in the browser. Use an unencrypted key from `epi keys generate`.');
    }
    const pemMatch = pemText.match(/-----BEGIN PRIVATE KEY-----([\s\S]+?)-----END PRIVATE KEY-----/);
    let pkcs8;
    if (pemMatch) {
        const b64 = pemMatch[1].replace(/\s+/g, '');
        const binary = atob(b64);
        pkcs8 = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) pkcs8[i] = binary.charCodeAt(i);
    } else if (/^[A-Za-z0-9+/=\s]+$/.test(pemText)) {
        const b64 = pemText.replace(/\s+/g, '');
        const binary = atob(b64);
        pkcs8 = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) pkcs8[i] = binary.charCodeAt(i);
    } else {
        throw new Error('Paste an unencrypted Ed25519 PKCS#8 private key (PEM from `epi keys generate`).');
    }
    for (let index = pkcs8.length - 34; index >= 0; index -= 1) {
        if (pkcs8[index] === 0x04 && pkcs8[index + 1] === 0x20) {
            return pkcs8.slice(index + 2, index + 34);
        }
    }
    throw new Error('Could not extract Ed25519 seed from PKCS#8 key.');
}

/**
 * Expand a partial manifest to the field set ManifestModel.model_dump() produces.
 * Python verify re-parses JSON into ManifestModel then hashes model_dump() (including
 * nulls). Browser signing must hash the same shape or signatures will not verify.
 */
function epiExpandManifestForSigning(manifest) {
    const src = manifest && typeof manifest === 'object' ? manifest : {};
    // Keys must match epi_core/schemas.py ManifestModel fields (except signature).
    const defaults = {
        analysis_error: null,
        analysis_status: null,
        approved_by: null,
        cli_command: null,
        container_format: null,
        corrected: null,
        created_at: null,
        env_snapshot_hash: null,
        failed: null,
        file_manifest: {},
        goal: null,
        governance: null,
        metrics: null,
        notes: null,
        passed: null,
        policy: null,
        public_key: null,
        source: null,
        spec_version: null,
        tags: null,
        total_llm_calls: null,
        total_steps: null,
        total_validators: null,
        trust: null,
        viewer_version: null,
        workflow_id: null,
    };
    const out = { ...defaults };
    for (const key of Object.keys(src)) {
        if (key === 'signature') continue;
        out[key] = src[key];
    }
    if (!out.file_manifest || typeof out.file_manifest !== 'object') {
        out.file_manifest = {};
    }
    // workflow_id must be canonical UUID string (Python UUID -> str())
    if (out.workflow_id != null) {
        out.workflow_id = String(out.workflow_id);
    }
    // created_at must match serialize.normalize (strip us, Z suffix)
    if (typeof out.created_at === 'string') {
        out.created_at = epiNormalizeDatetimeForCanonical(out.created_at);
    }
    return out;
}

/**
 * Sign a manifest dict the same way as epi_core/trust.py sign_manifest:
 * public_key set first, hash exclude signature, Ed25519 over SHA-256 digest,
 * signature = "ed25519:{sha256(pub_hex)[:16]}:{sig_hex}".
 */
async function epiSignManifest(manifest, seedBytes) {
    if (!globalThis.noble || !noble.signAsync) {
        throw new Error('Ed25519 signing is not available in this viewer build.');
    }
    const signed = epiExpandManifestForSigning(manifest);

    const publicKeyBytes = await noble.getPublicKeyAsync(seedBytes);
    const publicKeyHex = noble.etc.bytesToHex(publicKeyBytes);
    signed.public_key = publicKeyHex;

    // Hash the expanded shape (with nulls), excluding signature — matches get_canonical_hash.
    const jsonString = epiCanonicalJson(signed);
    const msgBytes = new TextEncoder().encode(jsonString);
    const hashArray = await epiSha256Bytes(msgBytes);
    const signatureBytes = await noble.signAsync(hashArray, seedBytes);
    const signatureHex = noble.etc.bytesToHex(signatureBytes);

    const keyNameSource = new TextEncoder().encode(publicKeyHex);
    const keyNameHash = await epiSha256Bytes(keyNameSource);
    const derivedKeyName = noble.etc.bytesToHex(keyNameHash).slice(0, 16);

    signed.signature = `ed25519:${derivedKeyName}:${signatureHex}`;
    return signed;
}

// ==========================================
// EPI Review v1.1 — artifact binding + review sign
// (matches epi_core/review.py; additive Model A)
// ==========================================

const EPI_REVIEW_VERSION = '1.1.0';
const EPI_LEGACY_REVIEW_VERSION = '1.0.0';
const EPI_REVIEW_BINDING_VERSION = '1.0.0';
const EPI_REVIEW_INDEX_VERSION = '1.0.0';

function epiAssertCanonicalReviewValue(value, path) {
    path = path || '$';
    if (value === null || typeof value === 'string' || typeof value === 'boolean') return;
    if (typeof value === 'number') {
        if (!Number.isFinite(value) || !Number.isInteger(value)) {
            throw new Error('Floats are not allowed in signed review payloads: ' + path);
        }
        return;
    }
    if (Array.isArray(value)) {
        value.forEach((item, i) => epiAssertCanonicalReviewValue(item, path + '[' + i + ']'));
        return;
    }
    if (typeof value === 'object') {
        Object.keys(value).forEach((key) => {
            if (typeof key !== 'string') throw new Error('Review JSON object keys must be strings: ' + path);
            epiAssertCanonicalReviewValue(value[key], path + '.' + key);
        });
        return;
    }
    throw new Error('Unsupported review JSON value at ' + path + ': ' + typeof value);
}

/** Canonical JSON for review hashing — same rules as epi_core/review.py canonical_review_json. */
function epiCanonicalReviewJson(value) {
    epiAssertCanonicalReviewValue(value);
    // Prefer strict integer-safe stringify with sorted keys (no float coercion).
    const walk = (v) => {
        if (v === null) return 'null';
        if (typeof v === 'boolean') return v ? 'true' : 'false';
        if (typeof v === 'number') return JSON.stringify(v);
        if (typeof v === 'string') return JSON.stringify(v);
        if (Array.isArray(v)) return '[' + v.map(walk).join(',') + ']';
        const keys = Object.keys(v).sort();
        let out = '{';
        for (let i = 0; i < keys.length; i++) {
            if (i > 0) out += ',';
            out += JSON.stringify(keys[i]) + ':' + walk(v[keys[i]]);
        }
        return out + '}';
    };
    return walk(value);
}

async function epiComputeReviewHash(reviewPayload) {
    const payload = JSON.parse(JSON.stringify(reviewPayload || {}));
    delete payload.review_hash;
    delete payload.review_signature;
    const json = epiCanonicalReviewJson(payload);
    return epiSha256Hex(new TextEncoder().encode(json));
}

function epiSafeToken(value) {
    const token = String(value || '').trim().replace(/[^A-Za-z0-9_.-]+/g, '-').replace(/^-+|-+$/g, '');
    return token || 'review';
}

function epiRandomHex(nBytes) {
    const bytes = noble.etc.randomBytes(nBytes);
    return noble.etc.bytesToHex(bytes);
}

function epiMakeReviewId(reviewedAt, reviewer) {
    const timestamp = epiSafeToken(String(reviewedAt || '').replace(/:/g, '').replace(/\+/g, 'Z'));
    const reviewerToken = epiSafeToken(String(reviewer || '').toLowerCase()).slice(0, 48);
    return 'review-' + timestamp + '-' + reviewerToken + '-' + epiRandomHex(6);
}

function epiIdentityFor(reviewer) {
    const value = String(reviewer || 'reviewer');
    return {
        type: value.includes('@') ? 'email' : 'name',
        value: value,
        role: 'Reviewer',
        org: 'Unknown',
        verified: false,
    };
}

/**
 * Extract inner ZIP payload from a full .epi (envelope-v2 or legacy-zip).
 * Matches epi_core/container.py extract_inner_payload / detect logic.
 */
function epiExtractInnerZipFromEpi(epiBytes) {
    const u8 = epiBytes instanceof Uint8Array ? epiBytes : new Uint8Array(epiBytes);
    if (u8.length < 4) throw new Error('EPI file too small');
    // envelope magic "<!--"
    if (u8[0] === 0x3c && u8[1] === 0x21 && u8[2] === 0x2d && u8[3] === 0x2d) {
        if (u8.length < EPI_ENVELOPE_HEADER_SIZE) throw new Error('EPI envelope too small');
        const view = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
        // payload_length at offset 8, little-endian u64 (use low 32 bits; EPI zips fit)
        const payloadLength = view.getUint32(8, true) + view.getUint32(12, true) * 0x100000000;
        const marker = new TextEncoder().encode(EPI_ZIP_MARKER_STR);
        const scanEnd = Math.min(u8.length, EPI_ENVELOPE_HEADER_SIZE + 4 * 1024 * 1024);
        let zipStart = EPI_ENVELOPE_HEADER_SIZE;
        // Find marker after header
        outer: for (let i = EPI_ENVELOPE_HEADER_SIZE; i + marker.length <= scanEnd; i++) {
            let ok = true;
            for (let j = 0; j < marker.length; j++) {
                if (u8[i + j] !== marker[j]) { ok = false; break; }
            }
            if (ok) {
                zipStart = i + marker.length;
                break outer;
            }
        }
        // If no marker, zip starts at 128
        if (zipStart === EPI_ENVELOPE_HEADER_SIZE) {
            // confirm PK
            if (!(u8[zipStart] === 0x50 && u8[zipStart + 1] === 0x4b)) {
                // maybe polyglot without match in scan — still use header offset
            }
        }
        const zip = u8.slice(zipStart, zipStart + payloadLength);
        if (zip.length !== payloadLength) {
            throw new Error('EPI envelope payload truncated');
        }
        return { zipBytes: zip, containerFormat: 'envelope-v2' };
    }
    // legacy-zip: whole file is ZIP
    if (u8[0] === 0x50 && u8[1] === 0x4b) {
        return { zipBytes: u8.slice(), containerFormat: 'legacy-zip' };
    }
    throw new Error('Not a valid .epi file (expected envelope-v2 or ZIP)');
}

/**
 * Build artifact_binding matching epi_core/review.py build_artifact_binding.
 * memberBytesByPath: map path -> Uint8Array of uncompressed member content.
 * manifestBytes: raw bytes of manifest.json member.
 */
async function epiBuildArtifactBinding({
    workflowId,
    manifestBytes,
    manifestSignature,
    manifestPublicKey,
    fileManifestPaths,
    memberBytesByPath,
    containerFormat,
}) {
    const manifestSha = await epiSha256Hex(
        manifestBytes instanceof Uint8Array ? manifestBytes : new Uint8Array(manifestBytes)
    );
    const paths = (fileManifestPaths || []).slice().sort();
    const entries = [];
    for (const path of paths) {
        const data = memberBytesByPath && memberBytesByPath[path];
        let sha;
        if (!data) {
            sha = '__missing__';
        } else {
            sha = await epiSha256Hex(data instanceof Uint8Array ? data : new Uint8Array(data));
        }
        entries.push({ path: path, sha256: sha });
    }
    const sealedPayload = { files: entries };
    const sealedSha = await epiSha256Hex(new TextEncoder().encode(epiCanonicalReviewJson(sealedPayload)));
    return {
        binding_version: EPI_REVIEW_BINDING_VERSION,
        binding_type: 'epi_artifact',
        workflow_id: String(workflowId || ''),
        manifest_sha256: manifestSha,
        manifest_signature: manifestSignature || null,
        manifest_public_key: manifestPublicKey || null,
        sealed_evidence_sha256: sealedSha,
        container_format: containerFormat || null,
    };
}

/**
 * Sign review_hash (hex) with Ed25519 seed.
 * Wire format: ed25519:{pub_hex}:{sig_hex} over raw hash bytes (not re-hashed).
 */
async function epiSignReviewHash(reviewHashHex, seedBytes) {
    if (!globalThis.noble || !noble.signAsync) {
        throw new Error('Ed25519 signing is not available in this viewer build.');
    }
    const hashBytes = noble.etc.hexToBytes(reviewHashHex);
    const sigBytes = await noble.signAsync(hashBytes, seedBytes);
    const pub = await noble.getPublicKeyAsync(seedBytes);
    const pubHex = noble.etc.bytesToHex(pub);
    return {
        review_signature: 'ed25519:' + pubHex + ':' + noble.etc.bytesToHex(sigBytes),
        publicKeyHex: pubHex,
        fingerprint: pubHex.slice(0, 16),
    };
}

/**
 * Build a complete signed v1.1 ReviewRecord dict (Model A).
 * humanStatus: approved|rejected|escalated → ledger outcome mapping.
 */
async function epiBuildSignedReviewRecord({
    reviewedBy,
    reviewedAt,
    humanStatus,
    notes,
    artifactBinding,
    previousReviewHash,
    seedBytes,
}) {
    const outcomeMap = {
        approved: 'dismissed',
        rejected: 'confirmed_fault',
        escalated: 'skipped',
    };
    const status = String(humanStatus || 'escalated').toLowerCase();
    const reviewed_at = reviewedAt || new Date().toISOString();
    const reviewed_by = String(reviewedBy || 'reviewer');
    const review_id = epiMakeReviewId(reviewed_at, reviewed_by);

    const record = {
        review_id: review_id,
        review_version: EPI_REVIEW_VERSION,
        reviewer_identity: epiIdentityFor(reviewed_by),
        reviewed_by: reviewed_by,
        reviewed_at: reviewed_at,
        reviews: [{
            fault_step: null,
            rule_id: null,
            fault_type: null,
            outcome: outcomeMap[status] || 'skipped',
            notes: notes || '',
            reviewer: reviewed_by,
            timestamp: reviewed_at,
        }],
        artifact_binding: artifactBinding,
        previous_review_hash: previousReviewHash || null,
        review_hash: null,
        review_signature: null,
        case_level_review: true,
        certification_level: 'audit',
    };

    const review_hash = await epiComputeReviewHash(record);
    record.review_hash = review_hash;
    const signed = await epiSignReviewHash(review_hash, seedBytes);
    record.review_signature = signed.review_signature;

    return {
        record: record,
        review_id: review_id,
        keyInfo: {
            source: 'review',
            fingerprint: signed.fingerprint,
            publicKeyHex: signed.publicKeyHex,
        },
    };
}

function epiBuildReviewIndex(records, latestReviewId) {
    return {
        review_index_version: EPI_REVIEW_INDEX_VERSION,
        latest_review_id: latestReviewId || null,
        reviews: (records || [])
            .filter((r) => r && r.review_id)
            .map((r) => ({
                review_id: r.review_id,
                path: 'reviews/' + r.review_id + '.json',
                reviewed_by: r.reviewed_by,
                reviewed_at: r.reviewed_at,
                review_hash: r.review_hash,
                previous_review_hash: r.previous_review_hash || null,
                review_version: r.review_version,
                case_level_review: Boolean(r.case_level_review),
            })),
    };
}

// Expose for Node regression tests and both viewer apps
globalThis.epiWrapEnvelopeV2 = epiWrapEnvelopeV2;
globalThis.epiSignManifest = epiSignManifest;
globalThis.epiResolveSigningSeed = epiResolveSigningSeed;
globalThis.epiPackEnvelopeHeader = epiPackEnvelopeHeader;
globalThis.epiSha256Hex = epiSha256Hex;
globalThis.epiSha256Bytes = epiSha256Bytes;
globalThis.EPI_LEGACY_MIMETYPE = EPI_LEGACY_MIMETYPE;
globalThis.EPI_ENVELOPE_HEADER_SIZE = EPI_ENVELOPE_HEADER_SIZE;
globalThis.EPI_ENVELOPE_MAGIC = EPI_ENVELOPE_MAGIC;
globalThis.EPI_ZIP_MARKER_STR = EPI_ZIP_MARKER_STR;
globalThis.epiCanonicalReviewJson = epiCanonicalReviewJson;
globalThis.epiComputeReviewHash = epiComputeReviewHash;
globalThis.epiBuildArtifactBinding = epiBuildArtifactBinding;
globalThis.epiExtractInnerZipFromEpi = epiExtractInnerZipFromEpi;
globalThis.epiSignReviewHash = epiSignReviewHash;
globalThis.epiBuildSignedReviewRecord = epiBuildSignedReviewRecord;
globalThis.epiBuildReviewIndex = epiBuildReviewIndex;
globalThis.epiMakeReviewId = epiMakeReviewId;
globalThis.epiIdentityFor = epiIdentityFor;
globalThis.EPI_REVIEW_VERSION = EPI_REVIEW_VERSION;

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
