"""NNUE/model.py -- the PyTorch float model (trainer side).

Mirrors the frozen Phase-1 architecture: shared feature transformer
(Embedding-sum == accumulator), CReLU clamps to [0,1], tail
[2H+T] -> D2 -> D3 -> 1, output in cp/OUT_CP units. clip_weights() applies
the quantization clips after every optimizer step (QAT-style: the float
model always stays inside the representable integer range, so the export
rounding is faithful -- naive post-training rounding of an unclipped model
reliably tanks net quality, per DESIGN_nnue.md Phase 3).
"""

import torch
import torch.nn as nn

from config import (IN_DIM, HIDDEN, HIDDEN_MAX, THREAT_DIM, D2, D3,
                    FT_WEIGHT_CLIP, FT_BIAS_CLIP, TAIL_WEIGHT_CLIP, QA, QB,
                    PAIR_DIM, PAIR_WEIGHT_CLIP)
from nnue_ref import PAD_IDX, PAIR_PAD


class NNUEModel(nn.Module):
    def __init__(self, d2=D2, d3=D3, hidden=HIDDEN, pairs=False,
                 l1_grid=QB):
        """d2/d3 default to the frozen config. They are parameters because the
        first tail layer is 94% of the tail's MACs (528x32 = 16,896 of 17,952)
        and the tail is ~96% of an evaluation, so narrowing it is the largest
        remaining speed lever -- Stockfish's HalfKAv2 is 512x2-16-32-1 for
        what looks like the same reason. The C loader already accepts any d2
        in 1..NN_D2_MAX and reads it from the .nnue header, so a narrower net
        needs no engine change at all.

        hidden is the accumulator width H. Same story: the header carries it
        and nnue.c sizes itself from it, up to HIDDEN_MAX.

        pairs adds the N8 pawn-pair rows (feature set 2) as a second
        embedding summed into the same accumulator. It starts at ZERO, so a
        pairs model warm-started from a plain checkpoint computes exactly
        that checkpoint's function until training moves it.

        l1_grid is the integer weight scale of the first tail layer: 64 like
        the other layers, or 128 (half the rounding step, half the range).
        It only sets the clip here and the scale at export."""
        super().__init__()
        self.d2, self.d3, self.hidden = int(d2), int(d3), int(hidden)
        self.l1_grid = int(l1_grid)
        if not 8 <= self.hidden <= HIDDEN_MAX:
            raise ValueError(f"hidden={self.hidden} outside 8..{HIDDEN_MAX}")
        self.ft = nn.Embedding(IN_DIM + 1, self.hidden, padding_idx=PAD_IDX)
        nn.init.normal_(self.ft.weight, std=0.05)
        with torch.no_grad():
            self.ft.weight[PAD_IDX].zero_()
        self.ft_bias = nn.Parameter(torch.zeros(self.hidden))
        self.pairs = bool(pairs)
        if self.pairs:
            self.pp = nn.Embedding(PAIR_DIM + 1, self.hidden,
                                   padding_idx=PAIR_PAD)
            nn.init.zeros_(self.pp.weight)
        self.l2 = nn.Linear(2 * self.hidden + THREAT_DIM, self.d2)
        self.l3 = nn.Linear(self.d2, self.d3)
        self.out = nn.Linear(self.d3, 1)

    def forward(self, idx_us, idx_them, threat_us_them,
                pair_us=None, pair_them=None):
        """idx_*: [B, 32] integer (PAD_IDX-padded); threat_us_them: [B, T]
        float in [0,1] (already stm-ordered); pair_*: [B, W] integer
        (PAIR_PAD-padded), pairs models only. Returns [B] in cp/OUT_CP.
        Indices may arrive as int16 (the trainer stores them that way to
        halve RAM); they are widened here, which changes no value."""
        a_us = self.ft(idx_us.long()).sum(dim=1) + self.ft_bias
        a_th = self.ft(idx_them.long()).sum(dim=1) + self.ft_bias
        if self.pairs:
            a_us = a_us + self.pp(pair_us.long()).sum(dim=1)
            a_th = a_th + self.pp(pair_them.long()).sum(dim=1)
        x = torch.cat([a_us.clamp(0, 1), a_th.clamp(0, 1)], dim=1)
        if THREAT_DIM:
            x = torch.cat([x, threat_us_them], dim=1)
        h = self.l2(x).clamp(0, 1)
        h = self.l3(h).clamp(0, 1)
        return self.out(h).squeeze(1)

    @torch.no_grad()
    def clip_weights(self):
        self.ft.weight.clamp_(-FT_WEIGHT_CLIP, FT_WEIGHT_CLIP)
        self.ft.weight[PAD_IDX].zero_()
        self.ft_bias.clamp_(-FT_BIAS_CLIP, FT_BIAS_CLIP)
        if self.pairs:
            self.pp.weight.clamp_(-PAIR_WEIGHT_CLIP, PAIR_WEIGHT_CLIP)
            self.pp.weight[PAIR_PAD].zero_()
        l1 = QA / self.l1_grid
        self.l2.weight.clamp_(-l1, l1)
        for lin in (self.l3, self.out):
            lin.weight.clamp_(-TAIL_WEIGHT_CLIP, TAIL_WEIGHT_CLIP)
