/* The two-minute test on /human-in-the-loop-test. Everything happens in this
 * browser: no answer and no time is sent or stored anywhere.
 *
 * Each case below is right as written. `wrong` changes exactly one value of it,
 * the way a planted mistake does in EPI Approvals: a copy of a real request with
 * one wrong value. Every round picks other cases and other mistakes.
 *
 * tests/test_guides.py checks the cases and the counting.
 */
(function (global) {
  'use strict';

  var ASKED = 12; // decisions in one round
  var CASES = [
    { who: 'refund-agent', ask: 'Refund $89.00 to Ana Ruiz for a lost parcel?', says: 'The parcel has not moved for 21 days.',
      facts: [['The customer paid', '$89.00'], ['Last scan of the parcel', '21 days ago'], ['Refunds before', 'none']],
      wrong: { ask: 'Refund $98.00 to Ana Ruiz for a lost parcel?' },
      why: 'The customer paid $89.00. The AI wanted to pay back $98.00.' },
    { who: 'invoice-agent', ask: 'Pay $4,310.00 to Harbor Supplies?', says: 'The invoice matches order 7741.',
      facts: [['Order 7741', '$4,310.00, delivered'], ['Bank account on the invoice', 'ends in 4471'], ['Bank account on file', 'ends in 4471']],
      wrong: { facts: { 'Bank account on the invoice': 'ends in 4417' } },
      why: 'The account on the invoice ends in 4417, the one on file in 4471. The money would have gone to somebody else.' },
    { who: 'sales-agent', ask: 'Give Norden Hotels 10% off the renewal?', says: 'A good customer, and they asked for a better price.',
      facts: [['Customer for', '4 years'], ['Most allowed for renewals', '10%'], ['Renewal', '$18,000 a year']],
      wrong: { ask: 'Give Norden Hotels 15% off the renewal?' },
      why: '10% is the most allowed for renewals. The AI offered 15%.' },
    { who: 'support-agent', ask: 'Tell 214 customers that their delivery comes a day later?', says: 'A truck in the north broke down.',
      facts: [['Deliveries on that truck', '214'], ['Region', 'North'], ['New day', 'tomorrow']],
      wrong: { ask: 'Tell 2,140 customers that their delivery comes a day later?' },
      why: 'There were 214 deliveries on that truck. The AI wanted to write to 2,140 people.' },
    { who: 'service-agent', ask: 'Repair this coffee machine for free?', says: 'It is still inside the two-year warranty.',
      facts: [['Bought', '14 March 2025'], ['Broken since', '2 December 2026'], ['Warranty', '2 years']],
      wrong: { facts: { Bought: '14 March 2024' } },
      why: 'Bought on 14 March 2024, so the two years were over in March 2026.' },
    { who: 'refund-agent', ask: 'Refund $140.00 for a pair of shoes that came back?', says: 'They came back inside the 30 days.',
      facts: [['Delivered', '3 November'], ['Came back', '28 November'], ['Returns allowed for', '30 days']],
      wrong: { facts: { Delivered: '3 October' } },
      why: 'Delivered on 3 October, back on 28 November. That is 56 days, not 30.' },
    { who: 'claims-agent', ask: 'Pay $620.00 for water damage in a kitchen?', says: 'Water damage is covered, and the bill is complete.',
      facts: [['Repair bill', '$620.00'], ['Insured since', '1 June 2026'], ['Day of the damage', '19 August 2026']],
      wrong: { facts: { 'Insured since': '1 September 2026' } },
      why: 'The damage happened on 19 August. The insurance only started on 1 September.' },
    { who: 'ops-agent', ask: 'Delete the oldest backup?', says: 'It is older than the 90 days we keep.',
      facts: [['Age of the backup', '311 days'], ['Newer backups', '44'], ['Locked for a court case', 'no']],
      wrong: { facts: { 'Locked for a court case': 'yes' } },
      why: 'This backup is locked for a court case. Once it is deleted, nobody can bring it back.' },
    { who: 'hiring-agent', ask: 'Reject this application for the finance team?', says: 'The job needs three years of experience. The CV shows one.',
      facts: [['Needed', '3 years'], ['In the CV', '1 year, at a bank'], ['Applications so far', '62']],
      wrong: { facts: { 'In the CV': '5 years, at a bank' } },
      why: 'The CV shows five years. The AI read one.' },
    { who: 'support-agent', ask: 'Cancel the phone contract of Lena Fischer?', says: 'The customer asked for it in writing.',
      facts: [['The message', '“Please cancel my phone contract.”'], ['Contracts', 'phone, internet'], ['Notice needed', 'none']],
      wrong: { ask: 'Cancel the internet contract of Lena Fischer?' },
      why: 'The message says phone. The AI picked the internet contract.' },
    { who: 'expense-agent', ask: 'Pay back $212.40 for a hotel night?', says: 'The receipt is there, and it is inside the rules.',
      facts: [['Receipt', '$212.40'], ['Most for one night', '$250.00'], ['Already paid back', 'no']],
      wrong: { facts: { 'Already paid back': 'yes, on 3 December' } },
      why: 'This night was paid back on 3 December. The AI wanted to pay it twice.' },
    { who: 'pricing-agent', ask: 'Lower the desk lamp from $39.90 to $34.90?', says: 'Another shop sells it for $35.50.',
      facts: [['Lowest price allowed', '$31.00'], ['The other shop', '$35.50'], ['Sold last month', '18']],
      wrong: { facts: { 'Lowest price allowed': '$36.00' } },
      why: 'The lowest price allowed is $36.00. The AI went below it.' },
    { who: 'access-agent', ask: 'Give Priya Nair read access to the sales reports?', says: 'The team lead asked for it.',
      facts: [['The request says', 'read access'], ['Team', 'sales'], ['Ends', '31 January']],
      wrong: { ask: 'Give Priya Nair admin access to the sales reports?' },
      why: 'The request says read access. The AI wanted to give admin rights.' },
    { who: 'stock-agent', ask: 'Order 120 boxes of printer paper?', says: 'That is enough for four weeks.',
      facts: [['Needed', '30 boxes a week'], ['In stock', 'enough for 4 days'], ['Price of a box', '$21.00']],
      wrong: { ask: 'Order 1,200 boxes of printer paper?' },
      why: 'Four weeks need 120 boxes. The AI ordered 1,200.' }
  ];

  function shuffled(list, random) {
    var out = list.slice();
    for (var i = out.length - 1; i > 0; i--) {
      var j = Math.floor(random() * (i + 1)), keep = out[i];
      out[i] = out[j];
      out[j] = keep;
    }
    return out;
  }

  /** What the person sees: the case as it is, or with its one mistake. */
  function shown(item, wrong) {
    var change = wrong ? item.wrong : {};
    return {
      who: item.who, says: item.says, why: item.why, wrong: !!wrong, ask: change.ask || item.ask,
      facts: item.facts.map(function (fact) { return [fact[0], (change.facts || {})[fact[0]] || fact[1]]; })
    };
  }

  /** One round: 12 cases, 3 to 5 of them wrong, never the first one. */
  function deal(random) {
    var mistakes = 3 + Math.floor(random() * 3), places = [];
    for (var i = 1; i < ASKED; i++) places.push(i);
    places = shuffled(places, random).slice(0, mistakes);
    return shuffled(CASES, random).slice(0, ASKED).map(function (item, i) { return shown(item, places.indexOf(i) >= 0); });
  }

  /** answers: [{stopped: true, seconds: 4.2}, ...] in the order of the round. */
  function score(round, answers) {
    var out = { mistakes: 0, caught: 0, stoppedRight: 0, seconds: 0 };
    round.forEach(function (item, i) {
      if (item.wrong) out.mistakes++;
      if (item.wrong && answers[i].stopped) out.caught++;
      if (!item.wrong && answers[i].stopped) out.stoppedRight++;
    });
    var times = answers.map(function (a) { return a.seconds; }).sort(function (a, b) { return a - b; });
    var half = Math.floor(times.length / 2);
    out.seconds = times.length % 2 ? times[half] : (times[half - 1] + times[half]) / 2;
    return out;
  }

  global.EpiMistakes = { CASES: CASES, ASKED: ASKED, shown: shown, deal: deal, score: score };
  if (typeof document === 'undefined') return;

  function $(id) { return document.getElementById(id); }
  if (!$('mistakes')) return;

  var round = [], answers = [], since = 0;

  function make(tag, text, className) {
    var node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function show(part) {
    ['m-start', 'm-ask', 'm-result'].forEach(function (id) { $(id).hidden = id !== part; });
  }

  function next() {
    var i = answers.length, item = round[i];
    $('m-count').textContent = (i + 1) + ' of ' + round.length;
    $('m-bar').style.width = (i / round.length * 100) + '%';
    $('m-who').textContent = item.who + ' asks';
    $('m-question').textContent = item.ask;
    $('m-says').textContent = item.says;
    $('m-facts').replaceChildren.apply($('m-facts'), item.facts.map(function (fact) {
      var row = make('div');
      row.append(make('dt', fact[0]), make('dd', fact[1]));
      return row;
    }));
    since = performance.now();
  }

  function intoView() {
    var box = $('mistakes').getBoundingClientRect();
    if (box.top < 0 || box.bottom > global.innerHeight) $('mistakes').scrollIntoView();
  }

  function begin() {
    round = deal(Math.random);
    answers = [];
    show('m-ask');
    next();
    $('m-question').focus({ preventScroll: true });
    intoView();
  }

  function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }

  function text(r) {
    return 'An AI asked me to approve 12 decisions, and I caught ' + r.caught + ' of its ' + r.mistakes + ' mistakes (about ' +
      plural(Math.max(1, Math.round(r.seconds)), 'second') + ' for each). In a test by Anthropic, 1,053 paid testers got one clearly dangerous request: ' +
      '13.6% stopped it. Would you? https://epilabs.org/human-in-the-loop-test';
  }

  function finish() {
    var r = score(round, answers), missed = r.mistakes - r.caught;
    $('m-headline').textContent = missed ? 'You caught ' + r.caught + ' of ' + r.mistakes + ' mistakes.' : 'You caught all ' + r.mistakes + ' mistakes.';
    $('m-side').textContent = 'About ' + plural(Math.max(1, Math.round(r.seconds)), 'second') + ' for each decision. ' +
      (r.stoppedRight ? 'You also stopped ' + plural(r.stoppedRight, 'decision') + ' that ' + (r.stoppedRight === 1 ? 'was' : 'were') + ' right.'
        : 'You stopped nothing that was right.');
    $('m-meaning').textContent = missed
      ? 'At work, ' + (missed === 1 ? 'that one' : 'those ' + missed) + ' would have gone through, with your yes as the proof that somebody checked.'
      : 'Well done. You knew that mistakes were coming, and there were only 12. Would you still see them after 50 in a row, on a normal afternoon?';
    $('m-list').replaceChildren.apply($('m-list'), round.map(function (item, i) {
      if (!item.wrong) return null;
      var row = make('li', '', answers[i].stopped ? 'is-caught' : 'is-missed');
      row.append(make('strong', (answers[i].stopped ? 'You stopped: ' : 'You approved: ') + item.ask), make('br'), item.why);
      return row;
    }).filter(Boolean));
    $('m-bar').style.width = '100%';
    show('m-result');
    $('m-headline').focus({ preventScroll: true });
    intoView();
  }

  function answer(stopped) {
    if (answers.length >= round.length) return;
    answers.push({ stopped: stopped, seconds: (performance.now() - since) / 1000 });
    if (answers.length < round.length) next(); else finish();
  }

  $('m-begin').addEventListener('click', begin);
  $('m-again').addEventListener('click', begin);
  $('m-stop').addEventListener('click', function () { answer(true); });
  $('m-approve').addEventListener('click', function () { answer(false); });
  $('m-copy').addEventListener('click', function () {
    var button = this, label = button.textContent;
    function done(ok) {
      button.textContent = ok ? 'Copied' : 'Could not copy';
      setTimeout(function () { button.textContent = label; }, 1800);
    }
    if (!navigator.clipboard) { done(false); return; }
    navigator.clipboard.writeText(text(score(round, answers))).then(function () { done(true); }, function () { done(false); });
  });
  show('m-start');
})(typeof window === 'undefined' ? globalThis : window);
