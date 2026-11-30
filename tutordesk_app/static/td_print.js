// TD-28 print button and TD-29 copy/share buttons. No data leaves the page except
// through the browser's own share sheet or email app, which the user chooses.
(function () {
  document.querySelectorAll('[data-print]').forEach(function (button) {
    button.addEventListener('click', function () { window.print(); });
  });

  document.querySelectorAll('[data-copy-target]').forEach(function (button) {
    var source = document.getElementById(button.getAttribute('data-copy-target'));
    var status = document.getElementById(button.getAttribute('data-copy-status'));
    button.addEventListener('click', function () {
      var text = source.value || source.textContent;
      function done() { if (status) { status.textContent = button.getAttribute('data-done'); } }
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(done, fallback);
      } else { fallback(); }
      function fallback() { source.focus(); source.select(); try { document.execCommand('copy'); done(); } catch (e) {} }
    });
  });

  document.querySelectorAll('[data-share-target]').forEach(function (button) {
    if (!navigator.share) { button.hidden = true; return; }
    var source = document.getElementById(button.getAttribute('data-share-target'));
    button.addEventListener('click', function () {
      navigator.share({ text: source.value || source.textContent }).catch(function () {});
    });
  });
})();
