// "Send PDF on WhatsApp" buttons (.js-wa-pdf): shares the invoice PDF itself, never a link.
// Where the browser can't share files, downloads the PDF and opens the chat to attach it by hand.
// Dispatches 'wa-pdf-sent' on the button once done, for the page to log.
(function () {
  var ready = new WeakMap();  // button -> File, kept for a second tap (see NotAllowedError below)

  function toast(text) {
    var el = document.createElement('div');
    el.className = 'no-print';
    el.setAttribute('role', 'status');
    el.textContent = text;
    el.style.cssText = 'position:fixed;left:50%;bottom:20px;transform:translateX(-50%);z-index:2000;' +
      'max-width:90%;padding:12px 18px;border-radius:6px;background:#222;color:#fff;font-size:14px';
    document.body.appendChild(el);
    setTimeout(function () { el.remove(); }, 6000);
  }

  function fetchPdf(url, name) {
    return fetch(url, { credentials: 'same-origin' }).then(function (res) {
      // A lost session or no access to Sales redirects to an HTML page with status 200.
      if (!res.ok || (res.headers.get('Content-Type') || '').indexOf('application/pdf') !== 0) {
        throw new Error('not a pdf');
      }
      return res.blob();
    }).then(function (blob) { return new File([blob], name, { type: 'application/pdf' }); });
  }

  function download(file) {
    var a = document.createElement('a');
    a.href = URL.createObjectURL(file);
    a.download = file.name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 60000);
  }

  document.addEventListener('click', function (e) {
    var btn = e.target.closest('.js-wa-pdf');
    if (!btn || btn.disabled) return;
    var d = btn.dataset;
    var name = 'Invoice_' + d.invoiceNo.replace(/[\\/]/g, '-') + '.pdf';
    var canShare = !!(navigator.canShare &&
      navigator.canShare({ files: [new File([''], name, { type: 'application/pdf' })] }));
    function done() { btn.dispatchEvent(new CustomEvent('wa-pdf-sent', { bubbles: true })); }

    // Clipboard and the new tab must happen now, while the click still counts as a user gesture.
    var copied = navigator.clipboard
      ? navigator.clipboard.writeText(d.message).then(function () { return true; }, function () { return false; })
      : Promise.resolve(false);
    if (!canShare) {
      window.open('https://wa.me/' + d.phone + '?text=' + encodeURIComponent(d.message), '_blank', 'noopener');
    }

    btn.disabled = true;
    var cached = ready.get(btn);
    (cached ? Promise.resolve(cached) : fetchPdf(d.pdfUrl, name)).then(function (file) {
      if (!canShare) {
        download(file);
        done();
        return copied.then(function (ok) {
          toast('Invoice PDF downloaded — attach it in WhatsApp' + (ok ? ' (message text copied)' : ''));
        });
      }
      ready.set(btn, file);
      return navigator.share({ files: [file], title: 'Invoice ' + d.invoiceNo, text: d.message }).then(done);
    }).catch(function (err) {
      if (err.name === 'AbortError') return;  // user closed the share sheet
      // Some browsers (iOS Safari) drop the gesture while the PDF downloads; it's cached now.
      toast(err.name === 'NotAllowedError' ? 'PDF ready — tap the button again to share'
        : 'Could not get the invoice PDF. Reload and check you can open this sale.');
    }).then(function () { btn.disabled = false; });
  });
})();
