"""NNUE/shims/engine_tmv2_hard25.py -- ClockV2 plus a later hard deadline.

engine_tmv2.py exactly, with HARD_MULT = 2.5. One variable on top of ClockV2.
Second stage: run it only after ClockV2 itself is decided, and against
engine_tmv2.py, not against cengine.py.

WHAT IT DOES. In v70 one number is both the base of every soft stop and the
hard C deadline. The soft stop is tested only between iterations, so an
iteration that is running when the budget ends is cut off. Here the deadline
is min(2.5 * budget, 0.40 * (clock - overhead)) and never earlier than the
budget. Every soft stop stays at the same second, so no new iteration starts
later than before. A running one may finish.

No change to cengine.py is needed. ClockV2 hands the search the deadline as
its time limit and shrinks the soft fractions by budget / deadline. See
_clock_search in engine_tmv2.py. Its comment also names the one case where a
soft stop does move: setup time over 5 ms.

EVIDENCE. 18.4% of all moves in 1,962 games at 50+0.5 (24.12.2026) and 21.0%
in 3,000 games at 10+0.1 (22.12.2026) end on the hard limit.

Two probes were made with THIS shim against engine_tmv2.py. Both ran on a
laptop under heavy load from other jobs, on book positions, with 10 s + 0.1 s
on the clock (budget 0.386 s, deadline 0.964 s). The soft-stop seconds were
equal in both arms on every position of both probes.

    probe                        time    mean depth       other move  longest
    150 positions, paired        +1.2%   13.70 to 13.81   4 of 150    1.35 x
    40 positions, a run per arm  +6.1%   13.20 to 13.10   1 of 40     1.80 x

"Longest" is the longest search as a multiple of its budget. Paired means
both arms on every position in one process, with the order alternating. In
the paired probe the arm was deeper on 21 positions and shallower on 5. The
base arm ended on the hard limit in 17 of the 150 searches. On those 17 the
arm went from mean depth 13.29 to 14.24, ran past the budget in 10 and chose
another move in 3.

In the 40-position probe each arm had its own run. Its mean depth went DOWN,
with 10 positions one ply shallower and 6 one ply deeper. The base arm ended
on the hard limit in 6 searches, and on 5 of those 6 the arm stopped below
its budget. That probe is too noisy to show the effect.

An earlier probe used another implementation, a cengine.py patch that gave
the C core the later deadline directly, on the old clock rule: 150 game
positions at 0.5 s, +5.4% time, mean depth 12.35 to 12.51, another move in 12
of 150, longest search 2.10 times its budget. It was not rerun with this
shim.

Stockfish keeps an optimum and a maximum time, and Weiss uses max = 5 x
optimal capped at 0.8 of the clock.

RISK. Long thinks close to the end of the clock. The deadline is never past
the largest budget ClockV2 itself can hand out at that clock (0.40 of the
clock after the overhead, 0.9 of an increment, or 20 ms). So the floor of the
clock is the one ClockV2 has, 0.79 s at 50+0.5 and 0.19 s at 10+0.1, as long
as no move runs past its deadline (computed from the rule, see
engine_tmv2.py).

In the allocation model the arm gets much closer to that floor than ClockV2.
Lowest clock at 50+0.5 and at 10+0.1: 0.90 s and 0.19 s if a cut-off move
takes 1.25 times its budget (20 of 6,000 sides under 0.3 s at 10+0.1), 0.81 s
and 0.19 s if every cut-off move takes the whole deadline (1,437 of 6,000
under 0.3 s). ClockV2 alone: 2.32 s and 0.30 s, no side under 0.3 s.

Moves do run past the deadline on a loaded machine. A tiny match at 1+0.01 on a
laptop under heavy load from other jobs had 26 games, and this arm lost 1 of
them on time, at a 71 ms clock and a 20 ms deadline. In that match this arm ran
up to 64 ms late and engine_tmv2.py up to 69 ms. On a rented box the largest
overshoot in 549,686 logged moves is 3 ms. Check on the box: zero losses on
time.

Gain guess: +1 to +5, not measured. Part of any gain is the extra time alone:
the allocation model reads +4.8 for budgets 10% larger (table in
engine_tmv2.py), and the two probes show 1.2% and 6.1% more time. The gain
may be too small for one 10,000-game screen.

STATUS. PENDING: screen not run. The command is one line:

    python3 match.py NNUE/shims/engine_tmv2_hard25.py NNUE/shims/engine_tmv2.py 5000 0 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 70 --sprt --sprt-min-pairs 1500
"""

import importlib.util
import os

import cengine

# The sibling shim is loaded by path: battle_worker.py imports an engine file
# under one fixed module name and does not put this folder on sys.path.
_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine_tmv2.py")
_s = importlib.util.spec_from_file_location("engine_tmv2", _p)
_m = importlib.util.module_from_spec(_s)
_s.loader.exec_module(_m)


class Engine(_m.ClockV2, cengine.Engine):
    HARD_MULT = 2.5           # ClockV2: 1.0, the budget is the deadline
