"""
cengine.py -- Python root driver for the C search core (csearch.so).
====================================================================

A drop-in ``Engine`` for the project's battle/match harness, with the
ENTIRE per-node search loop in C (csearch.c): board, move ordering,
transposition table, pruning, quiescence and the full static eval
(bit-exact port of engine.py's ``_evaluate_static``, verified over 3M
positions). Born as phase-3 step 6 of the C-core plan; the shipped engine
since Old Engine/31.

ITS DEFAULTS ARE v72.1 (2026-12-31, frozen as Old Engine/72.1): v72 at a
higher speed, with the same net, the same settings and the same search tree
(bench 250,810). +69.7% nodes per second over v72 on an EPYC 7R32 and +21% on
an Apple M5 Pro (docs/NPS_HUNT_2027-01.md); +81.15 +/- 5.2 over v72 on 5,000
games at 10+0.1 on that EPYC. cuci.py searches every move of a game on one
thread since then, so the correction history survives between moves.
v72 (2026-12-31, frozen as Old Engine/72) was: v71 plus the
v18 net (same size as v17, trained on more positions, NNUE_TEMPO 55),
HIST_BONUS (larger history bonus), CORR_FULL 3 (correction history),
TT_KEEP_MOVE and 23 constants from two SPSA tunes, measured as one bundle:
+117.63 +/- 3.7 over v71 on a fixed 10,000 games at 50+0.5. Bench signature
250,810 (v71: 362,336).
v71 (2026-12-28) was: v70 plus the
v17 net (384 wide, NNUE_TEMPO 50), TT_CUT_BONUS, KILLER_CLEAR, LMP_FORMULA
(one late move pruning limit for depth 1 to 10), CLOCK_V2 (the engine's own
clock rule) and 14 constants from one SPSA tune, measured as one bundle:
+171.07 +/- 4.2 over v70 on a fixed 10,000 games at 50+0.5. Bench signature
362,336 (v70: 683,814).
v70 (2026-12-21) was: v69 plus
THREAT_HIST (main history split by threatened from/to squares),
TT_EVAL_EARLY (a TT miss stores its static eval at once), QS_LAZY_NNUE
(FI-106's lazy bound at the qsearch stand-pat) and CHECK_EXT_BUDGET 0 (no
check extensions), measured as one bundle: +43.38 +/- 4.0 over v69 on a
fixed 10,000 games at 50+0.5. Bench signature 683,814 (v69: 862,766).
v69 (2026-12-17) was: v68 plus
QS_NNUE on by default -- the net is qsearch's stand-pat too, so the leaves
and the pruning above them read one eval: +78.05 +/- 7.7 over v68 on a fixed
3,200 games at 50+0.5. Bench signature 862,766 (v68: 718,610).
v68 (2026-12-15) was: v67 plus four
search changes on by default -- SINGULAR_EXT (singular extensions with
multicut and negative extension), CONT_HIST (continuation history in move
ordering), LMR_CHIST (history-driven LMR) and IMPROVING (the improving flag,
fixed for the net) -- measured as one bundle: +90.45 +/- 4.2 over v67 on a
fixed 10,000 games at 50+0.5. Bench signature 718,610 (v67: 593,598).
v67 (2026-11-25) was: v66 plus the
2026-11 bug-hunt score fixes on by default (R50_CHECK_DRAW, TB_ZEROING_FIX,
PROBCUT_MATE_FIX, TT_MATE_R50) and the node-identical futility-without-make
and LMP-bounded quiet sort (+5.1 to +6.1% NPS x86): +9.17 +/- 4.1 over v66 on
a fixed 10,000 games at 50+0.5 x86. Bench signature 593,598, unchanged.
v66 (2026-11-05) was: v65 with E-05
NNUE tempo +15 (+25.62 +/- 4.2) and the 2026-11 NPS audit (huge-page TT and w1
on Linux, lazy accumulator, early TT prefetch; node-identical, +11.29% NPS x86,
+26.32 +/- 4.1), each over a fixed 10,000 games at 50+0.5 x86 against v65, plus
Chess960. Bench signature 593,598. v65 (2026-10-14) was: v64 with the v15
net (+61.91 +/- 4.3 over 9,976 games at 50+0.5 on a fixed budget, x86, so the
ledger advances on it) and the post-v64 correctness fixes (history-bonus clamp,
cuckoo h8 shift, deadline overflow, Contempt TT handling, MultiPV bestmove,
SyzygyPath re-detect), none of which moves the bench signature. v64 was: v63 plus the
four-setting bundle (LMR_DIV 170, SEE_SCALED_K 75, SOFT_STOP_STABLE_FRAC 0.45,
SOFT_STOP_STABLE_ITERS 3, +6.19 +/- 4.1 over 11,896 games at 50+0.5) and the
v14 net (+78.82 +/- 8.3 over 3,004 games at 50+0.5, measured on top of that
bundle so the two are known to work together). v63 was: v62's settings on
v61's C core, plus FI-38 depth-scaled SEE pruning of losing captures at K=50
(SEE_SCALED_K = 50). OPEN 1 accepted the core-and-window candidate over v61
(LLR +3.049 at 50+0.5); FI-38 K=50 then accepted over that at 10+0.1 and at
50+0.5 (LLR +2.946 / +2.961), both bound-stopped, so the ledger does not move
on either. Bench signature 1,123,567. The FI-38 C code means csearch.so is no
longer byte-identical to Old Engine/61's; with SEE_SCALED_K = 0 it is
node-exact to it, and the retained-TT probe reads 2,479,366 there against the
shipped v62's 3,294,864.

WHY THE CORE MOVED. v62 shipped carrying bd101fd + 7c490f0, the b05 FI-115
completion, which had ALREADY measured ACCEPT H0 (LLR -5.98, 1,500 pairs) as
its own arm against Old Engine/61. The verdict was committed (b0e5575, 15:38
on 08-31); the code was not reverted, and the release froze it four hours
later. Reverting is not a new bet, it restores a measured decision.

S10 STILL STANDS. Its A/B was engine_s10_asp vs engine_v61b_deadtag, both
Python shims over the same live csearch.so, so the b05 core sat on BOTH arms
and cancelled: +18.40 +/- 7.6 at 50+0.5 is an honest reading of the window
change relative to that core. What was never measured is v62-as-shipped
against v61-as-shipped, and that A/B is now owed at 50+0.5 -- HEAD vs
Old Engine/61 prices the window repair on a clean core.

v62 itself is v61 plus FI-21/S10 (ASPIRATION_FI21 True); v61 is v60's
nnue_v12 net plus FI-115 dead-entry TT replacement (qsearch-only scope, which
is the part that measured +15.89 and the part that stays) and FI-113's
two-cache-line TT prefetch. Bench signature 1,203,792, UNCHANGED by the
revert -- bench, CE_LADDER and REF_NODES are all structurally blind to a TT
replacement rule, which is exactly how this shipped. C-era ledger ~+354 over
v31 -- UNCHANGED, and now doubly so: v62's number is bound-stopped, and the
core it was measured on is not the core here. The running history below is APPEND-ONLY and each paragraph describes the
version it names, not the current default -- this line is the one to trust for
"what ships today", and it is the one to update on every release.

v42 = v41 + CW-01 cannot-win eval
clamp (+3.27 +/-6.8 vs Old Engine/41, a null KEPT as correctness: the
eval no longer favors sides that cannot force mate; snapshotted Old
Engine/42). v43 = v42 MINUS CB-02's deep-null verification: NV-01
measured the removal at +5.18 +/-6.8 vs Old Engine/42 (pair ratio 1.08),
converging with CB-02's own -2.88 lean -- the insurance cost ~3-5 Elo of
nodes-to-depth and is DROPPED (modern-engine practice); snapshotted Old
Engine/43; FI-04 history-LMR read +2.15 null and is DORMANT -- the
finer-quiet-signal vein is 0-for-3). v44 = v43 + FI-26a, the unconditional
TT prefetch after apply_move (node-identical, +4.9% NPS): the timed A/B
priced it at +13.31 +/-6.8 vs Old Engine/43 @10k 50+0.20 (51.91%, pair
ratio 1.25, norm +27.85) -- P-45's null INVERTED by FI-01's free child
key, the biggest single NPS win of the C era in Elo terms; snapshotted
Old Engine/44 (a staged-quiet lazy pick was tried alongside and PARKED,
bench noise). v45 = v44 + FI-25, the TT-value pruning-eval sharpener:
+13.52 +/-6.8 vs Old Engine/44 @10k 50+0.20 (51.94%, pair ratio 1.22,
norm +28.34) -- sonnet5's top new idea confirmed at full value, back to
back with v44's +13.31; snapshotted Old Engine/45. FI-18 SEE pruning of
losing captures read -1.25 null and FI-06 root-move ordering read +2.26
null (both DORMANT, mechanisms kept) vs Old Engine/45. v46 = v45 with the
TT doubled to 22 bits (96 MB): +5.94 +/-6.8 vs Old Engine/45 @10k 50+0.20
(50.85%, pair ratio 1.10, norm +12.33) -- a borderline-positive (CI just
touches zero) shipped on the monotonic-low-risk rationale, motivated by a
hashfull capture showing a single deep search fills half the 48 MB table;
snapshotted Old Engine/46. v47 = v46 with the TT at 23 bits (192 MB):
+3.16 +/-6.8 vs Old Engine/46 @10k 50+0.20 (50.46%, norm +6.54) -- the
96->192 MB increment, net-positive at full load (same monotonic-low-risk
ship); the diminishing +5.94->+3.16 CLOSES memory-scaling (no 24 probe).
v47 also carries MultiPV (UCI spin 1..5, node-exact off). Snapshotted Old
Engine/47. Since v47: the time-policy vein closed on two more nulls --
soft_stop_frac 0.60 (+1.29 +/-6.8, nineteenth campaign) and the FI-09 bundle
(SINGLE_REPLY_INSTANT + EASY_MOVE, +0.69 +/-6.8, twentieth campaign vs Old
Engine/47) -- both reverted to their v47 defaults, dormant. FI-23
history-driven quiet pruning REJECTED 2026-07-16 (twenty-first campaign vs
Old Engine/47: -5.23 +/-7.1, SPRT ACCEPT H0 stopped early at 9,243 games --
a real negative; HIST_PRUNE reverted to 0, dormant, do-not-retry; the
shallow quiet/capture-prune vein is 0-for-2 with FI-18). v48 = v47 +
FI-30, the qsearch TT-quality batch: QS_TT_SHARPEN (FI-25's bound rule at
both qsearch stand-pat sites, raw_stand split keeping the FI-03 cache
exact) + QS_KEEP_MOVE (FB-22's keep-move rule for qs_tt_store move-0
stores). CONFIRMED 2026-07-16 over the longest campaign on the books
(twenty-second, vs Old Engine/47, four pooled tranches = 21,605 games @
50+0.20): +4.73 +/-3.19 (50.68%, pair ratio 1.08, norm +9.70), pooled
GSPRT[0,4] LLR +3.475 crossing the +2.944 accept -- the C era's first
sequential-test ACCEPT, reached after a premature 10k-cap revert was
walked back and the test ran to its own stopping rule. Snapshotted Old
Engine/48. v49 = v48 + FI-29, cuckoo upcoming-repetition (CYCLE_DETECT):
the side to move can force a repetition with one reversible move -> the
node takes the contempt draw a search earlier. KEPT-ON-NULL 2026-07-17
(+0.97 +/-6.8 @10k vs Old Engine/48, GSPRT LLR -0.19) -- the sixth
correctness release of its class; CYCLE_VERIFY differential 13,272/0,
paired matetrack noise-flat. Snapshotted Old Engine/49. Twenty-fourth
campaign (2026-07-18, vs Old Engine/49): the FI-50/51/52 qsearch-TT batch
(abi 14; QS_BETA_NARROW + QS_TTM_EXEMPT + QS_CHK_D1) read a dead NULL --
-0.28 +/-6.8 @10k, pair ratio 1.00, GSPRT LLR -0.797 flat -- all three
REVERTED to False (dormant, not correctness-class; matetrack had passed
907/778 vs 900/773). Defaults reproduce v49 node-exact. FI-48 flag-aware
TT replacement (TT_KEEP_EXACT, abi 15) built 2026-07-18 and CLOSED AS A
DEAD GATE pre-A/B: instrumented engagement ~0.001% of nodes at both
levels under the production config -- the probe-side EXACT cutoff
structurally prevents the overwrites the shield guards against, and the
192MB TT does not saturate at this TC (FI-08/FI-20 context). No slot
spent. Mechanism kept at 0 = v49 node-exact. Twenty-fifth campaign
(2026-07-18, vs Old Engine/49): FI-49 fail-high tightening REJECTED --
-3.65 +/-6.8 @10k, ratio 0.94, LLR -2.403 (reject-lean; the +28% node
cost never paid, as the matetrack dip predicted) -- reverted to dormant.
v50 = v49 + FI-53/54 (KEPT-ON-NULL 2026-07-18, twenty-sixth campaign vs
Old Engine/49 on rotated seed 50: +1.60 +/-6.8 @10k, LLR +0.117 flat --
seventh+eighth correctness-class releases; TT_R50/TERM_STORE/TT_MATE_CUT
= True are the shipped defaults, abi 17; matetrack had leaned positive
905/777 vs 893/768). Snapshotted Old Engine/50. v51 = v50 + FI-56
root-move LMR (ROOT_LMR=True, abi 18) -- the search/pruning lane's opening
statement and the C era's SECOND SPRT ACCEPT: twenty-seventh campaign vs
Old Engine/50 on seed 50, 2k screen +17.56 +/-15.3 (CI excluding zero, the
strongest screen on the books) then the offset-1000 main tranche ACCEPTED
H1 at 7,343 games (+9.37 +/-8.0, LLR +2.957, stopped early); pooled
verdict 9,343 games: **+11.12 +/-5.3** (51.60%, ptnml 220/996/1988/1173/
282, pair ratio 1.20, pooled GSPRT[0,4] LLR +4.549) -- the biggest
single-feature gain since FI-25. Matetrack had passed strongly positive
(924/794 vs 896/769). Snapshotted Old Engine/51; campaigns now run vs Old
Engine/51 on SUBSET_SEED 51. v52 = v51 + FI-24(a)+(b), the null-move
refinement batch (NULL_NODOUBLE: no null-after-null via the prev12
sentinel; NULL_EVALR: R += (prune_eval-beta)/200 capped +2 -- deep nulls
only at clearly-winning nodes): CONFIRMED 2026-07-21 (thirty-first
campaign vs Old Engine/51, nodes@1.75M): pooled 12,000 games **+6.63
+/-4.5**, pooled GSPRT[0,4] LLR +4.533 ACCEPT -- the third SPRT accept,
and the first verdict confirmed on the nodes instrument. Snapshotted Old
Engine/52; campaigns now run vs Old Engine/52 on SUBSET_SEED 52. Also in
this tree: real UCI pondering (go ponder/ponderhit, host layer).
v53 = v52 + the **Texel eval retune** -- NO change in this file or in
csearch.c: 44 eval scalars refitted in engine.py, which this module pushes
into csearch.so at construction (the eval-param oracle, _load_pyengine +
csearch_set_eval below). Fitted by tuning/texel.py on 4M quiet positions from
this project's own self-play logs, labelled with the GAME RESULT.
CONFIRMED 2026-07-22 (thirty-second campaign vs Old Engine/52,
nodes@1.75M): pooled 12,000 games **+37.52 +/-6.3** (55.38%, ptnml
245/1133/2264/1802/556, pair ratio 1.71, GSPRT[0,2] LLR +9.918 ACCEPT) --
the fourth SPRT accept, 2.8x the bound, and by a wide margin the largest
single gain in the C era (previous best +11.12). The eval lane's first
win, opened right after the search lane was declared exhausted. Full
detail in engine.py's version history. v54 = v53 + the **PST retune**
(tuning/texel.py --pst): the 736 piece-square entries fitted for the first time,
735 values moved, again NO change in this file. CONFIRMED 2026-07-23 vs Old
Engine/53 (nodes@1.75M): **+31.20 ±5.6 over 11,668 games** (54.48%, ptnml
312/1142/2185/1579/616, GSPRT[0,2] LLR +7.806 ACCEPT) -- the second-largest
release, both split halves positive. Snapshotted Old Engine/54; campaigns
now run vs Old Engine/54 on SUBSET_SEED 54.
v55 = v54 + **two node-identical SPEED changes** -- the first release in the
C era that buys no new moves at all, only more of them per second. FI-11
pin-aware legality (one pinned mask per node makes legality free for unpinned
ordinary movers out of check; king/ep/in-check keep the full scan) and FI-42
the (mg,eg,phase) accumulator on Board (apply_move maintains the tapered
material+PST sum on the squares FI-01's Zobrist update already touches, so
eval_white's 12 ctz loops over 32 pieces are gone). Both are bit-identical --
**bench signature 1,461,732 UNCHANGED**, ladder node-exact, perft --deep
1.49B clean, and a 117M-node accumulator differential -- so NO A/B slot was
spent and the ledger's Elo total is untouched. NPS, on the FI-84 instrument
with its new --repeat control: **+8.3% on x86** (Gold 6330, 48/48 rounds,
between-run spread 0.05) and **+13.5% on arm64**. FI-42 is ~+8 points of that
on BOTH machines; FI-11 is +5% on arm64 and a wash on x86, which is the
release's other lesson -- deleting work travels across architectures,
reorganising branches does not. CONFIRMED 2026-07-25 vs Old Engine/54 (TIMED 50+0.20 on
an Intel Gold 6330, 108 workers): **+9.66 +/-8.2 over 6,874 games** (51.39%,
ptnml 133/783/1460/866/188, pair ratio 1.15, normalized +14.98 (FB-54 scale; quoted as +21.18 pre-fix), GSPRT[0,4]
LLR +2.946 > +2.944 ACCEPT, stopped early) -- the C era's sixth SPRT accept.
TIMED on purpose: the --nodes instrument reads exactly zero for a
node-identical change (both sides search the same tree, and its NPS
calibration would cancel the speed being tested). THE CALIBRATION THIS BOUGHT:
+8.34% NPS -> +9.66 Elo = **~1.16 Elo per 1% NPS**, the LOW end of the
historical 1-2.7 band (v39 ~1, v44 ~2.7) -- so future bench items are worth
about a point per percent, which prices FI-83 (0-3%) at 0-3.5 Elo and makes
the NPS lane a minor one from here. Snapshotted Old Engine/55; campaigns now
run vs Old Engine/55 on SUBSET_SEED 55.
v56 = v55 + **FI-107 ProbCut** -- the fail-high half of forward pruning, which
this engine simply did not have. At a non-PV node past depth 5 a qsearch
filters each capture at beta + 200 and a real depth-4-reduced negamax CONFIRMS
before anything is cut; a deeper TT bound vetoes the probe. Nothing is ever
pruned on a static score, which is what sank FI-18 (-1.25) and FI-23 (-5.23) --
the two-stage verify is a different mechanism, not a wider-margin retry.
**Bench signature 1,461,732 -> 1,145,629 (-21.6%)** at a 2.4% NPS cost.
CONFIRMED 2026-07-30: **+4.11 +/-4.2 over 21,806 games** on --nodes 1.75M
(50.59%, ptnml 530/2606/4452/2706/609, GSPRT[0,4] LLR +2.971 ACCEPT), then the
pre-registered TIMED cross-check owed since FI-24: **+11.44 +/-6.9 over 5,940
games** at 50+0.20 vs Old Engine/55 (LLR +2.953 ACCEPT, nElo +17.07). The
timed figure is what the ledger banks (+294 -> +305), and the gap between the
two is the release's real lesson: **--nodes UNDER-CREDITS a node-saving
change**, because its NPS calibration charges the change for its own overhead
up front while a clock lets the saving become depth. Two more lessons banked:
the +15 screen gate is TRIAGE not a ship threshold (this read +2.90 on a 2k
screen and was wrongly closed as null), and match.py scores its pentanomial
from ENGINE 1 so the CANDIDATE GOES IN SLOT 1. Snapshotted Old Engine/56;
campaigns now run vs Old Engine/56 on SUBSET_SEED 56. Armed candidate: none
pinned. NNUE (FI-15 + FI-106) is CONFIRMED at +33.83 on a clock but is NOT
armed and NOT in this release -- it ships separately.
v57 = v56 + HOST-LAYER work only, and **the last pure-HCE release**: from here
the engine becomes an HCE/NNUE hybrid. NODE-IDENTICAL to v56 -- bench
signature 1,145,629 unchanged, ladder node-exact, every search toggle at its
v56 value -- so NO A/B slot was spent and the ledger stays at +305. What it
carries: the ponderhit soft-stop (a prediction hit used to spend the FULL
fresh budget re-confirming an already-stable move -- the documented v1
deviation from when ponder shipped; it now applies the same P-35/U-06
fractions the ID loop uses, measured 1.666s -> 0.686s, a ratio of 0.412
against the designed 0.40); the SoftStop/SoftStopStable/SoftStopUnstable/
SoftStopStableIters UCI options, which make the time-policy neighbourhood
sweepable with no rebuild; and a latent bug where cuci restored a HARDCODED
0.55 soft-stop fraction over whatever cengine.py had set -- harmless today
because the two agree, but it meant any future soft-stop tuning would work
under match.py and be silently discarded under UCI, i.e. in every real game.
Also dormant-but-present: FI-109 correction history (closed pre-screen).
FI-15 NNUE Phases 1-5
BUILT-DORMANT 2026-07-18 (abi 19): the full NN-eval infrastructure --
KA8T king-bucketed features + T16 threats, quantized int16/int8 net,
F49-31 accumulator stack, hybrid nn_eval-in-negamax/HCE-in-qsearch with
the F49-B02 depth-gated FI-03 cache -- behind USE_NNUE (default False =
v50+armed-defaults BYTE-EXACT; every gate in NNUE/README.md passed:
forward 100k/0 mismatches, increment 1.02M/0, NPS -37.8% with the toy
net on). Waits on Phases 6-8: real 50M dataset, bootstrap, screens.

v58 = v57 + **the NNUE net armed** -- the first HCE/NNUE hybrid release, and
the first net that pays. USE_NNUE flips True on nnue_v4_6f910e35bb1e.nnue:
GSPRT[0,4] ACCEPT H1 at 1,702 pairs, **+19.11 +/- 7.8 Elo** vs v57 on a clock
50s+0.20 (x86), ptnml 71/358/691/477/105, LLR +2.950 stopped early. Ledger
+305 -> +324. Bench signature 1,145,629 -> **1,074,820** and NPS drops ~30%
to the SIMD tail, which is the price the +19 is measured NET of.

The lesson is that the net was never the problem -- the TRAINING was. v3 read
+0.52 +/- 6.8 on this same instrument, i.e. nothing, and v4 changed neither
the dataset nor a single dimension: a cosine LR schedule in place of a flat
one took held-out val 0.074417 -> 0.066663, and that alone is the +19. Same
dims means same NPS, so none of it is speed. The 40-epoch run also settled
the next question by accident: val plateaued at epoch 4 while train fell
another 22%, so the net is DATA-limited, not epoch-limited, and more epochs
on this dataset are dead money. Labels are still 5,000-node searches while
the engine plays at 1.75M (FI-98 priced that at -0.580%), which is the
standing ceiling and the reason label DEPTH, not volume, is the next lever.

TWO CORRECTIONS TO THIS ENTRY, both found 2026-08-09.

(1) The +19.11 was NOT measured on this configuration. The candidate was
engine_nnue_v4.py, which sets LAZY_NNUE = True; this release ships
LAZY_NNUE = False. The number therefore prices NNUE WITH lazy evaluation
while the binary runs NNUE WITHOUT it. The gap is unmeasured: FI-106 has
never been isolated on either architecture, since its recorded +19.30 /
+5.91 come from engine_nnue_lazy.py against pre-NNUE HCE baselines and so
price the whole package. Re-measuring cengine.py (lazy off, as shipped)
against Old Engine/57 is the missing experiment.

(2) "val plateaued at epoch 4 ... the net is DATA-limited, not
epoch-limited" is wrong. The epoch sweep closed the other way: 8 is the
minimum, not a plateau at 4 (6 = 0.063989, 8 = 0.063676, 12 = 0.063858,
16 = 0.064264, 40 = 0.066663), so this net was trained for five times
longer than it should have been. The v5 net then took val down a further
4.5% and measured null, which is where "val is a weak predictor near the
floor" comes from. The label-DEPTH conclusion survives; the reasoning
that reached it did not.

PAID 2026-08-14: the arm64 confirmation. v59 as shipped vs Old Engine/57
on the Mac: GSPRT[0,4] LLR +2.955 ACCEPT at 671 pooled pairs, ~+46 pooled
(bound-stopped, biased), ptnml 11/97/306/219/38. The v3-era pattern held:
arm64 reads far above x86 for this net family (x86 read +26 bound-stopped
for the same comparison). Two instruments, never pooled, same verdict.

v59 = v58 + **FI-106 lazy NNUE eval armed** (LAZY_NNUE True): skip the net
where a cheap bound already decides the node. The FIRST release measured as
exactly the config that ships -- the candidate (engine_nnue_v4.py) was
byte-equivalent to this file plus the flip, vs Old Engine/58 on the
corrected (post-45dd989) harness: GSPRT[0,4] **ACCEPT** at 2,264 pooled
pairs, LLR +2.950, TIMED 50+0.5 x86, ptnml 69/509/975/595/116, pooled
51.99% -> **+13.84 +/- 6.4** (stopped early: magnitude bound-biased; the
verdict is the result). W/D/L 1,292/2,138/1,107 over 4,537 games. Ledger
+324 -> ~+338. Bench signature 1,074,820 -> **1,214,534** (+13% nodes for
+2.2% NPS on the d11 bench; on the clock the trade pays -- fewer net calls
per node buys more nodes than the extra tree costs). The v58-era package
readings (+19.30 arm64 / +5.91 x86, NNUE+lazy vs HCE) are superseded by
this isolated number.

v60 = v59 + **the net retrained on REAL GAMES** (nnue_v12): the search is
byte-identical to v59 and only NNUE_FILE moves. Every net before this learned
from self-play positions generated for the purpose; v12 learned from
24,825,823 positions harvested out of this project's own A/B match logs,
labelled by the search those games actually ran (depth 12-16) instead of a
5,000-node budget, every contributing side predating FI-29 so the cycle bound
cannot draw-flatten a label through path history the features cannot see.
Trained at LAMBDA 1.0 -- search scores ONLY, game result discarded -- which is
a correctness requirement rather than a tuning choice: those logs predate the
phantom-repetition fix and replay showed 1,479/1,479 and 2,215/2,215 of their
repetition draws were phantom, the game having ended a ply before the position
repeated. The cp column is sound, the result column is not.

vs Old Engine/59 (which ships nnue_v4), TIMED 50+0.50 on x86, SUBSET_SEED 59:
GSPRT[0,4] LLR **+2.957 ACCEPT H1** at 793 pairs, ptnml 27/137/301/272/56,
ratio 2.00, 56.09% over 1,594 games -> +42.50 +/- 17.3 (STOPPED EARLY, so the
magnitude is taken at a favourable fluctuation and the ledger is NOT advanced
on it). Bench 1,214,534 -> 1,140,099.

THREE THINGS THIS RELEASE DOES NOT KNOW. It was not measured to be the best
net available: against v10 it drew, +3.75 +/- 6.8 over a FULL 10,000 games,
LLR +1.235, and v12 ships as the point-estimate leader of two nets that could
not be separated. The attribution behind it is unsettled -- v10 shares v4's
corpus, recipe, dimensions AND default seed and still beat the baseline that
carries v4's net, and two runs of one recipe landing ~40 Elo apart is wide
enough to explain any single-net verdict here, this one included. And it does
not know endgame theory: tuning/eval_bench.py against Stockfish at depth 16
puts 39.6% of positions >10pp apart in win probability, with rook+bishop vs
rook and rook+knight vs rook -- textbook draws -- scored at +400 to +475.

v61 = v60 + **FI-115 dead-entry TT replacement** (TT_DEADTAG True), the owner's idea:
material is irreversible, so a TT entry whose stored piece count EXCEEDS the
current root's describes a position that can never recur -- garbage with
certainty, not a guess. It is evicted first, and a still-reachable old entry is
depth-protected instead of clobbered on age alone. The piece count rides in 6
spare bits of d2 and is stamped either way, so with the toggle off the store
path is byte-identical to v60. Nothing is ever swept; this is purely a better
victim choice, checked at store time.

v62 = v61 + **FI-21/S10 aspiration repair** (ASPIRATION_FI21 True): the root
window was opened flat at 30cp regardless of position and widened 2x per fail,
and a fail-low left beta where it was, which let a position oscillate low/high
and pay the whole ladder out to the 1920 fallback. Three riders replace that as
ONE policy -- they are not separable toggles: the opening delta scales with the
previous score (14 + prev^2/16384), a fail-low pulls beta to the midpoint
before alpha drops (Stockfish's order), and growth is 1.5x. Driver-only; the C
core is untouched and the CB-02/FB-23 provisional-move machinery is preserved
verbatim.

Confirmed at BOTH time controls against v61 with the same v12 net on both arms,
so the window policy is the only variable. Screen 10+0.1: ACCEPT H1, LLR +2.969
over 6,687 games (51.58%, ptnml 169/769/1341/802/256, ratio 1.13, nElo +15.42).
Shipping instrument 50+0.5: **+18.40 +/- 7.6** over 3,439 games (52.65%, ptnml
62/361/735/450/109, nElo +28.25), SPRT[0,4] LLR +2.959 -> ACCEPT H1, STOPPED
EARLY. Both runs crossed a bound, so both magnitudes carry the stopping bias
that turned FI-115's +33.83 into +19.11 at a fixed budget; a fixed-budget
50+0.5 re-run is owed before this number is treated as settled. The ledger therefore
STAYS at ~+354, per the v60 precedent.

It was the ONLY survivor of the 2026-08-31 campaign: eleven candidates, six
rejections (correction history -8.18, falling-eval time, all three v13 corpus
nets, and the FI-115 completion at -43.36), four nulls that never left the
middle (cutnode LMR, history-fed LMR, ProbCut 130, lazy margin 300), and one
skipped for want of an accepted P3.

vs engine_nnue_v12 with 192 MiB on BOTH sides -- the shipped table size -- TIMED
50+0.5 on x86, SUBSET_SEED 59, same v12 net both arms so the victim rule is the
only variable: **+15.89 +/- 4.2** over a FIXED 10,000-game budget (52.29%,
2,826W/4,805D/2,369L, ptnml 146/1044/2226/1375/209, ratio 1.33, nElo +25.77,
worker chi2 22.7/47 p=0.999). NO SPRT: nothing stopped early, so the magnitude
carries no stopping bias and is quotable as it stands. Post-hoc GSPRT[0,4] on
the same pentanomial reads LLR +7.771 against bounds +/-2.944. Ledger
~+338 -> **~+354**. Second-largest NNUE-era gain after v58's +19.11.

THE TABLE SIZE IS PART OF THE RESULT. The 10+0.1 screen that first accepted
this ran 24 MiB on both sides, chosen to MAXIMISE replacement pressure, and a
verdict from the regime built to favour a change does not transfer. 192 MiB at
10+0.1 would not have worked either -- the FI-116 ramp work measured a 192 MiB
table reaching only a ~22-bit working set by ply 40 at 0.15s/move, so nothing
is evicted and a victim rule has nothing to improve. It took the shipped size
AND a clock long enough to saturate it (hashfull 833 permille by ply 8 at
1.4s/move, full from ply 16) for the effect to be measurable at all.

Bench signature UNCHANGED at 1,140,099, and that is expected rather than
suspicious: bench searches from a cold TT, so the table never fills, nothing is
evicted, and the replacement rule has nothing to choose between. The bench and
the d14 ladder are both blind to this change by construction. Also carried in
v61: FI-113 (TT prefetch covering both cache lines of the 24-byte entry,
+4.9% -> +1.09% NPS re-bench, node-identical, adopted without a slot).

REJECTED alongside it, recorded so it is not re-minted: FI-116 growing TT
(start at 24 MiB, widen the active window at 75% full) measured **-2.88 +/- 4.4**
at 10+0.1 over a full 10,000 games, GSPRT[0,4] ACCEPT H0 pooled at 6,725 pairs.
The no-rehash variant drops every entry wanting the newly-exposed bit, and at
10+0.1 the window widens TWICE mid-game -- it throws away half the live table
while the game is still being decided. The copy-on-grow version is untested.

v63 = v62's settings on v61's C core + **FI-38 depth-scaled SEE pruning of
losing captures** (SEE_SCALED_K = 50): a capture that loses material by SEE, at
depth <= 6, off the PV, not in or giving check, is skipped when see < -50 *
depth. The b05 FI-115 completion v62 shipped by mistake is reverted, so the
core is v61's plus the FI-38 setter.

Measured in two steps, both against a clean core. OPEN 1, HEAD (v62 settings,
v61 core) vs Old Engine/61 at 50+0.5: ACCEPT H1, LLR +3.049 at 3,006 games,
+20.95 +/- 7.9 (ptnml 49/309/620/453/69, nElo +33.53). FI-38 K=50 over that:
10+0.1 ACCEPT H1, LLR +2.946 at 7,813 games (+9.34 +/- 5.3), then 50+0.5 ACCEPT
H1, LLR +2.961 at 6,802 games over two tranches (+9.50 +/- 6.0, ptnml
121/759/1491/860/165, nElo +15.19). K=25 read +6.15 at the 10k cap (called
accept by the near-bound rule); K=75 and K=100 were NULL at the full budget
(+2.74 / +0.63), so 50 is the setting. Every verdict here stopped at a bound, so
none of the magnitudes is a ledger number and the ledger STAYS at ~+354; a
fixed-budget 50+0.5 run of v63 vs Old Engine/61 is owed for the size.

Rejected on the way, recorded so they are not re-minted: the FI-38 QUIETS half
(see_quiet, K2=24 and K2=50, both ACCEPT H0 on top of K=50) and E-04
material-scaled net output (fixed-node, -10.64 +/- 6.3). Bench signature
1,203,792 -> 1,123,567.

Python keeps only what needs game/host state -- exactly the phase-3 plan:
  * the iterative-deepening loop with v30's aspiration windows,
  * v30's P-35/U-06 soft-stop time management (stability-scaled),
  * v30's partial-iteration rule (an aborted depth's result is used iff at
    least the first root move finished),
  * the opening-book probe (delegated to an embedded engine.Engine, which is
    also the single source of truth for every eval table/parameter synced
    into the C core at construction),
  * TT retention policy (the fixed-size C TT PERSISTS across game moves --
    P-14, CONFIRMED +23.52 into v33; TT_KEEP_WARM=False restores v30's
    wipe-after-irreversible-move rule, which only ever existed for the
    Python engine's unbounded dict TT) and the game-history keys for
    repetition detection.

API (battle_worker.py contract):
    Engine().get_best_move(board, depth)                     -> Move | None
    Engine().get_best_move_timed(board, seconds, max_depth)  -> Move | None
    attributes: nodes_searched / last_score (White POV) / last_depth /
    last_pv, constants MATE_SCORE / MATE_THRESHOLD, settable use_book /
    pv_uci.

Search-feature ledger -- each entry names its csearch.c setter and the
baseline its non-default setting restores node-exactly (the ladder pin).
Eval-side toggles (USE_KING_SHELTER / USE_OUTPOST / USE_SIMPLIFY) live on
the class attrs below with their own verdicts.

ON by default (A/B-confirmed, or free by construction):
  * FI-38 depth-scaled SEE pruning, CAPTURES half (set_see_scaled; K cp
    per ply, prune a SEE-losing capture at depth <= 6 when see < -K*depth;
    0 = the pre-FI-38 tree, node-exact). CONFIRMED 2026-09-11, default K=50:
    10+0.1 screen vs HEAD ACCEPT H1 (LLR +2.946, 7,813 games); 50+0.5 confirm
    vs HEAD ACCEPT H1 (LLR +2.961, 6,802 games over two tranches, +9.50 +/-
    6.0, bound-stopped). K=25 ended undecided at 10k (+6.15 +/- 4.8). Mac
    oracles K=0 -> K=50: kiwipete d12 670,778 -> 675,783, bench 1,203,792 ->
    1,123,567, retained-TT 2,479,366 -> 2,840,988; CE_LADDER re-pinned.
  * P-01 check extensions (set_check_ext; +6.81 +/-6.8 vs v33 ->
    snapshotted Old Engine/34; OFF = v33 node-exact). P-47 made the
    per-line budget runtime-settable (set_check_ext_budget; 5 = v36
    node-exact); raise-to-8 REJECTED 2026-07-10 (-4.59 +/-6.8 @10k
    50+0.20) -- the extensions vein is thin (P-01 +6.8, P-43 +3.5
    marginal, P-47 -4.6), do not re-try at this TC.
  * P-22 noisy-only qsearch generation (set_qgen; NODE-IDENTICAL by
    construction -- same noisy subset, same order, stalemate semantics
    preserved, verified over 8 FENs x 2 depths -- so it needs no ladder
    pin; +32% NPS mixed bench / +55% startpos. Timed Elo measured
    2026-07-10 as the P-22+P-44 bundle vs v34: ~+71.8 +/-8.5 @7k -- the
    NPS converts at the classic ~2-3 Elo/1%).
  * P-44 qsearch TT probe/store (set_qs_tt; isolation A/B vs the P-22 base
    +8.06 +/-6.8 @10k, CI clear of zero -> CONFIRMED into v35, snapshotted
    Old Engine/35; OFF = v34 node-exact): the node-majority qsearch probes
    the warm TT before movegen/eval and stores depth-0 entries that never
    displace negamax entries -- the persistent warm table across a game
    delivered what the flat cold-ladder time-to-depth bench could not show.
  * P-46 lazy qsearch generation (set_qs_lazy; node-identical, ~+1-3% NPS):
    eval + stand-pat run BEFORE movegen, so stand-pat exits never pay for
    generation.
  * P-23 staged move ordering (set_staged; +24.67 +/-6.8 @10k vs v35 ->
    CONFIRMED into v36, snapshotted Old Engine/36; set_staged(0) = v35
    node-exact): TT-move/captures/killers/counter/quiets/bad-captures
    generated lazily per stage -- ~+10-20% NPS AND a deliberate tree
    change (later stages score quiets with FRESHER history than v35's
    node-entry snapshot); stream equality under identical state proven by
    verify mode over ~1M nodes.
  * PV-01 triangular PV (cs_get_pv; NODE-EXACT, pure bookkeeping): the PV
    is collected during the search instead of TT-walked afterwards;
    _extract_pv emits the exact prefix in full, splicing the old TT walk
    only past any truncation. Necessary but NOT sufficient alone: with the
    warm TT, PV nodes hit exact entries almost immediately (check
    extensions inflate stored depths along mate lines), so the exact
    prefix was often 1 move and matetrack Bad-PVs stayed ~60%.
  * FI-02/FI-03 NPS batch (2026-07-11, NODE-IDENTICAL -- ladder passes
    bit-exactly, eval-cache differential clean over 15.9M nodes): mover PT
    read from the move word in apply_move (was a 5-branch bitboard probe);
    ordering's SEE verdict tagged into move-word bits 22-23 and reused by
    qsearch's losing-capture skip (every consumer masks to 15 bits);
    lazy pick_next ordering on the non-staged paths (stable shift-to-front,
    emission order == the full sort's; most nodes cut by move 3 and never
    sort the tail); static eval cached in the TT entry's spare 16 bits
    (deterministic per position => EXACT, reused on TT hits in negamax AND
    qsearch stand-pat -- the eval call is the most expensive per-node op).
    Paired alternating bench vs v38: +3.94% median, 9/9 pairs positive.
    Confirmed into v39 as the Phase-2 batch with FI-01 (+8.86 +/-6.8 vs Old
    Engine/38). (-flto was probed and read null on Apple Silicon, not adopted.)
  * FI-01 incremental Zobrist (2026-07-11, Phase-2 train part 2): the
    position key lives ON the Board and is XOR-maintained through
    apply_move/make_null (splitmix64 randoms, fixed seed) instead of the
    old 9-MIX full-state hash recomputed at every node; make_board computes
    it once per Python entry (key_from_scratch = the oracle). EP-01's FIDE
    filter became an O(1) fixup in board_key (phantom ep XORed back out),
    so set_ep_filter stays a runtime toggle at zero steady-state cost.
    ZKEY differential clean over 52.4M nodes (castling/ep/promo trees);
    d1-5 ladder bit-exact vs v38, deeper counts drift (different key
    values -> different TT index-collision patterns -- NOT a logic change);
    matetrack 896/767, zero Bad PVs. Paired bench: full Phase-2 train
    +8.92% NPS median vs v38, 9/9 pairs positive (Zobrist's own share
    ~+4.8% on top of part 1's +3.94%). A/B vs Old Engine/38: +8.86 +/-6.8
    @10k 50+0.20 (pair ratio 1.15, norm +18.89) -- CONFIRMED into v39.
  * PV-02 exact PV (set_pv_exact; CONFIRMED into v37 2026-07-10,
    snapshotted Old Engine/37; set_pv_exact(0) = v36's search): skip TT
    cutoffs/narrowing at PV nodes so the collected PV is complete
    end-to-end -- the same matetrack FEN goes 1-move -> full 13-ply mate
    PV, Bad-PVs -> zero. Tree-changing (d12 ~-23% nodes) yet the A/B was a
    clean null (+0.17 +/-6.8 @10k 50+0.20, pair ratio 1.02): for a
    correctness feature, a null means FREE.

  * CB-01 correctness batch (set_score_hygiene; CONFIRMED into v38
    2026-07-10, snapshotted Old Engine/38; set_score_hygiene(0) = v37
    node-exact): seven sub-resolution "score draws as draws, keep proven
    bounds" fixes -- Texel-consistent delta-pruning values, qsearch
    in-check repetition + insufficient-material detection (both draws
    decided BEFORE the qsearch TT probe, repetition sees qsearch plies via
    g_path logging), null-move fail-soft return + TT LOWER store (unproven
    mates clamped to beta), qsearch TT lower-bound alpha narrowing,
    mate-distance pruning (NON-PV nodes only: at a PV node the fastest-mate
    score lands exactly on the clamped beta and starves PV-01's in-window
    store -- matetrack caught it, 470 Bad PVs), deep-qsearch killers read
    slot 63 not the root's. A/B vs v37: +1.36 +/-6.8 @10k 50+0.20 (pair
    ratio 1.02) -- a clean null KEPT as correctness (PV-02 precedent);
    matetrack @0.5s 692/600 -> 868/751, ZERO Bad PVs (MDP ~+25% found).
  * EP-01 FIDE-exact ep hashing (set_ep_filter / EP_FILTER class attr;
    CONFIRMED into v40 2026-07-11, snapshotted Old Engine/40;
    EP_FILTER=False = v39 node-exact): the position key counts an
    en-passant square only when a legal ep capture actually exists
    (= python-chess's _transposition_key), so repetition detection agrees
    with the FIDE arbiter -- a phantom ep after a double push no longer
    splits one FIDE-identical position across two keys, missing
    repetitions in either direction. Since FI-01 it is an O(1) fixup in
    board_key that only runs when an ep square is set: near-zero cost,
    and merging the phantom-ep TT entries even saves nodes (d12 ladder
    713,014 -> 562,363). A/B vs Old Engine/39: +4.31 +/-6.8 @10k 50+0.20
    (50.62%, ptnml 227/1203/2064/1231/275, pair ratio 1.05, norm +9.14)
    -- a null KEPT as correctness (PV-02/CB-01 precedent).
  * CB-02 correctness batch #4 (set_cb2 + the CB2 driver logic; CONFIRMED
    into v41 2026-07-11, snapshotted Old Engine/41; CB2=False = v40
    node-exact): null-move TT store obeys the replacement policy (deeper
    entries and their moves survive), qsearch 50-move rule, verified deep
    null cutoffs (depth >= 10, g_no_null suppresses nulls in the
    verification subtree), root fail-high adoption/promotion across
    aspiration calls. A/B vs Old Engine/40: -2.88 +/-6.8 @10k 50+0.20
    (49.59%, ptnml 287/1198/2086/1169/260, pair ratio 0.96, norm -6.04)
    -- a null KEPT as correctness, the fourth of its class.
  * CW-01 cannot-win eval clamp (set_cantwin / CANTWIN class attr,
    mirrored into the embedded engine's use_cantwin; CONFIRMED into v42
    2026-07-11, snapshotted Old Engine/42; CANTWIN=False = v41 eval
    exactly): the eval clamps to 0 when the favored side has no pawns, no
    rooks/queens, and at most a lone minor (or two knights) -- it cannot
    force mate, so the true upper bound is a draw. A/B vs Old Engine/41:
    +3.27 +/-6.8 @10k 50+0.20 (50.47%, ptnml 257/1115/2159/1215/254, pair
    ratio 1.07, norm +6.98) -- a null KEPT as correctness, the fifth of
    its class.
  * FI-26a TT prefetch (unconditional TT_PREFETCH(c.key) after apply_move
    at the three child-recursion sites; CONFIRMED into v44 2026-07-12,
    snapshotted Old Engine/44; node-identical, no toggle -- deleting the
    macro line restores v43): FI-01's incremental child key made the
    prefetch address free, inverting P-45's original null. +4.9% NPS
    (median, 3/3 warmup-discarded pairs); A/B vs Old Engine/43: +13.31
    +/-6.8 @10k 50+0.20 (51.91%, ptnml 250/1050/2073/1321/306, pair ratio
    1.25, norm +27.85) -- the biggest single NPS win of the C era.
  * FI-25 TT-value pruning-eval sharpener (set_tt_eval_sharpen /
    TT_EVAL_SHARPEN class attr; CONFIRMED into v45 2026-07-12, snapshotted
    Old Engine/45; False = v44 node-exact): the TT hit's SEARCH value
    replaces the raw static eval in RFP / null-move / frontier futility
    whenever its bound provably improves the estimate (LOWER above / UPPER
    below / EXACT always; non-mate values, any entry depth); static_eval
    stays RAW for the FI-03 cache and the P-04 stack. A/B vs Old
    Engine/44: +13.52 +/-6.8 @10k 50+0.20 (51.94%, ptnml
    225/1100/2056/1299/320, pair ratio 1.22, norm +28.34).

DORMANT (default OFF, mechanism kept for longer-TC re-tests):
  * FI-38 depth-scaled SEE pruning, QUIETS half (set_see_quiet; K2 cp,
    threshold -K2 * depth^2 at depth <= 4, 0 = node-exact). REJECTED
    2026-09-11 at both settings on top of the K=50 captures default, 10+0.1:
    K2=24 ACCEPT H0 (LLR -2.966, -19.32 +/- 8.5), K2=50 ACCEPT H0 (LLR
    -2.951, -15.89 +/- 7.8), both bound-stopped. Pruning quiets costs strength
    here; do not retry at this TC. Built on a NEW see_quiet (eval_c.c): see()
    returns 0 for any non-capture, so the audit's spec built on see() could
    never have fired. Engagement pin kept (kiwipete d12 712,510 at K2=24).
  * E-04 material-scaled NNUE output (set_nn_matscale; the net's value x
    (96 + phase) / 120, 0.8 in a bare endgame; False = node-exact). REJECTED
    2026-09-11: fixed-node 1.75M screen against the K=50 tree, ACCEPT H0,
    LLR -2.955 over 4,932 games (-10.64 +/- 6.3, bound-stopped). Mac, off ->
    on: kiwipete d12 670,778 -> 756,334, startpos 551,685 -> 294,830, bench
    1,203,792 -> 1,367,701, retained-TT 2,479,366 -> 2,050,728, identical to the
    audit's scratch build. Closes only the HCE-leaf variant: it does not
    transfer if E-07 ever puts the net at the qsearch leaves.
  * E-05 NNUE tempo (set_nn_tempo; NNUE_TEMPO cp added to the net's stm-POV
    value; 0 = v65 node-exact). CONFIRMED at +15, the default since v66:
    +25.62 +/-4.2 over a fixed 10,000 games @50+0.5 vs v65 (x86 EPYC, 48
    workers), after the 10+0.1 screen ACCEPTed H1. v15's export carries a +29 cp stm offset (l2.weight
    rounding) worth ~55 Elo, so the net path's missing tempo term was real.
  * P-43 single-reply / forced-move extension (set_single_reply; +3.5
    +/-4.8 over 20k pooled games vs v34 -- positive-leaning on every
    signal but sub-significant, kept-marginal by user call; OFF = v34
    node-exact).
  * P-04 "improving" heuristic (set_improving; +0.38 +/-6.8 @10k vs v34 --
    a dead null despite -56% nodes and +1 ply: at this TC the deeper tree
    saw nothing new. v30's recipe: eval stack vs ply-2 feeding RFP depth /
    frontier-futility margin / LMR+1; OFF = v34 node-exact). Graduated to
    ON-by-default in v68 after the net-era fix (13.12.2026): confirmed inside
    the combined v68 run, +90.45 +/- 4.2 vs v67.
  * Q-01 continuation history (set_cont_hist; -0.87 +/-6.8 @10k 50+0.20 vs
    v36, 2026-07-10 -- a dead NULL: the 1-ply/2-ply continuation scores
    (v30's #1.6, piece-to keyed int16 tables) bought nothing at this depth
    and their ~1.6MB of tables cost cache; OFF = v36 node-exact). Deleted
    27.07.2026; re-added 08.12.2026 in the coloured one-table form as
    CONT_HIST, which PASSED its screen on the NNUE core (SPRT ACCEPT H1,
    09.12.2026). Confirmed with LMR_CHIST (+6.95 +/- 4.1, 15.12.2026) and
    ON-by-default since v68.
  * (EP-01 graduated from this list to ON-by-default: CONFIRMED into v40,
    see the ledger above.)
  * FI-08 qsearch depth-0 eviction guard (set_qs_evict_max; +0.14 +/-6.8
    @10k vs Old Engine/40 -- dead null, not correctness, so unlike
    PV-02/CB-01/EP-01 it reverted: -1 = off = v40 rule, mechanism kept).
  * (CW-01 graduated from this list to ON-by-default: CONFIRMED into
    v42, see the ledger above.)

Deliberate deviations from v30 (documented, revisit if an A/B says so):
  * no root random tiebreak (deterministic best move),
  * no razoring (dormant or absent in v30 at match depths anyway); singular
    extensions are ON since v68 (SINGULAR_EXT),
  * repetition detection covers negamax nodes; quiescence only its
    in-check nodes (CB-01, path-logged keys),
  * (the raw-ep-hash deviation was FIXED by EP-01 in v40: the key now
    counts an ep square only when a legal ep capture exists,)
  * Lazy SMP exists in-process (csearch pthreads + lockless shared TT) but
    is strictly OPT-IN (smp_workers / UCI Threads; default 1, Elo
    unmeasured); tablebase probe exists but defaults off (use_tb=False,
    v30 match).

ERROR BARS BEFORE 2026-08-25 ARE ~1.4x TOO WIDE (most of them).
match.py's elo() computed its 95% margin as se = 0.5/sqrt(n) -- Bernoulli
variance 0.25, i.e. every game a coin flip. Real games are not: at a 41% draw
rate the per-game variance is 0.148, and the pentanomial cuts it to 0.062 per
pair. Fixed 2026-08-25; elo() now derives the variance from the pentanomial
(or W/D/L), and agrees exactly with Testing/sprt.py, which was always right.

Provenance is MIXED, so do not apply a blanket factor: numbers that came
through Testing/sprt.py were already correct (v58 +19.11 +/-7.8, v59 +13.84
+/-6.4, NNUE v4, the v5 LTC null -- all within 1% of the recomputed value).
Numbers printed by match.py's summary were 1.06x-1.72x too wide.

Re-checked all 46 historical results carrying a pentanomial:
  * NO verdict flips from rejected/null to a POSITIVE gain -- the ledger stands
  * 3 flip from null to significantly NEGATIVE (v8 control net, P-41 revert,
    FI-64): tighter bars made those rejections stronger, not weaker
  * 39 unchanged, 4 already correct
Point estimates never moved; only the +/- does.
"""

