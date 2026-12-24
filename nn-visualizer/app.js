/*
 * Page behaviour: canvases, sliders and buttons. The model maths lives in net.js.
 * Every canvas is drawn in fixed logical units and scaled to the width it sits in.
 */
(function () {
  "use strict";

  var C = window.NNCore;
  var M = window.NN_MODEL;
  if (!C || !M) {
    var note = document.createElement("p");
    note.className = "note";
    note.textContent = "The model file did not load, so the demos are off. Reload the page.";
    (document.querySelector(".hero .shell") || document.body).appendChild(note);
    return;
  }
  var W = M.weights;

  var MONO = "'JetBrains Mono', ui-monospace, Menlo, monospace";
  var SERIF = "'Instrument Serif', Georgia, serif";
  // Read when used, not once at load, so a change to the OS setting takes effect.
  function motionReduced() {
    return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  var AMBER = [255, 178, 74];
  var BLUE = [79, 157, 255];
  var INK = [236, 230, 215];
  var DARK = [20, 28, 38];
  var PANEL = [17, 24, 33];
  var BG = [11, 15, 20];

  var NET_W = 640, NET_H = 420;      // network diagram, logical units
  var GX = 36, GY = 136, CELL = 18;  // input grid
  var X_H1 = 290, X_H2 = 430, X_OUT = 548;
  var NEU_W = 760, NEU_H = 380;
  var ACT = {
    relu: { name: "ReLU", f: function (z) { return Math.max(0, z); } },
    sigmoid: { name: "sigmoid", f: function (z) { return 1 / (1 + Math.exp(-z)); } },
    tanh: { name: "tanh", f: function (z) { return Math.tanh(z); } }
  };
  var PRESETS = [
    { id: "blank", name: "a blank page" },
    { id: "noise", name: "random static" },
    { id: "cross", name: "a cross" },
    { id: "ring", name: "a ring" },
    { id: "box", name: "a square" }
  ];

  // ---- shared state ---------------------------------------------------------
  var CURRENT = { res: null };          // the input the network reads now (steps 2 to 4)
  var PAD = { strokes: [], raster: null, drawing: null, stage: null };
  var SAMPLE = { idx: 0 };
  var FOL = { idx: 0 };                 // the test digit followed through the layers (step 3)
  var TILES = { sel: -1, stage: null };
  var EP = { idx: 6 };
  var GD = { lr: 0.3 };
  var NEU = { x1: 0.6, x2: 0.2, w1: 0.8, w2: -0.5, b: 0.1, act: "relu" };
  var PRE = { name: "ring", res: null, stage: null };
  var NETPAD = null;
  var MAX_W1 = maxAbs(W.W1);
  var MAX_SNAP = 0;
  M.snapshots.W1.forEach(function (rows) { MAX_SNAP = Math.max(MAX_SNAP, maxAbs(rows)); });

  // ---- small helpers --------------------------------------------------------
  function $(id) { return document.getElementById(id); }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function mix(a, b, t) {
    t = clamp(t, 0, 1);
    return [
      Math.round(a[0] + (b[0] - a[0]) * t),
      Math.round(a[1] + (b[1] - a[1]) * t),
      Math.round(a[2] + (b[2] - a[2]) * t)
    ];
  }
  function rgb(c, a) { return "rgba(" + c[0] + "," + c[1] + "," + c[2] + "," + (a === undefined ? 1 : a) + ")"; }
  function solid(c) { return "rgb(" + c[0] + "," + c[1] + "," + c[2] + ")"; }
  function pct0(p) { return Math.round(p * 100) + "%"; }
  function pct1(p) { return (p * 100).toFixed(1) + "%"; }
  function prob(p) { return p < 0.001 ? "<0.1%" : pct1(p); }
  function num(v, d) {
    var s = Math.abs(v).toFixed(d === undefined ? 2 : d);
    return (v < 0 && Number(s) !== 0 ? "−" : "") + s;
  }
  function pn(v) { return v < 0 ? "(" + num(v) + ")" : num(v); }
  function maxAbs(rows) {
    var m = 0;
    rows.forEach(function (r) { r.forEach(function (v) { m = Math.max(m, Math.abs(v)); }); });
    return m;
  }
  function mulberry32(a) {
    return function () {
      a |= 0; a = (a + 0x6d2b79f5) | 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // ---- Stage: a canvas drawn in logical units, scaled to its CSS width -------
  function Stage(canvas, w, h, paint) {
    var s = { canvas: canvas, w: w, h: h, k: 1, ctx: canvas.getContext("2d"), queued: false, lastCw: -1 };
    s.fit = function () {
      var cw = canvas.clientWidth || w;
      var dpr = Math.min(window.devicePixelRatio || 1, 2);
      s.k = cw / w;
      canvas.style.height = (h * s.k).toFixed(2) + "px";
      canvas.width = Math.round(cw * dpr);
      canvas.height = Math.round(h * s.k * dpr);
      s.ctx.setTransform(s.k * dpr, 0, 0, s.k * dpr, 0, 0);
    };
    s.request = function () {
      if (s.queued) return;
      s.queued = true;
      window.requestAnimationFrame(function () {
        s.queued = false;
        paint(s);
      });
    };
    if (window.ResizeObserver) {
      new ResizeObserver(function () {
        var cw = canvas.clientWidth;
        if (cw === s.lastCw) return;   // only a width change needs a refit; ignores our own height set
        s.lastCw = cw;
        s.fit();
        paint(s);
      }).observe(canvas);
    } else {
      s.fit();
      paint(s);
    }
    // Canvas text uses the web fonts. Repaint once they load, or the labels stay in the fallback font.
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(function () { s.request(); });
    }
    return s;
  }
  function labelPx(s, base) { return Math.round(base * clamp(1 / s.k, 1, 1.8)); }

  // ---- the network diagram --------------------------------------------------
  function nodePos(layer, j) {
    if (layer === 0) return { x: GX + ((j % 8) + 0.5) * CELL, y: GY + (Math.floor(j / 8) + 0.5) * CELL };
    if (layer === 1) return { x: X_H1, y: 44 + j * 332 / 15 };
    if (layer === 2) return { x: X_H2, y: 44 + j * 332 / 15 };
    return { x: X_OUT, y: 60 + j * 300 / 9 };
  }

  // Keep only the strongest links in each layer. Each link's contribution is weight x input.
  function buildEdges(res, frac) {
    var lists = [[], [], []], i, j;
    for (i = 0; i < 64; i++) {
      if (res.x[i] < 0.02) continue;
      for (j = 0; j < 16; j++) lists[0].push({ t: 0, a: i, b: j, c: W.W1[j][i] * res.x[i] });
    }
    for (i = 0; i < 16; i++) {
      if (res.h1[i] <= 0) continue;
      for (j = 0; j < 16; j++) lists[1].push({ t: 1, a: i, b: j, c: W.W2[j][i] * res.h1[i] });
    }
    for (i = 0; i < 16; i++) {
      if (res.h2[i] <= 0) continue;
      for (j = 0; j < 10; j++) lists[2].push({ t: 2, a: i, b: j, c: W.W3[j][i] * res.h2[i] });
    }
    var edges = [];
    lists.forEach(function (list) {
      list.sort(function (p, q) { return Math.abs(q.c) - Math.abs(p.c); });
      var n = Math.min(list.length, Math.max(1, Math.round(list.length * frac)));
      var kept = list.slice(0, n);
      var top = kept.length ? Math.abs(kept[0].c) : 1;
      kept.forEach(function (e) {
        e.s = top > 0 ? Math.abs(e.c) / top : 0;
        edges.push(e);
      });
    });
    return edges;
  }

  function paintNet(s, v) {
    var ctx = s.ctx, res = v.res, now = performance.now();
    var dt = clamp((now - v.lastT) / 1000, 0, 0.05);
    v.lastT = now;
    if (v.anim < 4) {
      v.anim = Math.min(4, v.anim + dt * 2.6);
      s.request();
    }
    var anim = v.anim;
    var top = res ? C.rank(res.p)[0] : -1;
    ctx.clearRect(0, 0, NET_W, NET_H);

    // Links: width and colour show size and sign.
    v.edges.forEach(function (e) {
      var vis = clamp(anim - e.t, 0, 1);
      if (vis <= 0) return;
      var A = nodePos(e.t, e.a), B = nodePos(e.t + 1, e.b);
      ctx.strokeStyle = rgb(e.c >= 0 ? AMBER : BLUE, (0.08 + 0.7 * e.s) * vis);
      ctx.lineWidth = 0.5 + 2.2 * e.s;
      ctx.beginPath();
      ctx.moveTo(A.x, A.y);
      ctx.lineTo(B.x, B.y);
      ctx.stroke();
    });

    // Pulses: a dot rides each strong link while the signal passes through.
    if (anim < 4) {
      v.edges.forEach(function (e) {
        var p = anim - e.t;
        if (e.s < 0.45 || p <= 0 || p >= 1) return;
        var A = nodePos(e.t, e.a), B = nodePos(e.t + 1, e.b);
        ctx.fillStyle = rgb(e.c >= 0 ? AMBER : BLUE, 0.95);
        ctx.beginPath();
        ctx.arc(A.x + (B.x - A.x) * p, A.y + (B.y - A.y) * p, 2.4, 0, Math.PI * 2);
        ctx.fill();
      });
    }

    // Input grid: brightness is the pixel value after normalising.
    for (var i = 0; i < 64; i++) {
      var r = Math.floor(i / 8), c = i % 8, xv = res ? res.x[i] : 0;
      ctx.fillStyle = solid(mix(DARK, AMBER, xv));
      ctx.fillRect(GX + c * CELL + 1, GY + r * CELL + 1, CELL - 2, CELL - 2);
    }
    ctx.strokeStyle = rgb(INK, 0.22);
    ctx.lineWidth = 1;
    ctx.strokeRect(GX + 0.5, GY + 0.5, 8 * CELL - 1, 8 * CELL - 1);

    // Hidden layers: brightness is the ReLU output, scaled to the brightest neuron.
    [1, 2].forEach(function (layer) {
      var vals = res ? (layer === 1 ? res.h1 : res.h2) : null;
      var mx = 0, q;
      if (vals) for (q = 0; q < vals.length; q++) if (vals[q] > mx) mx = vals[q];
      var vis = clamp(anim - layer + 1, 0, 1);
      for (var j = 0; j < 16; j++) {
        var P = nodePos(layer, j);
        var a = vals && mx > 0 ? (vals[j] / mx) * vis : 0;
        ctx.beginPath();
        ctx.arc(P.x, P.y, 7, 0, Math.PI * 2);
        if (a > 0.3) {
          ctx.shadowColor = rgb(AMBER, 0.55 * a);
          ctx.shadowBlur = 16 * a;
        }
        ctx.fillStyle = solid(mix(DARK, AMBER, a));
        ctx.fill();
        ctx.shadowBlur = 0;
        ctx.strokeStyle = rgb(INK, 0.2);
        ctx.lineWidth = 1;
        ctx.stroke();
      }
    });

    // Output: one neuron per digit. Its size and glow follow the probability.
    for (var k = 0; k < 10; k++) {
      var Q = nodePos(3, k);
      var pk = res ? res.p[k] * clamp(anim - 2, 0, 1) : 0;
      ctx.beginPath();
      ctx.arc(Q.x, Q.y, 8 + 5 * pk, 0, Math.PI * 2);
      if (pk > 0.3) {
        ctx.shadowColor = rgb(AMBER, 0.6);
        ctx.shadowBlur = 18 * pk;
      }
      ctx.fillStyle = solid(mix(DARK, AMBER, pk));
      ctx.fill();
      ctx.shadowBlur = 0;
      if (k === top && anim >= 3) {
        ctx.beginPath();
        ctx.arc(Q.x, Q.y, 14 + 5 * pk, 0, Math.PI * 2);
        ctx.strokeStyle = rgb(INK, 0.85);
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }
      if (v.opts.labels) {
        ctx.textAlign = "left";
        ctx.textBaseline = "middle";
        ctx.fillStyle = rgb(INK, k === top ? 1 : 0.65);
        ctx.font = (k === top ? "600 " : "400 ") + labelPx(s, 14) + "px " + MONO;
        ctx.fillText(String(k), Q.x + 22, Q.y);
        if (res && anim >= 3) {
          ctx.fillStyle = rgb(INK, 0.6);
          ctx.font = labelPx(s, 11) + "px " + MONO;   // 11, not 12: "100%" ran past the 640 edge at phone width
          ctx.fillText(pct0(res.p[k]), Q.x + 40, Q.y);
        }
      }
    }

    if (v.opts.labels) {
      ctx.fillStyle = rgb(INK, 0.6);
      ctx.font = labelPx(s, 12) + "px " + MONO;
      ctx.textAlign = "center";
      ctx.textBaseline = "alphabetic";
      ctx.fillText("input", GX + 4 * CELL, 26);
      ctx.fillText("hidden 1", X_H1, 26);
      ctx.fillText("hidden 2", X_H2, 26);
      ctx.fillText("output", X_OUT, 26);
      ctx.fillText("8 × 8 pixels", GX + 4 * CELL, GY + 8 * CELL + 28);
    }
  }

  // One network view. Call show(res) with an inference result (or null to clear it).
  function NetView(canvas, opts) {
    var v = { opts: opts || {}, anim: 4, lastT: performance.now(), res: null, edges: [], frac: (opts && opts.frac) || 0.3 };
    v.stage = Stage(canvas, NET_W, NET_H, function (s) { paintNet(s, v); });
    v.show = function (res) {
      v.res = res;
      v.edges = res ? buildEdges(res, v.frac) : [];
      v.anim = motionReduced() ? 4 : 0;
      v.lastT = performance.now();
      v.stage.request();
    };
    v.setFrac = function (f) {
      v.frac = f;
      if (v.res) v.edges = buildEdges(v.res, f);
      v.stage.request();
    };
    return v;
  }

  // ---- step 1: one neuron -----------------------------------------------------
  function neuronValues() {
    var z = NEU.w1 * NEU.x1 + NEU.w2 * NEU.x2 + NEU.b;
    return { z: z, out: ACT[NEU.act].f(z) };
  }

  function paintNeuron(s) {
    var ctx = s.ctx, val = neuronValues();
    var I1 = { x: 150, y: 110 }, I2 = { x: 150, y: 270 }, N = { x: 300, y: 190 };
    ctx.clearRect(0, 0, NEU_W, NEU_H);

    function wire(P, w) {
      ctx.strokeStyle = rgb(w >= 0 ? AMBER : BLUE, 0.85);
      ctx.lineWidth = 1 + 3 * Math.min(Math.abs(w), 2);
      ctx.beginPath();
      ctx.moveTo(P.x, P.y);
      ctx.lineTo(N.x, N.y);
      ctx.stroke();
    }
    wire(I1, NEU.w1);
    wire(I2, NEU.w2);

    ctx.font = labelPx(s, 13) + "px " + MONO;
    ctx.fillStyle = rgb(INK, 0.85);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    // Phone width draws this diagram at about 45%, so the weight labels sit clear of the z and bias labels.
    ctx.fillText("w1 " + num(NEU.w1), 220, 98);
    ctx.fillText("w2 " + num(NEU.w2), 214, 302);

    [[I1, NEU.x1, "x1"], [I2, NEU.x2, "x2"]].forEach(function (d) {
      var P = d[0];
      ctx.beginPath();
      ctx.arc(P.x, P.y, 22, 0, Math.PI * 2);
      ctx.fillStyle = solid(mix(DARK, AMBER, d[1]));
      ctx.fill();
      ctx.strokeStyle = rgb(INK, 0.3);
      ctx.lineWidth = 1.5;
      ctx.stroke();
      ctx.textAlign = "right";
      ctx.fillStyle = rgb(INK, 0.85);
      ctx.font = labelPx(s, 13) + "px " + MONO;
      ctx.fillText(d[2] + " " + num(d[1]), P.x - 34, P.y);
    });

    var fill = val.out >= 0 ? mix(DARK, AMBER, val.out) : mix(DARK, BLUE, -val.out);
    ctx.beginPath();
    ctx.arc(N.x, N.y, 40, 0, Math.PI * 2);
    ctx.fillStyle = solid(fill);
    ctx.fill();
    ctx.strokeStyle = rgb(INK, 0.3);
    ctx.lineWidth = 1.5;
    ctx.stroke();
    ctx.textAlign = "center";
    ctx.fillStyle = Math.abs(val.out) > 0.5 ? rgb(BG, 0.9) : rgb(INK, 0.9);
    ctx.font = labelPx(s, 22) + "px " + SERIF;
    ctx.fillText("f", N.x, N.y + 1);

    ctx.fillStyle = rgb(INK, 0.85);
    ctx.font = labelPx(s, 13) + "px " + MONO;
    ctx.fillText("z " + num(val.z), N.x, N.y - 62);
    ctx.fillText("bias " + num(NEU.b), N.x, N.y + 62);

    ctx.strokeStyle = rgb(INK, 0.5);
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(N.x + 40, N.y);
    ctx.lineTo(420, N.y);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(422, N.y);
    ctx.lineTo(412, N.y - 5);
    ctx.lineTo(412, N.y + 5);
    ctx.closePath();
    ctx.fillStyle = rgb(INK, 0.5);
    ctx.fill();
    ctx.fillStyle = rgb(INK, 0.85);
    ctx.fillText("out " + num(val.out), 396, N.y - 18);

    // Activation plot, with the current z marked on it.
    var X0 = 490, X1 = 736, Y0 = 40, Y1 = 330;
    // z reaches +/-6 with the slider ranges (w1 and w2 up to 2, x up to 1, bias up to 2), so the plot spans that.
    function px(zv) { return X0 + (zv + 6) / 12 * (X1 - X0); }
    function py(v) { return Y1 - (v + 1.2) / 7.2 * (Y1 - Y0); }
    ctx.strokeStyle = rgb(INK, 0.16);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(X0, py(0));
    ctx.lineTo(X1, py(0));
    ctx.moveTo(px(0), Y0);
    ctx.lineTo(px(0), Y1);
    ctx.stroke();

    ctx.beginPath();
    var first = true;
    for (var zz = -6; zz <= 6.0001; zz += 0.04) {
      var yy = ACT[NEU.act].f(zz);
      if (first) { ctx.moveTo(px(zz), py(yy)); first = false; } else { ctx.lineTo(px(zz), py(yy)); }
    }
    ctx.strokeStyle = rgb(AMBER, 0.95);
    ctx.lineWidth = 2.4;
    ctx.stroke();

    var mx = px(clamp(val.z, -6, 6)), my = py(clamp(val.out, -1.2, 6));
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = rgb(INK, 0.35);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(mx, py(0));
    ctx.lineTo(mx, my);
    ctx.moveTo(X0, my);
    ctx.lineTo(mx, my);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.beginPath();
    ctx.arc(mx, my, 6, 0, Math.PI * 2);
    ctx.fillStyle = solid(INK);
    ctx.fill();

    ctx.textAlign = "left";
    ctx.fillStyle = rgb(INK, 0.6);
    ctx.font = labelPx(s, 12) + "px " + MONO;
    ctx.fillText(ACT[NEU.act].name, X0, Y0 - 16);
    ctx.textAlign = "right";
    ctx.fillText("z", X1, py(0) + 18);
  }

  function neuronText() {
    var val = neuronValues();
    $("neu-formula").textContent =
      "z = " + pn(NEU.w1) + " × " + pn(NEU.x1) + " + " + pn(NEU.w2) + " × " + pn(NEU.x2) +
      " + " + pn(NEU.b) + " = " + num(val.z) + "\n" +
      "out = " + ACT[NEU.act].name + "(" + num(val.z) + ") = " + num(val.out);
  }

  // ---- step 2: the pad, the sample digits and the network ---------------------
  function tracePath(ctx, pts, width, color) {
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.beginPath();
    ctx.moveTo(pts[0][0], pts[0][1]);
    if (pts.length === 1) ctx.lineTo(pts[0][0] + 0.01, pts[0][1] + 0.01);
    for (var i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
    ctx.stroke();
  }

  function paintPad(s) {
    var ctx = s.ctx;
    ctx.fillStyle = solid(BG);
    ctx.fillRect(0, 0, 256, 256);
    if (PAD.raster) {
      for (var r = 0; r < 8; r++) {
        for (var c = 0; c < 8; c++) {
          ctx.fillStyle = solid(mix(BG, INK, PAD.raster[r * 8 + c]));
          ctx.fillRect(c * 32, r * 32, 32, 32);
        }
      }
    } else {
      PAD.strokes.forEach(function (pts) { tracePath(ctx, pts, 22, solid(INK)); });
    }
  }

  var offCanvas = document.createElement("canvas");
  offCanvas.width = 256;
  offCanvas.height = 256;
  var offCtx = offCanvas.getContext("2d", { willReadFrequently: true });

  // The drawing as the network sees it: 256 -> 32 by averaging, then normalise.
  function padGrid() {
    if (PAD.raster) return C.normalize32(C.upsample8(PAD.raster));
    offCtx.fillStyle = "#000";
    offCtx.fillRect(0, 0, 256, 256);
    PAD.strokes.forEach(function (pts) { tracePath(offCtx, pts, 22, "#fff"); });
    var data = offCtx.getImageData(0, 0, 256, 256).data;
    var g = new Float32Array(1024);
    for (var R = 0; R < 32; R++) {
      for (var Cc = 0; Cc < 32; Cc++) {
        var sum = 0;
        for (var dy = 0; dy < 8; dy++) {
          for (var dx = 0; dx < 8; dx++) {
            sum += data[((R * 8 + dy) * 256 + (Cc * 8 + dx)) * 4];
          }
        }
        g[R * 32 + Cc] = sum / (64 * 255);
      }
    }
    return C.normalize32(g);
  }

  function describe(res) {
    var order = C.rank(res.p), a = order[0], b = order[1];
    return "The network reads " + a + " at " + prob(res.p[a]) + ". Next guess: " + b + " at " + prob(res.p[b]) + ".";
  }

  function setInput(x, note) {
    var res = C.infer(W, x);
    CURRENT.res = res;
    NETPAD.show(res);
    $("pad-readout").textContent = (note ? note + " " : "") + describe(res);
    TILES.stage.request();
    tileText();
  }

  function padChanged() {
    var x = padGrid(), any = false;
    for (var i = 0; i < x.length; i++) {
      if (x[i] > 0) { any = true; break; }
    }
    if (!any) {
      CURRENT.res = null;
      NETPAD.show(null);
      PAD.stage.request();
      $("pad-readout").textContent = "Draw a digit to start.";
      TILES.stage.request();
      tileText();
      return;
    }
    setInput(x, "");
  }

  // ---- step 4: what each neuron looks for ------------------------------------
  function tileOrigin(i) { return { x: 13 + (i % 4) * 130, y: 13 + Math.floor(i / 4) * 130 }; }

  function paintTiles(s, rows, maxV, sel) {
    var ctx = s.ctx;
    ctx.clearRect(0, 0, 520, 520);
    for (var i = 0; i < 16; i++) {
      var o = tileOrigin(i);
      ctx.fillStyle = solid(PANEL);
      ctx.fillRect(o.x - 4, o.y - 4, 120, 120);
      for (var r = 0; r < 8; r++) {
        for (var c = 0; c < 8; c++) {
          var v = clamp(rows[i][r * 8 + c] / maxV, -1, 1);
          ctx.fillStyle = solid(v >= 0 ? mix(DARK, AMBER, v) : mix(DARK, BLUE, -v));
          ctx.fillRect(o.x + c * 14, o.y + r * 14, 13, 13);
        }
      }
      if (i === sel) {
        ctx.strokeStyle = rgb(INK, 0.9);
        ctx.lineWidth = 2;
        ctx.strokeRect(o.x - 5, o.y - 5, 122, 122);
      }
    }
  }

  function tileText() {
    var el = $("tile-readout");
    if (!CURRENT.res) { el.textContent = "Draw or load a digit in step 2 first."; return; }
    if (TILES.sel < 0) { el.textContent = "Pick a tile. Each one is a neuron in the first hidden layer."; return; }
    var i = TILES.sel, pre = CURRENT.res.a1[i];
    el.textContent = "Neuron " + i + " scores " + num(pre) + " for this digit. " +
      (pre > 0
        ? "It fires, so its value moves on to the next layer."
        : "The ReLU blocks it, so the next layer hears nothing from this neuron.");
  }

  // ---- step 5: training playback and gradient descent ------------------------
  function paintCurve(s) {
    var ctx = s.ctx, loss = M.curve.loss, acc = M.curve.accuracy, n = loss.length;
    var E = M.snapshots.epochs[EP.idx];
    // L leaves room for the "0.0001" tick once the labels scale up on a phone (the 1.8x cap).
    var L = 100, R = 736, lT = 22, lB = 176, aT = 226, aB = 300;
    function xOf(e) { return L + (e / (n - 1)) * (R - L); }
    function yLoss(v) {
      var l = clamp(Math.log10(Math.max(v, 1e-4)), -4, 0.5);   // the first epochs are above 1 (2.53, 1.13)
      return lB - ((l + 4) / 4) * (lB - lT);
    }
    function yAcc(a) { return aB - clamp((a - 0.8) / 0.2, 0, 1) * (aB - aT); }

    ctx.clearRect(0, 0, 760, 360);
    ctx.font = labelPx(s, 12) + "px " + MONO;
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    [1, 0.1, 0.01, 0.001, 0.0001].forEach(function (t) {
      var y = yLoss(t);
      ctx.strokeStyle = rgb(INK, 0.08);
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(R, y); ctx.stroke();
      ctx.fillStyle = rgb(INK, 0.6);
      ctx.fillText(String(t), L - 10, y);
    });
    [0.8, 0.9, 1.0].forEach(function (t) {
      var y = yAcc(t);
      ctx.strokeStyle = rgb(INK, 0.08);
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(R, y); ctx.stroke();
      ctx.fillStyle = rgb(INK, 0.6);
      ctx.fillText(Math.round(t * 100) + "%", L - 10, y);
    });

    ctx.beginPath();
    loss.forEach(function (v, e) {
      if (e === 0) ctx.moveTo(xOf(e), yLoss(v)); else ctx.lineTo(xOf(e), yLoss(v));
    });
    ctx.strokeStyle = solid(AMBER);
    ctx.lineWidth = 2.2;
    ctx.stroke();

    ctx.beginPath();
    acc.forEach(function (a, e) {
      if (e === 0) ctx.moveTo(xOf(e), yAcc(a)); else ctx.lineTo(xOf(e), yAcc(a));
    });
    ctx.strokeStyle = rgb(INK, 0.85);
    ctx.lineWidth = 2;
    ctx.stroke();

    var mx = xOf(E);
    ctx.setLineDash([3, 4]);
    ctx.strokeStyle = rgb(INK, 0.5);
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(mx, lT - 8); ctx.lineTo(mx, aB); ctx.stroke();
    ctx.setLineDash([]);
    [[yLoss(loss[E]), AMBER], [yAcc(acc[E]), INK]].forEach(function (d) {
      ctx.beginPath(); ctx.arc(mx, d[0], 5.5, 0, Math.PI * 2);
      ctx.fillStyle = solid(d[1]);
      ctx.fill();
    });

    var best = 0;
    acc.forEach(function (a, e) { if (a > acc[best]) best = e; });
    ctx.textAlign = "left";
    ctx.fillStyle = rgb(INK, 0.75);
    ctx.fillText("best " + pct1(acc[best]) + " at epoch " + best, xOf(best) + 10, yAcc(acc[best]) + 24);
    ctx.fillStyle = rgb(INK, 0.6);
    // Loss starts at the top left, so its title goes top right, where the curve is already low.
    ctx.textAlign = "right";
    ctx.fillText("training loss, log scale", R, lT - 10);
    ctx.textAlign = "left";
    ctx.fillText("test accuracy, axis from 80%", L, aT - 14);   // values under 80% sit on the floor

    ctx.textAlign = "center";
    ctx.textBaseline = "alphabetic";
    [0, 25, 50, 100, 150].forEach(function (e) {
      ctx.fillText(String(e), xOf(e), aB + 22);
    });
    ctx.textAlign = "right";   // centred on R, the word ran past the canvas edge
    ctx.fillText("epoch", R, aB + 44);
  }

  function epText() {
    var E = M.snapshots.epochs[EP.idx];
    $("ep-readout").textContent = "Epoch " + E + " of " + (M.curve.loss.length - 1) +
      ". Training loss " + M.curve.loss[E].toFixed(4) + ". Test accuracy " + pct1(M.curve.accuracy[E]) + ".";
    // The slider's value is a snapshot index, so screen readers need the epoch number.
    $("ep-range").setAttribute("aria-valuetext", "Epoch " + E + " of " + (M.curve.loss.length - 1));
  }

  function paintGD(s) {
    var ctx = s.ctx;
    var X0 = 60, X1 = 700, Y0 = 210, Y1 = 22, XMIN = -1.7, XMAX = 1.7, YMAX = 3;
    function px(x) { return X0 + (x - XMIN) / (XMAX - XMIN) * (X1 - X0); }
    function py(y) { return Y0 - clamp(y, 0, YMAX) / YMAX * (Y0 - Y1); }
    ctx.clearRect(0, 0, 760, 240);

    ctx.beginPath();
    var first = true;
    for (var x = XMIN; x <= XMAX + 1e-9; x += 0.02) {
      if (first) { ctx.moveTo(px(x), py(x * x)); first = false; } else { ctx.lineTo(px(x), py(x * x)); }
    }
    ctx.strokeStyle = rgb(INK, 0.35);
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.strokeStyle = rgb(INK, 0.12);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(X0, Y0); ctx.lineTo(X1, Y0);
    ctx.stroke();

    // Each step moves x by -lr * slope, and the slope of x^2 is 2x.
    var xs = [1.5], cur = 1.5, lost = 0;
    for (var n = 1; n <= 10; n++) {
      cur = cur - GD.lr * 2 * cur;
      if (Math.abs(cur) > XMAX) { lost = n; break; }
      xs.push(cur);
    }
    ctx.beginPath();
    xs.forEach(function (v, i) {
      if (i === 0) ctx.moveTo(px(v), py(v * v)); else ctx.lineTo(px(v), py(v * v));
    });
    ctx.strokeStyle = rgb(AMBER, 0.6);
    ctx.lineWidth = 1.5;
    ctx.stroke();

    ctx.font = labelPx(s, 11) + "px " + MONO;
    ctx.textAlign = "center";
    ctx.textBaseline = "bottom";
    xs.forEach(function (v, i) {
      var last = i === xs.length - 1;
      ctx.beginPath();
      ctx.arc(px(v), py(v * v), last ? 6 : 4.5, 0, Math.PI * 2);
      ctx.fillStyle = solid(last ? AMBER : mix(DARK, AMBER, 0.6));
      ctx.fill();
    });
    // Labels go in priority order (last step first). A label that would sit on one already placed is skipped.
    var placedX = [];
    [xs.length - 1, 0, 1, 2, 3, 4].filter(function (i) { return i < xs.length; }).forEach(function (i) {
      var lx = px(xs[i]);
      if (placedX.some(function (q) { return Math.abs(q - lx) < 26; })) return;
      placedX.push(lx);
      ctx.fillStyle = rgb(INK, 0.6);
      ctx.fillText(i === 0 ? "start" : String(i), lx, py(xs[i] * xs[i]) - 10);
    });

    var text;
    if (lost) {
      text = "Step " + lost + " overshot the valley and left the chart. Each step now lands farther from the bottom than the last.";
    } else {
      var fin = xs[xs.length - 1];
      // Above lr 0.5 each step crosses the bottom, so "try a larger step" would be wrong advice there.
      var flips = 1 - 2 * GD.lr < 0;
      var verdict = Math.abs(fin) < 0.05 ? "It has reached the bottom."
        : flips ? "It flips to the other side of the valley each step. A smaller step settles faster."
        : "Still rolling. Try a larger step.";
      text = "After " + (xs.length - 1) + " steps the ball is at " + num(fin) + ". " + verdict;
    }
    $("gd-readout").textContent = text;
  }

  // ---- step 6: confidence on inputs that are not digits ----------------------
  function makePreset(id) {
    var g = new Float32Array(1024), rnd = mulberry32(7);
    function put(r, c) { if (r >= 0 && r < 32 && c >= 0 && c < 32) g[r * 32 + c] = 1; }
    var r, c;
    if (id === "noise") { for (r = 0; r < 1024; r++) g[r] = rnd() < 0.3 ? rnd() : 0; }
    if (id === "cross") {
      for (c = 0; c < 32; c++) {
        for (var t = 14; t < 18; t++) { put(t, c); put(c, t); }
      }
    }
    if (id === "ring") {
      for (r = 0; r < 32; r++) {
        for (c = 0; c < 32; c++) {
          if (Math.abs(Math.hypot(r - 15.5, c - 15.5) - 10) < 1.6) put(r, c);
        }
      }
    }
    if (id === "box") {
      for (r = 0; r < 32; r++) {
        for (c = 0; c < 32; c++) {
          var inside = r >= 6 && r <= 25 && c >= 6 && c <= 25;
          if (inside && (r < 8 || r > 23 || c < 8 || c > 23)) put(r, c);
        }
      }
    }
    return g;
  }

  function runPreset(id) {
    PRE.name = id;
    PRE.res = C.infer(W, C.normalize32(makePreset(id)));
    PRE.stage.request();
    var label = PRESETS.filter(function (p) { return p.id === id; })[0].name;
    var a = C.rank(PRE.res.p)[0];
    $("pre-readout").textContent = "Input: " + label + ". The top guess is " + a + " at " +
      prob(PRE.res.p[a]) + ". The bars still add up to 100%.";
    document.querySelectorAll("[data-preset]").forEach(function (b) {
      b.setAttribute("aria-pressed", b.getAttribute("data-preset") === id ? "true" : "false");
    });
  }

  function paintPresets(s) {
    var ctx = s.ctx, res = PRE.res;
    ctx.clearRect(0, 0, 760, 300);
    for (var i = 0; i < 64; i++) {
      var r = Math.floor(i / 8), c = i % 8, xv = res ? res.x[i] : 0;
      ctx.fillStyle = solid(mix(DARK, AMBER, xv));
      ctx.fillRect(40 + c * 22 + 1, 40 + r * 22 + 1, 20, 20);
    }
    ctx.strokeStyle = rgb(INK, 0.22);
    ctx.lineWidth = 1;
    ctx.strokeRect(40.5, 40.5, 175, 175);
    ctx.font = labelPx(s, 12) + "px " + MONO;
    ctx.fillStyle = rgb(INK, 0.6);
    ctx.textAlign = "left";
    ctx.textBaseline = "alphabetic";
    // Two lines: one line runs into the digit labels at phone width.
    ctx.fillText("what the network", 40, 246);
    ctx.fillText("reads", 40, 246 + labelPx(s, 12) * 1.3);
    if (!res) return;

    var top = C.rank(res.p)[0];
    ctx.textBaseline = "middle";
    for (var k = 0; k < 10; k++) {
      var y = 26 + k * 26, p = res.p[k];
      ctx.fillStyle = rgb(INK, k === top ? 1 : 0.6);
      ctx.fillText(String(k), 272, y);
      ctx.fillStyle = rgb(k === top ? AMBER : INK, k === top ? 0.95 : 0.22);
      ctx.fillRect(300, y - 8, 340 * p, 16);
      ctx.fillStyle = rgb(INK, k === top ? 1 : 0.6);
      ctx.fillText(prob(p), 300 + 340 * p + 10, y);
    }
  }

  // ---- step 3: one digit, stage by stage -------------------------------------
  // The cells are DOM elements, not canvas, so the text follows the page size.
  function fillGrid(el, vals, top) {
    el.textContent = "";
    for (var i = 0; i < vals.length; i++) {
      var cell = document.createElement("span");
      cell.className = "cell";
      cell.style.background = solid(mix(DARK, AMBER, top > 0 ? vals[i] / top : 0));
      el.appendChild(cell);
    }
  }

  function paintFollow() {
    var smp = M.samples[FOL.idx];
    var r = inferSample(FOL.idx);
    var top = C.rank(r.p)[0];
    // Pixels are 0 to 1 already. Each hidden layer is scaled to its own largest value.
    fillGrid($("fol-raw"), smp.pixels, 1);
    fillGrid($("fol-norm"), r.x, 1);
    fillGrid($("fol-h1"), r.h1, Math.max.apply(null, r.h1));
    fillGrid($("fol-h2"), r.h2, Math.max.apply(null, r.h2));
    var bars = $("fol-out");
    bars.textContent = "";
    for (var k = 0; k < 10; k++) {
      var row = document.createElement("div");
      row.className = "bar" + (k === top ? " bar--top" : "");
      var digit = document.createElement("span");
      digit.textContent = String(k);
      var track = document.createElement("span");
      track.className = "bar__track";
      var fill = document.createElement("span");
      fill.className = "bar__fill";
      fill.style.width = (r.p[k] * 100).toFixed(2) + "%";
      track.appendChild(fill);
      var pct = document.createElement("span");
      pct.className = "bar__pct";
      pct.textContent = prob(r.p[k]);
      row.appendChild(digit);
      row.appendChild(track);
      row.appendChild(pct);
      bars.appendChild(row);
    }
    $("fol-readout").textContent = "Test digit " + (FOL.idx + 1) + " of " + M.samples.length +
      " is labelled " + smp.label + ". The network reads " + top + " at " + prob(r.p[top]) + (top === smp.label ? ". It is right." : ". It is wrong.");
  }

  // The next sample the network gets wrong, searching forward and wrapping round.
  function nextWrong() {
    var n = M.samples.length;
    for (var s = 1; s <= n; s++) {
      var i = (FOL.idx + s) % n;
      if (C.rank(inferSample(i).p)[0] !== M.samples[i].label) return i;
    }
    return -1;   // every sample is right
  }

  // ---- startup ----------------------------------------------------------------
  function inferSample(i) {
    return C.infer(W, C.normalize32(C.upsample8(M.samples[i].pixels)));
  }

  function init() {
    // Hero: the network cycles through real test digits.
    var heroNet = NetView($("hero"), { labels: false, frac: 0.35 });
    var heroIdx = 3;
    heroNet.show(inferSample(heroIdx));
    window.setInterval(function () {
      if (document.hidden || motionReduced()) return;   // no cycling in a background tab or with reduced motion
      heroIdx = (heroIdx + 1) % M.samples.length;
      heroNet.show(inferSample(heroIdx));
    }, 4800);

    // Step 1
    var neuronStage = Stage($("neuron"), NEU_W, NEU_H, paintNeuron);
    function readNeuron() {
      NEU.x1 = +$("n-x1").value;
      NEU.x2 = +$("n-x2").value;
      NEU.w1 = +$("n-w1").value;
      NEU.w2 = +$("n-w2").value;
      NEU.b = +$("n-b").value;
      NEU.act = $("n-act").value;
      neuronStage.request();
      neuronText();
    }
    ["n-x1", "n-x2", "n-w1", "n-w2", "n-b", "n-act"].forEach(function (id) {
      $(id).addEventListener("input", readNeuron);
    });
    readNeuron();

    // Step 2
    NETPAD = NetView($("net"), { labels: true, frac: 0.3 });
    PAD.stage = Stage($("pad"), 256, 256, paintPad);
    var pad = $("pad");
    function toPad(e) {
      var r = pad.getBoundingClientRect();
      return [(e.clientX - r.left) / r.width * 256, (e.clientY - r.top) / r.height * 256];
    }
    // One pointer draws at a time. A second finger, or a right-click, must not take over or end the stroke.
    var padPointer = null;
    pad.addEventListener("pointerdown", function (e) {
      if (padPointer !== null) return;
      if (e.pointerType === "mouse" && e.button !== 0) return;
      e.preventDefault();
      padPointer = e.pointerId;
      pad.setPointerCapture(e.pointerId);
      PAD.raster = null;
      PAD.drawing = [toPad(e)];
      PAD.strokes.push(PAD.drawing);
      PAD.stage.request();
    });
    pad.addEventListener("pointermove", function (e) {
      if (!PAD.drawing || e.pointerId !== padPointer) return;
      PAD.drawing.push(toPad(e));
      PAD.stage.request();
    });
    function endStroke(e) {
      if (e.pointerId !== padPointer) return;
      padPointer = null;
      if (!PAD.drawing) return;
      PAD.drawing = null;
      padChanged();
    }
    pad.addEventListener("pointerup", endStroke);
    pad.addEventListener("pointercancel", endStroke);

    $("pad-clear").addEventListener("click", function () {
      PAD.strokes = [];
      PAD.raster = null;
      padChanged();
    });
    $("pad-sample").addEventListener("click", function () {
      SAMPLE.idx = (SAMPLE.idx + 1) % M.samples.length;
      var smp = M.samples[SAMPLE.idx];
      PAD.strokes = [];
      PAD.raster = Float32Array.from(smp.pixels);
      PAD.stage.request();
      setInput(C.normalize32(C.upsample8(PAD.raster)), "This is a test digit labelled " + smp.label + ".");
    });
    $("links").addEventListener("input", function () {
      NETPAD.setFrac(+this.value / 100);
      $("links-out").textContent = this.value + "%";
    });

    // Step 3: follow one digit
    paintFollow();
    $("fol-prev").addEventListener("click", function () {
      FOL.idx = (FOL.idx + M.samples.length - 1) % M.samples.length;
      paintFollow();
    });
    $("fol-next").addEventListener("click", function () {
      FOL.idx = (FOL.idx + 1) % M.samples.length;
      paintFollow();
    });
    $("fol-wrong").addEventListener("click", function () {
      var j = nextWrong();
      if (j < 0) { $("fol-readout").textContent = "None of the samples is wrong."; return; }
      FOL.idx = j;
      paintFollow();
    });

    // Step 4
    TILES.stage = Stage($("tiles"), 520, 520, function (s) { paintTiles(s, W.W1, MAX_W1, TILES.sel); });
    var tilesCanvas = $("tiles");
    tilesCanvas.addEventListener("pointerdown", function (e) {
      var r = tilesCanvas.getBoundingClientRect();
      var lx = (e.clientX - r.left) / r.width * 520, ly = (e.clientY - r.top) / r.height * 520;
      for (var i = 0; i < 16; i++) {
        var o = tileOrigin(i);
        if (lx >= o.x - 4 && lx <= o.x + 116 && ly >= o.y - 4 && ly <= o.y + 116) {
          TILES.sel = i;
          TILES.stage.request();
          tileText();
        }
      }
    });
    // Arrow keys move the selection, Home and End jump to the first and last tile.
    tilesCanvas.tabIndex = 0;
    tilesCanvas.addEventListener("keydown", function (e) {
      if (e.ctrlKey || e.metaKey || e.altKey) return;   // leave browser shortcuts (Ctrl+Home, Alt+Left) alone
      if (e.key === "Home" || e.key === "End") {
        e.preventDefault();
        TILES.sel = e.key === "Home" ? 0 : 15;
        TILES.stage.request();
        tileText();
        return;
      }
      var move = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
      if (!move) return;
      e.preventDefault();
      if (TILES.sel < 0) {   // the first arrow press selects tile 0 and moves nothing
        TILES.sel = 0;
        TILES.stage.request();
        tileText();
        return;
      }
      var cur = TILES.sel;
      var col = clamp(cur % 4 + move[0], 0, 3), row = clamp(Math.floor(cur / 4) + move[1], 0, 3);
      TILES.sel = row * 4 + col;
      TILES.stage.request();
      tileText();
    });

    // Step 5
    // 360 tall, not 340: the "epoch" axis word sits at y 344 and would be cut off.
    var curveStage = Stage($("curve"), 760, 360, paintCurve);
    var epStage = Stage($("tiles-epoch"), 520, 520, function (s) {
      paintTiles(s, M.snapshots.W1[EP.idx], MAX_SNAP, -1);
    });
    var ep = $("ep-range");
    ep.max = M.snapshots.epochs.length - 1;
    ep.value = EP.idx;
    ep.addEventListener("input", function () {
      EP.idx = +ep.value;
      curveStage.request();
      epStage.request();
      epText();
    });
    epText();
    var gdStage = Stage($("gd"), 760, 240, paintGD);
    $("gd-out").textContent = num(GD.lr);
    $("gd-lr").addEventListener("input", function () {
      GD.lr = +this.value;
      $("gd-out").textContent = num(GD.lr);
      paintGD(gdStage);   // synchronous: the readout must follow the slider at once
    });

    // Step 6
    PRE.stage = Stage($("presets"), 760, 300, paintPresets);
    document.querySelectorAll("[data-preset]").forEach(function (b) {
      b.addEventListener("click", function () { runPreset(b.getAttribute("data-preset")); });
    });
    runPreset("ring");

    // Start with a real digit in the pad, so the page opens on a working network.
    PAD.raster = Float32Array.from(M.samples[0].pixels);
    PAD.stage.request();
    setInput(C.normalize32(C.upsample8(PAD.raster)), "This is a test digit labelled " + M.samples[0].label + ".");
  }

  init();
})();
