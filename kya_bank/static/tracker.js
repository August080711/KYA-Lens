/* KYA Demo Bank passive tracker.
 * Records WHEN and WHERE things happen, never WHAT is typed:
 *  - keys: only a category (char / backspace / enter / ...), never the character
 *  - inputs: only the input type (insertText / insertFromPaste / ...), never the value
 *  - paste: only that a paste happened, clipboard is not read
 *  - positions: normalised to the viewport (0-1); click offsets from the element centre
 * The server whitelists fields again before storing (kya_core.sanitize_event).
 */
(function () {
  'use strict';
  function meta(n) { var m = document.querySelector('meta[name="' + n + '"]'); return m ? m.content : ''; }
  var SID = meta('kya-session');
  var REQ = meta('kya-req');
  if (!SID) { return; }

  var ENDPOINT = '/api/events';
  var BATCH = 300;
  var q = [];
  var seq = 0;
  var origin = (performance && performance.timeOrigin) ? performance.timeOrigin : Date.now() - performance.now();

  function now() { return Math.round((origin + performance.now()) * 10) / 10; }
  function r3(v) { return Math.round(v * 1000) / 1000; }
  function r10(v) { return Math.round(v / 10) * 10; }

  function push(type, d) {
    d = d || {};
    d.type = type;
    d.t = now();
    d.seq = seq++;
    q.push(d);
    if (q.length >= BATCH) { flush(false); }
  }

  function desc(el) {
    if (!el || el.nodeType !== 1) { return null; }
    var k = el.closest ? el.closest('[data-kya]') : null;
    if (k) { return k.getAttribute('data-kya'); }
    var s = el.tagName.toLowerCase();
    if (el.id) { s += '#' + el.id; } else if (el.getAttribute && el.getAttribute('name')) { s += '[' + el.getAttribute('name') + ']'; }
    return s.slice(0, 40);
  }

  function interactive(el) {
    return (el && el.closest) ? el.closest('a,button,input,select,textarea,label,[role="button"]') : null;
  }

  function vx(clientX) { return r3(clientX / Math.max(1, window.innerWidth)); }
  function vy(clientY) { return r3(clientY / Math.max(1, window.innerHeight)); }

  function keyCat(e) {
    var k = e.key;
    if (k === 'Backspace') { return 'backspace'; }
    if (k === 'Delete') { return 'delete'; }
    if (k === 'Enter') { return 'enter'; }
    if (k === 'Tab') { return 'tab'; }
    if (k === ' ') { return 'space'; }
    if (k && k.indexOf('Arrow') === 0) { return 'arrow'; }
    if (k === 'Shift' || k === 'Control' || k === 'Alt' || k === 'Meta' || k === 'CapsLock') { return 'modifier'; }
    if (e.ctrlKey || e.metaKey) { return 'shortcut'; }
    if (k === 'Process' || k === 'Unidentified' || e.isComposing) { return 'ime'; }
    if (k && k.length === 1) { return 'char'; }
    return 'other';
  }

  // ---- page load (navigation timing + coarse device info)
  function pageLoad() {
    var nav = (performance.getEntriesByType && performance.getEntriesByType('navigation')[0]) || null;
    var res = performance.getEntriesByType ? performance.getEntriesByType('resource').length : null;
    push('page_load', {
      path: location.pathname.slice(0, 40),
      nav: nav ? nav.type : '',
      ttfb: nav ? Math.round(nav.responseStart) : null,
      dcl: nav ? Math.round(nav.domContentLoadedEventEnd) : null,
      load: nav ? Math.round(nav.loadEventStart) : null,
      res: res,
      t0: Math.round(origin * 10) / 10,
      vw: r10(window.innerWidth), vh: r10(window.innerHeight),
      sw: r10(screen.width), sh: r10(screen.height),
      dpr: Math.round((window.devicePixelRatio || 1) * 4) / 4,
      touch: (navigator.maxTouchPoints || 0) > 0,
      wd: navigator.webdriver === true
    });
  }
  if (document.readyState === 'complete') { setTimeout(pageLoad, 0); }
  else { window.addEventListener('load', function () { setTimeout(pageLoad, 0); }); }

  // ---- clicks and pointers
  document.addEventListener('click', function (e) {
    var it = interactive(e.target);
    var box = (it || e.target).getBoundingClientRect();
    var cx = box.left + box.width / 2;
    var cy = box.top + box.height / 2;
    push('click', {
      x: vx(e.clientX), y: vy(e.clientY),
      dx: box.width ? r3((e.clientX - cx) / (box.width / 2)) : 0,
      dy: box.height ? r3((e.clientY - cy) / (box.height / 2)) : 0,
      dxp: Math.round(e.clientX - cx), dyp: Math.round(e.clientY - cy),
      tgt: desc(e.target), it: !!it, tr: e.isTrusted, btn: e.button, det: e.detail
    });
  }, true);

  document.addEventListener('pointerdown', function (e) {
    push('pointer_down', { x: vx(e.clientX), y: vy(e.clientY), ptr: e.pointerType, btn: e.button, tr: e.isTrusted, tgt: desc(e.target) });
  }, true);
  document.addEventListener('pointerup', function (e) {
    push('pointer_up', { x: vx(e.clientX), y: vy(e.clientY), ptr: e.pointerType, btn: e.button, tr: e.isTrusted });
  }, true);

  var lastMove = 0;
  document.addEventListener('pointermove', function (e) {
    var t = performance.now();
    if (t - lastMove < 50) { return; }
    lastMove = t;
    push('pointer_move', { x: vx(e.clientX), y: vy(e.clientY), ptr: e.pointerType, tr: e.isTrusted });
  }, { capture: true, passive: true });

  // ---- keyboard and inputs (categories only)
  document.addEventListener('keydown', function (e) {
    push('key_down', { cat: keyCat(e), rep: e.repeat, tgt: desc(e.target), tr: e.isTrusted });
  }, true);
  document.addEventListener('keyup', function (e) {
    push('key_up', { cat: keyCat(e), tgt: desc(e.target), tr: e.isTrusted });
  }, true);
  document.addEventListener('input', function (e) {
    push('input', { itype: (e.inputType || '').slice(0, 40), tgt: desc(e.target), tr: e.isTrusted });
  }, true);
  document.addEventListener('paste', function (e) {
    push('paste', { tgt: desc(e.target), tr: e.isTrusted });
  }, true);

  // ---- field focus order
  function order(el) { var o = el && el.getAttribute ? el.getAttribute('data-kya-order') : null; return o === null ? null : Number(o); }
  document.addEventListener('focusin', function (e) { push('field_focus', { tgt: desc(e.target), order: order(e.target) }); }, true);
  document.addEventListener('focusout', function (e) { push('field_blur', { tgt: desc(e.target), order: order(e.target) }); }, true);
  document.addEventListener('submit', function (e) { push('submit', { form: desc(e.target), tr: e.isTrusted }); flush(true); }, true);

  // ---- scroll, resize, visibility
  var lastScroll = 0;
  window.addEventListener('scroll', function () {
    var t = performance.now();
    if (t - lastScroll < 100) { return; }
    lastScroll = t;
    var max = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
    push('scroll', { sy: r3(window.scrollY / max) });
  }, { passive: true });

  var lastResize = 0;
  window.addEventListener('resize', function () {
    var t = performance.now();
    if (t - lastResize < 250) { return; }
    lastResize = t;
    push('resize', { vw: r10(window.innerWidth), vh: r10(window.innerHeight) });
  });

  window.addEventListener('focus', function () { push('focus_window'); });
  window.addEventListener('blur', function () { push('blur_window'); });
  document.addEventListener('visibilitychange', function () {
    push('visibility', { vis: document.visibilityState });
    if (document.visibilityState === 'hidden') { flush(true); }
  });
  window.addEventListener('pagehide', function () { push('page_hide'); flush(true); });

  // ---- sending
  function flush(unloading) {
    while (q.length) {
      var body = JSON.stringify({ sid: SID, req: REQ, events: q.splice(0, BATCH) });
      var sent = false;
      if (unloading && navigator.sendBeacon) {
        try { sent = navigator.sendBeacon(ENDPOINT, new Blob([body], { type: 'text/plain' })); } catch (err) { sent = false; }
      }
      if (!sent) {
        try {
          fetch(ENDPOINT, { method: 'POST', body: body, keepalive: true, credentials: 'same-origin',
            headers: { 'Content-Type': 'text/plain' } });
        } catch (err2) { /* drop silently: tracking must never break the page */ }
      }
    }
  }
  setInterval(function () { flush(false); }, 2000);
})();