import ctypes
import os
import sys
import threading
import time

import chess

_DIR = os.path.dirname(os.path.abspath(__file__))

CS_INF = 30000
CS_MATE_THRESH = CS_INF - 1000


def _load_pyengine():
    """Import the sibling engine.py (param source + book probe)."""
    if _DIR not in sys.path:
        sys.path.insert(0, _DIR)
    import engine as pyengine
    return pyengine


# FB-04: csearch.so's eval params + toggles + TT are PROCESS-WIDE. Two Engine
# instances with different configs in one process silently share them (the
# second construction re-syncs the globals under the first). Refuse instead.
_SYNCED_FINGERPRINT = None
_SYNCED_PY = None      # the eval engine of the config that owns this process


class Engine:
    MATE_SCORE = 1_000_000
    MATE_THRESHOLD = MATE_SCORE - 1_000
    # Chess960: castling is king-takes-own-rook on a chess960 board, all the
    # way down (cs_set_chess960); battle_worker refuses 960 games to engines
    # without this marker, i.e. every snapshot that predates it.
    SUPPORTS_CHESS960 = True
    safety_net_hits = 0          # root key missing/illegal -> legal[0] played
    _tb_carry = None             # (search verdict, table score) after a
                                 # tablebase answer; see _search_impl

    # P-20a king shelter: REJECTED at C-core depth (A/B vs v32, 2026-07-08:
    # 10k games @ 45+0.1, 49.38% = -4.27 +/-6.8, norm -7.98). The depth-8
    # signal (+10 +/-10 on the old engine) did not survive depth 14 --
    # deep search sees king attacks concretely, subsuming the static term.
    # False reproduces the v32 eval exactly (node-verified). Do not re-try
    # at this TC; the mechanism stays for future eval-toggle A/Bs.
    USE_KING_SHELTER = False

    # Outpost re-test: NULL, OFF (A/B vs Old Engine/37 2026-07-10, fourth
    # 50+0.20 campaign: -0.90 +/-6.8 @10k, 49.87%, ptnml 289/1230/1982/
    # 1216/283, pair ratio 0.99 -- the Python-era +0 +/-10 depth-8 signal
    # stayed a null at depth ~14, exactly P-20a's subsumption logic; unlike
    # a correctness null this buys nothing and costs eval work, so OFF).
    # C-era eval add-ons now 0-for-2 (shelter -4.27, outpost -0.90): no new
    # static-eval term without a 2k-game screen first. Same sync mechanism
    # as USE_KING_SHELTER; False = v37 eval exactly.
    USE_OUTPOST = False

    # FI-85 x-ray slider mobility REMOVED 2026-07-24: SCREEN-KILLED
    # (-4.52 +/-15.3, do-not-retry) and its gating in all six slider loops
    # cost NPS while dormant. See eval_c.c.

    # CB-01 correctness batch (LIVE CANDIDATE, fifth 50+0.20-era campaign,
    # A/B vs Old Engine/37 PENDING; selftest pins the ladder to off).
    # One master toggle over seven sub-+/-6.8 "score draws as draws, keep
    # proven bounds" fixes -- csearch.c set_score_hygiene: (a) delta pruning
    # budgets Texel piece values (queen 1150 vs classic 900), (b) qsearch
    # in-check repetition detection (perpetuals scored as eval before, and
    # P-44 persisted the misscore into the warm TT), (c) qsearch
    # insufficient-material draws, (d) null-move fail-soft return + TT
    # LOWER store (unproven mates clamped), (e) qsearch TT lower-bound
    # alpha narrowing, (f) mate-distance pruning, (g) deep-qsearch killers
    # read slot 63, not the root's. KEEP-ON-NULL (PV-02 precedent:
    # correctness nulls are free); False = v37 node-exact.
    SCORE_HYGIENE = True

    # EP-01 FIDE-exact ep hashing: CONFIRMED into v40 (seventh 50+0.20-era
    # campaign, A/B vs Old Engine/39 2026-07-11: +4.31 +/-6.8 @10k, 50.62%,
    # pair ratio 1.05 -- a null KEPT as correctness, PV-02/CB-01 precedent).
    # The position key counts an en-passant square only when a legal ep
    # capture actually exists (= python-chess's _transposition_key), so
    # repetition detection agrees with the FIDE arbiter. Since FI-01 the
    # filter is an O(1) fixup in board_key that only runs when an ep square
    # is set -- near-zero cost. False = v39 node-exact.
    EP_FILTER = True

    # FI-08 / Q-03 qsearch depth-0 eviction guard: DORMANT (eighth 50+0.20
    # campaign, A/B vs Old Engine/40 2026-07-11: +0.14 +/-6.8 @10k, 50.02%,
    # pair ratio 1.01 -- a dead NULL; not a correctness fix, so the
    # Q-01/P-04 rule applies: default OFF, mechanism kept). Verdict also
    # prices the warm-TT-protection vein: at 48 MB / 50+0.20 the table is
    # not saturation-bound, deprioritizing FI-20 (gen-touch/2-slot bucket).
    # >= 0 = replace old-gen entries only up to that depth; -1 = v40 rule.
    QS_EVICT_MAX = -1

    # CB-02 correctness batch #4: CONFIRMED into v41 (ninth 50+0.20-era
    # campaign, A/B vs Old Engine/40 2026-07-11: -2.88 +/-6.8 @10k, 49.59%,
    # pair ratio 0.96 -- a null KEPT as correctness, the fourth of its
    # class after PV-02/CB-01/EP-01). C side (set_cb2): (a) FB-22 null-move
    # TT store obeys the replacement policy (never clobbers deeper entries,
    # keeps a same-key entry's move); (b) FI-27.1 qsearch 50-move rule;
    # (c) FI-24c deep null cutoffs (depth >= 10) verified with a reduced
    # no-null re-search (zugzwang insurance). Driver side (this attr):
    # FB-23 root fail-high moves adopted/promoted across aspiration calls
    # (v30's _partial_root_move rule). False = v40 node-exact.
    CB2 = True

    # CW-01 cannot-win clamp: CONFIRMED into v42 (tenth 50+0.20-era
    # campaign, A/B vs Old Engine/41 2026-07-11: +3.27 +/-6.8 @10k, 50.47%,
    # pair ratio 1.07 -- a null KEPT as correctness, the fifth of its
    # class). Eval clamps to 0 when the side it favors has no pawns and
    # cannot force mate (lone minor / two knights) -- no more shuffling at
    # "+2.6" to dodge a drawing capture (user-reported position goes
    # +2.92/shuffles -> 0.00/plays Kxc4). Bit-exact twin of engine.py's
    # use_cantwin (mirrored below: GUI eval bar and search always agree);
    # oracle differential clean over 389 positions. False = v41 eval.
    CANTWIN = True

    # FI-76 wrong-bishop clamp REMOVED 2026-07-24: SCREEN-NULL (+0.17
    # +/-15.3, ~9% pair engagement, 46 up / 44 down inside it) and it cost
    # per-node work at both eval return sites while gated off. See csearch.c
    # for the do-not-re-add condition.

    # NV-01 verification isolation: RESOLVED into v43 (eleventh 50+0.20
    # campaign, A/B vs Old Engine/42 2026-07-11: +5.18 +/-6.8 @10k for the
    # REMOVAL, 50.74%, pair ratio 1.08, norm +10.82). Converging evidence
    # (CB-02's own -2.88 lean + a recovered ply of nodes-to-depth) priced
    # CB-02(c)'s zugzwang insurance at ~3-5 Elo -- v43 drops it, matching
    # modern practice (Stockfish-family runs unverified null; has_non_pawn
    # + the TT cover zugzwang). True = v42's verifying search.
    NULL_VERIFY = False

    # FI-04 history-based LMR: DORMANT (twelfth 50+0.20-era campaign, A/B
    # vs Old Engine/43 2026-07-12: +2.15 +/-6.8 @10k, 50.31%, pair ratio
    # 1.05 -- a null below the pre-registered +3 tune threshold, so no
    # divisor tune; not correctness => the Q-01/P-04 rule: default 0,
    # mechanism kept). The finer-quiet-signal vein is now 0-for-3 at this
    # TC (Q-01 -0.87, P-42 -16.4, FI-04 +2.15) -- even the v39+ wave's
    # 5/5-consensus form doesn't pay; do not re-try without a longer TC.
    # divisor > 0 enables (adj = hist/div clamped +/-1); 0 = v43 exact.
    #
    # FI-105 (2026-07-29) ABANDONED PRE-SCREEN on the EBF gate, and found a
    # defect in the verdict above while doing it. **At the documented armed
    # divisor 8192 this is a DEAD GATE**: bench reads 1,461,732 -- byte
    # identical to baseline -- so the mechanism never fires there. Same trap
    # FI-23 recorded ("armed at 256, NOT the spec's 8192 -- that measured as a
    # dead gate"): cs_search_begin zeroes g_history every move, so within one
    # search it rarely passes a few hundred and hist/8192 clamps to 0. The
    # +2.15 +/-6.8 campaign therefore measured a mechanism at the very edge of
    # engagement, and the divisor was never tuned because the result fell
    # below the tune threshold -- circular.
    #
    # Re-armed at LIVE divisors on top of FI-103+FI-104, EBF vs baseline:
    #     pair alone        -7.49%
    #     + LMR_HIST 2048   -7.02%   (worse)
    #     + LMR_HIST  512   -3.32%   (much worse)
    # It claims better reductions and does not deliver them, so the one-sided
    # gate abandons it. This was R10's designated falsification point.
    #
    # SCREENED 2026-07-30 anyway, because the same gate produced a FALSE
    # NEGATIVE on FI-107 (abandoned, then shipped at +4.11). Armed as
    # CUTNODE_LMR + LMR_HIST 2048, without TTPV_LMR (+31.8% nodes on its own):
    # -1.51 +/- 12.4 over 3,000 games, LLR -0.404 of -2.944. CLOSED here --
    # a formal reject costs ~18,900 more games to prove a negative nobody
    # would ship. The gate was right about this one; it is only discredited
    # for constant-factor changes, which this is not.
    # Finer-quiet-signal vein now 0-for-4 at this TC.
    LMR_HIST = 0

    # FI-25 TT-value pruning-eval sharpener: ARMED (fourteenth 50+0.20-era
    # campaign, A/B vs Old Engine/44 PENDING -- sonnet5's top new idea).
    # FI-03 reuses the cached STATIC eval; the TT entry's SEARCH value is
    # strictly better information whenever its bound applies (LOWER above /
    # UPPER below the static eval, EXACT always), so it replaces the raw
    # eval in RFP / null-move / frontier futility -- prunes both more
    # accurately and less wrongly at the same depth, Stockfish-family
    # practice. Non-mate values only; the FI-03 TT cache and the P-04 eval
    # stack keep the RAW static eval (exactness invariants). False = v44
    # node-exact. CONFIRMED into v45 (fourteenth 50+0.20-era campaign, A/B
    # vs Old Engine/44 2026-07-12: +13.52 +/-6.8 @10k, 51.94%, pair ratio
    # 1.22 -- confirmed at full value, back to back with v44's +13.31).
    TT_EVAL_SHARPEN = True

    # FI-18 SEE pruning of losing captures: DORMANT (fifteenth 50+0.20-era
    # campaign, A/B vs Old Engine/45 2026-07-13: -1.25 +/-6.8 @10k, 49.82%,
    # pair ratio 0.98 -- a dead null with a negative lean; not correctness
    # => the Q-01/P-04 rule: default False, mechanism kept). Even the
    # standard-everywhere shallow losing-capture prune doesn't pay at this
    # TC -- bad captures are already ordered last, so alpha-beta was
    # getting most of the skip for free. matetrack stayed clean (913/783),
    # the Elo just wasn't there. False = v45 node-exact.
    # DELETED from csearch.c 2026-07-27 (FI-91 wave 2): set_see_prune is an
    # accepted no-op, so this attribute is INERT and __init__ refuses True.
    SEE_PRUNE = False

    # FI-38 depth-scaled SEE pruning, CAPTURES half only: CONFIRMED 2026-09-11,
    # SHIPPED DEFAULT K=50. 10+0.1 screen vs HEAD: ACCEPT H1, LLR +2.946 at
    # 7,813 games. 50+0.5 confirm vs HEAD: ACCEPT H1, LLR +2.961 over 6,802
    # games in two tranches (+9.50 +/- 6.0, bound-stopped, not a ledger number).
    # K=25 screened too and ended undecided at 10k (+6.15 +/- 4.8).
    # Originally PENDING 2026-09-10.
    # A SEE-losing capture at depth <= 6, non-PV, not in check and not giving
    # check is pruned when see < -K * depth (K in cp per ply: 25 prunes a d6
    # capture below -150). It differs from FI-18 above -- sign-only, -1.25,
    # deleted -- by the depth-scaled margin, which keeps shallow tactical
    # sacrifices alive. Audit scratch build, d12 at HEAD defaults: K=25 saves
    # 19.4% of nodes cold and 22.3% retained. 0 = off = node-exact. Screened
    # at 10+0.1 against HEAD as K=25 and K=50, two slots, because the audit's
    # reason for preferring 25 did not survive its own config correction.
    SEE_SCALED_K = 69      # v72 tune; 74 in v71, 75 in v64 to v70.
                           # v64 bundle member. K=50 was confirmed alone into
                           # v63; 75 alone read +2.74 (NULL) and only pays
                           # inside the bundle.                      # 0 = off = the pre-FI-38 tree, node-exact

    # FI-38 QUIETS half: REJECTED 2026-09-11 at both settings, screened on top
    # of K=50 at 10+0.1: K2=24 ACCEPT H0 (LLR -2.966, 3,043 games, -19.32 +/-
    # 8.5) and K2=50 ACCEPT H0 (LLR -2.951, 3,588 games, -15.89 +/- 7.8).
    # Mechanism kept, default 0. A quiet move at depth <= 4 is
    # pruned when the mover would lose more than K2 * depth^2 on its square.
    # Needed its own SEE (see_quiet): see() returns 0 for every non-capture,
    # so the audit's spec built on see() would have been a silent no-op.
    # Separate toggle and slot from SEE_SCALED_K; screened on top of whichever
    # captures setting confirms. 0 = off = node-exact.
    SEE_QUIET_K2 = 0

    # FI-06 root-move ordering: DORMANT (sixteenth 50+0.20-era campaign, A/B
    # vs Old Engine/45 2026-07-13: +2.26 +/-6.8 @10k, 50.32%, pair ratio
    # 1.02 -- a positive lean landing in the predicted +0-4 band but the CI
    # covers zero; not correctness => the Q-01/P-04 rule: default False,
    # mechanism kept). Same magnitude/verdict as FI-04's +2.15: a free-ish
    # ordering tweak that can't clear the noise floor isn't banked. Three
    # root-only refinements (subtree-node-count ordering + warm-TT
    # iteration-1 seed, main thread only). False = v45 node-exact.
    ROOT_ORDER = False

    # FI-10: TT size in bits (2^bits x 24-byte entries; 21 = 48 MB, 22 =
    # 96 MB, 23 = 192 MB). CONFIRMED into v46 at 22 (seventeenth 50+0.20-era
    # campaign, A/B vs Old Engine/45 2026-07-13: +5.94 +/-6.8 @10k, 50.85%,
    # pair ratio 1.10, norm +12.33 -- a BORDERLINE-positive, CI just touches
    # zero, shipped on the monotonic-low-risk rationale: a bigger table
    # cannot worsen decision quality at fixed nodes and its only downside
    # (DRAM bandwidth) was exercised at the full 223-worker load = net +).
    # Motivated by the user's hashfull capture (a single deep search fills
    # ~half the 48 MB table). CONFIRMED into v47 at 23 (192 MB, eighteenth
    # campaign, A/B vs Old Engine/46 2026-07-13: +3.16 +/-6.8 @10k, 50.46%,
    # pair ratio 1.03, norm +6.54 -- the 96->192 MB increment; net-positive
    # at full load = bandwidth hasn't bitten, so same monotonic-low-risk
    # ship as v46). MEMORY-SCALING CLOSES HERE: +5.94 then +3.16 is halving
    # each doubling, so 24 (384 MB) would gain ~+1.5 = sub-noise; not worth
    # a campaign (RAM would still fit at ~85 GB). The UCI Hash option (cuci)
    # maps MB onto this; a resize wipes the table. 22 = v46 exact.
    #
    # RE-EXAMINED 2026-07-30 and the verdict STANDS, but the note above lacked
    # the counter-argument, so here it is measured. Warm table across a real
    # game at 1.4s/move (the 50+0.20 operating point), hashfull in permille:
    #
    #             ply 8   ply 16   ply 24   ply 32   ply 40
    #   192 MB      833      974      995     1000     1000
    #   768 MB      329      564      721      813      886
    #
    # 192 MB is FULLY SATURATED from move 16 and stays full for the rest of
    # every game -- every store after that evicts something. A cold search
    # hides this completely (bench hashfull reads 17 permille), which is why
    # it had never been seen.
    #
    # It still does not justify a raise, for a reason that is about the
    # HARNESS rather than the engine: match.py runs TWO engine processes per
    # worker and each allocates its own table, so the default is multiplied by
    # 2N. At 111 workers, 768 MB is 170 GB and 384 MB is 85 GB; on a 16 GB
    # laptop 768 MB caps local runs at ~5 workers instead of ~20. Measuring a
    # ~+1.5 item would cost a 4x slower campaign. Hash is exposed over UCI up
    # to 20 GB -- serious long games set it there, which is the right place
    # for this knob to live.
    TT_BITS = 23
    # FI-115 CONFIRMED and ARMED 2026-08-29. Dead-entry TT replacement: an
    # entry whose stored piece count exceeds the root's is provably
    # unreachable (material is irreversible), so it is evicted first, and a
    # still-reachable old entry is depth-protected instead of clobbered on
    # age alone. +15.89 +/- 4.2 Elo at 50+0.5 with 192 MiB on BOTH sides --
    # the shipped table size on the release instrument, 10,000 games at a
    # FIXED budget so the number carries no stopping bias.
    TT_DEADTAG = True
    # TT_DEADSIG (31.12.2026, owner's idea, UNMEASURED): a stronger proof that
    # an old entry can never recur. Men, pawns and castling rights PER SIDE
    # only go down, so an entry with more of any of them than the root is
    # dead; FI-115 only compares the total count. Over 4 replayed rating games
    # it proves 60% of the used table dead at moves 20-29 (the count: 31%).
    # It only decides for qsearch stores, because negamax stores take any old
    # entry already, so expect a small effect. Risk: DEADTAG_PC_FIX, which
    # also killed more entries, read -7.87 +/- 5.3. Needs TT_DEADTAG.
    # False = v72 node-exact.
    TT_DEADSIG = False
    # FI-116, the growing TT: start on 20 index bits and widen the window at
    # 75% full. REJECTED 28.08.2026 (-2.88 +/-4.4 at 10+0.1, full 10k games;
    # shim NNUE/shims/engine_grow_on.py). False = the whole table from move 1.
    TT_GROW = False
    # TT_WAYS (18.12.2026, NULL 20.12.2026: -0.87 +/- 4.3 over 10,000 games
    # at 10+0.1, both arms at TT_BITS 20, EPYC 7R32, LLR -1.12; engine
    # survey 4.9). Not a bundle candidate: the point estimate is negative
    # even with the table under pressure. 2 =
    # the table becomes 2-way: a key maps to an aligned pair of slots, the
    # probe checks both, and a miss stores over the weaker one (dead FI-115
    # entry, then older search, then shallower). Same memory and entry
    # format. 1 = direct-mapped = v69 node-exact.
    TT_WAYS = 1

    # Simplify-at-500 (v30's use_simplify ported: material-diff bonus past a
    # >=500cp gate; v30's 200cp version A/B'd -14, traded into drawn endings).
    # DROPPED FROM THE QUEUE 2026-07-13 -- not on the final_improvements plan
    # (it survives only as one cheap screen inside FI-14, low-prio). Kept as a
    # dormant off-by-default toggle: threshold 0 (off) = v36 eval exactly,
    # node-exact, so it costs nothing to leave. Pushed via csearch_set_simplify.
    USE_SIMPLIFY = False
    SIMPLIFY_THRESHOLD = 500

    # P-14 (CONFIRMED v33, +23.52 +/-6.8 vs v32): KEEP the C TT across
    # irreversible root moves. v30's wipe-on-capture/pawn-move rule existed
    # because its dict TT grew unbounded and dead entries wasted memory; the
    # C table is fixed-size with generation-aware replacement and
    # full-key-checked probes, and repetition/50-move draws are decided
    # BEFORE the TT probe -- so the wipe only discarded still-reachable
    # entries (the whole subtree behind the irreversible move) on a very
    # frequent event. False = v32's exact behavior.
    TT_KEEP_WARM = True

    # P-47: per-line check-extension budget (v30's MAX_CHECK_EXT recipe).
    # 0 = v70 default: no check extensions. SCREEN ACCEPT 21.12.2026 at
    # 1.75M nodes vs v69: +15.71 +/- 6.7 over 3,718 games, stopped early; then
    # CONFIRMED with TT_EVAL_EARLY and QS_LAZY_NNUE as one bundle, +24.60
    # +/- 4.0 over a fixed 10,000 games at 50+0.5 (EPYC 7R32). With
    # SINGULAR_EXT on, the check extension mostly double-counted. 5 = v69
    # and v36 node-exact. Raise-to-8 REJECTED 2026-07-10: -4.59 +/-6.8 @10k
    # vs v36 (49.34%, pair ratio 0.96, norm -9.09) -- deeper check lines
    # cost more than they find at this TC; extensions vein confirmed thin
    # (P-01 +6.8, P-43 +3.5 marginal, P-47 -4.6). Do not re-try at this TC.
    CHECK_EXT_BUDGET = 0         # v70 default (v69: 5)

    # PV-02 (CONFIRMED into v37, 2026-07-10): skip TT cutoffs/narrowing at
    # PV nodes so the triangular PV (PV-01, always on) is complete
    # end-to-end -- the standard strong-engine rule; the TT move still
    # orders. A/B vs Old Engine/36 @ 50+0.20 10k: +0.17 +/-6.8 (pair ratio
    # 1.02) -- a clean null, i.e. the exact PV is FREE; kept ON as a
    # correctness feature (it fixed matetrack's ~60% Bad-PV rate).
    # False restores v36's search.
    PV_EXACT = True

    # FI-09(a): a forced move (exactly one legal reply) is played instantly,
    # banking the whole time budget -- no tree change, pure clock save.
    # FI-09 BUNDLE RESOLVED 2026-07-14 (twentieth 50+0.20 campaign vs Old
    # Engine/47, 10k games): +0.69 +/-6.8 (norm +1.49, SPRT LLR -0.314, no
    # decision within budget) -- dead-null, single-reply/easy-move roots are too
    # rare at this TC to move the needle. REVERTED to False (shipped v47 clock
    # behavior; the CE_LADDER never saw a single-reply root either way). Kept as
    # dormant infrastructure, not deleted -- do-not-retry at this TC.
    SINGLE_REPLY_INSTANT = False

    # FI-09(b): easy-move fast-out -- when the best root move leads the 2nd-best
    # by >= EASY_MARGIN_CP for EASY_ITERS consecutive iterations (depth >=
    # EASY_MIN_DEPTH), bank the clock by capping the soft-stop at EASY_FRAC.
    # Scales INTO the U-06 machinery (min with the stability frac), never a new
    # clock path. second-best = cs_search_root's out_second, an UPPER bound on
    # the true 2nd-best (failing scouts fail soft), so the test is conservative
    # -- it never over-claims dominance. NULL alongside FI-09(a) in the same
    # bundle A/B (see above) -- REVERTED to False 2026-07-14 (shipped v47 clock;
    # only affects TIMED search, the fixed-depth CE_LADDER is untouched).
    EASY_MOVE = False                        # FI-09 BUNDLE NULL, do-not-retry
    EASY_MARGIN_CP = 250
    EASY_ITERS = 3
    EASY_MIN_DEPTH = 8
    EASY_FRAC = 0.35

    # FI-23: history-driven quiet pruning -- LMP prunes by move-count only;
    # this adds the signal sibling, skipping quiets the EXISTING butterfly
    # history has consistently punished (same shallow/non-PV/not-in-check/
    # non-check-giving gate as LMP/FI-18). Reuses g_history read-only, no new
    # bookkeeping or ABI change. 0 = off = v47 node-exact; threshold is a
    # magnitude on the +-HIST_MAX=16384 scale. Armed at 256 after an
    # engagement sweep (8192 through 512 measured bit-identical to off --
    # cs_search_begin zeroes g_history every move, so one search's history
    # rarely swings a slot past a few hundred; see git history for the sweep).
    # FI-23 REJECTED 2026-07-16 (twenty-first 50+0.20 campaign vs Old
    # Engine/47): -5.23 +/-7.1 @9,243 games, pair ratio 0.92, norm -10.89,
    # SPRT[0,4] LLR -2.955 ACCEPT H0 (stopped early) -- a real negative, not
    # a null. With FI-18's -1.25 the shallow quiet/capture-prune vein is
    # 0-for-2 in the C era: within-search history is too thin a signal at
    # depth <= 3 to beat the ordering that already buried those moves.
    # REVERTED to 0 (dormant, do-not-retry at this TC). DELETED from
    # csearch.c 2026-07-27 (FI-91 wave 2): set_hist_prune is an accepted
    # no-op, so this attribute is INERT and __init__ refuses a nonzero value.
    HIST_PRUNE = 0

    # FI-30: (a) QS_TT_SHARPEN -- FI-25's rule applied at qsearch's
    # stand-pat: on a TT hit whose bound didn't cut, the entry's SEARCH
    # value replaces the static eval as the stand-pat wherever the bound
    # provably improves it (LOWER above / UPPER below / EXACT; non-mate);
    # the FI-03 TT-eval cache keeps the RAW eval (raw_stand split).
    # (b) QS_KEEP_MOVE -- a stand-pat (move-0) store keeps a same-key
    # entry's best move (FB-22's rule applied to qs_tt_store).
    # CONFIRMED 2026-07-16 => v48 (twenty-second campaign vs Old
    # Engine/47, four pooled tranches = 21,605 games @ 50+0.20):
    # +4.73 +/-3.19 (50.68%, ptnml 606/2518/4309/2714/655, pair ratio
    # 1.08, norm +9.70), pooled GSPRT[0,4] LLR +3.475 crossing the
    # +2.944 accept bound -- the C era's first sequential-test ACCEPT.
    # A premature revert at the 10k cap was walked back: the SPRT said
    # CONTINUE, and extensions ran until it decided (never cap a
    # sequential test at a fixed budget again).
    QS_TT_SHARPEN = True
    QS_KEEP_MOVE = True

    # FI-29: cuckoo upcoming-repetition (van Kervinck / SF has_game_cycle).
    # is_repetition only sees repetitions already ON the path; the cuckoo
    # table (8192 slots, one Zobrist delta per reversible non-pawn move)
    # detects that the side to move can FORCE one with a single move, so
    # the node scores the contempt draw a full search earlier -- pruning
    # lost shuffle subtrees and banking perpetual half-points sooner.
    # In-tree only, never in check, alpha-raise (not hard return); a match
    # that would strip castling rights is rejected (key-soundness beyond
    # SF's envelope). KEPT-ON-NULL => v49 2026-07-17 (twenty-third
    # campaign vs Old Engine/48, 10,000 games @ 50+0.20): +0.97 +/-6.8
    # (50.14%, pair ratio 1.02, norm +2.01, GSPRT[0,4] LLR -0.19) -- the
    # pre-registered correctness-class rule ships the null, the sixth of
    # its class (EP-01/CB-01/CB-02/PV-02/CW-01 precedent). Build gates:
    # CYCLE_VERIFY 13,272 claims / 0 mismatches over 1.1M nodes; paired
    # matetrack noise-flat (899/773 on vs 905/774 off); blocked-pawn
    # fortress d16 11,893 -> 4,310 nodes, score snaps to 0.
    CYCLE_DETECT = True

    # FI-50/51/52: the qsearch-TT batch -- FI-30's direct descendant, three
    # non-overlapping toggles ganged as one campaign (the grouped-toggle
    # precedent FI-30 set):
    #  (50) QS_BETA_NARROW -- narrow beta from a TT_UPPER qsearch hit (the
    #       CB-01(e) alpha-narrow's mirror; negamax has done both all along).
    #  (51) QS_TTM_EXEMPT  -- the qsearch TT move dodges the losing-SEE skip and
    #       delta pruning (a nonzero stored bm beat stand-pat at store time).
    #  (52) QS_CHK_D1      -- in-check RESOLVED qsearch stores tagged depth 1 so
    #       negamax's TT_DEPTH>=depth gate can cut directly from them.
    # NULL 2026-07-18 (twenty-fourth campaign vs Old Engine/49, 10,000 games
    # @ 50+0.20): -0.28 +/-6.8 (49.96%, ptnml 295/1177/2055/1187/286, pair
    # ratio 1.00, norm -0.57, GSPRT[0,4] LLR -0.797 no decision, trend flat)
    # -- a dead null, NOT correctness-class => all three REVERTED to False
    # (dormant, mechanisms kept). The never-cap doctrine wasn't triggered:
    # it protects tests trending toward a bound (FI-30's LLR climbed and
    # never reversed); this one sat flat-to-negative. Not split for
    # attribution (~$54 to price three likely-zeros against symmetric
    # ptnml); FI-50 alone stays a cheap solo re-run candidate (its entry
    # priced it keep-on-null-adjacent, unexercisable from a batch verdict).
    # Paired matetrack had PASSED pre-verdict (ON 907/778 vs OFF 900/773
    # found/best mates on mates2000 @0.5s -- noise-flat, no tactical or
    # PV-integrity regression; the mechanisms are safe, just not worth Elo).
    QS_BETA_NARROW = False
    QS_TTM_EXEMPT = False
    QS_CHK_D1 = False

    # FI-48: flag-aware TT replacement -- shield same-key EXACT entries from
    # equal-depth bound-only overwrites; level 2 adds a +2 cross-key
    # effective-depth bonus for EXACT incumbents. CLOSED AS DEAD GATE
    # 2026-07-18 pre-A/B (FI-23/P-33 doctrine: never spend a 10k on a config
    # that barely runs). Instrumented count under the full production config
    # (PV-02 on, warm TT): level 1 fired 26x over ~4M+ nodes of bench +
    # timed search (577k same-key store checks -> 26 qualified); level 2
    # added ~170 cross-key blocks per ~20M timed nodes -- ~0.001% either
    # way. STRUCTURAL cause, not tuning: a node that would overwrite an
    # equal/deeper same-key EXACT entry is cut off by that very entry at
    # its own probe before it can store (only PV-02-skipped PV nodes
    # escape), and cross-key pressure is starved because the 192MB table
    # does not saturate at 50+0.2 (same reason FI-08 nulled / FI-20 is
    # gated). Mechanism kept for a cheap re-measure if the TT shrinks, the
    # TC lengthens, or FI-20's hashfull gate ever shows saturation.
    TT_KEEP_EXACT = 0

    # FI-49: TT fail-high depth tightening (SF-standard) -- an equal-depth
    # TT_LOWER whose value would cut (v >= beta, non-mate) needs TT_DEPTH >=
    # depth+1 before the negamax cutoff/narrowing block fires. REJECTED
    # 2026-07-18 (twenty-fifth campaign vs Old Engine/49, 10,000 games @
    # 50+0.20, seed 42): -3.65 +/-6.8 (49.48%, ptnml 310/1234/2002/1159/295,
    # pair ratio 0.94, norm -7.44, GSPRT[0,4] LLR -2.403 -- 82% of the way
    # to the H0 bound at full budget). A reject-lean null, not flat: the
    # +28% fixed-depth node cost was not bought back, exactly as the paired
    # matetrack's ~-1.5% best-mate dip predicted (pre-registered
    # corroboration). The warm-cross-move-TT argument for SF's rule does
    # not transfer to Pygin at this TC. REVERTED to False (dormant,
    # do-not-retry at this TC); mechanism kept.
    TT_FH_TIGHT = False

    # FI-53 + FI-54: the store/probe-policy pair. KEPT-ON-NULL => v50
    # 2026-07-18 (twenty-sixth campaign vs Old Engine/49, 10,000 games @
    # 50+0.20, first on rotated SUBSET_SEED 50): +1.60 +/-6.8 (50.23%,
    # ptnml 278/1155/2106/1165/296, pair ratio 1.02, norm +3.33, GSPRT[0,4]
    # LLR +0.117 flat) -- the pre-registered correctness-class rule ships
    # the null, the seventh and eighth releases of the class (EP-01/CB-01/
    # CB-02/PV-02/CW-01/FI-29 precedent). Build gates had leaned positive:
    # paired matetrack ON 905/777 vs OFF 893/768 (the mate machinery
    # visibly helps mate-finding), KQvK@hmc95 correctly scored 0.
    #  FI-53 TT_R50      -- at hmc>=90 refuse TT cutoffs/narrowing for
    #       decisive-but-non-mate stored values (|v|>=500cp): the promised
    #       win may not be convertible before the rule draw. Mates and
    #       quiet values still cut (mate finds never lost by construction).
    #  FI-54 TERM_STORE  -- terminal mate/stalemate returns write a
    #       permanent TT_EXACT entry at sentinel depth 200 (a forced mate
    #       is depth-invariant); provably safe half.
    #  FI-54 TT_MATE_CUT -- negamax probe cuts on mate-range TT values
    #       regardless of stored depth (GHI exposure = SF's accepted
    #       tradeoff; if matetrack shows wrong mates, arm TERM_STORE alone).
    # All False = v49 node-exact.
    TT_R50 = True
    TERM_STORE = True
    TT_MATE_CUT = True

    # FI-56: root-move LMR -- late (i>=4) quiet
    # non-promotion root moves that neither respond to nor give check are
    # scouted at depth-1-R (R = g_lmr[d][i]/2, cap depth-2, depth>=3), with
    # a full-depth zero-window verify before the full-window re-search --
    # negamax's standard cascade, now at the root. Deliberately overturned
    # the "no reductions at root" design stance; 3/4-convergent,
    # SF-standard. CONFIRMED => v51 2026-07-18 (twenty-seventh campaign vs
    # Old Engine/50, seed 50): 2k screen +17.56 +/-15.3 (CI > 0), main
    # tranche (offset 1000) ACCEPT H1 at 7,343 games (+9.37 +/-8.0, LLR
    # +2.957 > +2.944, stopped early) -- the C era's SECOND SPRT accept;
    # pooled 9,343 games: +11.12 +/-5.3 (51.60%, ptnml 220/996/1988/1173/
    # 282, ratio 1.20, pooled LLR +4.549). The -28% fixed-depth node cut
    # converted to depth at fixed time (matetrack +28 mates presaged it).
    # False = v50 node-exact.
    ROOT_LMR = True

    # FI-55: IIR weak-evidence trigger -- P-03 reduces on a missing TT move;
    # this also reduces when the TT move exists but is weak ordering
    # evidence: a TT_UPPER entry stored shallower than the current depth
    # (the move is whatever the fail-low search last tried -- no cutoff
    # evidence, ordering nearly as blind as a miss). Current-SF trigger
    # form (!ttMove || bound == UPPER); IIR_MIN_DEPTH/!in_chk gates kept;
    # the F1 depth-gap sub-variant is NOT built and now stays that way.
    # SCREEN-KILLED 2026-07-19 (twenty-eighth candidate vs Old Engine/51,
    # seed 51, 2k screen): -9.04 +/-15.2 (48.70%, ptnml 63/250/408/234/45,
    # pair ratio 0.89, norm -18.90) -- a negative lean on a +0-2 prior
    # fails the screen gate; no 10k spent. CALIBRATION LESSON recorded:
    # the paired matetrack had read the STRONGEST result on the books
    # (+100 mates, 1049/877 vs 949/811) and the screen still leaned
    # negative -- matetrack magnitude does NOT predict Elo (it measures
    # tactics-finding; the re-firing reduction mis-ranks quiet positions).
    # REVERTED to False (dormant, do-not-retry at this TC); mechanism
    # kept, abi 20 stays.
    IIR_WEAK = False

    # FI-64: LMR on SEE-losing captures -- badcaps (ordered dead last,
    # almost never best) share the g_lmr reduction table instead of getting
    # full-depth zero-window scouts. Reduction NOT pruning: a reduced
    # badcap that fails high re-searches at full depth via the PVS ladder,
    # so no move is ever lost (deep sacs seen one iteration later at
    # worst) -- unlike the closed FI-18 pruning vein. The FI-04 history
    # nudge is quiet-gated in the same edit (butterfly history is
    # quiet-only). SCREEN-KILLED 2026-07-21 (twenty-ninth candidate vs Old
    # Engine/51, seed 51 -- the first screen on the nodes instrument,
    # 2k @ --nodes 2M NPS-calibrated on the cheap server): -10.95 +/-15.3
    # (48.43%, ptnml 40/281/427/206/46, pair ratio 0.79, norm -24.07).
    # The earlier GCloud TIMED screen had read +2.78 +/-15.2 -- the two
    # reads straddle null within joint noise; combined evidence
    # null-to-negative on a +0-2 prior = no 10k. The FI-18 diagnosis
    # ("these subtrees already fail low fast -- alpha-beta gets the skip
    # for free") stands as the likely story. REVERTED to False (dormant,
    # do-not-retry at this TC); mechanism kept, abi 21 stays; the FI-04
    # quiet-gate fix inside the widened block survives (latent-bug value).
    LMR_BADCAP = False

    # P-26 selectivity spins as VISIBLE class attrs (previously hardcoded in
    # the _sync_c_params push below; exposing them is the sweep's precondition
    # -- house rule: no hidden values, a candidate is an attr change here).
    # SWEEP POINT 1 ARMED 2026-07-21 (thirtieth campaign vs Old Engine/51,
    # the selectivity lane's zero-code opener): LMR_DIV 200 -> 170, i.e.
    # every LMR reduction scales by ~1.18 (R = 0.75 + ln(d)ln(m)/1.70).
    # Fixed-depth engagement is the depth-thesis direction: bench
    # 1,083,772 -> 965,336 (-10.9%; 185 read -4.9%, 150 -12.8% and
    # flattening -- 170 is the knee). Known exposure: over-reduction of
    # late quiets (tactical misses) -- paired matetrack is the gate, and
    # the interior-reduction 0-for-2 record (FI-55/64) is priced in: this
    # scales the CONFIRMED-good existing reduction structure rather than
    # adding new reduction sites. NULL_BASE 2->3 was measured and PARKED:
    # +17.5% fixed-depth nodes (R+1 pushes shallow nulls below the child-
    # depth floor, losing null pruning where the tree is widest) -- anti-
    # thesis, screen it only if the sweep exhausts better points.
    # (2, 6, 200) = v51 node-exact. NOT correctness-class: revert on null;
    # a kept point re-pins and the next point sweeps from there.
    # POINT 1 VERDICT: NULL 2026-07-21 (thirtieth campaign, split 2k screen
    # @ nodes 1.75M on two cheap servers, pooled): +0.69 (50.10%, ptnml
    # 56/230/412/258/44, ratio 1.06, LLR -0.063 dead flat) -- LMR
    # aggressiveness is measurably FLAT near the default at this
    # resolution; reverted to 200, sweep advances to the next lever.
    #
    # THE v71 TUNE (27.12.2026). One SPSA run at 10+0.1 moved 14 constants
    # together: RFP_MARGIN, FUT_MARGIN, DELTA_MARGIN, PROBCUT_MARGIN,
    # SEE_SCALED_K, QS_LAZY_MARGIN, LAZY_NNUE_MARGIN, LMR_DIV, NULL_DIV,
    # SOFT_STOP_STABLE_FRAC, SOFT_STOP_UNSTABLE_FRAC and the three CLOCK_
    # values. +51.8 +/- 5.7 over 4,050 games at 50+0.5 against the same engine
    # untuned (stopped by owner call at 4,050 of 6,000, not at a bound).
    # Measured as a set: no single value has a number of its own. "v71 tune"
    # below means this run; the older verdicts beside it are from other trees.
    #
    # THE v72 TUNES (30.12.2026). Two SPSA runs at 10+0.1 on the v18 net, 20,000
    # game pairs each, moved 24 constants together: RFP_MARGIN, FUT_MARGIN,
    # DELTA_MARGIN, PROBCUT_MARGIN, SEE_SCALED_K, QS_LAZY_MARGIN,
    # LAZY_NNUE_MARGIN, SINGEXT_MARGIN, LMR_DIV, HIST_BONUS_CHIST_DIV and the
    # TUNE CONSTANTS below except ASP_SCORE_DIV. LMR_DIV ended where it began.
    # The first run gained +30.71 +/- 6.9, the second +6.71 +/- 4.0 on top; both
    # stopped at the bound, so both read high. "v72 tune" means the two runs.
    NULL_BASE = 2.83       # v72 tune; 2 up to v71
    NULL_DIV = 2.73        # v72 tune; 4 in v71, 6 in v70
    # RFP_MARGIN (23.12.2026; engine survey 4.10 item 2; the 65 and 95 screens
    # vs v70 were not finished and the v71 tune replaced them): how far, in cp per ply of depth, the static
    # eval must beat beta before reverse futility pruning cuts. Never swept
    # with the net; surveyed engines use about 50 to 90. Half of it is
    # also the futility term of a node that is not improving (csearch.c
    # fut_imp). 80 = v70 node-exact.
    RFP_MARGIN = 60        # v72 tune; 62 in v71, 80 in v70
    # RFP_DEPTH (23.12.2026, 8 is PENDING, its screen vs v70 was cut early; engine survey
    # 4.10 item 2): the deepest node that reverse futility pruning may cut on
    # its static eval, margin 80 cp per ply. Never measured with the net. Most
    # surveyed engines go to 7 or deeper. 6 = v70 node-exact.
    RFP_DEPTH = 6
    # RFP_DEEP_STEP (31.12.2026, UNMEASURED in games): the margin above grows
    # by RFP_MARGIN per ply for the first 2 plies and by this many cp for each
    # further ply. In 400 of v72's own games at 50,000 nodes per move, one of
    # 128 candidate nodes was searched without the cut. How often a cut is
    # wrong depends on the gap between eval and beta, from depth 3 on hardly
    # on the depth: at
    # 120 to 160 cp above beta 0.8 to 1.8% at depth 3 to 6 and 0.4 to 1.1% at
    # depth 7 and 8. With one slope depth 6 waits for 300 to 360 cp, and
    # 0.2 to 0.4% of its cuts are wrong. Below the sampled node the search pruned as
    # usual, so the deep rates are a lower bound. A margin that also follows
    # the size of the score and the number of men was closed before an A/B:
    # at an equal number of cuts only 0 to 12% fewer were wrong at depth 1 to
    # 4. The arm is 20 with
    # RFP_DEPTH = 8. 0 = one slope, v72 node-exact.
    RFP_DEEP_STEP = 0
    # FUT_MARGIN and DELTA_MARGIN: the depth-1 futility margin and the qsearch
    # delta margin, in cp. They were literals in the setter calls until
    # 28.12.2026. Both from the v72 tune; 154 and 226 in v71, 150 and 200 in v70.
    FUT_MARGIN = 169
    DELTA_MARGIN = 259
    # TUNE CONSTANTS (30.12.2026): these were literals in csearch.c (the last
    # three: in _root_aspiration). Attributes now, so that an SPSA tune can
    # move them. All but ASP_SCORE_DIV carry the v72 tune; the value of v71,
    # the old literal, stands beside each.
    # None of them has a verdict of its own. _TUNE_C holds the order and the
    # fixed point of the C table; a value outside the C range raises.
    LMR_BASE = 1.01            # 0.75. LMR table: base + ln(depth) * ln(move) / div
    HIST_BONUS_SLOPE = 223     # 170. Read with HIST_BONUS on: min(slope * depth, cap)
    HIST_BONUS_CAP = 1546      # 1500
    FUT_DECLINE = 30           # None. Futility margin term of a not-improving node,
                               # in cp. None = FUT_IMPROVING's rule (RFP_MARGIN / 2)
    NULL_EVAL_DIV = 177        # 200. NULL_EVALR: cp above beta per extra ply
    LMP_BASE = 4.71            # 3.0. LMP_FORMULA: base + slope * depth^2
    LMP_SLOPE = 1.04           # 1.0
    CORR_FULL_WEIGHT = 41      # 25. CORR_FULL 2, 3: read-out, /1024 (41 = at most 164 cp)
    CORR_FULL_GAIN = 51        # 32. CORR_FULL 2, 3: size of an update, /256
    IIR_MIN_DEPTH = 5          # 4
    ASP_BASE = 8               # 14. Aspiration: base + prev_score^2 / ASP_SCORE_DIV
    ASP_SCORE_DIV = 16384
    ASP_GROWTH = 0.421         # 0.5. The window grows by this share after a fail
    # NULL_BASE, NULL_DIV and SINGEXT_MARGIN may be fractions too (0.01 steps).
    _TUNE_C = (("LMR_BASE", 100), ("HIST_BONUS_SLOPE", 1),
               ("HIST_BONUS_CAP", 1), ("FUT_DECLINE", 1),
               ("NULL_EVAL_DIV", 1), ("LMP_BASE", 100), ("LMP_SLOPE", 100),
               ("CORR_FULL_WEIGHT", 1), ("CORR_FULL_GAIN", 1),
               ("IIR_MIN_DEPTH", 1), ("NULL_BASE", 100), ("NULL_DIV", 100),
               ("SINGEXT_MARGIN", 100))
    LMR_DIV = 163          # v71 tune; 170 in v64 to v70.
                           # v64 bundle: 170 CONFIRMED 2026-09-13 as part of the
                           # four-setting bundle (+6.19 +/- 4.1 at 50+0.5 over
                           # 11,896 games). 230 (less reduction) was REJECTED at
                           # -7.94 in the same batch, so the sign is a measured
                           # slope. Alone, 170 read only +4.66 +/- 4.7 (NULL).
                           # 150 on top of SINGULAR_EXT REJECTED 15.12.2026:
                           # -10.94 +/- 6.1 at 1.75M nodes, LLR -2.974.

    # FI-24(a)+(b): the null-move refinement batch, ARMED 2026-07-21 for
    # the thirty-first campaign vs Old Engine/51 (nodes@1.75M standard).
    # Two toggles, ONE campaign per the entry's pre-registration (same
    # null-mechanism family -- the FI-30 batching precedent, not the
    # FI-50/51/52 anti-pattern):
    #  (a) NULL_NODOUBLE -- no null-after-null (prev12 sentinel): two
    #      stand-pats in a row prove nothing and hide zugzwang 2 plies in.
    #  (b) NULL_EVALR -- R += (prune_eval-beta)/200 capped +2: deep nulls
    #      only at clearly-winning nodes; the shallow-null population is
    #      untouched, so the measured NULL_BASE cliff cannot recur.
    # Both False = v51 node-exact. CONFIRMED => v52 2026-07-21 (thirty-first
    # campaign vs Old Engine/51, nodes@1.75M NPS-calibrated, split across two
    # cheap servers): split 2k screen +15.82 pooled (LLR +1.403), then two
    # 5k tranche halves (+4.79 / +10.84); POOLED 12,000 games **+6.63 +/-4.5**
    # (50.95%, ptnml 257/1376/2490/1558/319, pair ratio 1.15, pooled
    # GSPRT[0,4] LLR **+4.533 ACCEPT**) -- the C era's THIRD SPRT accept and
    # the first campaign confirmed on the nodes instrument. Owes the
    # one-time timed cross-check (instrument validation, pre-registered).
    NULL_NODOUBLE = True
    NULL_EVALR = True

    # FI-63: SF-style quietCheckEvasions -- in-check qsearch nodes are the
    # last node population with ZERO pruning; after QS_EVASION_CAP
    # fully-searched quiet evasions the rest are skipped (captures and
    # promotion evasions ALWAYS searched), never while the node still reads
    # mated (best <= -MATE_THRESH), so a mate can't be concluded from a
    # pruned set. Known unsoundness, delta-pruning class: a capped fail-low
    # node stores TT_UPPER at the searched best -- a wrong-way bound if a
    # skipped evasion was better, which the TT-quality machinery (P-44/
    # FI-30 sharpening) then reads; paired matetrack is the PRIMARY gate.
    # CLOSED AS A DEAD GATE 2026-07-21, pre-A/B (FI-48 precedent, second
    # of its class): the feature has NO useful operating point. Cap sweep
    # at fixed depth -- 2: 1,163,657 nodes (+10.5%!), 3: +0.5%, 4: +0.3%,
    # 6: ~0 (vacuous). At the spec's armed value it ENGAGES but costs a
    # tenth of the tree (the named wrong-way TT_UPPER mis-bounding forcing
    # re-search upstream); at cap>=3 it barely fires at all, because
    # in-check qsearch nodes rarely hold more than two quiet evasions. And
    # the PRIMARY gate failed: paired matetrack ON 930/802 vs OFF 948/811
    # (-18 found, -9 best) -- the skipped-saving-evasion mode is real, not
    # theoretical. Against an entry priced +0-1 Elo, no screen is
    # warranted. Mechanism kept at 0 (v52 node-exact, abi 23); re-measure
    # only if qsearch evasion ordering changes materially.
    QS_EVASION_CAP = 0

    # P-33 REVISIT: singular extensions. Rejected in the PYTHON era (null
    # @depth 8, negative @depth 6) -- but that measured a depth-~8 engine,
    # and singular is the classic technique whose value scales WITH depth;
    # the C core now searches ~19. At a non-root node with a deep-enough
    # TT move (TT_DEPTH >= depth-3, LOWER/EXACT, non-mate), a reduced
    # zero-window search with that move EXCLUDED runs at a lowered beta;
    # if every other move fails below it, the TT move is singular and gets
    # +1 ply (spending from the P-01 check-extension budget, so stacking
    # stays bounded). Inside an exclusion search the node takes no TT
    # cutoff and writes no TT entry -- both would be exclusion-relative.
    # ARMED for the thirty-second campaign vs Old Engine/52 (seed 52,
    # nodes@1.75M) at the MEASURED point, not the textbook one. The
    # spec-default 8/64 costs +57% nodes on the d11 bench and +25% at d16
    # -- FI-49 died at +28%, so that config was never viable on a
    # fixed-node instrument. Swept at d16 (the d11 bench is BLIND above
    # min_depth 11 -- it reads 0% there because no such nodes exist, a
    # measurement artifact worth remembering):
    #   10/128 +25.0%, 12/128 +24.6%, 14/128 +13.4%, 14/192 -2.8%, 16 vacuous
    # 14/192 is the point where the extensions pay for their own
    # verification searches (fewer total nodes than baseline while still
    # firing -- it differs from the off-run, unlike the vacuous 16). In
    # game conditions (~1.75M nodes/move, depth ~17-19) nodes at depth
    # >= 14 are a real population. False = v52 node-exact. NOT
    # correctness-class: revert on null.
    # CLOSED 2026-07-21 pre-A/B, on TWO independent matetrack failures --
    # the Python-era verdict (null @d8, negative @d6) earns its second
    # confirmation, now at depth ~19 where the "singular scales with depth"
    # argument should have favored it. Run 1 (extension spending from the
    # P-01 chk budget): ON 905/754 vs OFF 939/803 = -34 found / -49 best.
    # Hypothesis: singular was starving the check extensions that find
    # mates. Fix built (SE_BUDGET, an INDEPENDENT per-line cap threaded
    # through negamax; cost -2.8% -> +1.8% nodes @d16). Run 2: ON 909/763
    # vs OFF 943/807 = -34 / -44 -- essentially IDENTICAL damage, so the
    # hypothesis was WRONG and the loss is intrinsic to extending the TT
    # move here: in mate-bearing lines the mating move often is NOT the TT
    # move, and the extra ply spent on the TT move is effort taken from it.
    # Parameter sweeps recorded for the graveyard (d16, 3 positions):
    # 10/128 +25.0%, 12/128 +24.6%, 14/128 +13.4%, 14/192 -2.8%, 16 vacuous;
    # the spec-default 8/64 costs +57% on the d11 bench (FI-49 died at
    # +28%). No screen spent. Do-not-retry at this TC without a materially
    # different extension rule (e.g. extending on a non-TT-move criterion).
    # The mechanism is DELETED from csearch.c (set_singular* are accepted
    # no-ops kept for the ABI), so these four are INERT and __init__ refuses
    # SINGULAR=True.
    SINGULAR = False
    SE_MIN_DEPTH = 14
    SE_MARGIN = 192
    SE_BUDGET = 3        # per-line cap, INDEPENDENT of CHECK_EXT_BUDGET

    # FI-59 + FI-60: the ORDERING/HISTORY batch -- the untried mechanism
    # family after extensions and reductions were exhausted (FI-55/63/64 and
    # P-33 all closed or reverted). Two toggles, ONE campaign: both mutate
    # ordering/history only, neither touches the TT or bounds, and each is
    # priced +0-2 alone (batching per the FI-24 same-family precedent, NOT
    # the FI-50/51/52 anti-pattern of ganging independent mechanisms).
    #  FI-59 KILLER_INHERIT -- warm-start an untouched killer slot from two
    #    plies up (same side to move); one 8-byte copy per first-touch node,
    #    no new stage/band, both ordering paths see the same table.
    #  FI-60 QUIET_MALUS_ALL -- a bad-capture/promo cutoff also sweeps the
    #    -depth*depth malus over the quiets already tried (cutter not in the
    #    list, so the bound is nq); no bonus, no killer/counter write. With
    #    HIST_BONUS on the malus is that toggle's bonus, not depth*depth.
    # ARMING DECISION (measured, not planned): FI-59 goes SOLO. Per-toggle
    # cost at d16 (3 positions) -- FI-59 -3.2% nodes (cheaper AND better
    # ordered: the warm killer slot earns its cutoffs), FI-60 **+27.3%**,
    # both +28.7%. FI-60's profile is the one that killed FI-49 (+28%,
    # rejected -3.65) and FI-63 (+10.5%, closed): the extra malus traffic
    # drives history more negative, reshaping LMR/pruning into a bushier
    # tree, on a +0-2 prior. Not worth a fixed-node campaign -- PARKED with
    # this data (mechanism kept at 0, re-measure only if the history
    # gravity/clamp changes). Arming FI-59 alone also keeps attribution
    # clean, per the FI-50/51/52 batch-null lesson.
    # FI-58 (mate killers) is deliberately NOT here either: its own entry
    # prices self-play Elo at ~0 and makes matetrack the accept gate, so it
    # belongs to a matetrack decision, not an Elo campaign.
    # FI-59 VERDICT: SCREEN-KILLED 2026-07-21 (thirty-second candidate vs
    # Old Engine/52, split 2k screen @nodes 1.75M, pooled): -5.21 (49.25%,
    # ptnml 56/242/419/242/41, ratio 0.95, LLR -0.657) -- negative lean on
    # a +0-2 prior, no tranche spent. The two reproducible matetrack
    # declines (-15/-14 found) called it correctly after all: stale killers
    # from two plies up displace the real move in forcing lines, and the
    # -3.2% node saving does not buy that back. LESSON REFINED: matetrack
    # magnitude still does not predict Elo (FI-55), but a REPRODUCIBLE
    # decline is worth heeding even outside a feature's named risk mode --
    # the ambiguity call here was wrong, and the screen was the right
    # instrument to settle it for $2. REVERTED to False (dormant,
    # do-not-retry at this TC); SF's own removal of ply-2 killers now has
    # a local confirmation.
    KILLER_INHERIT = False
    QUIET_MALUS_ALL = False

    # FI-12: keep the history table across game moves, halved, instead of
    # wiping it (P-17 from v24, never tried in the C era). Consecutive
    # positions share most of their quiet-move structure, so a decayed table
    # starts move ordering warm the way the TT already does -- and the
    # TT-warm family is 2-for-2 (P-14 +23.5, P-44 +8.1). Killers and
    # countermoves are deliberately NOT kept: they are ply-indexed, so a
    # shifted root makes them wrong rather than merely stale. Watch the P-23
    # stager, which reads live history -- a warm start shifts early-iteration
    # ordering. SCREEN-NULL 2026-07-22 (thirty-third campaign vs Old
    # Engine/53, nodes@1.75M): +1.74 +/-15 pooled over 2,000 games on two
    # servers (ptnml 50/227/429/251/43, ratio 1.06, LLR +0.055), both halves
    # reading +1.74 -- a clean flat, not a noisy one. No 10k spent.
    # The tree really did get 12.8% cheaper at fixed depth and it bought
    # NOTHING: warm history reaches the same moves sooner, it does not find
    # better ones. That closes the history-refinement vein at 0-for-4
    # (Q-01, FI-04, FI-23, FI-12). Dormant, do-not-retry.
    HIST_KEEP = False
    # HIST_KEEP_ALL (10.12.2026; engine survey 4.7; NULL on box run 1:
    # -2.64 +/- 4.3 over 10,000 games at 1.75M nodes vs CONT_HIST): keep
    # every move-ordering table across game moves -- main, continuation,
    # capture and pawn history and countermoves -- unhalved; killers are
    # still wiped. Overrides HIST_KEEP. Screened with CONT_HIST on (against
    # engine_conthist), because the continuation table is where most of the
    # lost signal sits. All 22 surveyed engines keep histories. The tables
    # are wiped once per game (new_game(), called by match.py's worker and
    # cuci's ucinewgame), so a match does not carry them between games.
    # The tables are per thread. cuci runs every `go` on one thread since
    # 31.12.2026, so they are kept over UCI too; before that they were not.
    # Second test on v72.1, where HIST_BONUS makes old entries fade (the
    # depth^2 bonus of the first test hardly did): engine_re_histkeep.py,
    # UNMEASURED. False = v67 node-exact.
    HIST_KEEP_ALL = False

    # SINGULAR_EXT (10.12.2026; engine survey 4.6). CONFIRMED 14.12.2026:
    # +39.32 +/- 4.0 over 10,000 games at 50+0.5 vs v67 (AWS box, ptnml
    # 74/815/2221/1690/200), after a +49.39 nodes screen. ON since v68
    # (combined run +90.45 +/- 4.2 vs v67).
    # singular extensions as the modern package -- +1 ply for a TT move that
    # every other move fails to match at a lowered beta, multicut when the
    # excluded search still beats beta, and a -1 ply negative extension when
    # the TT move is not singular but its TT score is at or above beta.
    # Depth >= 7, sbeta = tt - 2*depth, verification at (depth-1)/2. P-33's
    # bare +1 was closed on a mate-suite drop alone and never screened; this
    # one is judged by a nodes screen, the mate suite is a diagnostic only.
    # (The old SINGULAR attribute above stays refused: it was P-33.)
    # Nodes at fixed depth 14 over 4 positions: 2,838,078 -> 4,025,538.
    # False = v67 node-exact.
    SINGULAR_EXT = True             # v68 default (combined run +90.45 +/- 4.2)
    # SE_DOUBLE (10.12.2026; needs SINGULAR_EXT). Screen NULL +6.01 +/- 4.1;
    # the 50+0.5 confirm vs SINGULAR_EXT on the AWS box 15.12.2026 read
    # +1.63 +/- 3.9 over 10,000 games: NULL, stays off. A singular
    # TT move whose alternatives fail 16+ cp below sbeta gets +2 ply, 100+
    # cp below (quiet TT move) +3, non-PV only. Weiss +11.52 / +11.18,
    # Simbelmyne +11.86. Screened against engine_singext.py. False =
    # SINGULAR_EXT alone.
    SE_DOUBLE = False
    # SINGEXT_MIN_DEPTH / SINGEXT_MARGIN (14.12.2026, sweep vs SINGULAR_EXT
    # at 1.75M nodes on the AWS box): the depth gate of the singular test
    # and the sbeta drop in cp per ply (sbeta = tt - MARGIN*depth). Only
    # read with SINGULAR_EXT on. 7 / 2 = the screened package. MARGIN 1:
    # NULL +3.65 +/- 4.0 over 10,000 games (null bundle list 2). MIN_DEPTH
    # 6: NULL +3.61 +/- 4.1 over 10,000 games (list 2). MARGIN 3 and
    # MIN_DEPTH 8 not run (box run 2 stopped 15.12.2026).
    SINGEXT_MIN_DEPTH = 7
    SINGEXT_MARGIN = 1.51  # v72 tune; 2 in v68 to v71

    # CORR_FULL (10.12.2026; engine survey 4.5). True/1 REJECTED on the box
    # 12.12.2026: -99.90 +/- 8.2 at 1.75M nodes, its EWMA corrections were too
    # big (mean 64 cp, 47% at the cap). 2 = the damped version:
    # Stockfish's gravity update (bonus gap*depth/8 capped at 256, entries
    # in +-1024, correction sum*25/1024), locally mean 28 cp and 0.1% at the
    # cap. REJECTED too on the AWS box 15.12.2026: -66.63 +/- 8.1 over 3,019
    # games, LLR -8.658. Smaller corrections did not save it, so the loss is
    # in applying a learned correction to this net's pruning eval at all,
    # not in the size. Do not retry without a new reason. Mode 1 as first
    # built:
    # correction history in the common modern form -- pawn, White non-pawn
    # and Black non-pawn tables per side to move, correction (2*pawn + npw +
    # npb)/4 capped at 100 cp, applied to the pruning eval in negamax (and to
    # the qsearch stand-pat only with QS_NNUE on: the tables learn the net's
    # gap; before v69 the default stand-pat was HCE); learned at every depth with Stockfish's rules
    # (not in check, quiet best move, bound agrees with the gap). Wiped once
    # per game. Independent of CORR_HIST (FI-109, pawn-only, prune_eval
    # only), which stays off. 18 of 22 surveyed engines. False = v67
    # node-exact.
    # 3 (29.12.2026, SCREEN PASSED 30.12.2026 vs v71: +41.46 +/- 6.8 over
    # 3,014 games at 1.75M nodes, LLR +6.69, stopped early, so the size reads
    # high; ON in v72): mode 2's tables with the
    # three code differences to the other engines removed: correct the raw
    # eval first and let the TT value replace it, learn against the corrected
    # eval, and let a capture block the update only when it raised alpha.
    # That is the new reason for a retry; docs/engine_survey_corr.md, V1.
    CORR_FULL = 3                # v72 default

    # CORR_START (31.12.2026, UNMEASURED in games): a new game loads the
    # correction tables of CORR_FULL from CORR_START_FILE instead of zeros, so
    # the first moves already have corrections. The file is the average, slot by
    # slot, of the tables at the end of 4,000 of v72's own games, replayed at
    # 100,000 nodes per move. On 2,000 games from other openings it lowered the error of the static eval inside the search by
    # 1.90 +/- 0.04 cp in the first 8 moves and by 0.66 +/- 0.22 cp later; the
    # score error against a 10 to 20 times longer search by 0.46 +/- 0.21 cp;
    # the same move as that search +0.32 +/- 0.30 points. Tables of 2^17 slots
    # were not better than the present 2^14. The file belongs to v72's net and
    # constants: make a new one for a new net. Needs CORR_FULL = 3. A release
    # with this on must ship the file. False = v72 node-exact.
    CORR_START = False
    CORR_START_FILE = os.path.join("data", "corr_start_v72.i16")

    # LMR_CHIST (10.12.2026; engine survey 4.8). CONFIRMED together with
    # CONT_HIST 15.12.2026: +6.95 +/- 4.1 over 10,000 games at 50+0.5 vs v67
    # (AWS box), after a +7.10 nodes screen vs CONT_HIST alone. A quiet
    # move's LMR moves by its summed history (butterfly + both continuation
    # rows) / 256, clamped to +-2 ply (the history bonus here is depth^2,
    # so the sum is small: 8192 never fired). With HIST_BONUS on the bonus is
    # larger and the divisor is HIST_BONUS_CHIST_DIV (4096), not 256.
    # Overrides LMR_HIST for quiets.
    # Screened with CONT_HIST on (engine_lmrchist.py vs engine_conthist.py),
    # since without it only the butterfly term is left. False = v67
    # node-exact.
    LMR_CHIST = True             # v68 default (combined run +90.45 +/- 4.2)

    # IMPROVING (P-04, built for v34; exposed here 13.12.2026; engine survey
    # 4.10). SCREEN ACCEPT H1 15.12.2026 vs v67 at 1.75M nodes (AWS box):
    # +24.29 +/- 7.8 over 3,023 games, LLR +3.518, stopped at the bound so
    # the size is biased high. Its confirm rode in the combined v68 run
    # (SINGULAR_EXT + CONT_HIST + LMR_CHIST + IMPROVING vs v67, 50+0.5,
    # 10,000 games): +90.45 +/- 4.2, CONFIRMED as a bundle. The members
    # alone add to about +46 without IMPROVING, so IMPROVING (or its
    # interplay with singular extensions) carries roughly +44 at the clock;
    # not measured alone. The side to move's static eval beat its
    # own eval two plies up. RFP prunes one ply deeper when improving, the
    # frontier futility margin widens by RFP_MARGIN/2 and LMR adds +1 on
    # quiets when not improving, and PV nodes compute a static eval. Measured
    # once, NULL +0.38 +/- 6.8 over 10k games at 45+0.1 vs v34 on the
    # hand-crafted eval (-56% nodes, +1 ply, nothing gained). Re-screened in
    # the net era: every surveyed engine ties its margins to it. Was
    # hard-pinned off in the setter loop below until v68. False = v67
    # node-exact.
    IMPROVING = True             # v68 default (combined run +90.45 +/- 4.2)

    # PRIOR_CM (13.12.2026; engine survey 4.17). REJECTED 15.12.2026 on the
    # AWS box: -5.42 +/- 4.6 over 8,785 games at 1.75M nodes vs v67, LLR
    # -2.955. The history vein stays closed apart from the confirmed
    # CONT_HIST + LMR_CHIST pair. When
    # a node fails low, the opponent's quiet move that led to it gains
    # depth^2 in the butterfly history (Stockfish's prior-countermove
    # bonus; with HIST_BONUS on it gains that toggle's bonus). Not after a
    # null move or a capture, not in a singular
    # exclusion search. The history-refinement vein here is weak (FI-04,
    # FI-12, FI-23, Q-01, HIST_KEEP_ALL, CAPT_HIST all NULL), so this is the
    # one small history item built, the one with the best prior. False =
    # v67 node-exact.
    PRIOR_CM = False

    # Lazy-SMP worker count. Plain class default -- no environment
    # read; hosts set it on the instance (match.py --smp).
    SMP_WORKERS = 1

    # FI-67: TT-move-first stage in the lazy qsearch path -- search a
    # validated TT move BEFORE gen_noisy/order_moves; a beta cutoff skips
    # both entirely. BENCH-CLASS: gates replicate the move loop verbatim, so
    # ON is node-identical (any bench drift is a bug) and the ship gate is
    # measured NPS + unchanged signature, no A/B slot. The savings population
    # is only bound-mismatch TT hits -- the depth-ungated value cutoff already
    # returns pre-movegen on most cut-capable nodes -- hence the abandon
    # threshold: < ~0.3% NPS means leave it dormant. MEASURED 2026-07-23:
    # node-identity PASSED everywhere (bench 1,122,753 exact with ON, ladder
    # pins exact, 1.55M-node differential over 8 positions x 11 depths clean)
    # but the NPS median over 32 paired d13 ratios was -0.26% -- below the
    # abandon threshold, exactly the shadowing the estimate predicted. The
    # correct implementation buys nothing on this tree. DORMANT, do-not-ship;
    # revisit only if the qsearch TT cutoff ever grows a depth gate. False =
    # v53 byte-exact.
    QS_TTFIRST = False

    # FI-90: qsearch skips a capture whose SEE is negative, at a threshold of
    # exactly 0 -- Stockfish runs a NEGATIVE margin there, because a
    # marginally-losing capture at a horizon node can still be best (the SEE
    # chain prices one square and cannot see the follow-up). The entire
    # affected population is ONE motif: defended BxN at SEE -10 is the only
    # capture class in the open interval (-100, 0); every other losing class
    # sits at -170 or worse and deserves the skip. Not a value-table artifact
    # -- the engine's own Texel fit prices B over N by a LARGER margin (MG
    # 306/322, EG 342/356) than SEE's 320/330. 0 = v55 node-exact; armed
    # value 100. SCREENED NULL twice 2026-07-27: +4.00 +/-15.2 alone, and
    # -2.95 +/-15.2 batched with FB-48 (LLR +0.268 / -0.423, both flat).
    # Closed -- batching two +0-priced items rescued neither. Both screens
    # measured a second change too: the staged picker of the main search sorts
    # captures into good and bad by the same margin.
    QS_SEE_MARGIN = 0

    # FI-103 (R10 wave 1): cut-node aware LMR. A zero-window child, or any
    # non-first child of a PV node, is expected to FAIL HIGH -- reduce it one
    # ply more. Pygin had zero notion of cut nodes; LMR was indexed on two
    # dimensions with three small adjustments against Stockfish's ~eight
    # signals, which is R10's diagnosis for the lane's 2-for-9 record.
    # PRICED +0 ALONE: FI-104 (ttPv) is the counterweight. False = node-exact.
    # SCREENED 2026-07-27: +2.43 +/-15.2 alone (LLR +0.109) -- the
    # foundation is not harmful, but priced +0 and it reads +0.
    # CLOSED 2026-07-31 on the PRE-REGISTERED stopping rule. Reopened after
    # ProbCut showed a 2k screen is triage (this had been closed on +2.43
    # +/-15.2), and rerun TIMED because --nodes was suspected of
    # under-crediting node savings.
    #
    #   pooled  +2.84 +/- 4.6 over 22,000 games (11,000 pairs), nElo +4.22
    #   penta   557 / 2620 / 4515 / 2702 / 606
    #   LLR     +0.870 -> +0.961 -> +1.698 -> +1.391 -> +1.620 of +2.944
    #
    # The rule was: at 10,000 pairs the LLR must be >= +1.9 or stop. It was
    # +1.391. Stopped. Switching to [0,2] post hoc would not have rescued it
    # either -- that reads +1.174, LOWER, because the effect sits between the
    # bounds in both brackets.
    #
    # TWO THINGS BANKED. (1) The instrument hypothesis is FALSIFIED: --nodes
    # read +2.43 and the clock reads +2.84, so ProbCut's +4.11 -> +11.44 gap
    # was specific to ProbCut, NOT general to node-saving changes -- the
    # backlog's --nodes nulls do not need re-reading. (2) A ~+3 effect is not
    # resolvable at any budget we will pay: 22,000 games left the CI at
    # [-1.8, +7.4]. Pick the SPRT bracket to match the expected effect BEFORE
    # the campaign, never after seeing the data.
    #
    # Mechanism stays off. Not "rejected" -- consistently positive across five
    # tranches and never confirmable. Costs 10.5% nodes; if a future change
    # makes the tree cheaper, it is worth one more look.
    CUTNODE_LMR = False

    # FI-104 (R10 wave 1): ttPv -- a node that was ever on a PV reduces LESS,
    # permanently. The counterweight to FI-103, not an independent idea:
    # cut-node reduction prunes hard everywhere, and this is what stops it
    # pruning hard in lines that once mattered. Storage was free (bit 2 of the
    # TT's 16-bit flag word, which carries a 2-bit bound); TT_FLAG masks to the
    # bound at the macro so ~15 existing comparison sites needed no edit.
    # False = node-exact. SCREENED AS THE PAIR 2026-07-29: -0.69 +/-15.2.
    # EBF fell 7.49% (vs -0.76%/+1.85% for the singles -- a real, large
    # interaction) and it did NOT convert to Elo. R10's thesis holds in
    # tree shape and fails in strength.
    TTPV_LMR = False

    # FI-106 (R10): RAZORING -- the fail-LOW side, absent from Pygin entirely
    # (0 refs before 2026-07-29). RFP covers fail-high, frontier futility
    # covers single moves; nothing covered a node whose eval is so far BELOW
    # alpha that no quiet move plausibly rescues it. A verifying QSEARCH
    # confirms before anything is returned -- never a static score, because
    # static forward pruning is what sank FI-18 and FI-23. 0 = node-exact;
    # armed 400 (+250/ply, depth <= RAZOR_DEPTH).
    #
    # ABANDONED ON THE EBF GATE 2026-07-29, before any screen. It cuts nodes
    # hard at FIXED DEPTH and makes the tree grow FASTER per ply:
    #     off          bench 1,461,732   EBF 1.713
    #     margin 400   bench 1,193,315   EBF 1.778  (+3.77%)
    #     margin 600   bench 1,174,896   EBF 1.795  (+4.74%)
    # A one-time saving that worsens the growth rate is the opposite of what
    # razoring claims. Likely mechanism: early fail-low returns seed the TT
    # with shallow bounds, so deeper nodes get worse information and re-search
    # more. Mechanism kept at 0.
    # 01.01.2027: gets its first games (engine_re_razor.py). The same gate spoke
    # against ProbCut, which then gained, and qsearch scores with the net since
    # v69. What it stores is unchanged; new is that it no longer runs inside a
    # singular exclusion search.
    RAZOR_MARGIN = 0
    RAZOR_DEPTH = 3

    # FI-107 (R10): ProbCut -- the fail-HIGH mirror of FI-106, and the one
    # big Stockfish node-saver Pygin has no equivalent of. A shallow search
    # at beta + PROBCUT_MARGIN that fails high is taken as evidence the full
    # search would too. Never static: a qsearch filters, a real reduced
    # search at depth - PROBCUT_RED confirms, and a deeper TT bound vetoes.
    # 0 = off = node-exact; armed 200 at depth >= 5, reduction 4.
    #
    # CONFIRMED 2026-07-30, SPRT ACCEPT: +4.11 Elo over 21,806 games
    # (10,903 pairs), GSPRT[0,4] LLR +2.971 -> ACCEPT H1. Fourth SPRT accept
    # in the program's history, and the first pruning MECHANISM to pay since
    # the search lane was declared exhausted.
    #
    # It was nearly lost twice: the EBF gate said ABANDON (+0.91%) -- a FALSE
    # NEGATIVE, because the gate reads the tree's SLOPE and this is a constant
    # factor (-21.6% nodes at fixed depth, flat growth rate) -- and I then read
    # the SPRT's LLR off the wrong engine and closed it as null. Both are
    # written up in the memory; the operative lesson for this file is that the
    # +15 screen gate is TRIAGE, not the ship threshold.
    # FI-109 (R10, the last item): CORRECTION HISTORY. Static eval is
    # systematically wrong in ways that REPEAT -- for a given pawn structure it
    # reads reliably high or low against what the search then proves. Track
    # that per (side, pawn key) as a depth-weighted EWMA and add it to
    # prune_eval, so RFP, razoring, futility and the null-move gate all get a
    # better number from ONE signal.
    #
    # DISPUTED and that is the point: P-42 measured this at -16.4 in the Python
    # engine at depth ~8. The counter is that FI-25 (+13.52) since proved the
    # prune_eval slot pays in the C core. Pre-registered as a 2k screen.
    #
    # It earns a build despite R10's abandonment rule (FI-105 read null, which
    # by that rule closes the section) because R10's items split by CATEGORY,
    # not by lane: missing-context-SIGNAL items went 0-for-3 (FI-103/104/105),
    # while ABSENT MECHANISMS went 1-for-2 and the winner was FI-107 at +11.44
    # -- shipped with both signal toggles OFF, so it never needed the
    # prerequisites R10 claimed. This is the last absent mechanism in the file.
    #
    # 0 = off = node-exact. The pawn key is computed from scratch inside the
    # gate rather than carried on Board: FI-31's incremental key would add 8
    # bytes to a struct copied at every node, an NPS cost paid even when this
    # is off. Dormant here costs nothing.
    # CLOSED PRE-SCREEN 2026-07-30, no server time spent. The dispute
    # resolves in P-42's favour (it measured -16.4 in the Python engine).
    #
    #   uncapped (+-512cp)  -25.5% nodes, tactics 289 -> 277  (-12)
    #   capped at 64cp      +4.9% nodes,  tactics 289 -> 284  (-5)
    #
    # The -25.5% was not the mechanism working, it was over-pruning driven by
    # an absurd clamp: a historical average was allowed to move prune_eval by
    # half a queen, and all four consumers prune on it at once. Bounded
    # sanely, the correction is BIDIRECTIONAL and costs 4.9% MORE nodes while
    # still losing 5 tactical positions -- worse than baseline on both axes,
    # so there is no path to positive Elo (cf. FI-49, rejected at -3.65 for a
    # node cost alone). Fifth item closed pre-A/B on measurement.
    #
    # WHY IT DOES NOT PAY HERE, which is the transferable part: correction
    # history corrects SYSTEMATIC eval bias. v53's Texel retune refitted 44
    # scalars against game results on Pygin's own self-play -- which is
    # precisely the procedure that removes systematic bias. There is little
    # left for the table to learn. Do not retry unless the eval changes
    # family (an NNUE net would be a different eval, and the argument resets).
    CORR_HIST = False
    CORR_CAP = 64          # max cp the correction may move prune_eval

    PROBCUT_MARGIN = 182   # v72 tune; 193 in v71, 200 in v70
    PROBCUT_DEPTH = 5
    PROBCUT_RED = 4

    # FB-48: contempt is ON by default and every rule draw routes through
    # draw_score -- insufficient material, 50-move, repetition, FI-29's cycle
    # gate, all three qsearch draws. Stalemate does NOT: all five in-tree
    # sites return a literal 0. So with a piece's difference a repetition
    # scores -50 and is correctly avoided while a stalemate -- the same half
    # point -- scores 0. FI-54 makes it persistent (depth-200 TT_EXACT).
    # Ships as ONE edit across both searches; a negamax-only or qsearch-only
    # fix would create a new inconsistency (the FB-40 warning). The ROOT site
    # is deliberately excluded: there n == 0 means the game is over and the
    # value is only reported to the GUI. False = v55 node-exact.
    # SHIPPED 2026-07-27 on a keep-on-null screen: -1.39 +/-15.2 over 2,000
    # games @nodes 1.75M vs Old Engine/55, ptnml [2, 61, 881, 55, 1] -- 88% of
    # pairs in the middle bucket, i.e. almost nothing moved, exactly as a
    # 0.363%-of-nodes endgame-only population predicts. Bench 1,461,732 and
    # the full CE_LADDER are UNCHANGED with it on, so it re-pins nothing.
    SM_CONTEMPT = True

    # R50_CHECK_DRAW (bug hunt 07.11.2026, ON since 20.11.2026 without an
    # A/B): at hmc >= 100 an in-check node with a legal evasion scores the
    # draw instead of playing on (both C sites; only a mate outranks the
    # rule). Off, the search read "mate 2" through a 50-move draw and gave
    # up a rook to dodge a phantom one (numbers in csearch.c at
    # set_r50_check_draw). Adopted as a rules fix: it is what FIDE and
    # match.py's arbiter score, and a screen cannot resolve a population
    # this small. Bench 593,598 either way: no bench node reaches hmc 100.
    R50_CHECK_DRAW = True

    # DEADTAG_PC_FIX (bug hunt 07.11.2026, REJECTED 24.11.2026): FI-115's
    # piece-count tag was packed AFTER the children ran, so it carried the
    # last descendant's count -- 66% of negamax stores over the bench
    # mis-tagged, always low, so dead entries escaped eviction. True recounts
    # at every store that can follow a child search. Bench 593,598 either way.
    # Timed 50+0.5 SPRT vs cengine on x86: -7.87 +/- 5.3 Elo, ACCEPT H0 at
    # 6,046 games. The low tag is load-bearing: FI-115 was measured and won
    # with it, so the "correct" count evicts too much. Stays OFF.
    DEADTAG_PC_FIX = False

    # PROBCUT_SENTINEL_FIX (bug hunt 07.11.2026, NULL 25.11.2026): ProbCut's
    # stage-2 search told its child "the parent played a null move" after a
    # real capture, so NULL_NODOUBLE blocked null move there (448 of 1,359
    # bench stage-2 searches) and the counter-move update was skipped. True
    # passes the capture's from/to. Bench 593,597 on vs 593,598 off.
    # --nodes 1.75M screen, full 10,000 games: -0.31 +/- 4.3 Elo, LLR -0.827,
    # no bound. Correct on paper, invisible in play. Off.
    PROBCUT_SENTINEL_FIX = False

    # ABORT_FAILLOW_KEEP (bug hunt 07.11.2026, NULL 25.11.2026): when an
    # iteration aborts (deadline, go nodes, stop) inside an aspiration window
    # where every searched move failed low, the partial result's move is the
    # one with the highest fail-soft UPPER bound -- unproven, and not the
    # previous depth's best. Measured on 432 node-limited searches (bench +
    # 3 middlegames, 20k-400k nodes): ~2% hit it, and 7 of 8 played moves
    # scored worse at d13 than the previous best (Kiwipete g2h3 -335 vs e2a6
    # -81). True keeps the previous best unless the partial move beat that
    # call's alpha (Stockfish keeps the PV move here). Bench 593,598 either
    # way (fixed depth never aborts); hits --nodes and timed play directly.
    # --nodes 1.75M screen, full 10,000 games: -0.97 +/- 4.2 Elo, LLR -1.187,
    # no bound. The bad moves are real but too rare to move a result. Off.
    ABORT_FAILLOW_KEEP = False

    # PROBCUT_MATE_FIX (bug hunt 21.11.2026, ON since 21.11.2026 without an
    # A/B, a score-correctness fix as Stockfish guards it): a confirmed
    # ProbCut subtracted its margin from mate scores too, returning fake mate
    # distances (29797 = "mate in 203 plies"; 2,376 times over 311 WAC
    # positions at 0.25 s) that parent TT entries then carried as mates. True
    # returns a mate score unchanged. Bench 593,598 either way.
    PROBCUT_MATE_FIX = True

    # TT_MATE_R50 (bug hunt 21.11.2026, ON since 21.11.2026 without an A/B,
    # a score-correctness fix as Stockfish has it): a TT mate stored at a
    # low 50-move clock cut at a node where its k plies no longer fit before
    # the draw (the key has no clock, TT_KEEP_WARM keeps entries all game).
    # Repro: 8/7k/1p6/p6K/P7/8/8/4Q3 b - - 97 120 after its king-move children
    # were searched at hmc 1 played b6b5 (mated in 3) instead of the draw.
    # True skips the cutoff for such entries. Bench 593,598 either way.
    TT_MATE_R50 = True

    # NULL_R50_GATE (bug hunt 21.11.2026; screened 24.12.2026 vs v70: no gain,
    # -3.20 +/- 4.0 over 10,000 games at 1.75M nodes, LLR -2.484, 0.46 short of
    # the reject bound, so it stays off): the null move hands
    # its child a 50-move clock of 0, so the 50-move draw is invisible inside
    # null subtrees: 1kr5/8/7n/4p3/4P2p/1P5P/4B3/4K3 w - - 95 35 plays e2c4
    # at -439 where Kd2 holds the draw. True skips null move at hmc >= 90.
    # Bench 593,598 either way.
    NULL_R50_GATE = False

    # CONT_HIST (re-added 08.12.2026; SCREEN PASSED 09.12.2026: 10+0.1 vs
    # v67, SPRT [0,4] ACCEPT H1 at 3,721 pairs, stopped early, so no effect
    # size; ON since v68, see the confirm below): continuation
    # history in quiet move ordering. One table keyed by the coloured
    # piece-to of the previous move (1-ply) and of our own move before it
    # (2-ply), summed onto butterfly history; quiet cutoffs update it with the
    # butterfly rule. Ordering only: LMR and pruning do not read it (a later,
    # separate toggle). Q-01, the colourless 1+2-ply form, was a dead NULL on
    # the v36 HCE engine (-0.87 +/-6.8 @10k 50+0.20) and was deleted; that
    # verdict is ~130 Elo of ledger and a different eval family old. Costs a
    # 1.18 MB per-thread table. False = v67 node-exact (bench 593,598).
    # Confirm alone 12.12.2026: +3.79 +/- 4.2 (NULL). With LMR_CHIST on top,
    # CONFIRMED 15.12.2026 at +6.95 +/- 4.1 (see LMR_CHIST): the pair ships.
    CONT_HIST = True             # v68 default (combined run +90.45 +/- 4.2)
    # CONT_HIST_46 (18.12.2026, NULL vs v69: +2.75 +/- 4.0 at 1.75M nodes,
    # 9,999 games on the Mac, LLR +0.872, no bound; docs/null_bundle.md list
    # 2; engine survey matrix row 13): two more continuation rows, our own moves 4 and 6 plies back.
    # They join the quiet ordering sum and take the same bonus and malus as
    # rows 1 and 2; LMR_CHIST still reads rows 1 and 2 only. Same table, no
    # new memory. Needs CONT_HIST. False = v69 node-exact.
    CONT_HIST_46 = False
    # THREAT_HIST (18.12.2026; engine survey 4.13): the main history split
    # into four planes by whether the move's from and to squares are
    # attacked by the side not to move. One attack union per negamax node.
    # SCREEN ACCEPT 18.12.2026 on the Mac at 1.75M nodes: +24.57 +/- 7.5
    # over 3,003 games, LLR +3.814, stopped at the 1,500-pair minimum (so
    # the size is biased up; calibration fell back to equal nodes, so its
    # ~1.7% NPS cost was not charged). CONFIRMED 21.12.2026 on the fixed
    # budget: +22.48 +/- 3.9 over 10,000 games at 50+0.5 vs v69 (EPYC 7R32,
    # box run 4), ptnml 70/982/2328/1472/148. Ships in v70.
    # False, with the other v70 changes back at their v69 values = v69.
    THREAT_HIST = True           # v70 default (+22.48 +/- 3.9 vs v69)
    # TT_CUT_BONUS (18.12.2026; survey small items). Screen ACCEPT 21.12.2026
    # at 1.75M nodes vs v69 after its one extension: +5.56 +/- 3.7 over
    # 12,211 games, LLR +2.947. CONFIRMED 23.12.2026 together with KILLER_CLEAR
    # and the pawn-pair net: +4.45 +/- 3.9 vs v70, fixed 10,000 games at
    # 50+0.5. On by default in v71. A TT cutoff that fails
    # high on a quiet TT move gives that move the usual depth^2 main-history
    # bonus (HIST_BONUS, when on, scales this credit with the cutoff bonus).
    # False = v69 node-exact.
    TT_CUT_BONUS = True          # v71 default
    # KILLER_CLEAR (18.12.2026, PROMOTED 22.12.2026 by the cap rule: +3.93
    # +/- 4.0 over 10,000 games at 1.75M nodes vs v70, LLR +1.56, no accept;
    # CONFIRMED 23.12.2026 in the same bundle as TT_CUT_BONUS, on by default
    # in v71; survey small items): every negamax node clears the
    # killers of ply+2 on entry, so grandchildren start from this subtree's cutoffs, not a sibling's.
    # Overlaps KILLER_INHERIT (off), which would then always copy the
    # grandparent's killers. False = v69 node-exact.
    KILLER_CLEAR = True          # v71 default
    # MALUS_SHRINK (18.12.2026, REJECTED 22.12.2026 vs v70: ACCEPT H0 after
    # 3,636 games at 1.75M nodes, -13.10 +/- 6.6, LLR -2.97; survey
    # small items): at a quiet cutoff the quiets tried before the cutter get
    # bonus * 8 / (8 + q) as malus by their place q in the order, not a flat
    # one. Main history and continuation rows. False = v69 node-exact.
    MALUS_SHRINK = False
    # TT_EVAL_EARLY (18.12.2026; SCREEN ACCEPT 20.12.2026 at 10+0.1 vs v69:
    # +14.68 +/- 6.6 over 4,311 games, stopped early; CONFIRMED in the
    # three-change bundle, +24.60 +/- 4.0 over a fixed 10,000 games at
    # 50+0.5; ships in v70): a negamax node
    # that missed the TT writes its static eval as an eval-only entry as
    # soon as it is computed, so early exits (RFP, null move, probcut) no
    # longer make the next visit pay for the net again. Takes only an
    # empty, old, dead or depth<=0 slot. Moves NPS, so timed. False, with the
    # other v70 changes back at their v69 values = v69.
    # Oracle 18.12.2026 (throwaway counting build, bench at d11): net calls
    # 403,589 -> 324,631 (-19.6%), per node 0.468 -> 0.407; nodes
    # 862,766 -> 797,149.
    TT_EVAL_EARLY = True         # v70 default
    # FUT_BEST (18.12.2026, NULL 21.12.2026: -1.46 +/- 4.0 over 10,000 games
    # at 1.75M nodes vs v69, LLR -1.48, negative so not a bundle
    # candidate): when frontier
    # futility prunes quiets at depth 1, the node's fail-soft best rises to
    # the futility value instead of staying at the best searched score.
    # False = v69 node-exact.
    FUT_BEST = False
    # Six quiet-move ideas (30.12.2026, PENDING, 10+0.1 on top of the v72
    # package; csearch.c has the rules). Off = v71 node-exact.
    LMR_TTCAP = False          # late quiets: +1 ply when the TT move captures;
                               # NULL 30.12.2026, +1.60 +/- 3.8, 10,000 games
    LMR_FAILHIGH = False       # +1 ply after three cutoffs at the child ply;
                               # NULL 30.12.2026, -1.91 +/- 3.8, 10,000 games
    LMR_CHECK = False          # late quiet checks are reduced too, 1 ply less;
                               # NULL 30.12.2026, -1.77 +/- 3.9, 10,000 games
    CONT_LMR = False           # an LMR re-search writes the continuation rows;
                               # NULL 30.12.2026, +1.02 +/- 2.7, 20,000 games
    QUIET_HIST_PRUNE = 0       # K: skip a quiet with history < -K * depth;
                               # K 3000 NULL 30.12.2026, -2.47 +/- 3.8, 10,000 games
    # (the sixth is CUTNODE_LMR = 2: NULL 30.12.2026, +0.24 +/- 3.9, 10,000 games)
    # RESEARCH_ADJ (20.12.2026, NULL 21.12.2026: +3.09 +/- 4.1 over 10,000
    # games at 1.75M nodes vs v69, LLR +1.06, in null bundle list 2; engine survey
    # 4.17, JustBot +7.29 / +3.67): a reduced scout that beats alpha is
    # re-searched one ply deeper when it beat the best score by more than
    # 50 cp, one ply shallower when by less than 8 cp. False = v69.
    RESEARCH_ADJ = False
    # ALPHA_RAISE (22.12.2026, NULL the same day: +0.90 +/- 4.0 over 10,000
    # games at 1.75M nodes vs v70, LLR -0.16, null bundle list 2; v70 audit I-02):
    # each time a move raises alpha at a PV node (depth 3 to 11), the moves
    # after it are searched one ply shallower. False = v70.
    ALPHA_RAISE = False
    # MULTICUT_SCORE (20.12.2026, REJECTED 23.12.2026 vs v70: ACCEPT H0 after
    # 5,879 games at 1.75M nodes, -8.22 +/- 5.3, LLR -2.96; engine survey 4.17,
    # Hobbes +5.36 / +4.62): multicut when the exclusion
    # search's score (not only its bound) reaches beta, returning the
    # midpoint of that score and beta. False = v69 node-exact.
    MULTICUT_SCORE = False
    # PROBCUT_STORE (20.12.2026, NULL 23.12.2026 vs v70: +3.40 +/- 4.0 over
    # 10,000 games at 1.75M nodes, LLR +1.24, just under the +1.30 of the cap
    # rule, null bundle list 2; engine survey 4.17,
    # JustBot +4.32): a ProbCut cut stores its verified LOWER
    # bound and the capture in the TT instead of leaving no entry.
    # False = v69 node-exact.
    PROBCUT_STORE = False
    # LMP_CHECK (REJECTED 23.12.2026 vs v70: ACCEPT H0 after 7,997 games at
    # 1.75M nodes, -5.69 +/- 4.6, LLR -2.953; engine survey port 3, JustBot
    # +2.18): late move pruning spares quiet moves that check the king
    # directly. False = v70 node-exact.
    LMP_CHECK = False
    # EVAL_SWING_HIST (20.12.2026, REJECTED 23.12.2026 vs v70: ACCEPT H0 after
    # 3,021 games at 1.75M nodes, -49.67 +/- 7.3, LLR -7.55; the port misses
    # an offset, see csearch.c; engine survey 4.17,
    # JustBot +8.44 at 40+0.4, Hobbes +1.63): the quiet move
    # that led to a node gains or loses butterfly history by the static-eval
    # swing it caused, clamped to [-3, 9]. Needs IMPROVING. PRIOR_CM on the
    # same entry lost 5.42, so the prior is mixed. False = v69 node-exact.
    EVAL_SWING_HIST = False
    # FUT_IMPROVING (21.12.2026, NULL 22.12.2026 vs v70: +0.49 +/- 4.0 over
    # 9,958 games at 1.75M nodes, LLR -0.42, null bundle list 2; v70 audit
    # B-01): the IMPROVING term of frontier futility has the wrong sign, so a
    # node whose eval declines cuts FEWER quiets. 1 = the documented rule
    # (margin 110), 2 = no term (150), 0 = v70 node-exact (190).
    FUT_IMPROVING = 0
    # LMP_DEEP (23.12.2026, screen ACCEPT H1 24.12.2026 vs v70: 6,436 games at
    # 1.75M nodes, stopped early, LLR +2.953; CONFIRMED 24.12.2026: +5.49
    # +/- 3.8 over a fixed 10,000 games at 50+0.5, on top of TT_CUT_BONUS,
    # KILLER_CLEAR and the pawn-pair net and against them; on in v71;
    # engine survey 4.10 item 3): late move pruning at depth 4 to 8 too, after 3 + depth^2 quiets,
    # or half of that (at least 14) when the node is not improving.
    # LMP_FORMULA, when on, replaces these limits. False = v70 node-exact.
    LMP_DEEP = True              # v71 default; not read while LMP_FORMULA is on
    # LMP_FORMULA (25.12.2026, CONFIRMED 27.12.2026: +10.57 +/- 3.7 over a
    # fixed 10,000 games at 50+0.5, on top of the other v71 toggles and a
    # 256-wide net and against them; on by default in v71; v70 audit I-04): one late move pruning limit for depth 1 to 10, 3 + depth^2
    # quiets, halved when the node is not improving (Stockfish's and Obsidian's rule,
    # no floor). It REPLACES the depth 1 to 3 table (6, 10, 14) and LMP_DEEP's
    # limits: with both on LMP_DEEP is never read. Against LMP_DEEP it is
    # tighter at depth 1 to 3 (4, 7, 12 improving; 2, 3, 6 not), has no floor
    # of 14 at depth 4 (9) and adds depth 9 and 10; depth 5 to 8 are the same
    # numbers. Why: the table is the loosest of the engines read. The audit
    # measured -31.6% nodes at depth 14, but 257 WAC positions solved against
    # 261, so the risk is tactical. Stash gained +2.99 and +4.10 from such a
    # formula. Bench 683,814 -> 419,554; on top of the v71 toggles 726,943 ->
    # 581,262.
    # False = LMP_DEEP's limits, then the depth 1 to 3 table.
    LMP_FORMULA = True           # v71 default
    # HIST_BONUS (25.12.2026, SCREEN PASSED on 30.12.2026: +23.35 +/- 6.6 over
    # 3,010 games at 1.75M nodes against v71, LLR +3.995, stopped early, so the
    # size reads high; ON in v72, measured there in the bundle. An earlier screen was cut at
    # 1,966 games, +11.7 +/- 8.8; v70 audit I-08): the bonus of a quiet cutoff is min(170 * depth, 1500) instead of
    # depth^2, for main, continuation and pawn history. With depth^2 the decay
    # term of the update is zero for most updates (19.0% non-zero in the
    # audit's count), so the tables barely forget. Five engines read give 113
    # to 714 at depth 3, against 9 here; Weiss gained +23.19 and +14.72 when
    # it left depth^2. Three things move with it: the LMR_CHIST divisor is
    # HIST_BONUS_CHIST_DIV instead of 256 (the sum it divides grows with the
    # bonus), TT_CUT_BONUS credits the new bonus (at depth^2 it would be 1/57
    # of a cutoff at depth 3), and so do PRIOR_CM and QUIET_MALUS_ALL.
    # THREAT_HIST needs no change: its planes are written with the caller's
    # bonus. Capture history keeps depth^2. Bench 683,814 -> 692,140; on top
    # of the v71 toggles 726,943 -> 552,642. Screen:
    #   python3 match.py NNUE/shims/engine_histbonus.py cengine.py 5000 0 \
    #       --nodes 1750000 --workers 0 --seed 70 --sprt --sprt-min-pairs 1500
    # (seed 71 on the box). Since v71 the defaults have TT_CUT_BONUS,
    # KILLER_CLEAR and LMP_FORMULA on.
    # False = node-exact with the code before it.
    HIST_BONUS = True            # v72 default
    # HIST_BONUS_CHIST_DIV (25.12.2026): the LMR_CHIST divisor while
    # HIST_BONUS is on, handed to set_hist_bonus. Not read while HIST_BONUS
    # is off, so any value is node-exact there. 4096 keeps the LMR history
    # term about as active as it is today: over the bench positions at depth
    # 13 it moves 23.5% of the reduced quiets on the v70 defaults (21.4% with
    # depth^2 and 256) and 9.0% on the v71 toggles (7.7%). 6144, the audit's
    # value and the first build's, moves about half as many (12.0% and 3.7%),
    # which would weaken the confirmed LMR_CHIST inside a screen of the
    # bonus. These are counts, not Elo results; the table is in csearch.c.
    # Range 256..32768, checked before the setter call.
    HIST_BONUS_CHIST_DIV = 3927  # v72 tune; 4096 before it

    # TT_KEEP_MOVE (29.12.2026; PASSED 30.12.2026 at 10+0.1 vs v71, +12.10
    # +/- 5.8 at an early stop; ON in v72): a fail-low
    # store keeps the move that the same position's TT entry already holds,
    # and stores none when there is none. No move of a fail-low node is proven
    # better than another, so its "best" move is a guess that the next visit
    # tries first. Stockfish does the same. False = v71 node-exact.
    TT_KEEP_MOVE = True          # v72 default
    # CYCLE_PV (24.12.2026, PENDING --nodes screen; audit finding L2b2-01): 1 =
    # an open-window node at depth >= 1 stays a PV node when the
    # upcoming-repetition bound (CYCLE_DETECT) raises alpha to beta - 1.
    # Without it the node is searched as a zero-window node, can prune the one
    # quiet move that forces the draw and return less than the draw it has
    # just proved. Rare: it needs the parent's alpha exactly 1 cp from the draw
    # score. 2 (audit finding LEAD-01) = 1, and a depth-0 node with that raise
    # never returns less than the draw (qsearch cannot find the quiet repeating
    # move); this needs no 1 cp match. 0 = node-exact with the code before it.
    CYCLE_PV = 0
    # LAZY_CANTWIN (24.12.2026, PENDING --nodes screen; audit findings L1b2-01
    # and L2b2-02): the lazy eval exits (LAZY_NNUE, QS_LAZY_NNUE) return the
    # cheap material eval without the CANTWIN clamp, so a dead-drawn K+N+N v K
    # reads as +680 and the search avoids the capture that reaches it. True =
    # no lazy exit where the clamp would turn the cheap value into 0. False =
    # node-exact with the code before it.
    LAZY_CANTWIN = False
    # FUT_LMR (23.12.2026, screen ACCEPT H1 vs v70: 8,034 games at 1.75M nodes,
    # stopped early, LLR +2.953; NOT CONFIRMED 24.12.2026: -0.63 +/- 3.8 over a
    # fixed 10,000 games at 50+0.5, on top of TT_CUT_BONUS, KILLER_CLEAR and
    # the pawn-pair net and against them; engine survey 4.10 item 4): futility
    # pruning past depth 1, on the depth left after the late-move reduction (up
    # to 8), margin 100 + 120 per ply. False = v70 node-exact.
    FUT_LMR = False
    # QS_LAZY_BOUND (21.12.2026, NULL 23.12.2026 vs v70: +1.32 +/- 3.9 over
    # 10,000 games at 1.75M nodes, LLR +0.10, null bundle list 2; v70 audit
    # B-07): a lazy qsearch stand-pat returns the bound its 200 cp margin
    # supports instead of the cheap eval itself, which the net contradicts in
    # 42% of the fail-lows. Needs QS_LAZY_NNUE. False = v70 node-exact.
    QS_LAZY_BOUND = False
    # THREAT_HIST_QS (21.12.2026, NULL 23.12.2026 vs v70: +1.60 +/- 4.1 over
    # 10,000 games at 1.75M nodes, LLR +0.22, null bundle list 2; v70 audit
    # B-10): qsearch in check orders its quiet evasions by the threat plane
    # they belong to instead of always "safe to safe". Needs THREAT_HIST.
    # False = v70 node-exact.
    THREAT_HIST_QS = False

    # PAWN_HIST (08.12.2026; NULL 09.12.2026: -1.81 +/-4.3 over the full
    # 10k at 10+0.1 vs v67, SPRT [0,4] LLR -1.61, no decision; kept off,
    # mechanism kept for a re-test on top of CONT_HIST): pawn-structure history
    # in quiet move ordering. A 512-bucket table keyed by the pawn hash, per
    # candidate coloured piece-to, summed onto butterfly history and updated
    # at quiet cutoffs with the butterfly rule. Other engines report it as a
    # small STC gain (+3.5 to +4.4); never tried here before. Ordering only.
    # 768 KiB per thread; the pawn key is computed only when armed.
    # False = v67 node-exact (bench 593,598).
    PAWN_HIST = False

    # QS_NNUE (10.12.2026; ON since v69): the net becomes qsearch's
    # stand-pat too. Since FI-15 the net scored only negamax's static eval and
    # qsearch stood pat on the HCE, so leaf values came from a different eval
    # than the pruning above them. Armed, qsearch's child sites record the
    # lazy accumulator delta and the stand-pat is nn_eval; the FI-03 eval
    # cache then holds one scale at every depth. Costs a forward pass per
    # evaluated qsearch node, so the screen is timed. The FI-106 lazy bound
    # is not applied in qsearch yet (a later, separate toggle).
    # Box run 3 (17.12.2026, v68 core): screen ACCEPT H1 +67.48 +/- 8.4 at
    # 10+0.1 (3,008 games, stopped early), then a fixed 3,200 games at
    # 50+0.5: +78.05 +/- 7.7. The score scale holds: over 399 game
    # positions at depth 9, on vs off regresses with slope 1.015, so the
    # WDL model needs no refit. False = v68 node-exact (bench 718,610).
    QS_NNUE = True               # v69 default (+78.05 +/- 7.7 vs v68)

    # QS_LAZY_NNUE (18.12.2026; SCREEN ACCEPT 20.12.2026 at 10+0.1 vs v69:
    # +7.47 +/- 4.5 over 9,071 games, stopped early; CONFIRMED in the
    # three-change bundle, +24.60 +/- 4.0 over a fixed 10,000 games at
    # 50+0.5; ships in v70): FI-106's lazy bound
    # at the qsearch stand-pat. v69 made every evaluated qsearch node pay a
    # forward pass; when the free incremental eval (material + PST + tempo)
    # is already QS_LAZY_MARGIN past beta or below alpha, the net is skipped
    # and that value stands pat. Never cached in the FI-03 eval slot (it only
    # answers this window), and a lazy node writes no qsearch TT entry
    # except a capture cutoff (a true lower bound). Needs QS_NNUE. The negamax bound measured
    # +13.84 +/- 6.4 (v59). NPS-moving, so the screen is TIMED.
    # False, with the other v70 changes back at their v69 values = v69
    # node-exact (bench 862,766).
    QS_LAZY_NNUE = True          # v70 default
    QS_LAZY_MARGIN = 356         # v72 tune; 257 in v71, 200 in v70

    # CAPT_HIST (10.12.2026; NULL on box run 1: -1.53 +/- 4.3 over 10,000
    # games at 1.75M nodes vs v67; engine survey item 4.4,
    # the old FI-05 idea, never built before): capture history. A table keyed
    # by colour, mover, target square and victim learns which captures cut;
    # captures order on victim class plus that score (a full-strength entry
    # moves a capture by about one victim class) instead of pure MVV-LVA. The
    # SEE split into good and bad captures is unchanged. Updated at every
    # negamax cutoff: the cutting capture gains, every other capture searched
    # at the node loses. Other engines: Simbelmyne +19.86 +/-9.10, Sirius
    # ablation ~19. 16 KiB per thread. False = v67 node-exact (bench 593,598).
    # 2 (01.01.2027, UNMEASURED) = the same with the HIST_BONUS size as bonus.
    # True uses depth^2: a cutoff at depth 10 moves a capture by 6 points
    # against 1024 for one victim class, so the NULL above says little about
    # the idea. Arm: NNUE/shims/engine_re_capthist.py.
    CAPT_HIST = False

    # RFP_BLEND (10.12.2026; NULL on box run 1: -2.50 +/- 4.2 over 10,000
    # games at 1.75M nodes vs v67; engine survey item 4.15):
    # reverse futility returns (eval + beta) / 2 instead of the eval. How far
    # past beta a static eval sits is its least reliable part, and the
    # fail-soft value goes to the parent and the TT. Simbelmyne and Obsidian
    # return the midpoint. False = v67 node-exact (bench 593,598).
    RFP_BLEND = False

    # FH_BLEND (10.12.2026; engine survey item 4.15). Screen ACCEPT H1 +9.26
    # +/- 5.2 (stopped at the bound), but the 50+0.5 confirm on the AWS box
    # 14.12.2026 read +1.53 +/- 4.1 over 10,000 games: NULL, stays off.
    # a negamax fail-high returns (best * depth + beta) / (depth + 1), so
    # the noisy margin past beta shrinks most at shallow nodes. Integral's
    # form (+7.57 STC / +2.04 LTC there). Mates untouched; the value stays
    # >= beta. False = v67 node-exact (bench 593,598).
    FH_BLEND = False

    # NMP_CUT (10.12.2026; REJECTED on box run 1: -4.99 +/- 4.5, ACCEPT H0
    # at 8,912 games, 1.75M nodes vs v67; engine survey item 4.11):
    # null move only at expected cut nodes, with Stockfish's cut/all labels
    # (first child of a cut node is an all node, a reduced scout expects a
    # cut, an unreduced scout or a re-search flips the label). v67's labels
    # call nearly every non-PV node a cut node, so the gate needs the new
    # labels to do anything. Stash: +9.74 STC / +2.99 LTC.
    # False = v67 node-exact (bench 593,598).
    NMP_CUT = False

    # HINDSIGHT (10.12.2026; NULL on box run 1: +1.29 +/- 4.3 over 10,000
    # games at 1.75M nodes vs v67; engine survey item 4.12):
    # hindsight depth adjustment. When the move into a node was searched with
    # a reduced scout, the node compares its static eval with its parent's:
    # a reduction of 3+ plies whose move did not help the opponent (eval sum
    # <= 0) gets a ply back; a reduction of 2+ where both evals favour the
    # side to move by 200+ cp loses one more ply. Stormphrax: +4.33 STC /
    # +11.92 LTC. False = v67 node-exact (bench 593,598). That eval sum has
    # no correction for the net's side-to-move offset (see EVAL_SWING_HIST in
    # csearch.c), so the NULL may not be a fair test. 2 = the same rule with
    # that offset removed: screen ACCEPT H1 23.12.2026 vs v70 (7,419 games at
    # 1.75M nodes, stopped early, LLR +2.961), but NOT CONFIRMED 24.12.2026:
    # -1.60 +/- 3.8 over a fixed 10,000 games at 50+0.5, on top of
    # TT_CUT_BONUS, KILLER_CLEAR and the pawn-pair net and against them.
    HINDSIGHT = False

    # DEPTH1_RESCUE_NODES (15.12.2026): node cap on the depth-1 rescue in
    # _search_impl (the re-arm after a stop or deadline that lands before any
    # root move is finished). Uncapped it ignored the clock: on a mates2000
    # position with eight pawns on the 7th rank, qsearch's promotion tree
    # makes depth 1 cost >2M nodes, and a `go movetime 250` answered after
    # 585 s. Depth-1 cost over 4,000 positions (mates2000 + UHO openings):
    # median 76 nodes, 99.9th pct 40,835, Kiwipete 687; only four promotion
    # setups exceed 400k. 100,000 keeps every normal case (~15 ms at 6M nps);
    # past it the rescue keeps a partial depth-1 move, else legal[0] as v66.
    # 0 = uncapped (v67/v68 behaviour). Host-only: bench is untouched.
    DEPTH1_RESCUE_NODES = 100_000

    # TB_ZEROING_FIX (bug hunt 07.11.2026, ON since 20.11.2026 without an
    # A/B): mirrored onto the embedded engine.py, whose local Syzygy mover
    # never zeroed a won pawn ending and drew it by repetition (details at
    # engine.py tb_zeroing_fix). Only reached with UseTB on and a SyzygyPath
    # set, which matches never use, so no screen could measure it.
    TB_ZEROING_FIX = True
    # Seconds a move must have before UseTB probes at all. A 20 ms move took
    # up to 190 ms when its probe hit a cold table. Host-only, UseTB only.
    TB_MIN_BUDGET = 0.05

    # FI-89: repetition against the ROOT or the pre-root GAME HISTORY draws on
    # the FIRST match, while match.py's arbiter (python-chess
    # can_claim_threefold_repetition) needs the THIRD. True adopts SF's
    # Position::is_draw split -- in-tree matches (k < ply) still draw on the
    # first, matches at or before the root need a second occurrence further
    # back -- at BOTH sites: is_repetition AND FI-29's upcoming_repetition,
    # which has the identical hole and would otherwise keep a false contempt
    # floor at the parent. Engagement is narrow by construction (needs
    # hmc >= ply, i.e. shallow plies in high-halfmove-clock positions --
    # grindy endings and shuffle phases, not ordinary middlegame nodes).
    # False = v55 node-exact. SCREEN-KILLED 2026-07-27: -20.17 +/-15.3,
    # which took the correctness class from 8-for-8 to 8-for-9.
    REP_STRICT = False

    # FI-15 NNUE (Phases 1-5 BUILT-DORMANT 2026-07-18): hybrid NN eval --
    # nn_eval replaces the HCE as negamax's static eval, qsearch stand-pat
    # stays HCE (the old MLP project's -203/-273 lesson; since v69 QS_NNUE
    # moves the stand-pat to the net too, see there), the FI-03 TT eval
    # cache is depth-gated per F49-B02 so the two scales never cross.
    # Architecture: KA8T king-bucketed features + T16 threat vector,
    # 6144->2x256->528->32->32->1 quantized int16/int8 (DESIGN_nnue.md
    # "Phase 1 spec" is the frozen contract; NNUE/README.md has every
    # command). CONFIRMED and ARMED 2026-08-03 with the v4 net: engine_nnue_v4
    # vs Old Engine/57 on a clock 50s+0.20, x86, GSPRT[0,4] ACCEPT H1 at 1,702
    # pairs (3,404 games) -- LLR +2.950, +19.11 +/- 7.8 Elo, ptnml
    # 71/358/691/477/105, ratio 1.36. Ledger +305 -> +324, the second-largest
    # confirmed gain after the v53 Texel retune, and the FIRST net to pay.
    # What changed between v3 (+0.52 +/- 6.8 on the same x86 instrument, i.e.
    # nothing) and v4 was the TRAINING, not the net: same dataset, same
    # dimensions, a cosine LR schedule instead of a flat one took held-out val
    # 0.074417 -> 0.066663. Identical dims means identical NPS, so the whole
    # +19 is judgement, not speed. OWED: an arm64 confirmation -- v3 read
    # +5.70 +/- 4.6 there against +0.52 here, so the architecture spread is
    # real and only x86 has been measured for v4 (risk direction is
    # favourable, arm64 read HIGHER for v3).
    # Net naming convention: NNUE/nets/nnue_vN_<first 12 hex of the file's
    # own sha256>.nnue -- Stockfish's scheme (nn-<12 hex>.nnue), so a net
    # can never be silently swapped for a different net under the same
    # name; vN keeps the human-readable ORDER the hash cannot express
    # (minor bump vN.M for small same-data fixes). NNUE/train.py stamps
    # the hash on at export (config.stamp_net_hash); retired nets move
    # FLAT into "NNUE/Old NNUE/". toy.nnue is the pipeline-proof artifact,
    # not a version, and is exempt from the hash.
    # Only read when USE_NNUE is True (load fails loudly if the file does
    # not exist -- no silent HCE fallback).
    USE_NNUE = True
    NNUE_FILE = os.path.join("NNUE", "nets",
                             "nnue_v18_f9e1138e4a44.nnue")   # v72, 384 wide
    # FI-104. The net's value is a RACE between its better judgement and the
    # nodes that judgement costs: v3 measured +5.70 +/- 4.6 while conceding
    # 30.6% of its nodes to a SIMD build. On a CPU with neither NEON nor AVX2
    # the tail falls back to the scalar loop -- ~3x slower again -- and the
    # deficit swallows the eval whole, so the net makes the engine WORSE. That
    # is a bad default to ship to a machine nobody here has measured. With
    # this True, a scalar build refuses to arm the net and plays the HCE.
    # Set it False to measure the scalar path deliberately (the only reason
    # to want it): a visible in-file line, not a hidden env switch.
    NNUE_REQUIRE_SIMD = True

    # FI-106 (CONFIRMED. Best measurement 2026-07-31: engine_nnue_lazy vs
    # Old Engine/56 -- the CURRENT engine, ProbCut armed on BOTH sides -- on a
    # clock 50s+0.20, arm64, FULL 2,000-game budget with NO early stop:
    # +19.30 +/- 15.3 Elo (52.78%), nElo +29.43, Ptnml 40/203/420/280/57,
    # pair ratio 1.39, 95% lower bound +4.00. Unbiased: the point estimate is
    # not conditioned on crossing a bound.
    # An earlier read of +33.83 was vs v55 with ProbCut off, and STOPPED EARLY
    # at the accept bound -- superseded, and its magnitude was inflated by the
    # stopping rule. x86 was weaker (+5.91 vs v55, 4,000 games); FI-110
    # (31.07.2026) found the AVX2 tail's extra gap is the hardware, not
    # fixable code -- see NNUE/README.md.)
    # v59 (2026-08-10): ISOLATED and CONFIRMED -- same v4 net both sides,
    # this toggle the only difference, vs Old Engine/58: GSPRT[0,4] LLR
    # +2.950 ACCEPT at 2,264 pairs (ptnml 69/509/975/595/116, pooled score
    # 51.99% -> +13.84 +/- 6.4, stopped early so the magnitude is
    # bound-biased). The package numbers above priced NNUE+lazy together;
    # this is the toggle alone, and it pays. Flipped True as v59.
    LAZY_NNUE = True
    # E-04 material-scaled net output: REJECTED 2026-09-11 on the fixed-node
    # screen against the K=50 tree: ACCEPT H0, LLR -2.955, 4,932 games,
    # -10.64 +/- 6.3 (bound-stopped). Mechanism kept, default False. Scales the net's
    # value by (96 + phase) / 120, so 0.8 in a bare endgame. Shapes pruning
    # and TT evals only (qsearch stands pat on the HCE), prior +0-3. Screened on
    # the fixed-node instrument. False = node-exact.
    NNUE_MATSCALE = False
    # E-05 NNUE tempo, cp added to the net's stm-POV value (the HCE paths
    # already add TEMPO; the net path added nothing). CONFIRMED at 15:
    # +25.62 +/-4.2 over a fixed 10,000 games @50+0.5 vs v65. v15's export
    # carries a +29 cp stm offset from rounding l2.weight, and removing it
    # cost ~55 Elo (v15b +5.80 vs v15a +60.46 @10+0.1). 0 = v65 node-exact.
    # 15 moves bench 672,025 -> 593,598. The value belongs to the net: 50 goes
    # with the v17 net and 55 with the v18 net, each only measured with its net.
    NNUE_TEMPO = 55        # v72, v18 net; 50 with v17 (v71), 15 with v15 (v66 to v70)
    LAZY_NNUE_MARGIN = 407     # v72 tune; 322 in v71, 200 in v70
    # NNUE_FINNY (18.12.2026, NULL 20.12.2026: +1.11 +/- 4.3 over 10,000
    # games at 10+0.1 vs v69 on EPYC 7R32, LLR -0.08; engine survey N4):
    # accumulator refresh cache. A king move that changes a perspective's
    # bucket or mirror rebuilt it from scratch (~1 us); armed, each thread
    # keeps one cached accumulator per [perspective][bucket][mirror] and only
    # the pieces that changed since that view was last used are applied.
    # Bit-exact accumulators, so NODE-IDENTICAL: a pure speed change, which
    # only a TIMED run can price (Ethereal +8.60 STC). False = v69.
    NNUE_FINNY = False

    # FAST_SEARCH: csearch.c holds a second copy of the search with the shipped
    # switch values compiled in, about 4% faster and node-identical. It runs
    # only while every switch has its shipped value. So in a TIMED match that
    # tests a switch, set this to False on BOTH sides, or the changed side also
    # pays the speed. Fixed-node tests need nothing.
    FAST_SEARCH = True

    # FI-105. Which shared object to load. Only an instrumented build has any
    # business changing this (NNUE/tools/lazy_probe.py compiles one with
    # -DCS_LAZY_PROBE), and it MUST keep a distinct filename: dyld resolves by
    # name, so a second .so sharing this one's name returns the first image
    # already mapped and the process silently searches with the wrong engine.
    CSEARCH_SO = "csearch.so"

    # v30 time-management / aspiration constants (ports, same values)
    ASPIRATION_MIN_DEPTH = 4
    ASPIRATION_DELTA = 30                    # centipawns; C scores are cp too
    ASPIRATION_FI21 = True                   # FI-21/S10 window policy, v62.
                                             # OFF restores the v61 window
                                             # (flat delta, 2x growth, no
                                             # midpoint pull) for A/B only.
    # ASP_DEPTH_CUT (29.12.2026; NULL 30.12.2026 at 10+0.1 vs v71, -0.87 +/-
    # 4.0 over 10,000 games, stays off): after a
    # fail-high the re-search runs one ply shallower, up to three, and at full
    # depth again after a fail-low or in the full-window fallback. The root
    # move has just proven better than expected, so the re-search mostly pays
    # for an exact score. A mate score adds no cut. The reported depth stays
    # the iteration's. Stockfish, Obsidian and Weiss do this. Python-only.
    # False = v71 node-exact.
    ASP_DEPTH_CUT = False
    SOFT_STOP_STABLE_FRAC = 0.441  # v71 tune; 0.45 in v64 to v70.
                                   # v64 bundle member; 0.45 alone was +2.54 NULL,
                                   # 0.35 was REJECTED at -7.03.
    # How long a PV may get. The EXACT prefix -- the line the search actually
    # proved, from the C triangular table -- is always emitted in full, past
    # this and past any cap (a mate PV must reach the mate). This bounds only
    # the SPECULATIVE TT tail that continues the line after the proven part
    # runs out. It used to be the current DEPTH, which is why every info line
    # came out ~depth plies and looked truncated; raised to the cs_get_pv
    # buffer size on the user's call 2026-07-30 so analysis shows the whole
    # line. The tail still stops on an illegal move, a repetition, or a dry TT,
    # so this is a ceiling and not a target.
    PV_MAX_LEN = 128

    SOFT_STOP_UNSTABLE_FRAC = 0.799  # v71 tune; 0.80 in v70
    # CLOCK_V2: how much of the clock one move may use. The engine owns the
    # rule (clock_budget_ms), and matches and cuci.py both ask it, so a clock
    # change can be tested one side at a time.
    #     moves_to_go = max(CLOCK_FLOOR, CLOCK_HORIZON - own moves played)
    #     budget      = clock / moves_to_go + CLOCK_INC_FRACTION * increment
    # then the clamps below. The old rule (lib/time_manager.py) guesses
    # moves_to_go from the material, spends 0.80 of the increment and left a
    # median of 18.5 s unused at 50+0.5. CONFIRMED 27.12.2026: +16.90 +/- 3.7
    # over a fixed 10,000 games at 50+0.5 with 35 / 18 / 1.0, the untuned
    # values; the three below are from the v71 tune. Two cases take the old
    # rule, because CLOCK_V2 was never measured there: `go movestogo`, and a
    # clock without increment, where it would leave under 1 s after 100 moves
    # of a 3+0 game (the old rule about 23 s; simulated, 28.12.2026).
    # CLOCK_FLOOR 18, which keeps more clock for the moves after 40, was
    # REJECTED on 30.12.2026: -11.24 +/- 6.0 over 4,266 games at 10+0.1.
    # Ceiling: own moves are counted from the moves sent with the position. A
    # GUI that sends a bare FEN each move stays at the first-move share, which
    # is the careful side.
    # False = the old rule. Node-exact at fixed nodes or depth either way.
    CLOCK_V2 = True                # v71 default
    CLOCK_HORIZON = 27.735         # v71 tune
    CLOCK_FLOOR = 13.149           # v71 tune
    CLOCK_INC_FRACTION = 1.145     # v71 tune
    CLOCK_MAX_FRACTION = 0.40      # never more than this share of the clock...
    CLOCK_INC_CAP_FRACTION = 0.90  # ...unless that is under 0.9 of an increment
    CLOCK_PANIC_S = 1.5            # below this clock, in seconds:
    CLOCK_PANIC_FRACTION = 0.50    # at most this share of what is left
    CLOCK_MIN_THINK_S = 0.020      # floor of a budget while the clock allows it
    # CLOCK_FACTORS (31.12.2026, owner's idea, UNMEASURED in games): the time of
    # a move follows the position instead of a fixed share of the budget. v72
    # stops at 0.44, 0.55 or 0.80 of the budget and can never pass it, so a
    # hard move gets under twice the time of a normal one (97th percentile
    # over median at moves 15-30: 1.87, against 2.75 to 5.01 for four rated
    # engines in the same games). With the switch on, after each iteration:
    #     normal = soft_stop_frac * budget
    #     stop at  normal * min(CLOCK_F_CAP, CLOCK_F_SCALE * best * drop * share)
    #     best  = max(STAB_MIN, STAB0 - STAB_STEP * iterations since it changed)
    #     drop  = 1 + DROP_K * (points lost over 3 iterations), in 1/DROP_MAX
    #             .. DROP_MAX: more time while the score falls
    #     share = 1 + NODE_W * (NODE_MID - best move's share of the root nodes),
    #             from depth NODE_TM_MIN_DEPTH: less time for a clear choice
    # and the hard limit becomes CLOCK_F_CAP * normal, inside the same clamps
    # as the budget (CLOCK_MAX_FRACTION; in panic the budget itself).
    # CLOCK_F_SCALE keeps the MEAN time per move at v72's, so a match measures
    # where the time goes and not how much is spent. It has to be refitted
    # whenever another CLOCK_F_ value changes.
    # The values come from 191 positions of rating games, searched to 8M nodes
    # with every iteration recorded (31.12.2026): at the same mean time these
    # rules stop on the move of the long search in 71.9% of the cases, v72's in
    # 69.5% (+2.4 +/- 1.9, and +1.6 when settings are picked on one half and
    # scored on the other). Twice the time under v72's rule reads 71.2%. A
    # proxy, not Elo. Best-move stability and node share carry the gain, the
    # score drop adds 0.3.
    # Only where CLOCK_V2 rules: `go movestogo`, a clock without increment and
    # `go movetime` keep their old rule. Replaces the soft fractions, NODE_TM
    # and EASY_MOVE while it is on. Ceiling: after a ponderhit cuci.py still
    # stops by the old fractions.
    # False = v72 behaviour. Node-exact at fixed nodes or depth either way.
    CLOCK_FACTORS = False
    CLOCK_F_CAP = 4.0
    CLOCK_F_SCALE = 0.784
    CLOCK_F_STAB0 = 2.4
    CLOCK_F_STAB_STEP = 0.15
    CLOCK_F_STAB_MIN = 0.5
    CLOCK_F_DROP_K = 1.4           # per 100 points
    CLOCK_F_DROP_MAX = 2.2
    CLOCK_F_NODE_MID = 0.6
    CLOCK_F_NODE_W = 1.4
    # NODE_TM (10.12.2026; NULL on box run 1, timed 10+0.1 vs v67, 10,000
    # games each: -0.17 +/- 4.6 at scale 1.0, +3.58 +/- 4.6 at 1.35;
    # engine survey item 4.3):
    # node-fraction time management. After each completed iteration from
    # NODE_TM_MIN_DEPTH on, the soft stop fraction (after the stability
    # rule) is multiplied by (NODE_TM_BASE - f) * NODE_TM_SCALE, where f is
    # the share of this move's root nodes spent on the current best move
    # (cs_root_node_frac). The hard limit is unchanged. 20 of 22 strong
    # engines do this: Weiss +11.37 STC / +11.76 LTC, Svart +8.15 / +14.31,
    # Simbelmyne +9.24, Halogen +7.88. The common form is (1.5 - f) * 1.35,
    # but measured here (30 UHO positions, depths 7-12) the mean f is ~0.57,
    # which would make that factor 1.26 on average: more time per move, not
    # better-placed time. SCALE 1.08 centres the mean factor on ~1.0, so
    # the screen measures the allocation only: f 0.9 -> x0.65, f 0.3 ->
    # x1.30. Python-only; the C bookkeeping is always on and node-exact.
    # False = v67 behaviour.
    NODE_TM = False
    NODE_TM_MIN_DEPTH = 7
    NODE_TM_BASE = 1.5
    NODE_TM_SCALE = 1.08
    # Ceiling on the scaled soft fraction: unstable positions (soft 0.80)
    # with a low f would otherwise reach 1.30, so the soft stop never fires
    # and the move eats its whole allocation, reserve included.
    NODE_TM_MAX_FRAC = 0.90
    SOFT_STOP_STABLE_ITERS = 3     # v64 bundle member; 3 alone was +1.01 NULL,
                                   # 1 was REJECTED at -4.52.
    MAX_DEPTH_CAP = 245                       # ID-loop ceiling only. The REAL
                                             # depth limit is the C core's
                                             # CS_MAXPLY=64: negamax returns the
                                             # eval once ply>=64 (arrays g_killers
                                             # /g_seval[64], g_path[64+8]), so the
                                             # engine cannot search past ~64 ply
                                             # no matter this value. At 45+0.1 the
                                             # soft-stop ends near depth ~22, so
                                             # this cap is never reached in play;
                                             # a fixed-depth call >64 just repeats
                                             # identical iterations (safe, the ply
                                             # guard prevents overflow -- P-01
                                             # check exts +<=5 ply graze it, eval
                                             # cut). To truly search deeper, raise
                                             # CS_MAXPLY in csearch.c + resize the
                                             # arrays; this Python constant alone
                                             # does nothing for depth.

    def _eval_fingerprint(self):
        """FB-55: sha1 of the exact eval payload csearch_set_eval and
        _sync_c_params push into csearch.so.

        Mirrors the push below field for field -- if a field is added there
        and not here, the guard silently stops covering it, so keep the two
        in lockstep (the FB-41/FB-42 lesson)."""
        import hashlib
        eng = self._py
        order = [chess.PAWN, chess.KNIGHT, chess.BISHOP,
                 chess.ROOK, chess.QUEEN, chess.KING]
        parts = [
            [v for pt in order for v in eng.mg_tables[pt]],
            [v for pt in order for v in eng.eg_tables[pt]],
            [eng.MG_VALUES[pt] for pt in order],
            [eng.EG_VALUES[pt] for pt in order],
            [eng.PHASE_WEIGHTS[pt] for pt in order],
            [eng.TEMPO, eng.DOUBLED_PAWN, eng.ISOLATED_PAWN, eng.BACKWARD_PAWN],
            list(eng.PASSED_PAWN_MG), list(eng.PASSED_PAWN_EG),
            [eng.MOPUP_MIN_ADV, eng.MOPUP_STRONG_CMD_WEIGHT,
             eng.MOPUP_STRONG_KING_WEIGHT],
            [eng.DOUBLED_PAWN_EG, eng.ISOLATED_PAWN_EG, eng.BACKWARD_PAWN_EG],
            [eng.CONTEMPT, eng.DRAW_AVOID_MARGIN],
            [eng.SIMPLIFY_WEIGHT],
        ]
        blob = ";".join(",".join(str(int(v)) for v in p) for p in parts)
        # Plus everything _sync_c_params pushes (mobility, king safety, rook
        # files, bishop pair, threats, outposts, ...), RECORDED from the call
        # itself rather than re-listed, so a field added there is covered
        # automatically. Without it a second Engine with KING_SHIELD_MG +40
        # constructed silently and changed the first one's d9 search.
        calls = []

        class _Rec:
            def __getattr__(self, name):
                def _call(*args):
                    calls.append((name, [list(a) if hasattr(a, "_length_")
                                         else a for a in args]))
                return _call
        orig = self._pymod._eval_lib
        self._pymod._eval_lib = _Rec()
        try:
            eng._sync_c_params()
        finally:
            self._pymod._eval_lib = orig
        blob += ";" + repr(calls)
        return hashlib.sha1(blob.encode()).hexdigest()[:16]

    def __init__(self):
        self._pymod = _load_pyengine()
        # The param sync below re-runs _sync_c_params, which early-returns
        # when engine.py fell back to pure-Python eval -- csearch.so would
        # then silently keep eval_c.c's COMPILED-IN defaults (which differ
        # from the engine's tuned values). Refuse to construct instead.
        if not self._pymod._USE_C_EVAL:
            raise RuntimeError(
                "engine.py loaded without eval_c.so (pure-Python fallback) "
                "-- cengine's eval-param sync would be skipped. Rebuild via "
                "./setup.sh; if this happens inside a benchmark/match worker "
                "that mixes engine versions in one process, isolate versions "
                "per process (fresh worker per cell).")
        self._py = self._pymod.Engine()      # book + the eval-param oracle
        # Eval toggles under A/B (see class attrs above): applied to the
        # embedded engine BEFORE _sync_c_params pushes them into csearch.so.
        self._py.use_king_shelter = bool(self.USE_KING_SHELTER)
        self._py.use_outpost = bool(self.USE_OUTPOST)
        self._py.tb_zeroing_fix = bool(self.TB_ZEROING_FIX)
        self._py.use_cantwin = bool(self.CANTWIN)          # CW-01 mirror
        # FI-27: mirror simplify too -- flipping USE_SIMPLIFY for its queued
        # re-test must not split the GUI eval bar (evaluate_position -> _py)
        # from the C search's eval. And use_pin_eval is the ONE
        # _evaluate_static input with no C port: a Python-era experiment
        # flipping it would silently desync the oracle -- refuse loudly.
        self._py.use_simplify = bool(self.USE_SIMPLIFY)
        self._py.SIMPLIFY_THRESHOLD = int(self.SIMPLIFY_THRESHOLD)
        assert not self._py.use_pin_eval, \
            "use_pin_eval has no C port; the eval oracle would desync"
        # Their C setters are no-ops now: arming one ran bench at 593,598
        # nodes either way, so an A/B of it would measure nothing.
        assert not (self.SEE_PRUNE or self.HIST_PRUNE or self.SINGULAR), \
            "SEE_PRUNE/HIST_PRUNE/SINGULAR were deleted from csearch.c"
        # _py.__init__ already synced eval_c.so with the toggles at their
        # engine.py defaults; the GUI eval bar (evaluate_position) runs on
        # eval_c.so, so re-push it or USE_OUTPOST=True read +25 there while
        # the C search's HCE read +58 -- the split FI-27 exists to prevent.
        self._py._sync_c_params()

        lib = ctypes.CDLL(os.path.join(_DIR, self.CSEARCH_SO))
        # BUG-04: must match the NEWEST abi whose exports this file calls
        # (abi 100 = set_capt_hist(2); 99 = set_fast_search; 98 = set_rfp_deep_step; 97 = set_corr_start; 96 = set_tt_deadsig, cs_set_root_sig; 95 = set_lmr_ttcap and four more; 94 = set_tune; 93 = set_tt_keep_move, set_corr_full(3); 92 = set_hist_bonus(2); 91 = set_hist_bonus; 90 = set_lmp_formula; 89 = set_lazy_cantwin; 88 = set_cycle_pv(2); 87 = set_cycle_pv; 86 = set_lmp_deep; 85 = set_fut_lmr; 84 = set_hindsight(2); 83 = set_lmp_check; 82 = set_alpha_raise; 81 = set_threat_hist_qs; 80 = set_qs_lazy_bound; 79 = set_fut_improving; 78 = cs_pv_walk; 77 = set_eval_swing_hist; 76 = set_probcut_store; 75 = set_multicut_score; 74 = set_research_adj; 73 = set_fut_best; 72 = set_tt_eval_early; 71 = set_malus_shrink; 70 = set_killer_clear; 69 = set_tt_cut_bonus; 68 = set_threat_hist; 67 = set_cont_46; 66 = set_tt_ways; 65 = set_nn_finny; 64 = set_qs_lazy_nnue; 63 = set_se_params; 62 = set_prior_cm; 61 = set_lmr_chist; 60 = set_corr_full; 59 = set_se_double; 58 = set_singular_ext; 57 = set_hist_keep(2); 56 = cs_root_node_frac; 55 = set_hindsight; 54 = set_nmp_cut; 53 = set_fh_blend; 52 = set_rfp_blend; 51 = set_capt_hist; 50 = set_qs_nnue; 49 = set_pawn_hist; 48 = set_cont_hist live again (CONT_HIST); 47 = set_null_r50; 46 = set_tt_mate_r50; 45 = set_probcut_mate; 44 = set_probcut_cp; 43 = set_tt_pcfix; 42 = set_r50_check_draw; 41 = cs_set_chess960; 40 = E-05 set_nn_tempo; 39 = E-04 set_nn_matscale; 38 = FI-38 set_see_quiet; 37 = FI-38 set_see_scaled; 35 = FI-103/104/106/107 set_cutnode_lmr/ttpv_lmr/razor/probcut) -- bump with csearch_abi.
        if lib.csearch_abi() < 100:
            raise RuntimeError("csearch.so too old -- rebuild via ./setup.sh")
        # FI-27: csearch.so links its OWN eval_c.c -- a shortcut rebuild that
        # touched eval_c without relinking csearch would silently drift the
        # param interface. Same gate engine.py applies to eval_c.so.
        if lib.abi_version() != self._pymod._EVAL_C_ABI:
            raise RuntimeError("csearch.so embeds a stale eval_c ABI -- "
                               "rebuild via ./setup.sh")
        # FI-27: the eval-setter argtypes were declared on eval_c.so's CDLL
        # only; ctypes argtypes live per-handle, so the PRODUCTION path ran
        # untyped. Copy engine.py's declarations onto this handle -- a future
        # signature change now fails loudly here too.
        for _n in ("set_mobility_params", "set_positional_params",
                   "set_mobility_area", "set_outpost_params",
                   "set_phalanx_params", "set_rook_on_7th_params",
                   "set_shelter_params", "set_space_params",
                   "set_storm_params", "set_threats_params",
                   "set_xray_mob"):
            try:
                getattr(lib, _n).argtypes = \
                    getattr(self._pymod._eval_lib, _n).argtypes
            except AttributeError:
                pass
        # FB-04 + FB-18: one process = one config. Checked BEFORE any
        # lib.set_* / eval-sync call -- a rejected second construction must
        # never have already retargeted the process-wide globals under the
        # first instance (the gui.py EvE bug class); the tuple includes
        # TT_BITS (a construction-time free+calloc of the SHARED table) and
        # TT_KEEP_WARM (per-move wipe policy on it).
        global _SYNCED_FINGERPRINT, _SYNCED_PY
        fp = (self.USE_KING_SHELTER, self.USE_OUTPOST, self.USE_SIMPLIFY,
              self.SIMPLIFY_THRESHOLD, self.CHECK_EXT_BUDGET, self.PV_EXACT,
              self.SCORE_HYGIENE, self.EP_FILTER, self.QS_EVICT_MAX,
              self.CB2, self.CANTWIN, self.NULL_VERIFY, self.LMR_HIST,
              self.TT_EVAL_SHARPEN, self.SEE_PRUNE, self.SEE_SCALED_K, self.SEE_QUIET_K2, self.NNUE_MATSCALE, self.NNUE_TEMPO, self.NNUE_FINNY, self.FAST_SEARCH, self.TT_WAYS, self.CONT_HIST_46, self.THREAT_HIST, self.TT_CUT_BONUS, self.KILLER_CLEAR, self.MALUS_SHRINK, self.TT_EVAL_EARLY, self.FUT_BEST, self.RESEARCH_ADJ, self.LMR_TTCAP, self.LMR_FAILHIGH, self.LMR_CHECK, self.CONT_LMR, self.QUIET_HIST_PRUNE, self.ALPHA_RAISE, self.MULTICUT_SCORE, self.PROBCUT_STORE, self.LMP_CHECK, self.FUT_LMR, self.LMP_DEEP, self.LMP_FORMULA, self.HIST_BONUS, self.HIST_BONUS_CHIST_DIV, self.CYCLE_PV, self.LAZY_CANTWIN, self.EVAL_SWING_HIST, self.FUT_IMPROVING, self.QS_LAZY_BOUND, self.THREAT_HIST_QS, self.ROOT_ORDER,
              self.TT_BITS, self.TT_KEEP_WARM, self.HIST_PRUNE,
              self.QS_TT_SHARPEN, self.QS_KEEP_MOVE, self.CYCLE_DETECT,
              self.QS_BETA_NARROW, self.QS_TTM_EXEMPT, self.QS_CHK_D1,
              self.TT_KEEP_EXACT, self.TT_FH_TIGHT, self.TT_R50,
              self.TERM_STORE, self.TT_MATE_CUT, self.ROOT_LMR,
              self.USE_NNUE, self.NNUE_FILE, self.NNUE_REQUIRE_SIMD,
              self.LAZY_NNUE, self.LAZY_NNUE_MARGIN,
              self.TT_DEADTAG, self.TT_DEADSIG, self.TT_GROW,
              self.IIR_WEAK, self.LMR_BADCAP,
              self.NULL_BASE, self.NULL_DIV, self.RFP_MARGIN, self.RFP_DEPTH, self.RFP_DEEP_STEP, self.LMR_DIV,
              self.FUT_MARGIN, self.DELTA_MARGIN,
              tuple(getattr(self, _n) for _n, _ in self._TUNE_C),
              self.NULL_NODOUBLE, self.NULL_EVALR, self.QS_EVASION_CAP,
              self.SINGULAR, self.SE_MIN_DEPTH, self.SE_MARGIN, self.SE_BUDGET,
              self.KILLER_INHERIT, self.QUIET_MALUS_ALL, self.HIST_KEEP,
              self.HIST_KEEP_ALL, self.SINGULAR_EXT, self.SE_DOUBLE,
              self.CORR_FULL, self.CORR_START, self.CORR_START_FILE, self.TT_KEEP_MOVE, self.LMR_CHIST, self.IMPROVING, self.PRIOR_CM,
              self.SINGEXT_MIN_DEPTH, self.SINGEXT_MARGIN,
            self.QS_TTFIRST, self.REP_STRICT, self.QS_SEE_MARGIN,
            self.CUTNODE_LMR, self.TTPV_LMR,
            self.RAZOR_MARGIN, self.RAZOR_DEPTH,
            self.PROBCUT_MARGIN, self.PROBCUT_DEPTH, self.PROBCUT_RED,
            self.CORR_HIST, self.CORR_CAP,
            self.SM_CONTEMPT, self.R50_CHECK_DRAW, self.DEADTAG_PC_FIX,
            self.PROBCUT_SENTINEL_FIX,
            self.PROBCUT_MATE_FIX,
            self.TT_MATE_R50,
            self.NULL_R50_GATE,
            self.CONT_HIST,
            self.PAWN_HIST,
            self.QS_NNUE,
            self.QS_LAZY_NNUE, self.QS_LAZY_MARGIN,
            self.CAPT_HIST,
            self.RFP_BLEND,
            self.FH_BLEND,
            self.NMP_CUT,
            self.HINDSIGHT,
            self.NODE_TM, self.NODE_TM_MIN_DEPTH, self.NODE_TM_BASE,
            self.NODE_TM_SCALE, self.NODE_TM_MAX_FRAC,
              # FB-55: the guard covered 49 TOGGLES and not one EVAL VALUE --
              # a hole exactly where the .so-cross-contamination class bites.
              # csearch.so's eval params are process-wide too, so two engines
              # whose only difference is a retuned scalar (a texel candidate
              # vs the shipped eval -- the commonest same-process pairing in
              # this project) passed the guard and silently shared whichever
              # was constructed FIRST. The pushed vector is hashed, not
              # listed: it is ~1,500 numbers and must not bloat the tuple.
              self._eval_fingerprint())
        if _SYNCED_FINGERPRINT is not None and _SYNCED_FINGERPRINT != fp:
            # the eval sync above already went to eval_c.so, which both share:
            # give the running engine its own values back (the GUI eval bar)
            _SYNCED_PY._sync_c_params()
            raise RuntimeError(
                "cengine: two different Engine configs in one process -- "
                "csearch.so's eval params/toggles are process-wide; run the "
                "second config in its own process")
        _SYNCED_FINGERPRINT = fp
        _SYNCED_PY = self._py
        B = ctypes.c_uint64
        BOARD_ARGS = [B] * 8 + [ctypes.c_int] * 2 + [B]
        lib.cs_search_begin.argtypes = [ctypes.POINTER(B), ctypes.c_int,
                                        ctypes.c_double]
        lib.cs_search_root.argtypes = BOARD_ARGS + [ctypes.c_int] * 3 + \
            [ctypes.c_uint32, ctypes.c_int, ctypes.POINTER(B),
             ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
             ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
        lib.cs_search_root.restype = ctypes.c_uint32
        lib.cs_board_key.argtypes = BOARD_ARGS
        lib.cs_set_root_sig.argtypes = [ctypes.c_uint64] * 4    # TT_DEADSIG
        lib.set_corr_start.argtypes = [ctypes.c_char_p, ctypes.c_int]
        lib.cs_board_key.restype = B
        lib.cs_tt_probe_move.argtypes = BOARD_ARGS
        lib.cs_tt_probe_move.restype = ctypes.c_uint32
        lib.cs_pv_walk.argtypes = BOARD_ARGS + [
            ctypes.c_uint32, ctypes.c_int, ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_int]
        lib.cs_pv_walk.restype = ctypes.c_int
        lib.cs_get_pv.argtypes = [ctypes.POINTER(ctypes.c_uint32),
                                  ctypes.c_int]
        lib.cs_get_pv.restype = ctypes.c_int
        lib.cs_root_node_frac.argtypes = [ctypes.c_uint32]      # NODE_TM
        lib.cs_root_node_frac.restype = ctypes.c_double
        self._lib = lib
        lib.set_check_ext_budget(int(self.CHECK_EXT_BUDGET))   # P-47
        lib.set_pv_exact(1 if self.PV_EXACT else 0)            # PV-02
        lib.set_score_hygiene(1 if self.SCORE_HYGIENE else 0)  # CB-01
        lib.set_ep_filter(1 if self.EP_FILTER else 0)          # EP-01
        lib.set_qs_evict_max(int(self.QS_EVICT_MAX))           # FI-08/Q-03
        lib.set_cb2(1 if self.CB2 else 0)                      # CB-02
        lib.set_cantwin(1 if self.CANTWIN else 0)              # CW-01
        lib.set_lmr_hist(int(self.LMR_HIST))                   # FI-04
        lib.set_tt_eval_sharpen(1 if self.TT_EVAL_SHARPEN else 0)  # FI-25
        lib.set_see_scaled(int(self.SEE_SCALED_K))              # FI-38 (FI-18's setter is a no-op)
        lib.set_see_quiet(int(self.SEE_QUIET_K2))               # FI-38 quiets half
        lib.set_root_order(1 if self.ROOT_ORDER else 0)        # FI-06
        lib.set_null_verify(1 if self.NULL_VERIFY else 0)      # NV-01
        lib.set_tt_bits(int(self.TT_BITS))                     # FI-10 (Hash)
        lib.set_tt_ways(int(self.TT_WAYS))                     # TT_WAYS
        # FI-115: dead-entry tag for TT replacement. Default OFF -- with it
        # off the store path is byte-identical to before (the piece count is
        # stamped into spare bits either way; only the victim rule changes).
        if hasattr(lib, "set_tt_deadtag"):
            lib.set_tt_deadtag(1 if self.TT_DEADTAG else 0)
            lib.set_tt_deadsig(1 if self.TT_DEADSIG else 0)
        # FI-116: growing TT. Default OFF -- on, the table is allocated at
        # TT_BITS but indexed with 20 bits (24 MiB) until it passes 75% full,
        # doubling the active window from there. Must run AFTER set_tt_bits,
        # which sets the allocation the window grows into.
        if hasattr(lib, "set_tt_grow"):
            lib.set_tt_grow(1 if self.TT_GROW else 0)
        lib.set_hist_prune(int(self.HIST_PRUNE))               # FI-23
        lib.set_qs_tt_sharpen(1 if self.QS_TT_SHARPEN else 0)  # FI-30(a)
        lib.set_qs_keep_move(1 if self.QS_KEEP_MOVE else 0)    # FI-30(b)
        lib.set_cycle(1 if self.CYCLE_DETECT else 0)           # FI-29
        lib.set_qs_beta_narrow(1 if self.QS_BETA_NARROW else 0)  # FI-50
        lib.set_qs_ttm_exempt(1 if self.QS_TTM_EXEMPT else 0)    # FI-51
        lib.set_qs_chk_d1(1 if self.QS_CHK_D1 else 0)            # FI-52
        lib.set_tt_keep_exact(int(self.TT_KEEP_EXACT))           # FI-48
        lib.set_tt_fh_tight(1 if self.TT_FH_TIGHT else 0)        # FI-49
        lib.set_tt_r50(1 if self.TT_R50 else 0)                  # FI-53
        lib.set_term_store(1 if self.TERM_STORE else 0)          # FI-54
        lib.set_tt_mate_cut(1 if self.TT_MATE_CUT else 0)        # FI-54
        lib.set_root_lmr(1 if self.ROOT_LMR else 0)              # FI-56
        lib.set_iir_weak(1 if self.IIR_WEAK else 0)              # FI-55
        lib.set_lmr_badcap(1 if self.LMR_BADCAP else 0)          # FI-64
        lib.set_lazy_nnue(1 if self.LAZY_NNUE else 0)            # FI-106
        lib.set_nn_matscale(1 if self.NNUE_MATSCALE else 0)      # E-04
        lib.set_nn_tempo(int(self.NNUE_TEMPO))                   # E-05
        lib.set_fast_search(1 if self.FAST_SEARCH else 0)
        lib.set_nn_finny(1 if self.NNUE_FINNY else 0)            # NNUE_FINNY
        lib.set_lazy_margin(int(self.LAZY_NNUE_MARGIN))          # FI-106
        # FI-15 NNUE (abi 19): load-then-arm. A load failure with USE_NNUE
        # on raises loudly -- a missing/corrupt net must never silently
        # fall back to HCE (the A/B would be mislabeled). set_use_nnue(0)
        # is pushed unconditionally per the FB-06 authority rule.
        lib.nnue_load.argtypes = [ctypes.c_char_p]
        # FI-104: SIMD gate, BEFORE the load so a scalar box never even opens
        # the file. self.USE_NNUE (not the class attr) is what everything
        # downstream reads -- battle_worker.describe_nnue asks the ENGINE, so
        # a disarmed run reports its net as off rather than claiming one it
        # is not playing with. Announced on stderr because a silent downgrade
        # is how an A/B ends up mislabeled.
        if self.USE_NNUE and self.NNUE_REQUIRE_SIMD and hasattr(
                lib, "nnue_kernel_name"):
            lib.nnue_kernel_name.restype = ctypes.c_char_p
            _kern = lib.nnue_kernel_name().decode()
            # The "SCALAR" prefix is the contract (NNUE/nnue.c); verify.py and
            # tools/profile_nnue.py print the same string.
            if _kern.startswith("SCALAR"):
                print(f"!! NNUE disabled: this build has no SIMD dot kernel "
                      f"({_kern}). The node cost would outweigh the eval. "
                      f"Rebuild with ./setup.sh on a NEON/AVX2 host, or set "
                      f"NNUE_REQUIRE_SIMD = False to measure it anyway.",
                      file=sys.stderr)
                self.USE_NNUE = False
        if self.USE_NNUE:
            _np = (self.NNUE_FILE if os.path.isabs(self.NNUE_FILE)
                   else os.path.join(_DIR, self.NNUE_FILE))
            _rc = lib.nnue_load(_np.encode())
            if _rc != 0:
                raise RuntimeError(
                    f"nnue_load({_np!r}) failed (rc={_rc}) -- USE_NNUE "
                    "needs a valid .nnue file (NNUE/README.md: train or "
                    "regenerate the toy net)")
        lib.set_use_nnue(1 if self.USE_NNUE else 0)              # FI-15
        # FB-06: cengine is AUTHORITATIVE over every behavioral C toggle --
        # a stale .so or drifted compiled-in default must not silently change
        # the search. Values = the confirmed ledger state (all defaults, so
        # this is node-identical; the selftest ladder is the drift detector).
        for setter, val in (("set_use_tt", 1), ("set_prune", 1),
                            ("set_qsearch", 1), ("set_order_mode", 1),
                            ("set_iir", 1), ("set_check_ext", 1),
                            ("set_qgen", 1), ("set_qs_tt", 1),
                            ("set_qs_lazy", 1), ("set_staged", 1),
                            ("set_single_reply", 0)):
            getattr(lib, setter)(val)
        lib.set_cont_hist(1 if self.CONT_HIST else 0)               # CONT_HIST
        lib.set_cont_46(1 if self.CONT_HIST_46 else 0)            # CONT_HIST_46
        lib.set_threat_hist(1 if self.THREAT_HIST else 0)          # THREAT_HIST
        lib.set_tt_cut_bonus(1 if self.TT_CUT_BONUS else 0)        # TT_CUT_BONUS
        lib.set_killer_clear(1 if self.KILLER_CLEAR else 0)        # KILLER_CLEAR
        lib.set_malus_shrink(1 if self.MALUS_SHRINK else 0)        # MALUS_SHRINK
        lib.set_tt_eval_early(1 if self.TT_EVAL_EARLY else 0)      # TT_EVAL_EARLY
        lib.set_fut_best(1 if self.FUT_BEST else 0)                # FUT_BEST
        lib.set_research_adj(1 if self.RESEARCH_ADJ else 0)        # RESEARCH_ADJ
        lib.set_lmr_ttcap(1 if self.LMR_TTCAP else 0)              # LMR_TTCAP
        lib.set_lmr_failhigh(1 if self.LMR_FAILHIGH else 0)        # LMR_FAILHIGH
        lib.set_lmr_check(1 if self.LMR_CHECK else 0)              # LMR_CHECK
        lib.set_cont_lmr(1 if self.CONT_LMR else 0)                # CONT_LMR
        lib.set_quiet_hist_prune(int(self.QUIET_HIST_PRUNE))       # QUIET_HIST_PRUNE
        lib.set_alpha_raise(1 if self.ALPHA_RAISE else 0)          # ALPHA_RAISE
        lib.set_multicut_score(1 if self.MULTICUT_SCORE else 0)    # MULTICUT_SCORE
        lib.set_probcut_store(1 if self.PROBCUT_STORE else 0)      # PROBCUT_STORE
        lib.set_lmp_check(1 if self.LMP_CHECK else 0)              # LMP_CHECK
        lib.set_fut_lmr(1 if self.FUT_LMR else 0)                  # FUT_LMR
        lib.set_lmp_deep(1 if self.LMP_DEEP else 0)                # LMP_DEEP
        lib.set_lmp_formula(1 if self.LMP_FORMULA else 0)          # LMP_FORMULA
        if not 256 <= int(self.HIST_BONUS_CHIST_DIV) <= 32768:
            # the C setter falls back to 4096 outside this range, which
            # would make a tune arm silently measure the default
            raise ValueError("HIST_BONUS_CHIST_DIV must be 256..32768")
        lib.set_hist_bonus(1 if self.HIST_BONUS else 0,            # HIST_BONUS
                           int(self.HIST_BONUS_CHIST_DIV))
        lib.set_cycle_pv(int(self.CYCLE_PV))                       # CYCLE_PV
        lib.set_lazy_cantwin(1 if self.LAZY_CANTWIN else 0)        # LAZY_CANTWIN
        lib.set_eval_swing_hist(1 if self.EVAL_SWING_HIST else 0)  # EVAL_SWING_HIST
        lib.set_fut_improving(int(self.FUT_IMPROVING))             # FUT_IMPROVING
        lib.set_qs_lazy_bound(1 if self.QS_LAZY_BOUND else 0)      # QS_LAZY_BOUND
        lib.set_threat_hist_qs(1 if self.THREAT_HIST_QS else 0)    # THREAT_HIST_QS
        lib.set_pawn_hist(1 if self.PAWN_HIST else 0)               # PAWN_HIST
        lib.set_qs_nnue(1 if self.QS_NNUE else 0)                   # QS_NNUE
        lib.set_qs_lazy_nnue(1 if self.QS_LAZY_NNUE else 0,
                             int(self.QS_LAZY_MARGIN))              # QS_LAZY_NNUE
        lib.set_capt_hist(int(self.CAPT_HIST))                      # CAPT_HIST
        lib.set_rfp_blend(1 if self.RFP_BLEND else 0)               # RFP_BLEND
        lib.set_fh_blend(1 if self.FH_BLEND else 0)                 # FH_BLEND
        lib.set_nmp_cut(1 if self.NMP_CUT else 0)                   # NMP_CUT
        lib.set_hindsight(int(self.HINDSIGHT))               # HINDSIGHT
        # FB-19: the six P-26 selectivity knobs, pushed authoritatively too
        # (values = the compiled defaults, so this is a node-identical no-op
        # TODAY; a drifted default or stale .so now fails the ladder instead
        # of silently changing every non-UCI campaign).
        lib.set_rfp(int(self.RFP_MARGIN), int(self.RFP_DEPTH))     # P-26 sweep
        lib.set_rfp_deep_step(int(self.RFP_DEEP_STEP))              # RFP_DEEP_STEP
        lib.set_fut_margin(int(self.FUT_MARGIN))
        lib.set_delta_margin(int(self.DELTA_MARGIN))
        lib.set_lmp(6, 10, 14)
        lib.set_lmr_div(int(self.LMR_DIV))                          # P-26 sweep
        lib.set_null_nodouble(1 if self.NULL_NODOUBLE else 0)       # FI-24a
        lib.set_null_evalr(1 if self.NULL_EVALR else 0)             # FI-24b
        lib.set_qs_evasion_cap(int(self.QS_EVASION_CAP))            # FI-63
        lib.set_singular(1 if self.SINGULAR else 0)                 # P-33
        lib.set_singular_params(int(self.SE_MIN_DEPTH),
                                int(self.SE_MARGIN))                # P-33
        lib.set_singular_budget(int(self.SE_BUDGET))                # P-33
        lib.set_killer_inherit(1 if self.KILLER_INHERIT else 0)     # FI-59
        lib.set_quiet_malus_all(1 if self.QUIET_MALUS_ALL else 0)   # FI-60
        lib.set_singular_ext(1 if self.SINGULAR_EXT else 0)         # 4.6
        lib.set_se_double(1 if self.SE_DOUBLE else 0)               # 4.6
        if not (4 <= int(self.SINGEXT_MIN_DEPTH) <= 16
                and 0 <= int(self.SINGEXT_MARGIN) <= 8):
            # the C setter falls back to 7 / 2 outside these ranges, which
            # would make a sweep shim silently measure the default
            raise ValueError("SINGEXT_MIN_DEPTH must be 4..16 and "
                             "SINGEXT_MARGIN 0..8")
        lib.set_se_params(int(self.SINGEXT_MIN_DEPTH), 2)           # 4.6
        self.push_tune()             # TUNE CONSTANTS, SINGEXT_MARGIN, NULL_*
        lib.set_improving(1 if self.IMPROVING else 0)               # P-04
        lib.set_prior_cm(1 if self.PRIOR_CM else 0)                 # 4.17
        lib.set_corr_full(self.CORR_FULL if self.CORR_FULL in (2, 3)  # 4.5
                          else (1 if self.CORR_FULL else 0))
        self._load_corr_start(lib)                                  # CORR_START
        lib.set_tt_keep_move(1 if self.TT_KEEP_MOVE else 0)         # TT_KEEP_MOVE
        lib.set_lmr_chist(1 if self.LMR_CHIST else 0)               # 4.8
        lib.set_hist_keep(2 if self.HIST_KEEP_ALL                   # FI-12 /
                          else 1 if self.HIST_KEEP else 0)          # 4.7
        lib.set_qs_ttfirst(1 if self.QS_TTFIRST else 0)             # FI-67
        lib.set_rep_strict(1 if self.REP_STRICT else 0)             # FI-89
        lib.set_qs_see_margin(int(self.QS_SEE_MARGIN))              # FI-90
        lib.set_cutnode_lmr(int(self.CUTNODE_LMR))           # FI-103
        lib.set_ttpv_lmr(1 if self.TTPV_LMR else 0)                 # FI-104
        lib.set_razor(int(self.RAZOR_MARGIN), int(self.RAZOR_DEPTH))  # FI-106
        lib.set_probcut(int(self.PROBCUT_MARGIN), int(self.PROBCUT_DEPTH),
                        int(self.PROBCUT_RED))               # FI-107
        lib.set_corr_hist(1 if self.CORR_HIST else 0,
                          int(self.CORR_CAP))                       # FI-109
        lib.set_sm_contempt(1 if self.SM_CONTEMPT else 0)           # FB-48
        lib.set_r50_check_draw(1 if self.R50_CHECK_DRAW else 0)
        lib.set_tt_pcfix(1 if self.DEADTAG_PC_FIX else 0)
        lib.set_probcut_cp(1 if self.PROBCUT_SENTINEL_FIX else 0)
        lib.set_probcut_mate(1 if self.PROBCUT_MATE_FIX else 0)
        lib.set_tt_mate_r50(1 if self.TT_MATE_R50 else 0)
        lib.set_null_r50(1 if self.NULL_R50_GATE else 0)
        # FB-04: entries scored under a PREVIOUS construction's eval params
        # would poison this one (the table is process-global and persistent).
        # First construction: the table is empty, reset is a no-op.
        lib.cs_tt_reset()

        # --- sync every eval parameter from the live engine.py instance --- #
        # 1. mobility/king-safety & friends: csearch.so links its OWN copy of
        #    eval_c.c's globals (whose compiled-in defaults DIFFER from the
        #    engine's values), so re-run _sync_c_params against this library.
        orig = self._pymod._eval_lib
        self._pymod._eval_lib = lib
        try:
            self._py._sync_c_params()
        finally:
            self._pymod._eval_lib = orig
        # 2. base/pawn/mop-up tables for the C static eval.
        eng = self._py
        IA = lambda seq: (ctypes.c_int * len(seq))(*seq)
        order = [chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK,
                 chess.QUEEN, chess.KING]
        lib.csearch_set_eval(
            IA([v for pt in order for v in eng.mg_tables[pt]]),
            IA([v for pt in order for v in eng.eg_tables[pt]]),
            IA([0] + [eng.MG_VALUES[pt] for pt in order]),
            IA([0] + [eng.EG_VALUES[pt] for pt in order]),
            IA([0] + [eng.PHASE_WEIGHTS[pt] for pt in order]),
            eng.TEMPO, eng.DOUBLED_PAWN, eng.ISOLATED_PAWN, eng.BACKWARD_PAWN,
            IA(eng.PASSED_PAWN_MG), IA(eng.PASSED_PAWN_EG),
            eng.MOPUP_MIN_ADV, eng.MOPUP_STRONG_CMD_WEIGHT,
            eng.MOPUP_STRONG_KING_WEIGHT,
        )
        # FI-86: the EG halves, AFTER csearch_set_eval (which defaults them
        # flat and is what builds the taper the first time).
        lib.csearch_set_pawn_eg(eng.DOUBLED_PAWN_EG, eng.ISOLATED_PAWN_EG,
                                eng.BACKWARD_PAWN_EG)
        # 3. contempt draw scoring.
        lib.csearch_set_draw(eng.CONTEMPT, eng.DRAW_AVOID_MARGIN)
        self.contempt = eng.CONTEMPT     # FB-34: fingerprint honesty (cuci
                                         # echoes this; setoption updates it)
        # 4. simplify-at-500 (threshold 0 = off = v36 eval exactly).
        lib.csearch_set_simplify(
            int(self.SIMPLIFY_THRESHOLD) if self.USE_SIMPLIFY else 0,
            int(eng.SIMPLIFY_WEIGHT))

        # --- host-visible state (battle_worker contract) ------------------ #
        # OFF by default (user call 2026-08-29). A book is an opening
        # PREFERENCE, not strength: a GUI or bot operator who wants one says
        # so, and every A/B harness here already sets it explicitly. Silently
        # playing book moves also makes the first plies of an analysis session
        # not the engine's own judgement, which is rarely what is wanted.
        self.use_book = False
        # Tablebase probe (delegated to the embedded engine, root-only), OFF
        # by default like v30. When on, it is additionally gated to
        # *difficult* positions: at ~2.5M nps the search converts clearly
        # won endings on its own faster than the network round-trip, so the
        # probe only fires when the previous search's verdict was NOT
        # already decisive (see TB_DIFFICULT_CP).
        self.use_tb = False
        self.TB_DIFFICULT_CP = 500           # |last score| >= this: skip probe
                                             # (ONLINE probe only -- a local
                                             # file probe is never gated)
        self.syzygy_path = None              # UCI SyzygyPath; forwarded to
                                             # the embedded engine on set
        self.pv_uci = True
        # Lazy SMP: helper search threads inside csearch.so (shared lockless
        # TT, per-thread everything else). Default 1 -- the SMP Elo gain is
        # not yet A/B-measured, so multi-threading is strictly opt-in (set
        # this attr, or the Threads option in cuci.py). CLAUDECHESS_SMP env
        # honored like engine.py.
        # FB-13c: clamp to the C-side ceiling (set_threads clamps at 256
        # silently -- the Python attr must not misrepresent the real count).
        self.smp_workers = min(512, max(1, int(self.SMP_WORKERS)))   # csearch CS_MAX_THREADS
        # FB-53: `go searchmoves ...` restricts the ROOT to a whitelist. The
        # host applies it as a C-level exclusion list, which the book and TB
        # probes below never see -- they run BEFORE the search and used to
        # return an unlisted move, breaking the promise the GUI was given.
        # None = unrestricted; a set of chess.Move = the permitted set.
        self.search_moves = None
        # FB-09: optional node budget (UCI `go nodes N`); None = unlimited.
        self.node_limit = None
        self.nodes_searched = 0
        self.last_score = 0                  # White POV, v30 mate convention
        self.last_depth = 0
        self.last_pv = ""
        # Host-owned abort flag (engine.py's P-05 ownership rule): set by
        # stop(), NEVER cleared by the engine itself -- the host clears it
        # before starting the next search (cuci.py's `go`, experiment.py's
        # _maybe_start_engine). This closes the stop-vs-go race that
        # cs_stop() alone cannot: a stop landing before the search thread
        # reaches cs_search_begin was ERASED there (begin resets the C
        # g_abort), so a `go infinite` + quick `stop` searched to the depth
        # cap and hung the UCI host in search_thread.join().
        self._abort = False
        # v30 live-stats surface (experiment.py's heartbeat reads BOTH of
        # these mid-search): .nodes updates per completed ID depth, and
        # .start_time is the search's perf_counter start.
        self.nodes = 0
        self.start_time = 0.0
        # GUI contract (experiment.py / WebChess): per-completed-depth and
        # final info callbacks, same record dicts v30 emits.
        self.on_depth = None
        self.on_final = None
        self.search_log = []
        # P-35/U-06 knobs, same semantics as engine.py.
        # TIME-POLICY TUNE RESOLVED 2026-07-13 (nineteenth 50+0.20 campaign vs
        # Old Engine/47): base soft-stop 0.60 read +1.29 +/-6.8 (norm +2.79,
        # SPRT LLR -0.009 dead-null) -> REVERTED to 0.55 (v47). Base-frac tuning
        # is exhausted (P-35 +38 -> U-06 +11 -> X-09 null -> 0.60 null); the
        # remaining time-policy idea is U-06 refinement (score-drop panic /
        # second-move gap = FI-22 stage 3), not the base fraction.
        self.soft_stop_frac = 0.55
        self.use_stability_time = True
        # (reentrancy lock is CLASS-level -- see _SEARCH_LOCK below)

    # ------------------------------------------------------------------ #
    # GUI helpers (experiment.py / WebChess use these beyond battle API)
    # ------------------------------------------------------------------ #
    def evaluate_position(self, board):
        """Terminal-aware static eval, White's perspective -- delegated to
        the embedded Python engine. This is the HAND-CRAFTED eval (bit-exact
        with the C search's HCE), NOT the net: with USE_NNUE on (the shipped
        default) the search scores with NNUE, so this reads differently
        (+7 vs +42 raw net in the Two Knights after 3...Nf6)."""
        return self._py.evaluate_position(board)

    @property
    def book_path(self):
        """Book probing is delegated to the embedded engine, so the book
        override (WebChess 'book file' picker) must reach IT, not us."""
        return self._py.book_path

    @book_path.setter
    def book_path(self, value):
        self._py.book_path = value
        # FB-28: engine.py's _resolve_book latches _book_resolved on the
        # first probe; without this reset a BookFile setoption arriving
        # after any `go` silently keeps serving the OLD book (and <empty>
        # could never restore the bundled scan). Invalidate on assignment
        # so every host gets live switching.
        self._py._book_resolved = False
        self._py._book_reader = None

    def _emit(self, record, final=False):
        self.search_log.append(record)
        cb = self.on_final if final else self.on_depth
        if cb is not None:
            cb(record)

    # ------------------------------------------------------------------ #
    # ctypes marshaling helpers
    # ------------------------------------------------------------------ #
    @staticmethod
    def _bargs(board):
        ep = board.ep_square if board.ep_square is not None else -1
        return (board.pawns, board.knights, board.bishops, board.rooks,
                board.queens, board.kings,
                board.occupied_co[chess.WHITE], board.occupied_co[chess.BLACK],
                1 if board.turn else 0, ep, board.clean_castling_rights())

    @staticmethod
    def _key_to_move(key):
        """15-bit C move key -> chess.Move (promo PT ids match python-chess)."""
        if not key:
            return None
        promo = (key >> 12) & 7
        return chess.Move(key & 63, (key >> 6) & 63, promotion=promo or None)

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def _clear_stale_abort(self):
        """FB-10: `_abort` is host-owned (the host clears it before its next
        `go`) -- but a DIRECT API caller who did stop() after a finished
        search would otherwise get an instant garbage move from the next
        call. A set flag with NO search running is by definition stale;
        a stop aimed at a live search is untouched (the lock is held).

        FB-21: while a host-issued `go` is IN FLIGHT (`_go_pending`, set by
        cuci before thread.start()), a set flag is NOT stale -- it is a
        stop that raced the search thread's startup (buffered stdin
        delivers `go\nstop` before the child runs a bytecode). Erasing it
        here made `go infinite` + quick `stop` search to the depth cap
        with the host wedged in join(). The pending window closes below,
        once the flag has been sampled by the starting search."""
        if getattr(self, "_go_pending", False):
            return
        if self._abort and not Engine._SEARCH_LOCK.locked():
            self._abort = False

    def _root_men(self, board):
        """Tell the C core what the root still has (FI-115, TT_DEADSIG)."""
        self._lib.cs_set_root_pc(int(bin(board.occupied).count("1")))
        if self.TT_DEADSIG:
            self._lib.cs_set_root_sig(
                board.pawns, board.occupied_co[chess.WHITE],
                board.occupied_co[chess.BLACK], board.clean_castling_rights())

    def _load_corr_start(self, lib):
        """CORR_START: hand the start tables to the C core, or switch them off."""
        if not self.CORR_START:
            lib.set_corr_start(None, 0)
            return
        if self.CORR_FULL != 3:
            raise ValueError("CORR_START needs CORR_FULL = 3")
        with open(os.path.join(_DIR, self.CORR_START_FILE), "rb") as f:
            t = f.read()                 # int16, little-endian
        if not lib.set_corr_start(t, len(t)):
            raise ValueError(f"{self.CORR_START_FILE}: wrong size {len(t)}")

    def new_game(self):
        """A new game starts: HIST_KEEP, HIST_KEEP_ALL, CORR_HIST and
        CORR_FULL (on in v72) wipe their kept tables once (every search thread, at its next search). A
        no-op for every other setting. CORR_START loads its file instead of zeros.
        match.py's worker and cuci's ucinewgame call it."""
        self._lib.cs_new_game()

    def get_best_move(self, board, depth):
        self._root_men(board)
        self._clear_stale_abort()
        self._go_pending = False             # FB-21: window closed
        return self._search(board, None, depth)

    def get_best_move_timed(self, board, time_limit, max_depth=245,
                            hard_limit=None):
        self._root_men(board)
        # Default = MAX_DEPTH_CAP so the clock, not the cap, is the limit --
        # the old default of 10 silently capped ad-hoc timed searches (the C
        # core passes depth 10 in well under a second).
        self._clear_stale_abort()            # FB-10
        self._go_pending = False             # FB-21: window closed
        return self._search(board, time_limit, max_depth, hard_limit)

    def clock_budget_ms(self, board, my_ms, opp_ms, inc_ms, overhead_ms=40,
                        movestogo=None):
        """Milliseconds this move may use, from the raw clocks. See CLOCK_V2."""
        if (not self.CLOCK_V2 or inc_ms <= 0
                or (movestogo is not None and movestogo > 0)):
            from time_manager import calculate_move_time    # lib/, on the path
                                                            # since engine.py
            return calculate_move_time(board, my_ms, opp_ms, inc_ms,
                                       overhead_ms=overhead_ms,
                                       movestogo=movestogo)
        clock = max(0, my_ms) / 1000.0
        inc = max(0, inc_ms) / 1000.0
        usable = clock - overhead_ms / 1000.0
        if usable <= self.CLOCK_MIN_THINK_S:
            return max(0.001, usable) * 1000.0      # nearly out: what is left
        moves_to_go = max(1.0, self.CLOCK_FLOOR,
                          self.CLOCK_HORIZON - len(board.move_stack) // 2)
        b = clock / moves_to_go + inc * self.CLOCK_INC_FRACTION
        if clock < self.CLOCK_PANIC_S:
            b = min(b, usable * self.CLOCK_PANIC_FRACTION)
        cap = max(usable * self.CLOCK_MAX_FRACTION,
                  min(usable, inc * self.CLOCK_INC_CAP_FRACTION))
        return max(self.CLOCK_MIN_THINK_S, min(b, cap, usable)) * 1000.0

    def clock_hard_s(self, budget_ms, my_ms, inc_ms, overhead_ms=40,
                     movestogo=None):
        """The hard limit in seconds that goes with a clock_budget_ms budget,
        or None where the budget itself is the limit. See CLOCK_FACTORS."""
        if (not self.CLOCK_FACTORS or not self.CLOCK_V2 or inc_ms <= 0
                or self.soft_stop_frac is None
                or (movestogo is not None and movestogo > 0)):
            return None
        usable = (my_ms - overhead_ms) / 1000.0
        budget = budget_ms / 1000.0
        if my_ms / 1000.0 < self.CLOCK_PANIC_S:
            return budget
        cap = max(usable * self.CLOCK_MAX_FRACTION,
                  min(usable, inc_ms / 1000.0 * self.CLOCK_INC_CAP_FRACTION))
        return max(budget, min(
            cap, budget * self.soft_stop_frac * self.CLOCK_F_CAP))

    def _clock_factor(self, stab_iters, scores, share):
        """CLOCK_FACTORS: this move's time as a multiple of a normal move's.
        `scores` are the finished iterations' (side to move), `share` the best
        move's share of the root nodes, or None while it says nothing."""
        x = max(self.CLOCK_F_STAB_MIN,
                self.CLOCK_F_STAB0 - self.CLOCK_F_STAB_STEP * stab_iters)
        drop = (scores[-4] if len(scores) > 3 else scores[0]) - scores[-1]
        x *= min(self.CLOCK_F_DROP_MAX,
                 max(1.0 / self.CLOCK_F_DROP_MAX,
                     1.0 + self.CLOCK_F_DROP_K * drop / 100.0))
        if share is not None:
            x *= max(0.2, 1.0 + self.CLOCK_F_NODE_W
                     * (self.CLOCK_F_NODE_MID - share))
        return min(self.CLOCK_F_CAP, self.CLOCK_F_SCALE * x)

    def get_best_move_clock(self, board, wt, bt, wi, bi):
        """Search on the raw clocks (ms). battle_worker.py and odds.py call this
        in a timed game when an engine has it. Depth cap 30 is match.py's."""
        my, opp, inc = (wt, bt, wi) if board.turn else (bt, wt, bi)
        budget = self.clock_budget_ms(board, my, opp, inc)
        hard = self.clock_hard_s(budget, my, inc)
        return self.get_best_move_timed(board, budget / 1000.0, 30,
                                        *([] if hard is None else [hard]))

    def stop(self):
        """Host-requested abort (UCI `stop`): the search unwinds and the
        driver returns the best move found so far.

        Two signals, covering both sides of the race with the search start:
        `_abort` survives cs_search_begin (which clears the C-side g_abort),
        so a stop that lands BEFORE the search thread arms the C search still
        aborts at the ID loop's next depth check instead of being lost. The
        host clears `_abort` before its next search (see __init__)."""
        self._abort = True
        self._lib.cs_stop()

    # ------------------------------------------------------------------ #
    # Iterative deepening driver (port of v30's get_best_move_timed loop)
    # ------------------------------------------------------------------ #
    # PROCESS-wide, not per-instance: csearch.so's search state (deadline,
    # abort flag, game-history keys, TT generation) is per-PROCESS, so the
    # serialization must be too. A per-instance lock let gui.py's
    # Engine-vs-Engine mode (TWO Engine instances, one csearch.so) race:
    # instance B's cs_search_begin cleared the shared abort flag while
    # instance A was still unwinding its deadline abort, so A's root loop
    # accepted a garbage-scored move as best and PLAYED it (the observed
    # "[19] c6d8 ... [Final] h6e6" queen blunder).
    _SEARCH_LOCK = threading.Lock()

    def _search(self, board, time_limit, max_depth, hard_limit=None):
        """Serialized search entry: LAST CALLER WINS. If any Engine in this
        process starts a search while one is running (host bugs observed in
        both experiment.py and gui.py EvE), abort the in-flight search and
        take over once it fully unwinds."""
        if not Engine._SEARCH_LOCK.acquire(blocking=False):
            self._lib.cs_stop()              # old search unwinds within ms
            Engine._SEARCH_LOCK.acquire()    # serialized takeover
        try:
            if hard_limit is None:           # test arms override this with three
                return self._search_impl(board, time_limit, max_depth)
            return self._search_impl(board, time_limit, max_depth, hard_limit)
        finally:
            Engine._SEARCH_LOCK.release()

    def _search_impl(self, board, time_limit, max_depth, hard_limit=None):
        t0 = time.perf_counter()
        prev_verdict = self.last_score       # previous MOVE's score (TB gate)
        if self._tb_carry is not None:
            # The previous move was a tablebase answer. Its last_score is the
            # table's display score (1000 or 2000), not a search verdict:
            # read as one, it switched the online probe off for the next
            # move of the very ending the table had just answered. Carry the
            # verdict from before it, unless last_score was reset since.
            if self.last_score == self._tb_carry[1]:
                prev_verdict = self._tb_carry[0]
            self._tb_carry = None
        self.nodes_searched = 0
        self.nodes = 0
        self.start_time = t0                 # heartbeat NPS reads this live
        self.last_score = 0
        self.last_depth = 0
        self.last_pv = ""
        self.search_log = []

        # Chess960: the C core encodes castling exactly as this board does --
        # king-takes-own-rook on a chess960 board, e1g1 on a standard one --
        # so the 15-bit keys it hands back ARE python-chess moves either way.
        # Set per search, before any C call: the flag is process-wide and a
        # host may alternate standard and 960 games between searches.
        chess960 = bool(board.chess960)
        self._lib.cs_set_chess960(1 if chess960 else 0)

        legal = list(board.legal_moves)
        if not legal:
            return None

        # FI-09(a): forced move -> play it instantly, bank the whole budget.
        # A single legal reply cannot be improved by search, book, or TB, so
        # short-circuit them all. last_score carries the prior verdict forward
        # (like the book path) so the TB difficulty gate stays armed.
        if self.SINGLE_REPLY_INSTANT and len(legal) == 1:
            only = legal[0]
            self.nodes_searched = self.nodes = 0
            self.last_depth = 0
            self.last_score = prev_verdict
            self.last_pv = only.uci()
            record = {"depth": 0, "move": only.uci(), "score": 0, "nodes": 0,
                      "time_ms": 0, "pv": only.uci()}
            self._emit(record)
            self._emit(dict(record, final=True), final=True)
            return only

        # Opening book (delegated; instant when it hits, like v30). Never in
        # Chess960: a Polyglot book is a standard-chess object -- its keys
        # only encode corner-rook castling rights, so a 960 position would
        # either miss or alias a standard one it merely resembles.
        if self.use_book and not chess960:
            self._py.use_book = True
            book = self._py._book_move(board)
            if (book is not None and self.search_moves is not None
                    and book not in self.search_moves):
                book = None          # FB-53: not in the permitted set -- fall
                                     # through to the restricted search
            if book is not None:
                # UCI hosts surface the move via the info pv (a bare depth-0
                # line was indistinguishable from a no-move result); depth
                # stays 0 + "book": True as the machine-readable marker.
                self.last_pv = book.uci()
                record = {"depth": 0, "move": book.uci(), "score": 0,
                          "nodes": 0, "time_ms": 0, "book": True,
                          "pv": book.uci()}
                self._emit(record)
                self._emit(dict(record, final=True), final=True)
                # FI-27: keep the TB difficulty gate armed across book moves
                # (last_score=0 would force a probe on the first post-book
                # move regardless of how decisive the game already is).
                self.last_score = prev_verdict
                return book

        # Tablebase probe (root-only, delegated to the embedded engine which
        # already skips trivial wins / insufficient material / too many
        # pieces). cengine adds the DIFFICULTY gate: if the previous move's
        # search verdict was already decisive, the search converts on its
        # own faster than the network round-trip -- skip the probe.
        # LOCAL first, and UNGATED. The difficulty gate below exists to avoid
        # paying a network round-trip for a position the search already wins
        # on its own; a local file probe reads every legal move's child from
        # disk and needs 1 to 20 ms warm, up to 160 ms for a table's first use
        # (busy Mac, 21.12.2026), so that trade does not apply and skipping it
        # would only lose exact play. The one exception is a budget the probe
        # itself could overrun: below TB_MIN_BUDGET the move goes to the
        # search. <=5 men is what the shipped .rtbw/.rtbz set covers; 6-7
        # still go to Lichess, which hosts tables we do not carry, and keep
        # the gate.
        tb = None
        # TB_LOCAL_MAX_PIECES is None until the first probe detects it from
        # disk (66a53a8 made the pin lazy); comparing against None raised
        # TypeError and turned EVERY UseTB search into bestmove 0000. None
        # means "unknown yet" and must fall through to the probe, which does
        # its own detection and its own piece-count gate (engine.py:2476).
        tb_ok = self.use_tb and (time_limit is None
                                 or time_limit >= self.TB_MIN_BUDGET)
        if tb_ok:
            _cap = self._py.TB_LOCAL_MAX_PIECES
            if _cap is None or board.occupied.bit_count() <= _cap:
                tb = self._py._tb_probe_local(board)
        if tb is None and tb_ok and abs(prev_verdict) < self.TB_DIFFICULT_CP:
            self._py.use_tb = True
            tb_to = self._py.tb_timeout
            if time_limit is not None:
                tb_to = min(tb_to, max(0.0, time_limit * 0.5))
            tb = self._py._tb_probe(board, tb_to)

        # De-nested on purpose: this consumes whichever probe produced `tb`.
        # It used to sit INSIDE the online branch, so once the local probe
        # started answering first, the verdict was computed and then thrown
        # away -- the engine played its own search move and reported +448 in a
        # position the tablebase had just called drawn.
        if (tb is not None and self.search_moves is not None
                and tb[1] not in self.search_moves):
            tb = None                # FB-53: same rule as the book above
        if tb is not None:
            wdl, tb_move = tb                # move already verified legal
            score_white = ((wdl if board.turn == chess.WHITE else -wdl)
                           * self._py.TB_SCORE_UNIT)
            self.last_score = score_white
            self._tb_carry = (prev_verdict, score_white)
            self.last_pv = tb_move.uci()
            record = {"depth": 0, "move": tb_move.uci(),
                      "score": score_white, "nodes": 0, "time_ms": 0,
                      "tb": True, "wdl": wdl, "pv": tb_move.uci()}
            self._emit(record)
            self._emit(dict(record, final=True), final=True)
            return tb_move

        # TT retention: v30's rule wiped on every irreversible root move
        # (halfmove_clock == 0); P-14 keeps the table warm instead (see the
        # class attr). With the toggle off this is v32's exact behavior.
        if board.halfmove_clock == 0 and not self.TT_KEEP_WARM:
            self._lib.cs_tt_reset()

        # Game-history keys for repetition detection: positions BEFORE the
        # root, most recent first, only as far as the halfmove clock reaches.
        hist = []
        h = board.copy()
        for _ in range(min(board.halfmove_clock, len(h.move_stack))):
            h.pop()
            hist.append(self._lib.cs_board_key(*self._bargs(h)))
        arr = (ctypes.c_uint64 * max(1, len(hist)))(*hist)
        # FB-29: node-limited searches force 1 thread HERE (the C budget
        # counts main-thread nodes only, and `go nodes` exists for
        # determinism) -- cuci's guard at go-parse time was dead code, this
        # push used to clobber it when the search started.
        self._lib.set_threads(1 if self.node_limit
                              else int(self.smp_workers))  # Lazy SMP
        # FB-09: node budget (0 = unlimited); node-identical when unset.
        self._lib.set_node_limit(
            ctypes.c_uint64(int(self.node_limit) if self.node_limit else 0))
        # FB-11: book/TB/history setup time comes OUT of the budget -- the C
        # deadline armed below must not extend the move past the allocation
        # (a 2s TB stall on a 3s budget used to spend 5s). Sub-5ms setup
        # (the normal path) is left alone: bit-identical clock behavior.
        if time_limit is not None:
            setup = time.perf_counter() - t0
            if setup > 0.005:
                # FB-24: floor never EXCEEDS the original budget (a 20ms
                # zeitnot allocation must not become 50ms)...
                time_limit = max(min(time_limit, 0.05), time_limit - setup)
                if hard_limit is not None:
                    hard_limit = max(time_limit, hard_limit - setup)
                # ...and elapsed restarts here so the ID loop's soft-stop
                # doesn't subtract the setup a SECOND time (v30 never
                # mutated the budget; the port double-counted).
                t0 = time.perf_counter()
        # 0.0 means "no deadline" to the C side, so a limit of exactly 0 (or
        # below) must not arrive as 0.0: it ran depth 1 with no bound at all.
        self._lib.cs_search_begin(arr, len(hist),
                                  0.0 if time_limit is None
                                  else max(float(hard_limit or time_limit),
                                           1e-6))

        bargs = self._bargs(board)
        hmc = board.halfmove_clock
        best_key = 0
        prev_score = None
        reached_depth = 0
        nodes = 0
        # U-06 stability tracking (port)
        stab_prev = None
        stab_iters = 0
        stab_changed = False
        easy_iters = 0                       # FI-09(b): easy-move streak
        scores = []                          # CLOCK_FACTORS: per iteration

        for depth in range(1, min(max_depth, self.MAX_DEPTH_CAP) + 1):
            if self._abort:
                break        # host stop() landed before/between C calls; the
                             # C-side g_abort covers stops DURING a cs_search_
                             # root call -- this covers the gaps around them
            key, score, nodes, done, aborted, second = self._root_aspiration(
                bargs, depth, best_key, prev_score, hmc)
            if aborted:
                # v30 partial-iteration rule: the PV move is searched first,
                # so >= 1 completed root move means the partial result is
                # same-or-better than the previous depth's move.
                if done >= 1 and key:
                    best_key = key
                    if depth == 1:
                        # No earlier depth exists: without this the move went
                        # out with depth 0 and score 0, and the match referee
                        # read that 0. Depth 1 has the full window, so a
                        # finished root move's score is exact (the rescue
                        # below applies the same rule).
                        prev_score = score
                        reached_depth = 1
                break

            # completed iteration
            if stab_prev is not None:
                if key == stab_prev:
                    stab_iters += 1
                    stab_changed = False
                else:
                    stab_iters = 0
                    stab_changed = True
            stab_prev = key
            # FI-09(b): easy-move streak -- best clearly ahead of the field
            if (self.EASY_MOVE and depth >= self.EASY_MIN_DEPTH
                    and second > -CS_INF
                    and score - second >= self.EASY_MARGIN_CP):
                easy_iters += 1
            else:
                easy_iters = 0
            best_key = key
            prev_score = score
            scores.append(score)
            reached_depth = depth
            self.nodes = nodes               # live-stats heartbeat surface

            # live search info (GUI contract), v30's record shape
            if self.on_depth is not None or self.on_final is not None:
                dmv = self._key_to_move(key)
                self.last_pv = self._extract_pv(board, dmv,
                                                self.PV_MAX_LEN)
                self._emit({
                    "depth": depth,
                    "move": dmv.uci() if dmv else "----",
                    "score": self._white_v30(score, board.turn),
                    "nodes": nodes,
                    "time_ms": int((time.perf_counter() - t0) * 1000),
                    "pv": self.last_pv,
                })

            if abs(score) > CS_MATE_THRESH:
                break                        # forced mate found
            if time_limit is not None:
                elapsed = time.perf_counter() - t0
                if hard_limit is not None:                  # CLOCK_FACTORS
                    f = (self._lib.cs_root_node_frac(key)
                         if depth >= self.NODE_TM_MIN_DEPTH else -1.0)
                    if elapsed >= min(
                            hard_limit, self.soft_stop_frac * time_limit
                            * self._clock_factor(stab_iters, scores,
                                                 f if f >= 0.0 else None)):
                        break
                    continue
                soft = self.soft_stop_frac
                if soft is not None and self.use_stability_time:
                    if stab_changed:
                        soft = self.SOFT_STOP_UNSTABLE_FRAC
                    elif stab_iters >= self.SOFT_STOP_STABLE_ITERS:
                        soft = self.SOFT_STOP_STABLE_FRAC
                # NODE_TM: scale by the best move's share of the root nodes
                if (soft is not None and self.NODE_TM
                        and depth >= self.NODE_TM_MIN_DEPTH):
                    f = self._lib.cs_root_node_frac(key)
                    if f >= 0.0:
                        soft = min(soft * (self.NODE_TM_BASE - f)
                                   * self.NODE_TM_SCALE, self.NODE_TM_MAX_FRAC)
                # FI-09(b): a dominant move banks even more of the clock
                if (soft is not None and self.EASY_MOVE
                        and easy_iters >= self.EASY_ITERS):
                    soft = min(soft, self.EASY_FRAC)
                if elapsed >= time_limit or (
                        soft is not None and elapsed >= soft * time_limit):
                    break

        if not best_key:
            # A stop that lands before depth 1 completes (`go` + `stop` back
            # to back, stdin EOF, a GUI "move now") left no move at all, and
            # the net below played legal[0]: Nxf7 on Kiwipete, 10 of 10.
            # Re-arm with no deadline and finish depth 1, a few hundred nodes,
            # under a NODE cap (DEPTH1_RESCUE_NODES): a promotion-heavy depth 1
            # once held a 250 ms move for 585 s. Capped out, a finished root
            # move still counts (same partial rule as the ID loop).
            # Only reachable after an abort, so fixed-depth bench is untouched.
            # A `go nodes N` budget stays the tighter bound (determinism).
            user_cap = int(self.node_limit) if self.node_limit else 0
            cap = int(self.DEPTH1_RESCUE_NODES or 0)
            if user_cap:
                cap = min(cap, user_cap) if cap else user_cap
            self._lib.set_node_limit(ctypes.c_uint64(cap))
            try:
                self._lib.cs_search_begin(arr, len(hist), 0.0)
                key, score, n1, done, aborted, _ = self._root(
                    bargs, 1, -CS_INF, CS_INF, 0, hmc)
            finally:
                self._lib.set_node_limit(ctypes.c_uint64(user_cap))
            # full window, so a finished root move's score is exact
            if key and (not aborted or done >= 1):
                best_key = key
                prev_score = score
                reached_depth = 1
                nodes += n1
        move = self._key_to_move(best_key)
        if move is None or move not in board.legal_moves:
            move = next((m for m in legal if self.search_moves is None
                         or m in self.search_moves), legal[0])  # safety net;
            # must never trigger. FB-53: inside `searchmoves` when one is set
            # Counted, not silent: the net makes every returned move legal by
            # construction, so a test asserting "the search played a legal
            # move" proves nothing unless it also asserts this stayed put.
            self.safety_net_hits += 1

        # --- stats in v30 conventions (battle_worker reads these) -------- #
        self.nodes_searched = nodes
        self.nodes = nodes
        self.last_depth = reached_depth
        self.last_score = self._white_v30(
            prev_score if prev_score is not None else 0, board.turn)
        self.last_pv = self._extract_pv(board, move, self.PV_MAX_LEN)
        self._emit({
            "depth": reached_depth,
            "move": move.uci() if move is not None else "----",
            "score": self.last_score,
            "nodes": nodes,
            "time_ms": int((time.perf_counter() - t0) * 1000),
            "pv": self.last_pv,
            "final": True,
        }, final=True)
        return move

    def _white_v30(self, score_c, turn):
        """CS_INF-relative stm score -> White-POV score in v30's MATE_SCORE
        convention (what battle_worker/GUIs expect)."""
        s = score_c
        if abs(s) > CS_MATE_THRESH:
            plies = CS_INF - abs(s)
            s = (1 if s > 0 else -1) * (self.MATE_SCORE - plies)
        return s if turn == chess.WHITE else -s

    def retune(self, name, value):
        """Change one TUNE CONSTANT on a live engine; a bad value raises and
        leaves the old one."""
        old = getattr(self, name)
        setattr(self, name, value)
        try:
            self.push_tune()
        except ValueError:
            setattr(self, name, old)
            self.push_tune()
            raise

    def push_tune(self):
        """Hand the TUNE CONSTANTS to the C side."""
        if not (1 <= self.ASP_BASE <= 200 and self.ASP_SCORE_DIV >= 100
                and 0.05 <= self.ASP_GROWTH <= 4):
            raise ValueError("ASP_BASE must be 1..200, ASP_SCORE_DIV >= 100, "
                             "ASP_GROWTH 0.05..4")
        for i, (name, scale) in enumerate(self._TUNE_C):
            v = getattr(self, name)
            v = -1000 if v is None else int(round(v * scale))
            if not self._lib.set_tune(i, v):
                raise ValueError(f"{name} = {getattr(self, name)!r}: outside "
                                 "the range of set_tune in csearch.c")

    def _root_aspiration(self, bargs, depth, prev_key, prev_score, hmc):
        """v30's aspiration wrapper: narrow window around the previous score,
        geometric widening on fail, full-window fallback."""
        if (depth < self.ASPIRATION_MIN_DEPTH or prev_score is None
                or abs(prev_score) >= CS_MATE_THRESH):
            return self._root(bargs, depth, -CS_INF, CS_INF, prev_key, hmc)
        # FI-21/S10, CONFIRMED into v62 2026-08-31. Three riders, measured
        # together as one change (they are one policy, not three toggles):
        # a score-scaled opening window instead of a flat 30cp, a fail-low
        # that pulls beta to the midpoint before dropping alpha, and 1.5x
        # growth instead of 2x. ACCEPT H1 at BOTH time controls -- 10+0.1
        # (LLR +2.969, 6,687 games) and the shipping 50+0.5 (LLR +2.959,
        # 3,439 games). Both stopped at a bound, so the magnitude is biased
        # upward and is NOT quoted here; a fixed-budget 50+0.5 run is owed.
        if self.ASPIRATION_FI21:
            delta = (int(round(self.ASP_BASE))
                     + (prev_score * prev_score) // int(self.ASP_SCORE_DIV))
        else:
            delta = self.ASPIRATION_DELTA
        alpha = max(-CS_INF, prev_score - delta)   # FB-26: well-formed even
        beta = min(CS_INF, prev_score + delta)     # at near-mate prev_score
        provisional = 0                      # CB-02/FB-23: best PROVEN move
        cut = 0                              # ASP_DEPTH_CUT: plies off
        while True:
            res = self._root(bargs, max(1, depth - cut), alpha, beta,
                             prev_key, hmc)
            if res[4]:                       # aborted: caller handles
                if self.CB2 and res[3] == 0 and provisional:
                    # FB-23a: the re-search died before finishing its first
                    # move -- play the move a completed call PROVED >= beta
                    # this depth, not the previous iteration's refuted one.
                    return (provisional, res[1], res[2], 1, True, res[5])
                if (self.ABORT_FAILLOW_KEEP and prev_key and res[0]
                        and res[0] != prev_key and res[1] <= alpha):
                    # every move so far failed low: none is proven better
                    # than the one ordered first, so keep that one
                    return (prev_key, res[1], res[2], res[3], True, res[5])
                return res
            score = res[1]
            if score <= alpha:               # fail low: widen downward
                if self.ASPIRATION_FI21:
                    # SF order: beta comes off the OLD bounds first, then
                    # alpha drops. Kills the fail-low/fail-high oscillation
                    # that otherwise pays the full ladder to the 1920 cap.
                    beta = (alpha + beta) // 2
                alpha = max(-CS_INF, score - delta)
                cut = 0
            elif score >= beta:              # fail high: widen upward
                if self.CB2 and res[0]:
                    # FB-23b: adopt the proven-better move as this depth's
                    # provisional best and order it FIRST in the re-search
                    # (v30's _partial_root_move rule, finally ported).
                    provisional = res[0]
                    prev_key = res[0]
                beta = min(CS_INF, score + delta)
                if self.ASP_DEPTH_CUT and abs(score) < CS_MATE_THRESH:
                    cut = min(cut + 1, 3)
            else:
                return res
            delta += (max(1, int(delta * self.ASP_GROWTH))
                      if self.ASPIRATION_FI21 else delta)
            if delta >= 2 * self.ASPIRATION_DELTA * 32:
                res = self._root(bargs, depth, -CS_INF, CS_INF, prev_key, hmc)
                if res[4] and self.CB2 and res[3] == 0 and provisional:
                    # FB-23a holds for this last, full-window call too
                    return (provisional, res[1], res[2], 1, True, res[5])
                return res

    def _root(self, bargs, depth, alpha, beta, prev_key, hmc):
        nodes = ctypes.c_uint64(0)
        score = ctypes.c_int(0)
        done = ctypes.c_int(0)
        aborted = ctypes.c_int(0)
        second = ctypes.c_int(0)             # FI-09(b): 2nd-best root score
        key = self._lib.cs_search_root(
            *bargs, depth, alpha, beta, prev_key, hmc,
            ctypes.byref(nodes), ctypes.byref(score),
            ctypes.byref(done), ctypes.byref(aborted), ctypes.byref(second))
        return (key, score.value, nodes.value, done.value, aborted.value,
                second.value)

    def _extract_pv(self, board, first_move, max_len):
        """PV-01: the exact line the search actually proved (the C triangular
        table, cs_get_pv), extended past any truncation by the old TT walk
        (legality-checked, stops on repetition). The exact prefix is emitted
        in full even beyond max_len (a mate PV must reach the mate); only the
        speculative TT tail respects the cap. Falls back to the pure TT walk
        (v30's _extract_pv) when the C PV is empty or disagrees with the
        chosen move (fail-low final iteration, partial abort)."""
        if first_move is None:
            return ""
        if self.pv_uci:                      # the UCI path: one C call
            key = (first_move.from_square | first_move.to_square << 6
                   | (first_move.promotion or 0) << 12)
            buf = (ctypes.c_uint32 * 256)()
            n = self._lib.cs_pv_walk(*self._bargs(board), key, max_len, buf, 256)
            return " ".join([self._key_to_move(k).uci() for k in buf[:n]])
        buf = (ctypes.c_uint32 * 128)()
        n = self._lib.cs_get_pv(buf, 128)
        if n == 0 or self._key_to_move(buf[0]) != first_move:
            n = 0                            # fallback: pure TT walk
        b = board.copy(stack=False)
        out = []
        seen = set()
        i = 0
        mv = self._key_to_move(buf[0]) if n else first_move
        while mv is not None:
            if i >= n and len(out) >= max_len:
                break                        # cap applies to the TT tail only
            if mv not in b.legal_moves:
                break
            try:
                out.append(mv.uci() if self.pv_uci else b.san(mv))
            except Exception:
                break
            b.push(mv)
            k = b._transposition_key()
            if i >= n and k in seen:
                break                        # TT walk may cycle; the exact
            seen.add(k)                      # prefix is finite by construction
            i += 1
            if i < n:
                mv = self._key_to_move(buf[i])
            else:
                mv = self._key_to_move(
                    self._lib.cs_tt_probe_move(*self._bargs(b)))
        return " ".join(out)
