/* "Copy the text" on /ai-agent-approval-policy: with headings and tables for
 * Word or Google Docs, and as plain text for everything else. */
(function () {
  'use strict';
  var button = document.getElementById('policy-copy'), policy = document.getElementById('policy');
  if (!button || !policy) return;

  function copy() {
    var text = policy.innerText;
    if (!navigator.clipboard) return Promise.reject();
    if (!window.ClipboardItem || !navigator.clipboard.write) return navigator.clipboard.writeText(text);
    return navigator.clipboard.write([new ClipboardItem({
      'text/html': new Blob([policy.innerHTML], { type: 'text/html' }),
      'text/plain': new Blob([text], { type: 'text/plain' })
    })]);
  }

  button.addEventListener('click', function () {
    var label = button.textContent;
    function done(ok) {
      button.textContent = ok ? 'Copied' : 'Could not copy';
      setTimeout(function () { button.textContent = label; }, 1800);
    }
    copy().then(function () { done(true); }, function () { done(false); });
  });
})();
