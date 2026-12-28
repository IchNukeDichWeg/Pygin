"""NNUE/shims/engine_tmv2.py -- ClockV2: the engine allocates its own clock.

SINCE v71 this rule is in cengine.py and on by default (CLOCK_V2), with tuned
constants: 27.735 / 13.149 / 1.145 instead of 35 / 18 / 1.0 here. CONFIRMED at
+16.90 +/- 3.7 over a fixed 10,000 games at 50+0.5. Run against today's
cengine.py, this shim compares the two sets of constants, not the two rules.
The text below is from before v71.

v70 exactly (cengine defaults), with a new rule for how much of the clock one
move may use. One variable: the budget. The search and every soft-stop
fraction inside the budget stay as they are.

WHAT IT DOES. match.py computes every budget itself (lib/time_manager.py) and
gives both sides the same rule, so an edit there moves both arms and an A/B
reads zero. battle_worker.py hands the RAW clocks to any engine that defines
get_best_move_clock(board, wt, bt, wi, bi), in milliseconds. ClockV2 defines
it, so this arm owns its clock and the base arm keeps the old rule (since
28.12.2026 the base has the hook too, and CLOCK_V2 = False there is that rule). In a
fixed-node or fixed-depth match the hook is never called: the shim is then
node-identical to its base. With --sf-our-clock match.py sends the budget
alone, and this arm then runs on the old rule too. Do not pass that flag.

The rule:

    moves_to_go = max(FLOOR, HORIZON - own moves played in this game)
    budget      = clock / moves_to_go + INC_FRACTION * increment

followed by the old rule's final clamps (at most MAX_FRACTION of the clock,
a panic cap below PANIC_S, OVERHEAD_S kept back for the harness). The old
rule takes moves_to_go from the material on the board (22 in a bare ending,
40 in the opening), spends 0.80 of the increment, adds up to 30% in the
middlegame, has a term for the clock balance, and has one more low-clock
clamp: with less than 10 increments on the clock, the budget before the final
clamps is at most 0.9 of an increment plus clock / moves_to_go. ClockV2 drops
the last three.

So below 10 increments (5 s at 50+0.5, 1 s at 10+0.1) ClockV2 has less
protection than the old rule. Example, computed from both rules: a rook
ending, 4.0 s on both clocks, 0.5 s increment, 50 own moves played. The old
rule gives 610 ms (641 ms without that clamp), ClockV2 gives 722 ms. The
model below replays both rules as they are, so its numbers include this.

ClockV2 is a mixin, so an arm can put it on any engine class:

    class Engine(ClockV2, some_base.Engine): pass

EVIDENCE. The old rule leaves clock unused. 1,962 games at 50+0.5 from
24.12.2026: the median side ends the game with 18.5 s left, and the lowest
clock of any side in any game is 5.36 s. The first 3,000 of 7,729 games of a
10+0.1 screen from 22.12.2026: median 3.4 s left, lowest 0.79 s.

An allocation model replays those games under other rules. The script is not
in the repository. It keeps each move's measured share of its budget and
values time at 84 Elo per doubling, weighted by how open the position is:

    rule                    50+0.5   lowest clock   10+0.1   lowest clock
    old rule                  0.0       5.36 s        0.0       0.79 s
    old rule, budget x1.1    +4.8       3.73 s       +4.8       0.50 s
    ClockV2 (35 / 18 / 1.0) +10.0       2.32 s       +9.9       0.30 s
    HORIZON 40, FLOOR 20     +6.8       3.19 s       +6.5       0.45 s
    FLOOR 15                +12.8       1.36 s      +12.4       0.20 s
    INC_FRACTION 0.8         +7.3       4.08 s       +7.1       0.65 s

The model is a PROXY, not Elo. It only ever rewards more time (ClockV2 spends
10% more per game and reads +10), so it cannot say where to stop. Its
calibration is two points, and both are weak. SOFT_STOP_STABLE_FRAC 0.40 to
0.45 was modelled at +4 to +5 and measured +2.54 +/- 4.7 over 10,000 games.
0.40 to 0.35 was modelled at about -6, and its screen stopped at the lower
SPRT bound after 7,360 games reading -7.03. A stopped run overstates its
size. The two modelled values come from an earlier run of the model and were
not repeated for this file. Read the model as between right and 2x too high.
An honest guess for ClockV2 is +3 to +10.

JustBot's commit 651602e makes the soft time bound's share of the clock grow
with the move number. The same commit also changes its increment share and
its hard bound. Its two SPRT runs stopped at the upper bound reading +10.85
+/- 4.66 (8+0.08) and +5.15 +/- 2.87 (40+0.4), so both numbers read high.

RISK. Low clocks in long games. The harness stops a game at ply 200 and
adjudicates, so it is kind to a rule that spends early. Below 10 increments
ClockV2 spends more than the old rule (the dropped clamp, see above).

The remaining clamps give the clock a floor at these two controls: if every
move used its whole budget and none ran late, the clock would not fall below
0.79 s at 50+0.5 or 0.19 s at 10+0.1. That is 1.5 increments plus the
overhead, computed from the rule over 2,000 own moves. The model's worst case
reads the same two numbers. Without an increment there is no floor.

For every clock of 41 ms or more, the deadline plus the overhead is inside
the clock, and the budget is never past the deadline. At 40 ms or less the
rule hands out 1 ms, which is more than is left. The old rule does the same.
Checked for every whole millisecond from 1 ms to 60 s, with five increments
and seven move numbers, for HARD_MULT 1.0 and 2.5.

A move can still run past its budget. The largest overshoot in 549,686 moves
logged on a rented box is 3 ms. In three tiny matches at 1+0.01 on a laptop
under heavy load from other jobs it was 4 ms in one and 67 to 69 ms in the
other two, and this arm's clock went down to 16 ms. Check in every run: zero
losses on time in the match log.

STATUS. CONFIRMED 27.12.2026: +16.90 +/- 3.7 over a fixed 10,000 games at
50+0.5 (screen +20.7 +/- 7.7 at 10+0.1, stopped early), no loss on time. The
rule now lives in cengine.py as CLOCK_V2, and cuci.py asks the engine for its
budget at both call sites. This shim stays as the record of the screen.

Time control is the subject, so the screen is timed. The command is one line:

    python3 match.py NNUE/shims/engine_tmv2.py cengine.py 5000 0 --tc 10+0.1 --workers $(($(nproc)/2)) --seed 70 --sprt --sprt-min-pairs 1500

Second stage, one change each on top of ClockV2: engine_tmv2_nodetm135.py and
engine_tmv2_hard25.py.
"""

