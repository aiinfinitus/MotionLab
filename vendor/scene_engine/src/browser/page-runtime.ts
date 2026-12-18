/**
 * In-page runtime for the static renderer. Serialized into the generated
 * HTML document as an inline ES module. Runs in the Playwright-controlled
 * browser only — never touches Node APIs, the filesystem, or the network.
 *
 * Safety contract: builds DOM exclusively through createElement /
 * createElementNS / textContent. No innerHTML, no eval, no remote fetches.
 */

export const PAGE_RUNTIME_JS = String.raw`(function () {
  'use strict';
  var SVG_NS = 'http://www.w3.org/2000/svg';

  var planNode = document.getElementById('asm-plan');
  var plan = JSON.parse(planNode.textContent);
  var W = plan.canvas.width;
  var H = plan.canvas.height;

  var root = document.getElementById('asm-scene-root');
  root.style.position = 'relative';
  root.style.width = W + 'px';
  root.style.height = H + 'px';
  root.style.overflow = 'hidden';
  root.style.background = plan.background;
  root.style.fontFamily = plan.fontStack;

  var audit = { outside: [], textOverflow: [], collisions: [], errors: [], layout: [] };
  window.__ASM_AUDIT__ = audit;

  var elMap = {}; // element id -> DOM node
  var nodeById = {}; // element id -> plan node
  plan.nodes.forEach(function (n) { nodeById[n.id] = n; });
  var sorted = plan.nodes.slice().sort(function (a, b) {
    return a.z - b.z || a.order - b.order;
  });

  function baseDiv(n) {
    var d = document.createElement('div');
    d.setAttribute('data-asm-element-id', n.id);
    d.setAttribute('data-asm-element-type', n.kind);
    d.style.position = 'absolute';
    d.style.boxSizing = 'border-box';
    if (n.opacity !== undefined && n.opacity !== 1) d.style.opacity = String(n.opacity);
    if (n.hidden) d.style.opacity = '0';
    elMap[n.id] = d;
    return d;
  }

  function positionNode(n, d) {
    if (n.inside) return; // reparented into the container in pass 2
    if (n.group) {
      var g = nodeById[n.group];
      if (g && g.x !== undefined && g.y !== undefined) {
        d.style.left = ((n.x || 0) - g.x) + 'px';
        d.style.top = ((n.y || 0) - g.y) + 'px';
        if (n.w !== undefined) d.style.width = n.w + 'px';
        if (n.h !== undefined) d.style.height = n.h + 'px';
        return;
      }
    }
    if (n.x !== undefined) d.style.left = n.x + 'px';
    if (n.y !== undefined) d.style.top = n.y + 'px';
    if (n.w !== undefined) d.style.width = n.w + 'px';
    if (n.h !== undefined) d.style.height = n.h + 'px';
    if (n.w === undefined) d.style.maxWidth = (W - (n.x || 0)) + 'px';
  }

  // ── element builders ──────────────────────────────────────────
  function buildText(n) {
    var d = baseDiv(n);
    d.style.display = 'flex';
    d.style.flexDirection = 'column';
    d.style.justifyContent = 'center';
    var span = document.createElement('div');
    span.style.fontFamily = plan.fontStack;
    span.style.fontSize = n.fontSize + 'px';
    span.style.fontWeight = String(n.fontWeight);
    span.style.lineHeight = String(n.lineHeight);
    span.style.color = n.color;
    span.style.textAlign = n.align;
    span.style.width = '100%';
    span.style.whiteSpace = 'pre-wrap';
    span.style.overflow = 'hidden';
    if (n.fit === 'ellipsis' && n.maxLines) {
      span.style.display = '-webkit-box';
      span.style.webkitLineClamp = String(n.maxLines);
      span.style.webkitBoxOrient = 'vertical';
      span.style.textOverflow = 'ellipsis';
    }
    span.textContent = n.content;
    // Engine-owned callout chip: subtle surface behind diagram lane
    // labels so they read as annotations, not floating text (Phase 7B).
    if (n.chip) {
      d.style.background = n.chip.fill;
      d.style.border = '2px solid ' + n.chip.stroke;
      d.style.borderRadius = n.chip.radius + 'px';
      d.style.boxSizing = 'border-box';
    }
    d.appendChild(span);
    d.__textSpan = span;
    return d;
  }

  function svgEl(tag, attrs) {
    var e = document.createElementNS(SVG_NS, tag);
    for (var k in attrs) e.setAttribute(k, String(attrs[k]));
    return e;
  }

  function buildShape(n) {
    var d = baseDiv(n);
    var svg = svgEl('svg', { width: '100%', height: '100%' });
    svg.style.display = 'block';
    var w = 100, h = 100; // percentage-based via viewBox-less absolute coords resolved post-layout
    d.__shapeNode = n;
    d.appendChild(svg);
    // Process step chrome (Phase 7B): accent bar + numbered badge on the
    // card's top edge. Engine-owned geometry, plan-driven colors only.
    if (n.topBar) {
      var inset = Math.max(10, n.radius || 0) + 8;
      var bar = document.createElement('div');
      bar.style.position = 'absolute';
      bar.style.left = inset + 'px';
      bar.style.right = inset + 'px';
      bar.style.top = '0px';
      bar.style.height = Math.max(6, Math.round((n.h || 100) * 0.05)) + 'px';
      bar.style.background = n.topBar;
      bar.style.borderRadius = '0 0 6px 6px';
      d.appendChild(bar);
    }
    if (n.badge) {
      var sz = n.badge.size;
      var b = document.createElement('div');
      b.style.position = 'absolute';
      b.style.width = sz + 'px';
      b.style.height = sz + 'px';
      b.style.left = '50%';
      b.style.top = '0px';
      b.style.transform = 'translate(-50%,-50%)';
      b.style.borderRadius = '50%';
      b.style.background = n.badge.fill;
      b.style.border = '3px solid ' + (n.stroke || plan.palette.ink);
      b.style.display = 'flex';
      b.style.alignItems = 'center';
      b.style.justifyContent = 'center';
      b.style.boxSizing = 'border-box';
      var bt = document.createElement('div');
      bt.style.fontFamily = plan.fontStack;
      bt.style.fontSize = Math.round(sz * 0.4) + 'px';
      bt.style.fontWeight = '800';
      bt.style.lineHeight = '1';
      bt.style.color = n.badge.color;
      bt.textContent = n.badge.text;
      b.appendChild(bt);
      d.appendChild(b);
    }
    return d;
  }

  function paintShape(n, d) {
    var r = d.getBoundingClientRect();
    var svg = d.firstChild;
    var w = Math.max(1, Math.round(r.width));
    var h = Math.max(1, Math.round(r.height));
    svg.setAttribute('viewBox', '0 0 ' + w + ' ' + h);
    var sw = n.strokeWidth || 0;
    var inset = sw / 2;
    var attrs = { fill: n.fill };
    if (n.stroke) { attrs.stroke = n.stroke; attrs['stroke-width'] = sw; }
    var shp;
    if (n.shape === 'rect' || n.shape === 'rounded_rect') {
      shp = svgEl('rect', {
        x: inset, y: inset, width: w - sw, height: h - sw,
        rx: n.shape === 'rounded_rect' ? n.radius : 0,
      });
    } else if (n.shape === 'circle') {
      var rad = Math.min(w, h) / 2 - inset;
      shp = svgEl('circle', { cx: w / 2, cy: h / 2, r: Math.max(0, rad) });
    } else if (n.shape === 'ellipse') {
      shp = svgEl('ellipse', {
        cx: w / 2, cy: h / 2,
        rx: Math.max(0, w / 2 - inset), ry: Math.max(0, h / 2 - inset),
      });
    } else { // line
      shp = svgEl('line', { x1: inset, y1: h / 2, x2: w - inset, y2: h / 2 });
      attrs.fill = 'none';
      if (!n.stroke) { attrs.stroke = plan.palette.ink; attrs['stroke-width'] = sw || 4; }
    }
    for (var k in attrs) shp.setAttribute(k, String(attrs[k]));
    svg.appendChild(shp);
  }

  function buildSvg(n) {
    var d = baseDiv(n);
    var svg = svgEl('svg', { viewBox: n.viewBox, width: '100%', height: '100%' });
    svg.style.display = 'block';
    n.paths.forEach(function (p) {
      var attrs = { d: p.d, fill: p.fill !== undefined ? p.fill : 'none' };
      if (p.stroke !== undefined) {
        attrs.stroke = p.stroke;
        attrs['stroke-width'] = p.strokeWidth !== undefined ? p.strokeWidth : 1;
      }
      svg.appendChild(svgEl('path', attrs));
    });
    d.appendChild(svg);
    return d;
  }

  function buildImage(n) {
    var d = baseDiv(n);
    d.style.display = 'flex';
    d.style.alignItems = 'center';
    d.style.justifyContent = 'center';
    if (n.mask === 'circle') d.style.borderRadius = '50%';
    if (n.mask === 'rounded') d.style.borderRadius = (n.borderRadius || 0) + 'px';
    if (n.mask !== 'none') d.style.overflow = 'hidden';
    if (n.src) {
      var img = document.createElement('img');
      img.setAttribute('src', n.src);
      img.style.width = '100%';
      img.style.height = '100%';
      img.style.objectFit = n.fit;
      d.appendChild(img);
    } else {
      // deterministic, visibly labeled placeholder
      d.style.border = '3px dashed ' + plan.palette.muted;
      d.style.background = plan.palette.surface;
      d.style.borderRadius = (n.borderRadius || 12) + 'px';
      var span = document.createElement('div');
      span.style.fontFamily = plan.fontStack;
      span.style.fontSize = '28px';
      span.style.color = plan.palette.muted;
      span.style.textAlign = 'center';
      span.textContent = n.placeholderLabel || 'Missing asset';
      d.appendChild(span);
    }
    return d;
  }

  function buildIcon(n) {
    var d = baseDiv(n);
    if (n.placeholderLabel || n.paths.length === 0) {
      d.style.border = '3px dashed ' + plan.palette.muted;
      d.style.borderRadius = '50%';
      var s0 = document.createElement('div');
      s0.style.fontSize = '16px';
      s0.style.color = plan.palette.muted;
      s0.textContent = n.placeholderLabel || 'icon';
      d.style.display = 'flex';
      d.style.alignItems = 'center';
      d.style.justifyContent = 'center';
      d.appendChild(s0);
      return d;
    }
    // Box-fit: the icon grows to the smaller side of its allocated box
    // (slots own size; n.size remains the intrinsic fallback for free
    // groups where the box already equals n.size).
    var bw = n.w !== undefined ? n.w : n.size;
    var bh = n.h !== undefined ? n.h : n.size;
    var isz = Math.min(bw, bh);
    if (!isFinite(isz) || isz <= 0) isz = n.size;
    // Large icons read as focal figures: wrap them in a soft badge disc
    // so scaled line art keeps a defined silhouette on white.
    var badge = isz >= 160;
    var inner = badge ? Math.round(isz * 0.62) : isz;
    var svg = svgEl('svg', {
      viewBox: n.viewBox, width: inner, height: inner,
      preserveAspectRatio: 'xMidYMid meet',
    });
    n.paths.forEach(function (pd) {
      svg.appendChild(svgEl('path', {
        d: pd, fill: 'none', stroke: n.color,
        'stroke-width': plan.iconStroke || 2.4,
        'stroke-linecap': 'round', 'stroke-linejoin': 'round',
      }));
    });
    d.style.display = 'flex';
    d.style.alignItems = 'center';
    d.style.justifyContent = 'center';
    if (badge) {
      var disc = document.createElement('div');
      disc.style.width = isz + 'px';
      disc.style.height = isz + 'px';
      disc.style.borderRadius = '50%';
      disc.style.background = plan.palette.surface;
      disc.style.border = Math.max(3, Math.round(isz * 0.014)) + 'px solid ' + n.color;
      disc.style.display = 'flex';
      disc.style.alignItems = 'center';
      disc.style.justifyContent = 'center';
      disc.appendChild(svg);
      d.appendChild(disc);
    } else {
      d.appendChild(svg);
    }
    return d;
  }

  function buildGroup(n) {
    var d = baseDiv(n);
    if (n.card) {
      d.style.background = n.card.fill;
      d.style.border = n.card.strokeWidth + 'px solid ' + n.card.stroke;
      d.style.borderRadius = n.card.radius + 'px';
      d.style.overflow = 'hidden';
      if (n.card.topBar) {
        var bar = document.createElement('div');
        bar.style.position = 'absolute';
        bar.style.left = '0';
        bar.style.right = '0';
        bar.style.top = '0';
        bar.style.height = '10px';
        bar.style.background = n.card.topBar;
        d.appendChild(bar);
      }
    }
    return d;
  }

  function buildDecor(n) {
    var d = baseDiv(n);
    if (n.decor === 'hrule') {
      d.style.background = n.stroke;
      d.style.borderRadius = Math.min(n.h / 2, n.strokeWidth) + 'px';
    } else if (n.decor === 'accent_underline' || n.decor === 'accent_band') {
      d.style.background = n.fill || n.stroke;
      if (n.radius) d.style.borderRadius = n.radius + 'px';
    } else if (n.decor === 'corner_dots') {
      // 3×2 dot grid — deterministic geometry inside the decor box.
      var dot = Math.max(4, Math.round(Math.min(n.w / 7, n.h / 5)));
      var gapX = (n.w - dot) / 3;
      var gapY = (n.h - dot) / 2;
      var svg = svgEl('svg', {
        viewBox: '0 0 ' + n.w + ' ' + n.h,
        width: n.w, height: n.h,
      });
      for (var r = 0; r < 2; r++) {
        for (var q = 0; q < 3; q++) {
          svg.appendChild(svgEl('circle', {
            cx: (dot / 2) + q * gapX,
            cy: (dot / 2) + r * gapY,
            r: dot / 2, fill: n.fill || n.stroke,
          }));
        }
      }
      d.appendChild(svg);
    }
    return d;
  }

  function buildChart(n) {
    var d = baseDiv(n);
    d.style.display = 'flex';
    d.style.flexDirection = 'column';
    d.style.alignItems = 'center';
    d.style.justifyContent = 'center';
    d.__chartNode = n;
    return d;
  }

  function fmt(n, v) {
    return n.format.prefix + v.toFixed(n.format.decimals) + n.format.suffix;
  }

  function paintChart(n, d) {
    var r = d.getBoundingClientRect();
    var w = Math.max(1, Math.round(r.width));
    var h = Math.max(1, Math.round(r.height));
    var ink = plan.palette.ink;
    if (n.chart === 'big_number') {
      var v = n.series.length && n.series[0].values.length ? n.series[0].values[0] : 0;
      var num = document.createElement('div');
      num.style.fontFamily = plan.fontStack;
      num.style.fontSize = Math.min(n.fonts.number.size, h * 0.62) + 'px';
      num.style.fontWeight = String(n.fonts.number.weight);
      num.style.lineHeight = '1';
      num.style.color = n.colors[0];
      num.textContent = fmt(n, v);
      d.__numSpan = num;
      d.appendChild(num);
      if (n.labels.length) {
        var cap = document.createElement('div');
        cap.style.fontFamily = plan.fontStack;
        cap.style.fontSize = n.fonts.caption.size + 'px';
        cap.style.color = ink;
        cap.style.marginTop = '12px';
        cap.textContent = n.labels[0];
        d.appendChild(cap);
      }
      return;
    }
    if (n.chart === 'progress') {
      var pv = n.series.length && n.series[0].values.length ? n.series[0].values[0] : 0;
      var trackH = Math.min(48, Math.round(h * 0.3));
      var track = document.createElement('div');
      track.style.width = '100%';
      track.style.height = trackH + 'px';
      track.style.background = plan.palette.surface;
      track.style.border = '4px solid ' + ink;
      track.style.borderRadius = trackH / 2 + 'px';
      track.style.overflow = 'hidden';
      var fill = document.createElement('div');
      fill.style.width = Math.max(0, Math.min(1, pv)) * 100 + '%';
      fill.style.height = '100%';
      fill.style.background = n.colors[0];
      track.appendChild(fill);
      d.appendChild(track);
      var pl = document.createElement('div');
      pl.style.fontFamily = plan.fontStack;
      pl.style.fontSize = n.fonts.label.size + 'px';
      pl.style.fontWeight = String(n.fonts.label.weight);
      pl.style.color = ink;
      pl.style.marginTop = '16px';
      pl.textContent = n.labels.length ? n.labels[0] : Math.round(pv * 100) + '%';
      d.appendChild(pl);
      return;
    }
    // svg charts: bar / line / donut
    var svg = svgEl('svg', { width: '100%', height: '100%', viewBox: '0 0 ' + w + ' ' + h });
    svg.style.display = 'block';
    var padL = 48, padB = 44, padT = 16, padR = 16;
    var cw = w - padL - padR, ch = h - padT - padB;
    var maxV = 0;
    n.series.forEach(function (s) {
      s.values.forEach(function (v) { if (v > maxV) maxV = v; });
    });
    if (n.chart === 'donut') {
      var total = 0;
      n.series.forEach(function (s) { s.values.forEach(function (v) { total += Math.max(0, v); }); });
      var cx = w / 2, cy = h / 2, rr = Math.min(w, h) / 2 - 16, ir = rr * 0.55;
      var acc = 0;
      var si = 0;
      n.series.forEach(function (s) {
        s.values.forEach(function (v) {
          var frac = total > 0 ? Math.max(0, v) / total : 0;
          var a0 = acc * 2 * Math.PI - Math.PI / 2;
          acc += frac;
          var a1 = acc * 2 * Math.PI - Math.PI / 2;
          var large = frac > 0.5 ? 1 : 0;
          var dd = 'M ' + (cx + rr * Math.cos(a0)) + ' ' + (cy + rr * Math.sin(a0)) +
            ' A ' + rr + ' ' + rr + ' 0 ' + large + ' 1 ' + (cx + rr * Math.cos(a1)) + ' ' + (cy + rr * Math.sin(a1)) +
            ' L ' + (cx + ir * Math.cos(a1)) + ' ' + (cy + ir * Math.sin(a1)) +
            ' A ' + ir + ' ' + ir + ' 0 ' + large + ' 0 ' + (cx + ir * Math.cos(a0)) + ' ' + (cy + ir * Math.sin(a0)) + ' Z';
          svg.appendChild(svgEl('path', { d: dd, fill: n.colors[si % n.colors.length], stroke: ink, 'stroke-width': 3 }));
          si++;
        });
      });
      d.appendChild(svg);
      return;
    }
    if (maxV <= 0) maxV = 1;
    svg.appendChild(svgEl('line', {
      x1: padL, y1: padT + ch, x2: padL + cw, y2: padT + ch,
      stroke: ink, 'stroke-width': 3,
    }));
    var nl = n.labels.length || 1;
    if (n.chart === 'bar') {
      var ns = Math.max(1, n.series.length);
      var groupW = cw / nl;
      var barW = Math.min(64, (groupW * 0.7) / ns);
      n.series.forEach(function (s, si2) {
        s.values.forEach(function (v, li) {
          var bh = (v / maxV) * ch;
          var bx = padL + li * groupW + (groupW - barW * ns) / 2 + si2 * barW;
          svg.appendChild(svgEl('rect', {
            x: bx, y: padT + ch - bh, width: barW, height: bh,
            fill: n.colors[si2 % n.colors.length], stroke: ink, 'stroke-width': 3,
          }));
        });
      });
    } else if (n.chart === 'line') {
      n.series.forEach(function (s, si2) {
        var pts = [];
        s.values.forEach(function (v, li) {
          var px = padL + (nl === 1 ? cw / 2 : (li * cw) / (nl - 1));
          var py = padT + ch - (v / maxV) * ch;
          pts.push(px + ',' + py);
          svg.appendChild(svgEl('circle', {
            cx: px, cy: py, r: 7, fill: n.colors[si2 % n.colors.length],
            stroke: ink, 'stroke-width': 3,
          }));
        });
        svg.appendChild(svgEl('polyline', {
          points: pts.join(' '), fill: 'none',
          stroke: n.colors[si2 % n.colors.length], 'stroke-width': 4,
          'stroke-linecap': 'round', 'stroke-linejoin': 'round',
        }));
      });
    }
    // x labels
    n.labels.forEach(function (lab, li) {
      var t = svgEl('text', {
        x: padL + (n.chart === 'bar' ? (li + 0.5) * (cw / nl)
          : (nl === 1 ? cw / 2 : (li * cw) / (nl - 1))),
        y: padT + ch + 32, 'text-anchor': 'middle',
        'font-size': 22, 'font-family': plan.fontStack, fill: ink,
      });
      t.textContent = lab;
      svg.appendChild(t);
    });
    d.appendChild(svg);
  }

  // ── connectors ────────────────────────────────────────────────
  function anchorPoint(rc, anchor, other) {
    var cx = rc.left + rc.width / 2;
    var cy = rc.top + rc.height / 2;
    switch (anchor) {
      case 'top': return { x: cx, y: rc.top };
      case 'bottom': return { x: cx, y: rc.bottom };
      case 'left': return { x: rc.left, y: cy };
      case 'right': return { x: rc.right, y: cy };
      case 'center': return { x: cx, y: cy };
      default: { // auto: nearest edge toward the other rect
        if (!other) return { x: cx, y: cy };
        var ox = other.left + other.width / 2;
        var oy = other.top + other.height / 2;
        var dx = ox - cx, dy = oy - cy;
        if (Math.abs(dx) >= Math.abs(dy)) {
          return { x: dx >= 0 ? rc.right : rc.left, y: cy };
        }
        return { x: cx, y: dy >= 0 ? rc.bottom : rc.top };
      }
    }
  }

  function buildConnector(n) {
    var d = baseDiv(n);
    d.style.left = '0px';
    d.style.top = '0px';
    d.style.width = W + 'px';
    d.style.height = H + 'px';
    d.style.pointerEvents = 'none';
    var svg = svgEl('svg', { width: W, height: H, viewBox: '0 0 ' + W + ' ' + H });
    svg.style.display = 'block';
    var fromEl = elMap[n.from.el];
    var toEl = elMap[n.to.el];
    if (!fromEl || !toEl) {
      audit.errors.push('connector ' + n.id + ': missing endpoint');
      d.appendChild(svg);
      return d;
    }
    var rr = root.getBoundingClientRect();
    var rf = fromEl.getBoundingClientRect();
    var rt = toEl.getBoundingClientRect();
    rf = { left: rf.left - rr.left, right: rf.right - rr.left, top: rf.top - rr.top, bottom: rf.bottom - rr.top, width: rf.width, height: rf.height };
    rt = { left: rt.left - rr.left, right: rt.right - rr.left, top: rt.top - rr.top, bottom: rt.bottom - rr.top, width: rt.width, height: rt.height };
    var p1 = anchorPoint(rf, n.from.anchor, rt);
    var p2 = anchorPoint(rt, n.to.anchor, rf);
    var dstr;
    if (n.connKind === 'elbow') {
      var horiz = n.from.anchor === 'left' || n.from.anchor === 'right' ||
        (n.from.anchor === 'auto' && Math.abs(p2.x - p1.x) >= Math.abs(p2.y - p1.y));
      // Row-wrap serpentine (Phase 7B): when a horizontal elbow must
      // travel back to a target on another row, a midpoint drop would cut
      // through cards. Route around instead: exit stub → inter-row band →
      // entry stub — deterministic, no card face crossed.
      if (horiz && Math.abs(p2.y - p1.y) > 8 &&
          ((n.from.anchor === 'right' && p2.x < p1.x - 8) ||
           (n.from.anchor === 'left' && p2.x > p1.x + 8))) {
        var stub = 24;
        var band = (p1.y + p2.y) / 2;
        if (n.from.anchor === 'right') {
          dstr = 'M ' + p1.x + ' ' + p1.y +
            ' L ' + (p1.x + stub) + ' ' + p1.y +
            ' L ' + (p1.x + stub) + ' ' + band +
            ' L ' + (p2.x - stub) + ' ' + band +
            ' L ' + (p2.x - stub) + ' ' + p2.y +
            ' L ' + p2.x + ' ' + p2.y;
        } else {
          dstr = 'M ' + p1.x + ' ' + p1.y +
            ' L ' + (p1.x - stub) + ' ' + p1.y +
            ' L ' + (p1.x - stub) + ' ' + band +
            ' L ' + (p2.x + stub) + ' ' + band +
            ' L ' + (p2.x + stub) + ' ' + p2.y +
            ' L ' + p2.x + ' ' + p2.y;
        }
      } else if (horiz) {
        var mx = (p1.x + p2.x) / 2;
        dstr = 'M ' + p1.x + ' ' + p1.y + ' L ' + mx + ' ' + p1.y + ' L ' + mx + ' ' + p2.y + ' L ' + p2.x + ' ' + p2.y;
      } else {
        var my = (p1.y + p2.y) / 2;
        dstr = 'M ' + p1.x + ' ' + p1.y + ' L ' + p1.x + ' ' + my + ' L ' + p2.x + ' ' + my + ' L ' + p2.x + ' ' + p2.y;
      }
    } else if (n.connKind === 'curve') {
      var ddx = p2.x - p1.x, ddy = p2.y - p1.y;
      var k = 0.4;
      dstr = 'M ' + p1.x + ' ' + p1.y +
        ' C ' + (p1.x + ddx * k) + ' ' + p1.y + ' ' + (p2.x - ddx * k) + ' ' + p2.y + ' ' + p2.x + ' ' + p2.y;
      void ddy;
    } else {
      dstr = 'M ' + p1.x + ' ' + p1.y + ' L ' + p2.x + ' ' + p2.y;
    }
    var markerId = 'mk-' + n.id;
    if (n.marker !== 'none') {
      // Arrowhead scales with the connector stroke (theme token
      // connector.arrowScale) so thin/heavy connectors stay balanced.
      var msize = Math.max(10, Math.round(n.strokeWidth * (plan.connectorArrowScale || 3)));
      var mhalf = msize / 2;
      var defs = svgEl('defs', {});
      var mk = svgEl('marker', {
        id: markerId, markerWidth: msize, markerHeight: msize,
        refX: n.marker === 'arrow' ? msize - 2 : mhalf, refY: mhalf,
        orient: 'auto-start-reverse', markerUnits: 'userSpaceOnUse',
      });
      if (n.marker === 'arrow') {
        mk.appendChild(svgEl('path', {
          d: 'M 1 1 L ' + (msize - 1) + ' ' + mhalf + ' L 1 ' + (msize - 1) + ' Z',
          fill: n.stroke,
        }));
      } else {
        mk.appendChild(svgEl('circle', { cx: mhalf, cy: mhalf, r: mhalf - 2, fill: n.stroke }));
      }
      defs.appendChild(mk);
      svg.appendChild(defs);
    }
    var attrs = {
      d: dstr, fill: 'none', stroke: n.stroke,
      'stroke-width': n.strokeWidth, 'stroke-linecap': 'round',
    };
    if (n.marker !== 'none') attrs['marker-end'] = 'url(#' + markerId + ')';
    svg.appendChild(svgEl('path', attrs));
    d.appendChild(svg);
    return d;
  }

  // ── text fitting ──────────────────────────────────────────────
  function fitText(n, d) {
    var span = d.__textSpan;
    if (!span) return;
    if (n.fit === 'ellipsis') return; // CSS line-clamp handles it
    var guard = 200;
    // Overflow is measured against the ELEMENT box (the space the text must
    // fit), not the text node itself — line boxes carry half-leading that
    // legitimately exceeds the node's clientHeight.
    var overflowing = function (size) {
      var maxH = d.clientHeight;
      if (n.maxLines) {
        maxH = Math.min(maxH, Math.ceil(n.maxLines * size * n.lineHeight));
      }
      return span.scrollHeight > maxH + 1 ||
        span.scrollWidth > d.clientWidth + 1;
    };
    if (n.fit === 'error') {
      if (overflowing(n.fontSize)) {
        audit.errors.push('RENDER_TEXT_OVERFLOW: text "' + n.id + '" overflows its box (fit=error)');
      }
      return;
    }
    // shrink: deterministic fixed-ratio decrement; role floor from Pass 1
    var floor = n.minFontPx !== undefined ? n.minFontPx : plan.minFontPx;
    var size = n.fontSize;
    while (overflowing(size) && size > floor && guard-- > 0) {
      size = Math.max(floor, size - Math.max(1, Math.round(size * 0.06)));
      span.style.fontSize = size + 'px';
    }
    if (overflowing(size)) {
      audit.textOverflow.push(n.id);
    }
  }

  // ── build pass ────────────────────────────────────────────────
  var doms = {};
  sorted.forEach(function (n) {
    var d;
    if (n.kind === 'text') d = buildText(n);
    else if (n.kind === 'shape') d = buildShape(n);
    else if (n.kind === 'svg') d = buildSvg(n);
    else if (n.kind === 'image') d = buildImage(n);
    else if (n.kind === 'icon') d = buildIcon(n);
    else if (n.kind === 'group') d = buildGroup(n);
    else if (n.kind === 'chart') d = buildChart(n);
    else if (n.kind === 'decor') d = buildDecor(n);
    else return; // connectors built after measurement
    positionNode(n, d);
    doms[n.id] = d;
    if (n.group && doms[n.group]) doms[n.group].appendChild(d);
    else root.appendChild(d);
  });

  // inside-labels and group children are reparented INTO their container
  // so ancestor animation transforms compose naturally
  sorted.forEach(function (n) {
    var d = doms[n.id];
    if (!d) return;
    if (n.group && doms[n.group] && d.parentNode !== doms[n.group]) {
      doms[n.group].appendChild(d);
    }
    if (!n.inside) return;
    var parent = doms[n.inside];
    if (!parent) return;
    var pad = n.pad || 0;
    parent.appendChild(d);
    d.style.left = pad + 'px';
    d.style.top = pad + 'px';
    d.style.width = Math.max(0, parent.clientWidth - 2 * pad) + 'px';
    d.style.height = Math.max(0, parent.clientHeight - 2 * pad) + 'px';
  });
  // charts + shapes need measured boxes
  sorted.forEach(function (n) {
    var d = doms[n.id];
    if (!d) return;
    if (n.kind === 'shape') paintShape(n, d);
    if (n.kind === 'chart') paintChart(n, d);
  });

  // z-order pass: re-append each node within its CURRENT parent so siblings
  // are ordered by (z, order) — hierarchy established above is preserved
  sorted.forEach(function (n) {
    var d = doms[n.id];
    if (d && d.parentNode) d.parentNode.appendChild(d);
  });

  // merge Pass-1 layout diagnostics into the audit
  audit.layout = (plan.diagnostics || []).map(function (dg) {
    return dg.code + (dg.elementId ? ':' + dg.elementId : '') +
      (dg.slot ? '@' + dg.slot : '');
  });

  // ── deterministic animation timeline (Phase 3) ────────────────
  // Seek-based only: no clock, no rAF — every frame derives from the
  // canonical compiled timeline. Absolute state, never incremental.
  var TL = plan.timeline || null;
  var TOT = TL ? TL.totalFrames : 0;
  var chanLists = {}; // targetId -> channel -> ordered animations
  if (TL) {
    TL.animations.forEach(function (a) {
      var m = chanLists[a.targetId] || (chanLists[a.targetId] = {});
      a.channels.forEach(function (ch) {
        (m[ch] = m[ch] || []).push(a);
      });
    });
    for (var tid0 in chanLists) {
      var mm = chanLists[tid0];
      for (var ch0 in mm) {
        mm[ch0].sort(function (x, y) {
          return x.startFrame - y.startFrame || x.order - y.order;
        });
      }
    }
  }

  var BEZ = {
    ease: [0.25, 0.1, 0.25, 1],
    ease_in: [0.42, 0, 1, 1],
    ease_out: [0, 0, 0.58, 1],
    ease_in_out: [0.42, 0, 0.58, 1],
  };
  function sx(b, t) { var u = 1 - t; return 3 * u * u * t * b[0] + 3 * u * t * t * b[2] + t * t * t; }
  function sy(b, t) { var u = 1 - t; return 3 * u * u * t * b[1] + 3 * u * t * t * b[3] + t * t * t; }
  function sdx(b, t) { var u = 1 - t; return 3 * u * u * b[0] + 6 * u * t * (b[2] - b[0]) + 3 * t * t * (1 - b[2]); }
  function easeP(ez, p) {
    if (p <= 0) return 0;
    if (p >= 1) return 1;
    var b = BEZ[ez];
    if (!b) return p;
    var t = p, i, x;
    for (i = 0; i < 8; i++) {
      x = sx(b, t) - p;
      if (Math.abs(x) < 1e-7) return sy(b, t);
      var dd = sdx(b, t);
      if (Math.abs(dd) < 1e-7) break;
      t -= x / dd;
    }
    var lo = 0, hi = 1;
    t = p;
    for (i = 0; i < 40; i++) {
      x = sx(b, t);
      if (Math.abs(x - p) < 1e-7) break;
      if (x < p) lo = t; else hi = t;
      t = (lo + hi) / 2;
    }
    return sy(b, t);
  }
  function norm6(v) {
    if (Math.abs(v) < 1e-9) return 0;
    if (Math.abs(v - 1) < 1e-9) return 1;
    return Math.round(v * 1e6) / 1e6;
  }
  function chRange(a, ch) {
    var d = a.params && a.params.distance_px !== undefined ? a.params.distance_px : 60;
    var s = a.params && a.params.scale_from !== undefined ? a.params.scale_from : 0.8;
    switch (a.effect) {
      case 'fade_in': return [0, 1];
      case 'fade_out': return [1, 0];
      case 'fade_up': return ch === 'translateY' ? [d, 0] : [0, 1];
      case 'fade_down': return ch === 'translateY' ? [-d, 0] : [0, 1];
      case 'slide_left': return [d, 0];
      case 'slide_right': return [-d, 0];
      case 'scale_in': return [s, 1];
      case 'scale_out': return [1, s];
      default: return [0, 1];
    }
  }
  function govAnim(list, f) {
    var g = list[0];
    for (var i = 0; i < list.length; i++) {
      if (list[i].startFrame <= f) g = list[i]; else break;
    }
    return g;
  }
  function computeState(f) {
    var out = {};
    for (var tid in chanLists) {
      var m = chanLists[tid], vs = {}, an = {};
      for (var ch in m) {
        var g = govAnim(m[ch], f);
        var r = chRange(g, ch), v;
        if (f < g.startFrame) v = r[0];
        else if (f >= g.endFrame) v = r[1];
        else if (f === TOT - 1 && g.endFrame >= TOT) v = r[1];
        else v = r[0] + (r[1] - r[0]) * easeP(g.easing, (f - g.startFrame) / g.durationFrames);
        vs[ch] = norm6(v);
        an[ch] = g;
      }
      out[tid] = { v: vs, an: an };
    }
    return out;
  }

  var pathCache = {}; // animId -> {el,len}
  var seg = null;     // Intl.Segmenter, lazy
  function decimalsOf(v) {
    var s = String(v);
    var i = s.indexOf('.');
    return i < 0 ? 0 : s.length - i - 1;
  }
  function strokeChildren(d) {
    var svg = d.querySelector('svg');
    if (!svg) return [];
    var out = [];
    for (var i = 0; i < svg.children.length; i++) {
      var c = svg.children[i];
      if (c.tagName === 'defs') continue;
      out.push(c);
    }
    return out;
  }

  function applyFrame(f) {
    if (!TL) return;
    var st = computeState(f);
    for (var tid in st) {
      var d = doms[tid];
      if (!d) continue;
      var n = nodeById[tid] || {};
      var vs = st[tid].v, an = st[tid].an;
      var baseOp = (n.opacity !== undefined ? n.opacity : 1) * (n.hidden ? 0 : 1);
      d.style.opacity = String(norm6(baseOp * (vs.opacity !== undefined ? vs.opacity : 1)));

      var tx = vs.translateX || 0;
      var ty = vs.translateY || 0;
      var sc = vs.scale !== undefined ? vs.scale : 1;
      var rot = 0;
      var pa = an.path;
      if (vs.path !== undefined && pa && pa.params && pa.params.d) {
        var pc = pathCache[pa.id];
        if (!pc) {
          var hsvg = document.createElementNS(SVG_NS, 'svg');
          var pel = document.createElementNS(SVG_NS, 'path');
          pel.setAttribute('d', pa.params.d);
          hsvg.appendChild(pel);
          hsvg.style.position = 'absolute';
          hsvg.style.visibility = 'hidden';
          hsvg.style.pointerEvents = 'none';
          hsvg.setAttribute('width', '1');
          hsvg.setAttribute('height', '1');
          root.appendChild(hsvg);
          pc = { el: pel, len: pel.getTotalLength() };
          pathCache[pa.id] = pc;
        }
        var pt = pc.el.getPointAtLength(vs.path * pc.len);
        tx += pt.x - ((n.x || 0) + (n.w || 0) / 2);
        ty += pt.y - ((n.y || 0) + (n.h || 0) / 2);
        if (pa.params.rotate) {
          var eps = Math.min(1, pc.len / 100);
          var q0 = pc.el.getPointAtLength(Math.max(0, vs.path * pc.len - eps));
          var q1 = pc.el.getPointAtLength(Math.min(pc.len, vs.path * pc.len + eps));
          rot = Math.atan2(q1.y - q0.y, q1.x - q0.x) * 180 / Math.PI;
        }
      }
      var tf = '';
      if (tx || ty) tf += 'translate3d(' + tx + 'px,' + ty + 'px,0)';
      if (sc !== 1) tf += (tf ? ' ' : '') + 'scale(' + sc + ')';
      if (rot) tf += (tf ? ' ' : '') + 'rotate(' + rot + 'deg)';
      d.style.transform = tf;
      if (tf) d.style.transformOrigin = 'center';

      if (vs.reveal !== undefined) {
        var ra = an.reveal;
        var rd = ra && ra.params ? ra.params.direction : undefined;
        var inv = (1 - vs.reveal) * 100;
        var inset;
        if (rd === 'left') inset = '0 ' + inv + '% 0 0';
        else if (rd === 'right') inset = '0 0 0 ' + inv + '%';
        else if (rd === 'down') inset = '0 0 ' + inv + '% 0';
        else inset = inv + '% 0 0 0';
        d.style.clipPath = 'inset(' + inset + ')';
      } else {
        d.style.clipPath = '';
      }

      if (vs.draw !== undefined) {
        var da = an.draw;
        var rev = da && da.params && da.params.direction === 'reverse';
        // Engine-owned markers follow the stroke tip deterministically:
        // endpoint marker appears when the draw (nearly) reaches the end;
        // start marker appears as soon as drawing begins. Reverse draws
        // swap the two (the visible tip starts at the path end).
        var endShow = rev ? vs.draw > 0 : vs.draw >= 0.95;
        var startShow = rev ? vs.draw >= 0.95 : vs.draw > 0;
        strokeChildren(d).forEach(function (gel) {
          var L = gel.__plen || (gel.__plen = gel.getTotalLength());
          gel.setAttribute('stroke-dasharray', String(L));
          gel.setAttribute('stroke-dashoffset', String((rev ? -1 : 1) * L * (1 - vs.draw)));
          if (gel.__mk === undefined) {
            gel.__mk = {
              e: gel.getAttribute('marker-end'),
              s: gel.getAttribute('marker-start'),
            };
          }
          var mka = gel.__mk;
          if (mka.e !== null) {
            if (endShow) gel.setAttribute('marker-end', mka.e);
            else gel.removeAttribute('marker-end');
          }
          if (mka.s !== null) {
            if (startShow) gel.setAttribute('marker-start', mka.s);
            else gel.removeAttribute('marker-start');
          }
        });
        // Endpoint marker ELEMENT owned by the drawable: a connector whose
        // "to" target is an svg-typed element (e.g. diagram callout anchor
        // dots) reveals that element when the drawn tip arrives. Elements
        // with their own animation state are never overridden.
        var toId = n.to && n.to.el;
        var toNode = toId ? nodeById[toId] : undefined;
        if (toId && doms[toId] && toNode && toNode.kind === 'svg' &&
            !(toId in st)) {
          doms[toId].style.visibility = endShow ? '' : 'hidden';
        }
      }

      if (vs.text !== undefined) {
        var ta = an.text;
        var span = d.__textSpan;
        if (span && n.kind === 'text' && ta) {
          var units = ta.textUnits || 0;
          if (!seg) seg = new Intl.Segmenter('en', { granularity: 'grapheme' });
          var k = Math.round(vs.text * units);
          var it2 = seg.segment(n.content)[Symbol.iterator]();
          var g2 = it2.next(), acc = '', ci = 0;
          while (!g2.done && ci < k) {
            acc += g2.value.segment;
            ci++;
            g2 = it2.next();
          }
          span.textContent = acc;
        }
      }

      if (vs.numeric !== undefined) {
        var na = an.numeric, fp = (na && na.params) || {};
        var from = fp.from !== undefined ? fp.from : 0;
        var to = fp.to !== undefined ? fp.to : 0;
        var val = from + (to - from) * vs.numeric;
        var dec = fp.decimals !== undefined ? fp.decimals : decimalsOf(to);
        var txt = (fp.prefix || '') + val.toFixed(dec) + (fp.suffix || '');
        var tgt = d.__numSpan || d.__textSpan;
        if (tgt) tgt.textContent = txt;
      }
    }
  }

  function seekFrame(f) {
    if (!TL || !Number.isInteger(f) || f < 0 || f >= TOT) {
      throw new Error('ANIMATION_FRAME_OUT_OF_RANGE: ' + f);
    }
    applyFrame(f);
    void root.offsetHeight; // synchronous style/layout flush
    audit.currentFrame = f;
    audit.currentTimeSec = norm6(f / TL.fps);
    var act = [], done = [];
    TL.animations.forEach(function (a) {
      if (f >= a.startFrame && f < a.endFrame) act.push(a.id);
      else if (f >= a.endFrame) done.push(a.id);
    });
    audit.activeAnimations = act;
    audit.completedAnimations = done;
    window.__ASM_FRAME_READY__ = f;
    return f;
  }

  window.__ASM_TIMELINE__ = {
    seekFrame: seekFrame,
    seekTime: function (sec) {
      var f = Math.min(Math.max(0, Math.round(sec * TL.fps)), Math.max(0, TOT - 1));
      return seekFrame(f);
    },
    getState: function (f) {
      var st = computeState(f);
      var targets = {};
      for (var tid in st) targets[tid] = st[tid].v;
      return { frame: f, timeSec: norm6(f / TL.fps), targets: targets };
    },
    getAudit: function () { return audit; },
  };

  // ── audit ─────────────────────────────────────────────────────
  document.fonts.ready.then(function () {
    sorted.forEach(function (n) {
      var d = doms[n.id];
      if (!d) return;
      if (n.kind === 'text') fitText(n, d);
    });

    // connectors LAST — anchors recomputed from final measured geometry
    sorted.forEach(function (n) {
      if (n.kind !== 'connector') return;
      var d = buildConnector(n);
      doms[n.id] = d;
      root.appendChild(d);
    });

    var boxes = [];
    sorted.forEach(function (n) {
      var d = doms[n.id];
      // decor is scene chrome behind all content (z ≪ 0) — intentional
      // overlap with slot elements is not a collision. Spec paint layers
      // (z<0: flow rings, zones, axes) get the same treatment.
      if (!d || n.kind === 'connector' || n.kind === 'group' || n.kind === 'decor' || n.hidden || n.z < 0) return;
      var r = d.getBoundingClientRect();
      var rr = root.getBoundingClientRect();
      var bx = { id: n.id, x: r.left - rr.left, y: r.top - rr.top, w: r.width, h: r.height, inside: n.inside || null, group: n.group || null, kind: n.kind };
      boxes.push(bx);
      if (bx.x < -1 || bx.y < -1 || bx.x + bx.w > W + 1 || bx.y + bx.h > H + 1) {
        audit.outside.push(n.id);
      }
    });
    // Ancestor-aware relatedness: elements inside the same group subtree
    // may intentionally overlay (icon/label on a node body, a hub inside
    // a flow ring) — same rule as the resolver related() classification.
    var parentOf = {};
    sorted.forEach(function (n) { if (n.group) parentOf[n.id] = n.group; });
    var ancestorsOf = function (id) {
      var chain = {}, cur = parentOf[id];
      while (cur && !chain[cur]) { chain[cur] = true; cur = parentOf[cur]; }
      return chain;
    };
    var relatedPair = function (a, b) {
      if (a.inside === b.id || b.inside === a.id) return true;
      var aa = ancestorsOf(a.id), ab = ancestorsOf(b.id);
      if (aa[b.id] || ab[a.id]) return true;
      for (var anc in aa) if (ab[anc]) return true;
      return false;
    };
    for (var i = 0; i < boxes.length; i++) {
      for (var j = i + 1; j < boxes.length; j++) {
        var a = boxes[i], b = boxes[j];
        if (relatedPair(a, b)) continue;
        var ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
        var oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
        if (ox > 4 && oy > 4) {
          audit.collisions.push(a.id + ' x ' + b.id);
        }
      }
    }
    window.__ASM_RENDER_READY__ = true;
  }).catch(function (e) {
    audit.errors.push(String(e));
    window.__ASM_RENDER_READY__ = true;
  });
})();
`;
