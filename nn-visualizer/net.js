/*
 * Model maths for the page. Same steps as train.py, with no DOM access, so Node can test it.
 * normalize32() must stay in step with normalize() in train.py: the accuracy the page
 * reports only holds if the two match.
 */
(function (root) {
  "use strict";

  var NNCore = {};

  function relu(v) {
    return v > 0 ? v : 0;
  }

  // 8x8 pixels (row-major, 0..1) -> 32x32. Each pixel becomes a 4x4 block.
  NNCore.upsample8 = function (pix64) {
    var out = new Float32Array(1024);
    for (var R = 0; R < 32; R++) {
      for (var C = 0; C < 32; C++) {
        out[R * 32 + C] = pix64[(R >> 2) * 8 + (C >> 2)];
      }
    }
    return out;
  };

  // Crop to the ink, make it square, average down to 8x8, scale the peak to 1.
  NNCore.normalize32 = function (src) {
    var out = new Float32Array(64);
    var r0 = 32, r1 = -1, c0 = 32, c1 = -1;
    var r, c, q;
    for (r = 0; r < 32; r++) {
      for (c = 0; c < 32; c++) {
        if (src[r * 32 + c] > 0.1) {
          if (r < r0) r0 = r;
          if (r > r1) r1 = r;
          if (c < c0) c0 = c;
          if (c > c1) c1 = c;
        }
      }
    }
    if (r1 < 0) return out;
    var h = r1 - r0 + 1, w = c1 - c0 + 1;
    var side = Math.ceil(Math.max(h, w) / 8) * 8;
    var k = side / 8;
    var oy = Math.floor((side - h) / 2), ox = Math.floor((side - w) / 2);
    for (r = 0; r < h; r++) {
      for (c = 0; c < w; c++) {
        var i = Math.floor((oy + r) / k), j = Math.floor((ox + c) / k);
        out[i * 8 + j] += src[(r0 + r) * 32 + (c0 + c)];
      }
    }
    var peak = 0;
    for (q = 0; q < 64; q++) {
      out[q] /= k * k;
      if (out[q] > peak) peak = out[q];
    }
    if (peak > 0) {
      for (q = 0; q < 64; q++) out[q] /= peak;
    }
    return out;
  };

  // y = W x + b, optionally followed by ReLU. W[j] is the row for output neuron j.
  NNCore.dense = function (Wm, b, input, useRelu) {
    var n = b.length, out = new Float32Array(n);
    for (var j = 0; j < n; j++) {
      var row = Wm[j], s = b[j];
      for (var i = 0; i < input.length; i++) s += row[i] * input[i];
      out[j] = useRelu ? relu(s) : s;
    }
    return out;
  };

  NNCore.softmax = function (z) {
    var m = -Infinity, i;
    for (i = 0; i < z.length; i++) if (z[i] > m) m = z[i];
    var out = new Float32Array(z.length), sum = 0;
    for (i = 0; i < z.length; i++) {
      out[i] = Math.exp(z[i] - m);
      sum += out[i];
    }
    for (i = 0; i < z.length; i++) out[i] /= sum;
    return out;
  };

  // Forward pass. Keeps every layer, so the page can draw the whole network.
  NNCore.infer = function (weights, x) {
    var a1 = NNCore.dense(weights.W1, weights.b1, x, false);
    var h1 = Float32Array.from(a1, relu);
    var a2 = NNCore.dense(weights.W2, weights.b2, h1, false);
    var h2 = Float32Array.from(a2, relu);
    var z = NNCore.dense(weights.W3, weights.b3, h2, false);
    return { x: x, a1: a1, h1: h1, a2: a2, h2: h2, z: z, p: NNCore.softmax(z) };
  };

  // Class indices sorted by probability, best first.
  NNCore.rank = function (p) {
    var idx = [];
    for (var i = 0; i < p.length; i++) idx.push(i);
    idx.sort(function (a, b) { return p[b] - p[a]; });
    return idx;
  };

  root.NNCore = NNCore;
})(typeof window !== "undefined" ? window : globalThis);
