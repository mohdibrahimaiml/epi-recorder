/* The numbers on /ai-autonomy-calculator. Everything happens in this browser:
 * nothing is sent. "Copy a link" puts the numbers behind the # of the address,
 * and browsers do not send that part to a server.
 *
 * The same formula as in EPI Approvals: exact margins (Clopper-Pearson) on two
 * counts, what people corrected and which planted mistakes they caught.
 * tests/test_guides.py checks it against an independent calculation.
 */
(function (global) {
  'use strict';

  var RISK = 0.025; // 97.5% on each of two numbers is 95% on both together
  var STEPS = [10, 20, 50, 100, 200, 500, 1000];
  var STUDY = 0.24; // what trained reviewers caught without planted mistakes, see the page

  // ln(x!) for whole numbers: exact sums for small ones, Stirling's series above.
  var FACTORIALS = [0];
  for (var i = 1; i <= 256; i++) FACTORIALS[i] = FACTORIALS[i - 1] + Math.log(i);
  function logFactorial(x) {
    if (x <= 256) return FACTORIALS[x];
    var z = x + 1;
    return (z - 0.5) * Math.log(z) - z + 0.5 * Math.log(2 * Math.PI) + 1 / (12 * z) - 1 / (360 * z * z * z);
  }

  /** The chance of k or fewer in n when each one has chance p. Exact below one half, which is all we ask. */
  function atMost(k, n, p) {
    if (p <= 0 || k >= n || k >= Math.ceil(n * p)) return 1;
    if (p >= 1) return 0;
    var term = Math.exp(logFactorial(n) - logFactorial(k) - logFactorial(n - k) + k * Math.log(p) + (n - k) * Math.log1p(-p));
    var sum = term;
    for (var i = k; i > 0 && term > sum * 1e-17; i--) {
      term *= i / (n - i + 1) * (1 - p) / p;
      sum += term;
    }
    return Math.min(1, sum);
  }

  /** The largest real share that still fits seeing only k of n. */
  function highest(k, n, risk) {
    if (k >= n) return 1;
    var low = 0, high = 1;
    for (var i = 0; i < 50; i++) {
      var middle = (low + high) / 2;
      if (atMost(k, n, middle) <= (risk || RISK)) high = middle; else low = middle;
    }
    return high;
  }

  /** The smallest real share that still fits seeing as many as k of n. */
  function lowest(k, n) { return k <= 0 ? 0 : 1 - highest(n - k, n); }

  /** The largest share of wrong decisions that fits what was seen, 95% sure. null: nothing can be said. */
  function wrongAtMost(found, decided, caught, tests) {
    var sees = tests ? lowest(caught, tests) : 0;
    if (!decided || !sees) return null;
    var share = highest(found, decided) / sees;
    return share < 1 ? share : null;
  }

  /** 0.0147 as 67: "at most 1 in 67". Always rounded to the careful side. */
  function oneIn(share) { return share ? Math.max(1, Math.floor(1 / share)) : null; }

  /** [more decisions without a mistake, 1 in N] for the next step up, or null. */
  function nextStep(found, decided, caught, tests) {
    var now = oneIn(wrongAtMost(found, decided, caught, tests)) || 0;
    var goal = STEPS.filter(function (n) { return n > now; })[0];
    if (!goal || !tests || !lowest(caught, tests)) return null;
    function enough(total) { return (oneIn(wrongAtMost(found, total, caught, tests)) || 0) >= goal; }
    var low = decided, high = Math.max(decided, 1);
    while (!enough(high)) high *= 2;
    while (high - low > 1) {
      var middle = Math.floor((low + high) / 2);
      if (enough(middle)) high = middle; else low = middle;
    }
    return [high - decided, goal];
  }

  /** Decisions in a row without a mistake for "at most 1 in N", 95% sure, if people catch this share of all mistakes. */
  function needed(n, catches) { return Math.ceil(Math.log(0.05) / Math.log1p(-(catches || 1) / n)); }

  /** The same when people did find some mistakes and catch every one. */
  function neededWith(found, n) {
    var low = found, high = n;
    while (atMost(found, high, 1 / n) > 0.05) high *= 2;
    while (high - low > 1) {
      var middle = Math.floor((low + high) / 2);
      if (atMost(found, middle, 1 / n) <= 0.05) high = middle; else low = middle;
    }
    return high;
  }

  global.EpiAutonomy = {
    highest: highest, lowest: lowest, wrongAtMost: wrongAtMost, oneIn: oneIn,
    nextStep: nextStep, needed: needed, neededWith: neededWith
  };
  if (typeof document === 'undefined') return;

  var FIELDS = { n: 'a-n', k: 'a-k', t: 'a-t', c: 'a-c', m: 'a-m' };
  function $(id) { return document.getElementById(id); }
  if (!$('autonomy')) return;

  function whole(x) { return Math.round(x).toLocaleString('en-US'); }

  function read() {
    var v = {}, warn = [];
    for (var key in FIELDS) {
      var field = $(FIELDS[key]);
      var x = Math.floor(parseFloat(field.value));
      if (!isFinite(x)) x = 0;
      v[key] = Math.min(parseFloat(field.max), Math.max(parseFloat(field.min), x));
    }
    if (v.k > v.n) {
      warn.push('You changed or refused ' + whole(v.k) + ' decisions, but only ' + whole(v.n) + ' were checked. The calculation uses ' + whole(v.n) + '.');
      v.k = v.n;
    }
    if (v.c > v.t) {
      warn.push('You caught ' + whole(v.c) + ' planted mistakes, but only ' + whole(v.t) + ' were planted. The calculation uses ' + whole(v.t) + '.');
      v.c = v.t;
    }
    return { v: v, warn: warn };
  }

  function address(v) {
    return 'https://epilabs.org/ai-autonomy-calculator#' +
      Object.keys(FIELDS).map(function (key) { return key + '=' + v[key]; }).join('&');
  }

  function show() {
    var parsed = read(), v = parsed.v;
    var warnEl = $('a-warn');
    if (warnEl) { warnEl.textContent = parsed.warn.join(' '); warnEl.hidden = !parsed.warn.length; }
    var share = wrongAtMost(v.k, v.n, v.c, v.t);
    var blind = highest(v.k, v.n, 0.05); // if people saw every mistake
    var step = nextStep(v.k, v.n, v.c, v.t);
    var why = '';

    $('r-main').textContent = share ? 'At most 1 in ' + whole(oneIn(share)) : 'Not known yet';
    $('r-found').textContent = whole(v.k) + ' of ' + whole(v.n);
    $('r-sees').textContent = v.t ? 'At least ' + Math.floor(lowest(v.c, v.t) * 100) + ' of 100' : 'Never tested';
    $('r-month').textContent = share ? 'Up to ' + whole(Math.ceil(v.m * share)) : 'Not known yet';
    $('r-next').textContent = step ? whole(step[0]) + ' more without a mistake: at most 1 in ' + whole(step[1]) : '';
    $('r-next').parentNode.hidden = !step;

    if (!v.t) {
      why = 'Nobody knows whether your people would have seen a mistake. If they see every one, at most 1 in ' + whole(oneIn(blind)) +
        ' is wrong. If they see 1 in 4, like the people in the study below, it is 1 in ' + whole(oneIn(Math.min(1, blind / STUDY))) +
        '. Plant a few mistakes to find out which it is.';
    } else if (!v.c) {
      why = 'Your people caught none of the planted mistakes. So their yes says nothing about the AI.';
    } else if (!share) {
      why = 'Too few decisions, or too many mistakes, to promise anything yet.';
    }
    $('r-why').textContent = why;
    $('r-why').hidden = !why;
  }

  var given = /(^|&)n=/.test(location.hash.slice(1));
  if (given) {
    location.hash.slice(1).split('&').forEach(function (part) {
      var pair = part.split('='), field = FIELDS[pair[0]] && $(FIELDS[pair[0]]);
      if (field && isFinite(parseFloat(pair[1]))) field.value = parseFloat(pair[1]);
    });
  }
  show();
  if (given) $('calculator').scrollIntoView();

  $('autonomy').addEventListener('input', show);
  $('autonomy').addEventListener('submit', function (event) { event.preventDefault(); });
  $('autonomy-link').addEventListener('click', function () {
    var button = this, label = button.textContent;
    function done(ok) {
      button.textContent = ok ? 'Copied' : 'Could not copy';
      setTimeout(function () { button.textContent = label; }, 1800);
    }
    if (!navigator.clipboard) { done(false); return; }
    navigator.clipboard.writeText(address(read().v)).then(function () { done(true); }, function () { done(false); });
  });
})(typeof window === 'undefined' ? globalThis : window);