import cengine


class ClockV2:
    """Mixin: owns the clock in a match. Every number is a class attribute so
    an arm or an automatic tune can move it."""

    # moves_to_go = max(FLOOR, HORIZON - own moves played). The model on
    # 1,962 games at 50+0.5: 35/18 +10.0 with a lowest clock of 2.32 s;
    # 40/20 +6.8 and 3.19 s; 35/15 +12.8 and 1.36 s; 30/18 +10.7 and 2.22 s.
    # FLOOR sets the low clock, HORIZON only moves time to earlier moves.
    HORIZON = 35
    FLOOR = 18
    # Share of the increment spent each move (old rule: 0.80). Model: 0.8
    # reads +7.3 and 0.9 reads +8.7, against +10.0 at 1.0. At 1.0 a budget
    # is more than one increment until a clamp binds. The clock holds up in
    # the model because the mean move uses 0.68 of its budget (0.72 at
    # 10+0.1).
    INC_FRACTION = 1.0
    # The clamps below are the old rule's numbers (lib/time_manager.py).
    # The old rule's extra clamp below 10 increments is not here (see the
    # docstring). With the measured time use, MAX_FRACTION 0.30 and 0.50
    # read the same gain as 0.40 on both logs. MAX_FRACTION does set the
    # floor of the clock when every move uses its whole budget: 0.79 s at
    # 50+0.5 and 0.19 s at 10+0.1 with 0.40, 1.21 s and 0.27 s with 0.30,
    # 0.54 s and 0.14 s with 0.50 (computed from the rule).
    MAX_FRACTION = 0.40         # never more than this share of the clock...
    INC_CAP_FRACTION = 0.90     # ...unless that is under 0.9 of an increment
    PANIC_S = 1.5               # below this clock, in seconds:
    PANIC_FRACTION = 0.50       # at most this share of what is left
    OVERHEAD_S = 0.040          # kept back for the pipe and the harness. The
                                # largest overshoot past a budget in 549,686
                                # moves logged on a rented box is 3 ms.
    MIN_THINK_S = 0.020         # floor of a budget while the clock allows it
    # The C deadline as a multiple of the budget. 1.0 = the budget is the
    # deadline (v70). Above 1.0 an iteration that is running when the budget
    # ends may finish, up to HARD_CLOCK_FRACTION of the clock. Not part of
    # ClockV2: engine_tmv2_hard25.py is the arm that sets it.
    HARD_MULT = 1.0
    HARD_CLOCK_FRACTION = 0.40
    # match.py hands depth cap 30 to an engine it budgets itself
    # (MAX_DEPTH_CAP). The same cap here keeps the budget the one variable.
    CLOCK_MAX_DEPTH = 30

    # The soft-stop fractions the search reads, all relative to the time
    # limit it was given. _clock_search scales them when HARD_MULT > 1.
    _SOFT_FRACS = ("SOFT_STOP_STABLE_FRAC", "SOFT_STOP_UNSTABLE_FRAC",
                   "NODE_TM_MAX_FRAC", "EASY_FRAC")

    def clock_budget(self, clock_s, inc_s, own_moves):
        """(budget, hard deadline) in seconds for one move."""
        usable = clock_s - self.OVERHEAD_S
        if usable <= self.MIN_THINK_S:
            # Nearly out: spend what is left. With 40 ms or less on the
            # clock nothing is left and the search gets 1 ms. 60 ms on the
            # clock gives a 20 ms search. The old rule does the same.
            b = max(0.001, usable)
            return b, b
        moves_to_go = max(1.0, self.FLOOR, self.HORIZON - own_moves)
        b = clock_s / moves_to_go + inc_s * self.INC_FRACTION
        if clock_s < self.PANIC_S:
            b = min(b, usable * self.PANIC_FRACTION)
        cap = max(usable * self.MAX_FRACTION,
                  min(usable, inc_s * self.INC_CAP_FRACTION))
        b = max(self.MIN_THINK_S, min(b, cap, usable))
        hard = b
        if self.HARD_MULT > 1.0:
            hard = max(b, min(b * self.HARD_MULT,
                              usable * self.HARD_CLOCK_FRACTION))
        return b, hard

    def get_best_move_clock(self, board, wt, bt, wi, bi):
        """battle_worker.py calls this with the raw clocks (ms) in a timed
        match. The base arm gets get_best_move_timed with match.py's budget."""
        my_ms, inc_ms = (wt, wi) if board.turn else (bt, bi)
        # Own moves played since the game's start position. The match
        # harness sends the start FEN plus the moves, so the stack holds the
        # whole game. The model counts the same way.
        budget, hard = self.clock_budget(max(0, my_ms) / 1000.0,
                                         max(0, inc_ms) / 1000.0,
                                         len(board.move_stack) // 2)
        self.last_clock_budget = (budget, hard)     # read by the smoke test
        return self._clock_search(board, budget, hard)

    def _clock_search(self, board, budget, hard):
        soft0 = self.soft_stop_frac
        if hard <= budget or soft0 is None:
            return self.get_best_move_timed(board, budget,
                                            self.CLOCK_MAX_DEPTH)
        # A later deadline without a change to cengine.py: the search takes
        # ONE time limit, which is both the C deadline and the base of every
        # soft fraction. Hand it the deadline and shrink the fractions by
        # budget / deadline. Every soft stop then lands at the same second as
        # before, and only the hard stop moves. The C core reads the limit as
        # a deadline and nothing else.
        # Two places in cengine.py read the limit in another way. Setup time
        # over 5 ms (book, tablebase) is taken off the limit, so here off the
        # deadline: the soft stops then land later than with HARD_MULT 1, by
        # at most (1 - budget / deadline) of the setup time. The tablebase
        # gate and its timeout read the larger limit. Matches run with the
        # book and the tablebases off (the defaults of match.py and
        # cengine.py).
        k = budget / hard
        own = {n: self.__dict__[n] for n in self._SOFT_FRACS
               if n in self.__dict__}       # values set on this instance
        try:
            self.soft_stop_frac = soft0 * k
            for name in self._SOFT_FRACS:
                setattr(self, name, getattr(self, name) * k)
            return self.get_best_move_timed(board, hard, self.CLOCK_MAX_DEPTH)
        finally:
            self.soft_stop_frac = soft0
            for name in self._SOFT_FRACS:
                self.__dict__.pop(name, None)
            self.__dict__.update(own)


class Engine(ClockV2, cengine.Engine):
    pass                 # the one variable is the clock rule
