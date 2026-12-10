// "Send PDF on WhatsApp" (.js-wa-pdf) and "Send with UPI QR" (.js-wa-qr). Both open the customer's own
// chat (wa.me/<phone>) with the message filled in; the file is attached by hand, because the OS share
// sheet ignores the phone number. Dispatches 'wa-pdf-sent' on the button, for the page to log.
(function () {
  var current;

  function toast(text) {
    if (current) current.remove();
    var el = current = document.createElement('div');
    el.className = 'no-print';
    el.setAttribute('role', 'status');
    el.textContent = text;
    el.style.cssText = 'position:fixed;left:50%;bottom:20px;transform:translateX(-50%);z-index:2000;' +
      'width:max-content;max-width:90%;padding:12px 18px;border-radius:6px;background:#222;color:#fff;font-size:14px';
    document.body.appendChild(el);
    setTimeout(function () { el.remove(); }, 8000);
  }

  function save(href, name) {
    var a = document.createElement('a');
    a.href = href;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  // Throws unless the response is the expected file (a lost session redirects to an HTML page).
  function expect(type) {
    return function (res) {
      if (!res.ok || (res.headers.get('Content-Type') || '').indexOf(type) !== 0) throw new Error('not ' + type);
      return res;
    };
  }

  document.addEventListener('click', function (e) {
    var btn = e.target.closest('.js-wa-pdf, .js-wa-qr');
    if (!btn || btn.disabled) return;
    var d = btn.dataset;
    var chat = 'https://wa.me/' + d.phone + '?text=' + encodeURIComponent(d.message);
    var ref = String(d.invoiceNo || d.ref).replace(/[\\/]/g, '-');
    function done() { btn.dispatchEvent(new CustomEvent('wa-pdf-sent', { bubbles: true })); }

    if (btn.classList.contains('js-wa-pdf')) {
      var name = 'Invoice_' + ref + '.pdf';
      // Everything here runs inside the click, so no pop-up blocker or lost clipboard permission.
      if (navigator.clipboard) navigator.clipboard.writeText(d.message).catch(function () {});
      save(d.pdfUrl, name);
      window.open(chat, '_blank', 'noopener');
      toast(name + ' downloaded — tap Attach (📎) in WhatsApp to send it');
      done();
      fetch(d.pdfUrl, { method: 'HEAD' }).then(expect('application/pdf')).catch(function () {
        toast('Could not get the invoice PDF. Reload and check you are still logged in.');
      });
      return;
    }

    btn.disabled = true;
    var png = fetch(d.qrUrl).then(expect('image/png')).then(function (res) { return res.blob(); });
    var copy;
    try {  // the write must start inside the click; it accepts the still-loading image
      copy = navigator.clipboard.write([new ClipboardItem({ 'image/png': png })]);
    } catch (err) {
      copy = Promise.reject(err);
    }
    // Open the chat only after copying: switching tabs first would make the browser refuse the copy.
    copy.then(function () { return true; }, function () { return false; }).then(function (copied) {
      return png.then(function (blob) {
        if (!copied) save(URL.createObjectURL(blob), 'UPI_QR_' + ref + '.png');
        var tab = window.open(chat, '_blank');
        if (tab) tab.opener = null; else window.location.href = chat;  // pop-up blocked after the wait
        toast('UPI QR ready — paste or attach in WhatsApp');
        done();
      });
    }).catch(function () {
      toast('Could not get the UPI QR. Reload and check you are still logged in.');
    }).then(function () { btn.disabled = false; });
  });
})();
