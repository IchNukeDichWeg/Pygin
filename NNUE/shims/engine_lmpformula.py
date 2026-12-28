"""NNUE/shims/engine_lmpformula.py -- LMP_FORMULA screen arm.

SINCE v71 THIS SHIM EQUALS cengine.py: LMP_FORMULA is the shipped default.
Kept so the old commands still resolve; it measures nothing new now.

cengine defaults, with LMP_FORMULA = True. One variable.

WHAT. One late move pruning limit for depth 1 to 10: after 3 + depth^2 quiet
moves the rest are dropped, or after half of that when the node is not
improving. No floor.

    depth            1   2   3   4   5   6   7   8   9   10
    improving        4   7  12  19  28  39  52  67  84  103
    not improving    2   3   6   9  14  19  26  33  42   51

It replaces the depth 1 to 3 table (6, 10, 14) and the limits of LMP_DEEP. With
both toggles on LMP_DEEP is never read, so this arm is the same search whether
the base has LMP_DEEP on (v71) or off (v70). What the screen measures depends
on the base:

    base v70 (LMP_DEEP off)  the formula against the table alone
    base v71 (LMP_DEEP on)   tighter limits at depth 1 to 3, no floor of 14 at
                             depth 4 (9), and pruning at depth 9 and 10.
                             Depth 5 to 8 do not change.

WHY. v70 audit I-04: the table is the loosest of the engines read, which use 2
to 4 moves at depth 1 and count all moves where Pygin counts quiets. This is
the formula of Stockfish and Obsidian. Stash gained +2.99 +/- 2.44 at 8+0.08
and +4.10 +/- 3.08 at 40+0.4 from a formula of this kind. The risk is
tactical: the audit solved 257 of 311 WAC positions at 200,000 nodes with it,
against 261 with the table.

Tree size over the bench positions at depth 11: 683,814 -> 419,554 nodes. On
top of the v71 toggles (TT_CUT_BONUS, KILLER_CLEAR, LMP_DEEP): 726,943 ->
581,262, and 1,836,192 -> 1,460,816 at depth 13.

Search decisions only, so the screen is fixed-node:

    python3 match.py NNUE/shims/engine_lmpformula.py cengine.py 5000 0 --nodes 1750000 --workers 0 --seed 70 --sprt --sprt-min-pairs 1500

RESULT. Screen ACCEPT H1 on the v71 toggles: +14.1 +/- 6.2 over 3,969 games at
1.75M nodes, stopped early. CONFIRMED 27.12.2026: +10.57 +/- 3.7 over a fixed
10,000 games at 50+0.5, with a 256-wide net and the three toggles on both
sides. v71 has it together with the 384-wide net.
"""

import cengine


class Engine(cengine.Engine):
    LMP_FORMULA = True      # the one variable (default: False)
