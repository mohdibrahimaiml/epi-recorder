/* The numbers on /pilot. Everything happens in this browser: nothing is sent.
 * "Copy a link" puts the numbers behind the # of the address, and browsers do
 * not send that part to a server.
 *
 * tests/test_buyer_pages.py checks the arithmetic.
 */
(function (global) {
  'use strict';

  var PRICE = 500; // EPI Approvals, dollars a month
  var CHECKED = 1 / 20; // of what the AI does alone, this many still go to a person
  var PLANTED = 1 / 20; // one planted mistake comes along with this many requests to people

  /** n decisions a month, m minutes each, c dollars an hour, s of 100 inside limits, a largest amount, d most a day */
  function plan(v) {
    var alone = v.s / 100;
    var forPeople = v.n * ((1 - alone) + alone * CHECKED) * (1 + PLANTED);
    var now = v.n * v.m / 60;
    var then = Math.min(now, forPeople * v.m / 60);
    var money = (now - then) * v.c;
    return { now: now, then: then, hours: now - then, money: money, net: money - PRICE, worst: v.a * v.d };
  }

  global.EpiPilot = { plan: plan, PRICE: PRICE };
  if (typeof document === 'undefined') return;

  var FIELDS = { n: 'c-n', m: 'c-m', c: 'c-c', s: 'c-s', a: 'c-a', d: 'c-d' };
  function $(id) { return document.getElementById(id); }
  if (!$('calc')) return;

  function whole(x) { return Math.round(x).toLocaleString('en-US'); }
  function dollars(x) { return (x < 0 ? '-$' : '$') + whole(Math.abs(x)); }
  function hours(x) { return (x > 0 && x < 10 ? x.toFixed(1) : whole(x)) + (x.toFixed(1) === '1.0' ? ' hour' : ' hours'); }

  function read() {
    var v = {};
    for (var key in FIELDS) {
      var field = $(FIELDS[key]);
      var x = parseFloat(field.value);
      if (!isFinite(x)) x = parseFloat(field.defaultValue);
      v[key] = Math.min(parseFloat(field.max), Math.max(parseFloat(field.min), x));
    }
    return v;
  }

  function address(v) {
    return 'https://epilabs.org/pilot#' + Object.keys(FIELDS).map(function (key) { return key + '=' + v[key]; }).join('&');
  }

  function message(v, r, link) {
    return 'Subject: Can our AI work alone? A three-week test\n\n' +
      'Today our people check about ' + whole(v.n) + ' AI decisions a month. That is about ' + hours(r.now) +
      ', and nobody can say how often the AI is wrong.\n\n' +
      'EPI Approvals gives us that number from our own decisions. If it is good enough, we sign what the AI may do alone, ' +
      'with limits and with a person on 1 in 20. That could save us about ' + hours(r.hours) + ' a month.\n\n' +
      'It runs on our own server, and the maker receives nothing unless we switch on its cloud. The trial is free and complete. After that it is $500 a month ' +
      'for the whole company, and we can stop any month.\n\n' +
      'I need: one engineer for the connection, the two or three people who check these decisions today, and somebody who may ' +
      'sign the limits.\n\n' +
      'The plan with our numbers: ' + link + '\n' +
      'Security answers for IT: https://epilabs.org/security\n\n' +
      'Shall we start with one kind of decision?';
  }

  var changed = false;
  function show() {
    var v = read(), r = plan(v);
    $('r-now').textContent = hours(r.now) + ' a month';
    $('r-then').textContent = hours(r.then) + ' a month';
    $('r-money').textContent = dollars(r.money) + ' a month';
    $('r-net').textContent = dollars(r.net) + ' a month';
    $('r-worst').textContent = $('d-worst').textContent = whole(r.worst);
    $('r-fit').textContent = r.net > 0 ? ''
      : 'With these numbers it costs more than it saves in working time. Then the reason to have it is the proof, not the hours.';
    $('message').textContent = message(v, r, changed ? address(v) : 'https://epilabs.org/pilot');
  }

  function copy(button, text) {
    var label = button.textContent;
    function done(ok) {
      button.textContent = ok ? 'Copied' : 'Could not copy';
      setTimeout(function () { button.textContent = label; }, 1800);
    }
    if (!navigator.clipboard) { done(false); return; }
    navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(false); });
  }

  var given = /(^|&)n=/.test(location.hash.slice(1));
  if (given) {
    location.hash.slice(1).split('&').forEach(function (part) {
      var pair = part.split('='), field = FIELDS[pair[0]] && $(FIELDS[pair[0]]);
      if (field && isFinite(parseFloat(pair[1]))) field.value = parseFloat(pair[1]);
    });
    changed = true;
  }
  show();
  if (given) $('numbers').scrollIntoView();

  $('calc').addEventListener('input', function () { changed = true; show(); });
  $('calc').addEventListener('submit', function (event) { event.preventDefault(); });
  $('pilot-print').addEventListener('click', function () { global.print(); });
  $('pilot-link').addEventListener('click', function () { copy(this, address(read())); });
  $('pilot-copy').addEventListener('click', function () { copy(this, $('message').textContent); });
})(typeof window === 'undefined' ? globalThis : window);
