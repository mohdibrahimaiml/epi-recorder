/* Interactive no-install preview of EPI Approvals (/approvals-preview).
 * Everything runs locally in the browser: nothing is signed, stored, or sent.
 */
(function (global) {
  'use strict';

  var ITEMS = [
    {
      id: 'refund-10482',
      who: 'support-bot',
      about: 'order 10482',
      question: 'Refund $480 to Ana Ruiz for a lost parcel?',
      aiSays: 'Refund the full amount on the order.',
      facts: [
        'Customer paid: $480.00 (3 items at $160 each)',
        'Order status: 2 of 3 items delivered; 1 item ($160) missing',
        'Previous refunds: none'
      ],
      field: { name: 'amount', label: 'Amount ($)', initial: '480', type: 'number' },
      doc: { name: 'Parcel tracking', note: 'Carrier log: 2 of 3 items delivered on 12 Dec. 1 item ($160) still missing.' },
      yesLabel: 'Refund $480',
      noLabel: "Don't refund",
      changeLabel: function (val) { return 'Change amount to $' + val + ' and refund'; }
    },
    {
      id: 'loan-ana',
      who: 'loan-agent',
      about: 'application L-8821',
      question: "Decline Ana Ruiz's loan application?",
      aiSays: 'Monthly income looks below the threshold.',
      facts: [
        'Verified payslip income: $3,850 a month',
        'Minimum required: $2,500 a month'
      ],
      field: null,
      doc: { name: 'Payslip summary', note: 'Payroll verified: $3,850/month net over the last 6 months.' },
      yesLabel: 'Decline the loan',
      noLabel: "Don't decline",
      changeLabel: null
    }
  ];

  function evaluateAction(item, choice, fieldVal, docOpened, reason) {
    var trimmedVal = fieldVal === undefined || fieldVal === null ? '' : String(fieldVal).trim();
    var changed = !!(item.field && choice === 'yes' && trimmedVal !== item.field.initial);
    if (item.field && choice === 'yes') {
      var num = Number(trimmedVal);
      if (!trimmedVal || !isFinite(num) || num < 0) {
        return { ok: false, error: 'Enter a valid amount before continuing.' };
      }
    }
    if (choice === 'yes' && !docOpened) {
      return { ok: false, error: 'Open ' + item.doc.name + ' first.' };
    }
    var kind = choice === 'no' ? 'no' : (changed ? 'change' : 'yes');
    var needsReason = kind === 'change';
    if (needsReason && !String(reason || '').trim()) {
      return { ok: false, error: 'Write why you changed the value.' };
    }
    var actionText = choice === 'no'
      ? item.noLabel
      : (changed ? item.changeLabel(trimmedVal) : item.yesLabel);
    return { ok: true, kind: kind, changed: changed, needsReason: needsReason, actionText: actionText, value: trimmedVal };
  }

  global.EpiApprovalsPreview = { ITEMS: ITEMS, evaluateAction: evaluateAction };
  if (typeof document === 'undefined') return;

  var root = document.getElementById('apv-root');
  if (!root) return;

  var state = freshState();

  function freshState() {
    return {
      waiting: ITEMS.slice(),
      done: [],
      activeId: null,
      opened: {},
      docVisible: false,
      valueDraft: {},
      confirming: null,
      error: '',
      openedAt: 0
    };
  }

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (k === 'class') node.className = attrs[k];
        else if (k === 'text') node.textContent = attrs[k];
        else if (k.indexOf('on') === 0 && typeof attrs[k] === 'function') node.addEventListener(k.slice(2), attrs[k]);
        else if (attrs[k] !== null && attrs[k] !== undefined && attrs[k] !== false) node.setAttribute(k, attrs[k] === true ? '' : String(attrs[k]));
      });
    }
    (children || []).forEach(function (child) {
      if (child) node.appendChild(typeof child === 'string' ? document.createTextNode(child) : child);
    });
    return node;
  }

  function findActive() {
    for (var i = 0; i < state.waiting.length; i++) {
      if (state.waiting[i].id === state.activeId) return state.waiting[i];
    }
    return null;
  }

  /* Everything is drawn anew after each click. Whoever uses a keyboard or a screen reader stays
   * where they were, or is taken to the heading of what has just opened. */
  function render(opened) {
    var had = root.contains(document.activeElement) ? document.activeElement.id : '';
    var active = findActive();
    if (active) {
      renderRequest(active);
    } else {
      renderQueue();
    }
    var next = opened ? root.querySelector('h2') : document.getElementById(had);
    if (next) next.focus();
  }

  function renderQueue() {
    var nodes = [];
    if (state.waiting.length) {
      nodes.push(el('h2', { class: 'apv-h2', tabindex: '-1', text: state.waiting.length + ' waiting for you' }));
      nodes.push(el('p', { class: 'apv-sub', text: 'EPI Approvals makes your AI ask a person before it acts, and keeps a signed proof of who decided. Open a request to try reviewing it.' }));
      var list = el('ul', { class: 'apv-queue' }, state.waiting.map(function (item) {
        return el('li', null, [
          el('button', {
            type: 'button',
            class: 'apv-card-btn',
            'data-open': item.id,
            onclick: function () {
              state.activeId = item.id;
              state.docVisible = false;
              state.confirming = null;
              state.error = '';
              state.openedAt = performance.now();
              if (item.field && state.valueDraft[item.id] === undefined) {
                state.valueDraft[item.id] = item.field.initial;
              }
              render(true);
            }
          }, [
            el('strong', { text: item.question }),
            el('span', { text: item.who + ' asks about ' + item.about + ' · 24 hours left' })
          ])
        ]);
      }));
      nodes.push(list);
    } else {
      nodes.push(el('h2', { class: 'apv-h2', id: 'apv-empty-heading', tabindex: '-1', text: 'Nothing is waiting for you' }));
      nodes.push(el('p', { class: 'apv-sub', text: 'EPI Approvals makes your AI ask a person before it acts, and keeps a signed proof of who decided. New requests show up here.' }));
    }

    if (state.done.length) {
      nodes.push(el('h3', { class: 'apv-h3', text: 'You answered' }));
      nodes.push(el('ul', { class: 'apv-done' }, state.done.map(function (row) {
        return el('li', null, [
          el('strong', { text: row.question }),
          el('span', { class: 'apv-pill apv-pill--' + row.kind, text: row.actionText }),
          el('small', { text: 'Opened ' + row.docName + ' · ' + row.seconds + 's' + (row.reason ? ' · Why: ' + row.reason : '') })
        ]);
      })));
    }

    if (state.done.length || !state.waiting.length) {
      nodes.push(el('div', { class: 'ap-actions ap-actions--tight' }, [
        el('button', {
          type: 'button',
          class: 'z-btn-ghost',
          id: 'apv-reset',
          onclick: function () { state = freshState(); render(true); }
        }, ['Reset preview']),
        el('a', { class: 'z-btn-primary', href: 'https://cloud.epilabs.org/approvals' }, ['Start the free trial'])
      ]));
    }

    root.replaceChildren.apply(root, nodes);
  }

  function renderRequest(item) {
    var val = item.field ? (state.valueDraft[item.id] !== undefined ? state.valueDraft[item.id] : item.field.initial) : '';
    var changed = !!(item.field && String(val).trim() !== item.field.initial);
    var docOpened = !!state.opened[item.id];
    var yesText = changed ? item.changeLabel(String(val).trim() || '?') : item.yesLabel;

    var yesBtn = el('button', {
      type: 'button',
      class: 'apv-answer',
      id: 'apv-yes',
      onclick: function () { startConfirm(item, 'yes'); }
    }, [yesText]);

    var noBtn = el('button', {
      type: 'button',
      class: 'apv-answer',
      id: 'apv-no',
      onclick: function () { startConfirm(item, 'no'); }
    }, [item.noLabel]);

    var nodes = [
      el('button', {
        type: 'button',
        class: 'apv-back',
        onclick: function () { state.activeId = null; state.confirming = null; state.error = ''; render(true); }
      }, ['← Back to queue']),
      el('p', { class: 'apv-from' }, [el('strong', { text: item.who }), ' asks about ' + item.about + '. 24 hours left to answer.']),
      el('h2', { class: 'apv-question', id: 'apv-question', tabindex: '-1', text: item.question }),
      el('section', { class: 'apv-box apv-box--ai' }, [
        el('h3', { text: 'The AI says' }),
        el('p', { text: item.aiSays })
      ]),
      el('section', { class: 'apv-box apv-box--facts' }, [
        el('h3', { text: 'From your system' }),
        el('ul', null, item.facts.map(function (line) { return el('li', { text: line }); }))
      ])
    ];

    if (item.field) {
      var input = el('input', {
        id: 'apv-field',
        type: 'number',
        step: 'any',
        value: val,
        oninput: function (e) {
          state.valueDraft[item.id] = e.target.value;
          state.error = '';
          var nowChanged = String(e.target.value).trim() !== item.field.initial;
          yesBtn.textContent = nowChanged ? item.changeLabel(String(e.target.value).trim() || '?') : item.yesLabel;
        }
      });
      nodes.push(el('div', { class: 'apv-field' }, [
        el('label', { for: 'apv-field', text: item.field.label }),
        input,
        el('small', { text: 'You can correct this value before deciding.' })
      ]));
    }

    var docStatus = el('small', {
      id: 'apv-doc-status',
      class: docOpened ? 'apv-opened' : '',
      text: docOpened ? 'opened' : 'not opened'
    });
    var docBtn = el('button', {
      type: 'button',
      id: 'apv-doc',
      class: 'apv-doc-btn',
      onclick: function () {
        state.opened[item.id] = true;
        state.docVisible = !state.docVisible;
        state.error = '';
        render();
      }
    }, [el('span', { text: item.doc.name }), docStatus]);
    nodes.push(el('section', { class: 'apv-docs' }, [
      el('h3', { text: 'Documents' }),
      docBtn,
      state.docVisible ? el('p', { class: 'apv-doc-note', id: 'apv-doc-note', text: item.doc.note }) : null
    ]));

    if (state.error) {
      nodes.push(el('p', { class: 'apv-error', id: 'apv-error', role: 'alert', text: state.error }));
    }

    if (state.confirming) {
      var info = evaluateAction(item, state.confirming, val, docOpened, 'placeholder');
      var needsReason = state.confirming === 'yes' && changed;
      var reasonInput = el('textarea', {
        id: 'apv-why',
        rows: '2',
        maxlength: '300',
        placeholder: needsReason ? 'Example: two of three items arrived' : 'Optional note for the record'
      });
      nodes.push(el('form', {
        class: 'apv-confirm',
        id: 'apv-confirm',
        onsubmit: function (e) {
          e.preventDefault();
          var check = evaluateAction(item, state.confirming, val, docOpened, reasonInput.value);
          if (!check.ok) {
            state.error = check.error;
            render();
            return;
          }
          var secs = Math.max(1, Math.round((performance.now() - state.openedAt) / 1000));
          state.done.unshift({
            question: item.question,
            kind: check.kind,
            actionText: check.actionText,
            docName: docOpened ? '1 of 1' : '0 of 1',
            seconds: secs,
            reason: String(reasonInput.value || '').trim()
          });
          state.waiting = state.waiting.filter(function (x) { return x.id !== item.id; });
          state.activeId = null;
          state.confirming = null;
          state.docVisible = false;
          state.error = '';
          render(true);
        }
      }, [
        el('h3', { text: 'Confirm: ' + info.actionText }),
        el('p', { class: 'apv-confirm-note', text: state.confirming === 'no' ? 'The AI will be told not to go ahead.' : 'The AI will go ahead with this exact action.' }),
        el('label', { for: 'apv-why', text: needsReason ? 'Why did you change it? (required)' : 'Why? (optional)' }),
        reasonInput,
        el('div', { class: 'apv-actions' }, [
          el('button', { type: 'button', class: 'z-btn-ghost', onclick: function () { state.confirming = null; state.error = ''; render(true); } }, ['Back']),
          el('button', { type: 'submit', id: 'apv-sign', class: 'z-btn-primary' }, ['Sign preview with Face ID / PIN'])
        ]),
        el('p', { class: 'apv-tiny', text: 'Preview only — no key is used and nothing leaves your browser.' })
      ]));
    } else {
      nodes.push(el('div', { class: 'apv-actions' }, [noBtn, yesBtn]));
    }

    root.replaceChildren.apply(root, nodes);
  }

  function startConfirm(item, choice) {
    var val = item.field ? state.valueDraft[item.id] : '';
    var docOpened = !!state.opened[item.id];
    var check = evaluateAction(item, choice, val, docOpened, 'check-only');
    if (!check.ok) {
      state.error = check.error;
      render();
      return;
    }
    state.error = '';
    state.confirming = choice;
    render();
    var why = document.getElementById('apv-why');
    if (why) why.focus();
  }

  render();
})(typeof window === 'undefined' ? globalThis : window);
