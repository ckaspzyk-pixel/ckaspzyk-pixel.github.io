/* Banner focus script. preview.py adds it to a TEMPORARY copy of a sim just before the banner screenshot;
   the published sim is never changed. It looks for a picture inside the page and fills the screen with it:
     1. the canvas, svg or img that would look biggest on a 16:9 card, among those showing when the page
        opens (the page is scrolled once first, so pictures that draw only when scrolled into view are drawn;
        blank canvases and small icons are skipped; empty margins are trimmed);
     2. if none, the richest diagram stored in the page's scripts as an "<svg ...</svg>" string
        (the review pages keep their question diagrams this way);
     3. if neither, the page is shown as it would look 1440 px wide, so the banner is a plain screenshot.
   The chosen picture is drawn on the colour of the panel it sits on, with a small margin.
   The overlay's data-banner-focus attribute says what was chosen (read it with Chrome --dump-dom). */
(function () {
  'use strict';
  var MIN_W = 150, MIN_H = 100, PAD = 0.06, RATIO = 16 / 9, PIXEL_ZOOM = 2;   // canvases and images blur if enlarged more

  function isClear(c) { return !c || c === 'transparent' || /rgba\(.*,\s*0\)$/.test(c); }
  function bgOf(el) {
    for (var e = el; e && e.nodeType === 1; e = e.parentElement) {
      var c = getComputedStyle(e).backgroundColor;
      if (!isClear(c)) return c;
    }
    return '#ffffff';
  }

  /* The part of a canvas that has something drawn on it, in canvas pixels; null if the canvas is blank. */
  function canvasTrim(c) {
    try {
      var sw = Math.min(c.width, 240), sh = Math.max(1, Math.round(c.height * sw / c.width));
      var t = document.createElement('canvas'); t.width = sw; t.height = sh;
      var x = t.getContext('2d'); x.drawImage(c, 0, 0, sw, sh);
      var d = x.getImageData(0, 0, sw, sh).data, x0 = sw, y0 = sh, x1 = -1, y1 = -1, odd = 0, rows = [];
      function drawn(i, y) {
        var p = (y * sw + i) * 4;
        return Math.abs(d[p] - d[0]) + Math.abs(d[p + 1] - d[1]) + Math.abs(d[p + 2] - d[2]) + Math.abs(d[p + 3] - d[3]) > 24;
      }
      for (var y = 0; y < sh; y++) {
        rows[y] = 0;
        for (var i = 0; i < sw; i++) if (drawn(i, y)) { odd++; rows[y]++; if (i < x0) x0 = i; if (i > x1) x1 = i; if (y < y0) y0 = y; if (y > y1) y1 = y; }
      }
      if (odd < sw * sh * 0.02) return null;                      // under 2% drawn: blank
      if (y1 - y0 > (x1 - x0) * 1.1) {                            // tall: drawings stacked? keep the one with most ink
        var gap = Math.max(3, sh * 0.04), bands = [], b = null, empty = 0;
        for (y = y0; y <= y1; y++) {
          if (rows[y]) { if (!b || empty >= gap) { b = { a: y, z: y, ink: 0 }; bands.push(b); } b.z = y; b.ink += rows[y]; empty = 0; }
          else empty++;
        }
        if (bands.length > 1) {
          b = bands.sort(function (p, q) { return q.ink - p.ink; })[0];
          y0 = b.a; y1 = b.z; x0 = sw; x1 = -1;
          for (y = y0; y <= y1; y++) for (i = 0; i < sw; i++) if (drawn(i, y)) { if (i < x0) x0 = i; if (i > x1) x1 = i; }
        }
      }
      var k = c.width / sw, m = 0.04 * Math.max(x1 - x0, y1 - y0) + 1;
      x0 = Math.max(0, x0 - m); y0 = Math.max(0, y0 - m); x1 = Math.min(sw, x1 + 1 + m); y1 = Math.min(sh, y1 + 1 + m);
      return { sx: x0 * k, sy: y0 * k, sw: (x1 - x0) * k, sh: (y1 - y0) * k };
    } catch (e) { return { sx: 0, sy: 0, sw: c.width, sh: c.height }; }   // unreadable canvas: keep it whole
  }

  /* The drawn part of an svg, as a viewBox, and its size on screen in CSS px. */
  function svgTrim(svg, cssW, cssH) {
    var b0 = svg.viewBox && svg.viewBox.baseVal, vb = b0 && b0.width ? b0 : { x: 0, y: 0, width: cssW, height: cssH };
    var b = null; try { b = svg.getBBox(); } catch (e) { /* not rendered */ }
    if (!b || b.width < 1 || b.height < 1) b = vb;
    var x0 = Math.max(vb.x, b.x), y0 = Math.max(vb.y, b.y);
    var x1 = Math.min(vb.x + vb.width, b.x + b.width), y1 = Math.min(vb.y + vb.height, b.y + b.height);
    if (x1 - x0 < 1 || y1 - y0 < 1) { x0 = vb.x; y0 = vb.y; x1 = vb.x + vb.width; y1 = vb.y + vb.height; }
    var m = 0.04 * Math.max(x1 - x0, y1 - y0) + 2; x0 -= m; y0 -= m; x1 += m; y1 += m;
    var k = Math.min(cssW / vb.width, cssH / vb.height);
    return { vb: [x0, y0, x1 - x0, y1 - y0], w: (x1 - x0) * k, h: (y1 - y0) * k };
  }

  function score(w, h) {           // how big the picture would look on a 16:9 card
    var a = w / h, cov = Math.min(a / RATIO, RATIO / a);
    return w * h * cov * cov;
  }

  var blankMax = 0, tries = 0;
  function domCandidates() {
    var out = [];
    document.querySelectorAll('canvas, svg, img').forEach(function (el) {
      var tag = el.tagName.toLowerCase();
      if (tag === 'svg' && el.parentElement && el.parentElement.closest('svg')) return;   // part of a bigger svg
      if (el.closest('[data-banner-focus]')) return;
      var r = el.getBoundingClientRect();
      if (r.width < MIN_W || r.height < MIN_H) return;                                   // icons, bars, hidden
      var cs = getComputedStyle(el); if (cs.visibility === 'hidden' || cs.opacity === '0') return;
      var c = { el: el, tag: tag };
      if (tag === 'canvas') {
        var t = canvasTrim(el); if (!t) { blankMax = Math.max(blankMax, r.width * r.height); return; }
        c.crop = t; c.w = t.sw * r.width / el.width; c.h = t.sh * r.height / el.height;
      } else if (tag === 'svg') {
        c.trim = svgTrim(el, r.width, r.height); c.w = c.trim.w; c.h = c.trim.h;
      } else {
        if (!el.complete || !el.naturalWidth) return;
        c.w = r.width; c.h = r.height;
      }
      if (c.w < 80 || c.h < 60) return;
      c.score = score(c.w, c.h);
      out.push(c);
    });
    return out.sort(function (a, b) { return b.score - a.score; });
  }

  function embeddedSvgs() {
    var out = [], re = /"(<svg\b(?:[^"\\]|\\.)*?<\\?\/svg>)"/g;
    for (var i = 0; i < document.scripts.length; i++) {
      var t = document.scripts[i].textContent, m;
      if (t.indexOf('<svg') < 0) continue;
      re.lastIndex = 0;
      while ((m = re.exec(t))) {
        if (m[1].indexOf('${') >= 0) continue;
        var s; try { s = JSON.parse('"' + m[1] + '"'); } catch (e) { continue; }   // not a plain string
        var vb = ((/viewBox="([^"]+)"/.exec(s) || [])[1] || '').split(/[\s,]+/).map(Number);
        if (!(vb[2] >= 200 && vb[3] >= 100)) continue;                               // icons
        var shapes = (s.match(/<(path|line|circle|ellipse|rect|polygon|polyline)\b/g) || []).length;
        if (shapes < 3) continue;
        var texts = (s.match(/<text\b/g) || []).length;
        out.push({ svg: s, w: vb[2], h: vb[3], score: Math.min(shapes, 40) - 0.5 * Math.max(0, texts - 8) });
      }
    }
    return out.sort(function (a, b) { return b.score - a.score; });
  }

  /* Empty copies of the element's ancestors (display:contents), so the page's CSS rules and inherited
     colours still reach a copied svg without the ancestors' boxes changing its size. */
  function ancestorShells(el) {
    var anc = [], top = null, inner = null;
    for (var e = el.parentElement; e && e !== document.body; e = e.parentElement) anc.unshift(e);
    anc.forEach(function (a) {
      var c = a.cloneNode(false);
      c.removeAttribute('hidden');
      c.style.cssText = 'display:contents !important';
      if (inner) inner.appendChild(c); else top = c;
      inner = c;
    });
    return { top: top, inner: inner };
  }

  function overlay(bg, what) {
    var ov = document.createElement('div');
    ov.setAttribute('data-banner-focus', what);
    ov.style.cssText = 'position:fixed;inset:0;z-index:2147483647;display:flex;align-items:center;justify-content:center;margin:0;padding:0;background:' + bg;
    document.querySelectorAll('dialog[open]').forEach(function (d) { try { d.close(); } catch (e) { /* ignore */ } });
    document.body.appendChild(ov);
    return ov;
  }

  function fit(node, w, h, most) {
    var s = Math.min(innerWidth * (1 - 2 * PAD) / w, innerHeight * (1 - 2 * PAD) / h, most || Infinity);
    ['width:' + (w * s) + 'px', 'height:' + (h * s) + 'px', 'max-width:none', 'max-height:none', 'min-width:0',
     'display:block', 'margin:0', 'transform:none', 'position:static'].forEach(function (d) {
      var p = d.split(':'); node.style.setProperty(p[0], p.slice(1).join(':'), 'important');
    });
  }

  function label(c) { return c.tag + ' ' + Math.round(c.w) + 'x' + Math.round(c.h) + ' ' + (c.el.id || c.el.getAttribute('class') || ''); }

  function focus() {
    blankMax = 0;
    var c = domCandidates()[0], ov, node, e = embeddedSvgs()[0];
    if (blankMax > (c ? c.w * c.h : 0) && tries++ < 8) { setTimeout(focus, 150); return; }   // a big canvas caught mid-redraw: look again
    // a small canvas or image would need enlarging past PIXEL_ZOOM: a stored vector diagram looks better
    var weak = c && c.tag !== 'svg' && Math.min(innerWidth * (1 - 2 * PAD) / c.w, innerHeight * (1 - 2 * PAD) / c.h) > PIXEL_ZOOM;
    if (c && !(weak && e)) {
      ov = overlay(bgOf(c.el.parentElement), label(c));
      if (c.tag === 'canvas') {          // copy the pixels now: a data-URL image may not be decoded before the screenshot
        node = document.createElement('canvas');
        node.width = Math.round(c.crop.sw); node.height = Math.round(c.crop.sh);
        node.getContext('2d').drawImage(c.el, c.crop.sx, c.crop.sy, c.crop.sw, c.crop.sh, 0, 0, node.width, node.height);
        ov.appendChild(node);
      } else if (c.tag === 'svg') {
        node = c.el.cloneNode(true);
        node.setAttribute('viewBox', c.trim.vb.join(' '));
        node.setAttribute('preserveAspectRatio', 'xMidYMid meet');
        var sh = ancestorShells(c.el);
        if (sh.top) { sh.inner.appendChild(node); ov.appendChild(sh.top); } else ov.appendChild(node);
      } else {
        node = c.el.cloneNode(true); ov.appendChild(node);
      }
      fit(node, c.w, c.h, c.tag === 'svg' ? 0 : PIXEL_ZOOM);
      return;
    }
    if (e) {
      var card = document.querySelector('.card, section, main') || document.body;
      ov = overlay(bgOf(card), 'embedded svg ' + e.w + 'x' + e.h);
      var box = document.createElement('div'); box.innerHTML = e.svg;
      node = box.querySelector('svg'); ov.appendChild(node);
      fit(node, e.w, e.h);                                   // render once to measure, then trim
      var t = svgTrim(node, e.w, e.h);
      node.setAttribute('viewBox', t.vb.join(' '));
      fit(node, t.w, t.h);
      return;
    }
    overlay('transparent', 'none: plain screenshot').style.pointerEvents = 'none';
    document.documentElement.style.zoom = String(innerWidth / 1440);   // plain screenshot, laid out as on a laptop
  }

  /* Scroll down the page once (pages may draw a canvas only when it comes into view), back to the top, then choose. */
  function start() {
    var y = 0, steps = 0;
    (function step() {
      var max = document.documentElement.scrollHeight - innerHeight;
      if (y < max && steps < 30) { y += innerHeight * 0.8; steps++; scrollTo(0, y); setTimeout(step, 50); return; }
      scrollTo(0, 0); setTimeout(focus, 1200);
    })();
  }
  if (document.readyState === 'complete') setTimeout(start, 600); else addEventListener('load', function () { setTimeout(start, 600); });
})();
