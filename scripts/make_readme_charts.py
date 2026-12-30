#!/usr/bin/env python3
"""make_readme_charts.py -- regenerate the README's progression SVGs.

    python3 make_readme_charts.py    # writes six SVGs to docs/

Hand-rolled SVG charts (no matplotlib). The main one, elo_progression.svg, is
the cumulative A/B Elo since the net came in (v57, the last version without it,
is 0). elo_c_era.svg has the same line for v31 to v57. Speed and mate-finding
run across the whole C era (v31+). Colours are the
GitHub palette on a transparent background, with mid-grey axes/labels that
read on both the light and dark site themes.

The DATA table below is the source of truth for the charts. Update it in the
same commit that adds a version's row in docs/VERSIONS.md -- ELO_DELTA is that version's
A/B result, NPS_M its single-thread bench (millions of nodes/s).
"""
import os

# v: (A/B Elo delta vs the previous version, single-thread NPS in millions).
# v31 is the C-era baseline (delta 0); its +215 vs v30 is odds-derived, not an
# A/B, so it does not enter the cumulative line.
DATA = {
    31: (0.00, 5.16), 32: (7.30, 5.24), 33: (23.52, 5.25), 34: (6.81, 5.21),
    35: (72.00, 5.61), 36: (24.67, 7.11), 37: (0.17, 7.02), 38: (1.36, 6.70),
    39: (8.86, 7.52), 40: (4.31, 7.58), 41: (-2.88, 7.01), 42: (3.27, 6.71),
    43: (5.18, 7.62), 44: (13.31, 7.09), 45: (13.52, 7.66), 46: (5.94, 7.42),
    47: (3.16, 7.19), 48: (4.73, 7.20), 49: (0.97, 7.15), 50: (1.60, 7.32),
    51: (11.12, 7.43), 52: (6.63, 7.35), 53: (37.52, 7.42), 54: (31.20, 7.26),
    55: (9.66, 7.46), 56: (11.44, 7.61), 57: (0.00, 7.64), 58: (19.11, 5.72),
    59: (13.84, 6.25), 60: (0.00, 6.19), 61: (15.89, 6.23), 62: (0.00, 6.23),
    63: (0.00, 6.23), 64: (5.94, 5.57), 65: (61.91, 5.97), 66: (51.94, 6.34),
    67: (9.17, 6.35), 68: (90.45, 5.98), 69: (78.05, None), 70: (43.38, None),
    71: (171.07, None), 72: (117.63, None),
}
# NPS None = not swept yet: the version joins the Elo chart and is left off the
# speed chart until the next whole-column sweep (v69: the Mac was at load ~24
# on 17.12.2026, so a sweep then would have measured the other work).

# EVERY NPS FIGURE ABOVE IS FROM ONE MACHINE and one instrument:
# nps_history_bench.py's trimmed mean across 10 positions, 3 runs x 4s,
# --workers 1, swept v31-v68 in ONE session on a Mac17,8 (Apple M5 Pro),
# 2026-12-15 19:18-20:02 CET, 1-minute load 1.8-4.3 (logged every minute;
# another project's job held ~2 cores throughout). Against the 2026-11-25
# sweep the median version reads -2.4% (range -16.6% at v44 to +6.8% at v40),
# v31 -1.7% (5.16 vs 5.25): a session offset again, and one version's step
# stays good to ~10% at best. v68 reads -5.8% under v67 (5.98 vs 6.35); the
# singular-extension verification searches change the tree, and no paired
# NPS run separates that from session noise.
# The 2026-11-25 sweep ran 15:33-16:15 CET, 1-minute load 1.2-2.7.
# An earlier sweep that afternoon ran beside another job at load ~35 and
# read v66 at 3.08M, half of the clean value: discarded, the load rule above it again.
# Against the 2026-11-05 sweep the median version reads +7.3% (range -7.3% at
# v39 to +13.1% at v51), v31 +2.9% (5.25 vs 5.10): a session offset, so read
# steps. v67 reads +0.9% over v66 here; that is the speed merge on arm64 as a
# cross-version step, not a paired measurement (x86 paired was +5.1 to +6.1%).
# The 2026-11-05 sweep ran 13:45-14:26 CET, load 3.7 at the start. Against the 2026-10-14 sweep v31
# reads +3.4% (5.10 vs 4.93) and v65 -1.4% (5.76 vs 5.84). v66 reads +7.2%
# over v65, inferred to be the NPS audit's arm64 code half (+4.57% search-only,
# paired) plus the tempo term's different tree. The 2026-10-14 sweep ran
# 22:20-23:35 CEST on a lightly loaded machine (load ~2-5: the
# sweep itself plus a browser). Against the 2026-09-13 idle sweep the median
# version moved -1.3%, the range -12.5% (v43) to +1.6% (v45) -- so a single
# version's step is only good to ~10% between sessions. v31 itself read 5%
# lower (4.93 vs 5.20), which alone moves v64's multiplier 1.09x -> 1.15x:
# the baseline moved, not v64 (5.66 vs 5.65). The whole column is re-swept every
# time, never appended to: the previous column was taken earlier the same day
# while the machine was loaded and read 3.32M at v64 where the idle machine
# reads 5.65M, a 70% understatement that the 2026-08-31 sweep (v31 5.34, v62
# 5.94, within 3% of this one) exposes as load and not engine. Sweep on an idle
# machine or the column measures the machine's other work. The column used to mix
# a per-version bench-signature NPS taken on older hardware, which made the
# multiplier chart read 1.43x at v58 where one consistent machine reads
# 0.99x -- a hardware artefact plotted as an engine trend. NPS is
# architecture-specific (the same node-identical change measured +8.3% on
# x86 and +13.5% on arm64), so this column is comparable to itself and to
# nothing else. Re-sweep the whole range when the machine changes; do not
# append a single version measured somewhere else.

# v68 to v71 are from their own session, 28.12.2026 01:57-02:17 CET, Mac17,8,
# concurrency 2 instead of 6 (load ~3-5, some other light work ran beside it).
# v68 read 49.35 / 38.45 in the full run below, so this session is 0.80 / 0.50
# higher, and the step v67 -> v68 is that much too large in the chart. Within
# the session: v69 finds as many mates as v68, v70 +3.95, v71 +2.00.
#
# Mate-finding across the C era: matetrack on mates2000.epd @ 0.25s,
# concurrency 6. (version, found%, best%) -- "found" is any mate, "best" is
# the SHORTEST mate. v1-v30 predate the C core and are not runnable through
# cuci_old, so the series starts at v31.
#
# v31 to v67 are from ONE session, 2026-12-15 20:02-20:59 CET, Mac17,8,
# load ~2-7, ~60s per version except v67 and v68, which took ~10 min each
# while the load FELL to ~1.5 (the same v67 stall as the 2026-11-25 run; cause
# still not found, a 300-position probe with syzygy runs both in ~7s). Their
# counts agree with a load-immune fixed-node run (2M nodes: v67 897 found,
# v68 1001; here 880 and 987). Against the 2026-11-25 run the median version
# reads 0.60 points LOWER (range -1.60 to -0.35). v67 -> v68 is +5.35 found
# (44.00 -> 49.35) but only +0.40 shortest: singular extensions find more
# mates, not shorter ones.
# The 2026-11-25 run was 16:15-17:00 CET, Mac17,8, load ~6, ~55s per version
# except v67 (10 min, same stall). Against the 2026-11-05 run the median version
# reads 0.48 points HIGHER (range -0.10 to +2.10). v66 -> v67 is flat, 44.70 ->
# 44.55 found, 38.55 shortest both: the bug-hunt score fixes and the faster
# search neither cost nor buy mate-finding at 0.25s.
# The 2026-11-05 run was 14:28-15:03 CET, Mac17,8,
# ~57s per version. Against the 2026-10-14 run the median version reads 0.85
# points HIGHER (range -0.30 to +1.95), so again read steps, not the level. v65 -> v66 is +1.85
# found (42.20 -> 44.05), +1.15 shortest: the tempo term and the faster search
# together, not separated. The 2026-10-14 run was 23:16-23:58 CEST, Mac17,8,
# lightly loaded (load ~3-5), ~70s per version. Against the 2026-09-13 idle
# re-run the median version reads ~0.6 points LOWER (range -1.65 at v64 to
# +0.35 at v40) -- a near-uniform session offset, so steps between versions
# are what to read, not the level. v64 -> v65 is flat (41.30 -> 41.35 found):
# the new net neither costs nor buys mate-finding at 0.25s. The v61 -> v62 dip
# (FI-21's tighter window) held a third time, 39.85 -> 39.45. v60 runs through
# its own snapshot (matetrack_history.sh used to hardcode it as the live tree,
# which put v64's number under a v60 label).
MATETRACK = [
    (31, 23.80, 21.40), (32, 26.15, 23.30), (33, 25.85, 23.05), (34, 27.05, 24.00),
    (35, 41.85, 36.25), (36, 44.30, 38.40), (37, 44.40, 38.85), (38, 50.75, 44.35),
    (39, 51.60, 45.20), (40, 51.30, 44.80), (41, 51.20, 44.60), (42, 51.20, 44.65),
    (43, 51.15, 44.90), (44, 51.45, 45.15), (45, 51.55, 44.55), (46, 51.05, 43.90),
    (47, 50.30, 43.15), (48, 50.85, 43.45), (49, 51.35, 44.00), (50, 51.15, 44.55),
    (51, 52.35, 45.15), (52, 48.30, 41.50), (53, 48.80, 41.50), (54, 48.35, 41.00),
    (55, 48.70, 41.35), (56, 43.65, 36.95), (57, 43.65, 36.95), (58, 37.85, 33.70),
    (59, 39.85, 35.70), (60, 40.70, 36.00), (61, 40.65, 35.95), (62, 39.70, 35.45),
    (63, 39.85, 35.65), (64, 42.65, 36.95), (65, 41.80, 36.45), (66, 43.90, 37.80),
    (67, 44.00, 38.05), (68, 50.15, 38.95), (69, 50.15, 37.95), (70, 54.10, 41.20),
    (71, 56.10, 40.95),
]

# Knight odds win% vs FULL-STRENGTH Stockfish 18 -- the external yardstick.
# Four real measurements (odds.py records them all): v31/v49/v52 at 400-1,000
# games each, then the PST candidate that shipped as v54 running it OUT --
# 197 games, zero SF wins and zero draws. Knight odds is a closed rung now;
# pawn odds (f2) is the live yardstick, not yet measured.
ODDS_KNIGHT = [(31, 76.75), (49, 79.05), (52, 81.65), (54, 100.0)]
# Pawn odds (f2) is the ACTIVE rung -- the only handicap SF still scores
# against. One version measured so far (v54), so it draws as a lone dot beside
# the closed knight line rather than a one-point "trend".
# 87.66% is the pooled NEW-regime figure (1,900 games: 1,500 + 400), i.e. SF
# managing its own clock via go wtime/btime (FI-88). The pre-FI-88 number was
# 84.88% over 2,000 games, when OUR time_manager budgeted SF's moves -- that
# turned out to OVER-feed it (~926ms/move where SF gives itself 549ms median),
# so the old figure UNDERSTATED us by +2.78% +/-2.16 (z=2.53).
# v59 2026-08-13: 81.00% over 1,000 games (704W/212D/84L) on the CORRECTED
# harness. The 90.30% read at v58 is WITHDRAWN: it came from the termination bug
# that erased Stockfish's won endgames (fixed 45dd989), and about nine points of
# it were that bug rather than strength. The v54 dot predates the fix too and is
# kept only because it is the other side of an era change (45+0.15 -> 50+0.50,
# workers halved to cores/2); treat the line between the points as crossing two
# instrument changes, not as a trend.
ODDS_PAWN = [(54, 87.66), (59, 81.00)]
# The odds LADDER vs full-strength SF: how big a material handicap the engine
# can spot it and still win. Latest measurement of each. Queen, rook and
# knight are all SATURATED at v54 -- rook was re-measured 2026-07-24 (106
# games, zero SF wins and zero draws) and the old 95.5% turned out to be a
# stale v49 number, not a real inversion under knight. Pawn is the only rung
# with headroom left, which is why it is the active yardstick.
ODDS_LADDER = [("Queen", 100.0, "v-"), ("Rook", 100.0, "v54"),
               ("Knight", 100.0, "v54"), ("Pawn", 81.00, "v59")]

LAST_HCE = 57        # the net is armed from v58 on

W, H = 760, 300
ML, MR, MT, MB = 58, 22, 44, 34          # margins
AXIS = "#8b949e"                          # readable on light AND dark GitHub
GRID = "#8b949e33"
SVG_OPEN = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
            f'viewBox="0 0 {W} {H}" preserveAspectRatio="xMidYMid meet" '
            f'font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif">')


def _chart(title, unit, xs, ys, colour, fmt, y0=None, ymax=None, dots=False):
    y0 = min(ys) if y0 is None else y0
    ymax = max(ys) if ymax is None else ymax
    pad = (ymax - y0) * 0.08 or 1
    lo, hi = y0 - pad * (y0 != 0), ymax + pad
    px = lambda x: ML + (x - xs[0]) / (xs[-1] - xs[0]) * (W - ML - MR)
    py = lambda y: H - MB - (y - lo) / (hi - lo) * (H - MT - MB)
    pts = [(px(x), py(y)) for x, y in zip(xs, ys)]

    s = [SVG_OPEN]
    s.append(f'<defs><linearGradient id="g{colour[1:]}" x1="0" y1="0" x2="0" y2="1">'
             f'<stop offset="0" stop-color="{colour}" stop-opacity="0.28"/>'
             f'<stop offset="1" stop-color="{colour}" stop-opacity="0"/></linearGradient></defs>')
    s.append(f'<text x="{ML}" y="24" fill="{AXIS}" font-size="15" '
             f'font-weight="700">{title}</text>')
    s.append(f'<text x="{W-MR}" y="24" fill="{AXIS}" font-size="12" '
             f'text-anchor="end">{unit}</text>')

    # horizontal gridlines + y labels
    for i in range(5):
        yv = lo + (hi - lo) * i / 4
        yy = py(yv)
        s.append(f'<line x1="{ML}" y1="{yy:.1f}" x2="{W-MR}" y2="{yy:.1f}" stroke="{GRID}"/>')
        s.append(f'<text x="{ML-8}" y="{yy+4:.1f}" fill="{AXIS}" font-size="11" '
                 f'text-anchor="end">{fmt(yv)}</text>')
    # x labels
    # A 5-step tick two versions from the end collides with the final label
    # -- v60 printed on top of v61 in the shipped charts. Drop it.
    # Up to 20 versions fit with a label each.
    ticks = xs if len(xs) <= 20 else (
        [xs[0]] + [v for v in range(35, xs[-1], 5) if xs[-1] - v > 2] + [xs[-1]])
    for xv in ticks:
        s.append(f'<text x="{px(xv):.1f}" y="{H-12}" fill="{AXIS}" font-size="11" '
                 f'text-anchor="middle">v{xv}</text>')

    area = f'M{pts[0][0]:.1f},{py(lo):.1f} ' + " ".join(
        f'L{x:.1f},{y:.1f}' for x, y in pts) + f' L{pts[-1][0]:.1f},{py(lo):.1f} Z'
    s.append(f'<path d="{area}" fill="url(#g{colour[1:]})"/>')
    s.append(f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x,y in pts)}" '
             f'fill="none" stroke="{colour}" stroke-width="2.5" '
             f'stroke-linejoin="round"/>')
    if dots:
        for x, y in pts[:-1]:
            s.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{colour}"/>')
    # end dot + value
    ex, ey = pts[-1]
    s.append(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="4" fill="{colour}"/>')
    # Keep the final value INSIDE the plot. On a monotonically rising series
    # the last point is also the highest, so ey-9 lands above the top margin
    # and the number is clipped by the chart frame -- which is exactly the
    # number a reader came for. Flip it below the dot when it would not fit.
    ly = ey - 9 if ey - 9 > MT + 12 else ey + 19
    # After a steep last step the line runs through both places: level with
    # the dot is free.
    if pts[-2][1] - ey > 30:
        ly = ey + 4
    s.append(f'<text x="{ex-8:.1f}" y="{ly:.1f}" fill="{colour}" font-size="13" '
             f'font-weight="700" text-anchor="end">{fmt(ys[-1])}</text>')
    s.append('</svg>')
    return "\n".join(s)


def _line_points(title, unit, series, ylo, yhi):
    """Sparse line chart (few, irregular x), one labelled dot per point.

    `series` is [(name, colour, pts)]. A series with a single point draws
    as a lone dot -- deliberate: pawn odds has exactly one measurement, and
    a one-point "trend" line would be a drawn claim we cannot support.
    """
    xs = sorted({p[0] for _, _, pts in series for p in pts})
    span = (xs[-1] - xs[0]) or 1
    px = lambda x: ML + (x - xs[0]) / span * (W - ML - MR)
    py = lambda y: H - MB - (y - ylo) / (yhi - ylo) * (H - MT - MB)
    s = [SVG_OPEN]
    s.append('<defs>' + "".join(
        f'<linearGradient id="g{c[1:]}" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" stop-color="{c}" stop-opacity="0.28"/>'
        f'<stop offset="1" stop-color="{c}" stop-opacity="0"/></linearGradient>'
        for _, c, _ in series) + '</defs>')
    s.append(f'<text x="{ML}" y="24" fill="{AXIS}" font-size="15" font-weight="700">{title}</text>')
    s.append(f'<text x="{W-MR}" y="24" fill="{AXIS}" font-size="12" text-anchor="end">{unit}</text>')
    for i in range(5):
        yv = ylo + (yhi - ylo) * i / 4; yy = py(yv)
        s.append(f'<line x1="{ML}" y1="{yy:.1f}" x2="{W-MR}" y2="{yy:.1f}" stroke="{GRID}"/>')
        s.append(f'<text x="{ML-8}" y="{yy+4:.1f}" fill="{AXIS}" font-size="11" '
                 f'text-anchor="end">{yv:.0f}%</text>')
    for name, colour, pts in series:
        P = [(px(x), py(y)) for x, y, *_ in pts]
        if len(P) > 1:
            area = f'M{P[0][0]:.1f},{py(ylo):.1f} ' \
                + " ".join(f'L{x:.1f},{y:.1f}' for x, y in P) \
                + f' L{P[-1][0]:.1f},{py(ylo):.1f} Z'
            s.append(f'<path d="{area}" fill="url(#g{colour[1:]})"/>')
            s.append(f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x,y in P)}" '
                     f'fill="none" stroke="{colour}" stroke-width="2.5" '
                     f'stroke-linejoin="round"/>')
        for i, ((x, y), (cx, cy)) in enumerate(zip(pts, P)):
            s.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" fill="{colour}"/>')
            # a value label on the last dot would overhang the viewBox: right-align it
            anchor, tx = ("end", W - MR) if cx > W - MR - 30 else ("middle", cx)
            # a lone dot at the right edge would put its value on top of the
            # other series' line -- hang it to the LEFT of the dot instead
            if len(P) == 1 and cx > W - MR - 30:
                anchor, tx = "end", cx - 9
            # ...and a steep NEXT segment would draw straight through a centred
            # label (v52's 81.65% vs the climb to 100%), so push that one left
            if i + 1 < len(P) and P[i + 1][1] < cy - 40:
                anchor, tx = "end", cx - 7
            s.append(f'<text x="{tx:.1f}" y="{cy-11:.1f}" fill="{colour}" font-size="12.5" '
                     f'font-weight="700" text-anchor="{anchor}">{y:.2f}%</text>')
        # series name rides the FIRST dot, so the two lines are tellable apart
        # -- flipped to the left when that dot is hard against the right edge
        # (the single-point pawn series sits on the last x)
        nx, nanch = ((P[0][0] - 9, "end") if P[0][0] > W - MR - 40
                     else (P[0][0] + 9, "start"))
        s.append(f'<text x="{nx:.1f}" y="{P[0][1]+16:.1f}" fill="{colour}" '
                 f'font-size="12" font-weight="600" text-anchor="{nanch}">{name}</text>')
    for x in xs:
        s.append(f'<text x="{px(x):.1f}" y="{H-12}" fill="{AXIS}" font-size="11" '
                 f'text-anchor="middle">v{x}</text>')
    s.append('</svg>')
    return "\n".join(s)



def _dual_line(title, unit, series, ylo, yhi, fmt=lambda v: f"{v:.0f}%"):
    """Dense two-series line chart: many points, NO per-point labels.

    _line_points labels every dot, which is right for four odds measurements
    and catastrophic for thirty-one versions -- the first cut of the mate
    chart was a wall of overlapping text. Here only the two END values are
    labelled, with a legend carrying the series names, the way a reader
    actually consumes a trend line.
    """
    xs = [x for _, _, pts in series for x, _ in pts]
    x0, x1 = min(xs), max(xs)
    pad = (yhi - ylo) * 0.08
    lo, hi = ylo - pad, yhi + pad
    px = lambda x: ML + (x - x0) / (x1 - x0) * (W - ML - MR)
    py = lambda y: MT + (hi - y) / (hi - lo) * (H - MT - MB)

    s = [SVG_OPEN]
    s.append(f'<text x="{ML}" y="{MT-20}" fill="#c9d1d9" font-size="15" '
             f'font-weight="600">{title}</text>')
    s.append(f'<text x="{W-MR}" y="{MT-20}" fill="{AXIS}" font-size="11" '
             f'text-anchor="end">{unit}</text>')
    for i in range(5):
        yv = lo + (hi - lo) * i / 4
        yy = py(yv)
        s.append(f'<line x1="{ML}" y1="{yy:.1f}" x2="{W-MR}" y2="{yy:.1f}" '
                 f'stroke="{GRID}"/>')
        s.append(f'<text x="{ML-8}" y="{yy+4:.1f}" fill="{AXIS}" font-size="11" '
                 f'text-anchor="end">{fmt(yv)}</text>')
    # Drop any 5-step tick that would sit on top of the final one -- v60 and
    # v61 rendered as overlapping text in the first cut.
    ticks = [x0] + [v for v in range(35, x1, 5) if x1 - v > 2] + [x1]
    for xv in ticks:
        s.append(f'<text x="{px(xv):.1f}" y="{H-12}" fill="{AXIS}" font-size="11" '
                 f'text-anchor="middle">v{xv}</text>')

    for li, (label, colour, pts) in enumerate(series):
        P = [(px(x), py(y)) for x, y in pts]
        s.append(f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in P)}" '
                 f'fill="none" stroke="{colour}" stroke-width="2.5" '
                 f'stroke-linejoin="round"/>')
        for a, b in P:
            s.append(f'<circle cx="{a:.1f}" cy="{b:.1f}" r="2.4" fill="{colour}"/>')
        ex, ey = P[-1]
        # clear of the last few points too: the label is that wide
        ys = [b for _, b in P[-3:]]
        ly = min(ys) - 10 if li == 0 else max(ys) + 18
        s.append(f'<text x="{ex-6:.1f}" y="{ly:.1f}" fill="{colour}" '
                 f'font-size="13" font-weight="700" text-anchor="end">'
                 f'{pts[-1][1]:.1f}%</text>')
        # legend, top-left inside the plot where the early data is lowest
        lx, lyy = ML + 14, MT + 16 + li * 19
        s.append(f'<circle cx="{lx}" cy="{lyy-4}" r="4" fill="{colour}"/>')
        s.append(f'<text x="{lx+11}" y="{lyy}" fill="{colour}" font-size="12" '
                 f'font-weight="600">{label}</text>')
    s.append('</svg>')
    return "\n".join(s)


def _bars(title, unit, rows, colour):
    """Horizontal bars, one per label, values 0..100%."""
    n = len(rows); gap = 16
    bh = (H - MT - MB - gap * (n - 1)) / n
    x0 = ML + 46
    px = lambda v: x0 + v / 100 * (W - MR - x0 - 52)
    s = [SVG_OPEN]
    s.append(f'<text x="{ML-30}" y="24" fill="{AXIS}" font-size="15" font-weight="700">{title}</text>')
    s.append(f'<text x="{W-MR}" y="24" fill="{AXIS}" font-size="12" text-anchor="end">{unit}</text>')
    for i, (label, v, note) in enumerate(rows):
        y = MT + i * (bh + gap)
        s.append(f'<rect x="{x0}" y="{y:.1f}" width="{W-MR-x0-52:.1f}" height="{bh:.1f}" '
                 f'rx="4" fill="{GRID}"/>')
        s.append(f'<rect x="{x0}" y="{y:.1f}" width="{px(v)-x0:.1f}" height="{bh:.1f}" '
                 f'rx="4" fill="{colour}"/>')
        s.append(f'<text x="{x0-10}" y="{y+bh/2+5:.1f}" fill="{AXIS}" font-size="13" '
                 f'font-weight="600" text-anchor="end">{label}</text>')
        # a near-full bar pushes its value label into the note column, so put
        # that one INSIDE the bar (dark on orange reads in both GitHub themes)
        vx, van, vfill = px(v) + 8, "start", colour
        if vx + 46 > W - MR - 26:
            vx, van, vfill = px(v) - 10, "end", "#0d1117"
        s.append(f'<text x="{vx:.1f}" y="{y+bh/2+5:.1f}" fill="{vfill}" font-size="13" '
                 f'font-weight="700" text-anchor="{van}">{v:.1f}%</text>')
        s.append(f'<text x="{W-MR}" y="{y+bh/2+5:.1f}" fill="{AXIS}" font-size="11" '
                 f'text-anchor="end">{note}</text>')
    s.append('</svg>')
    return "\n".join(s)


def main():
    os.makedirs("docs", exist_ok=True)
    vs = sorted(DATA)
    cum, running = [], 0.0
    for v in vs:
        running += DATA[v][0]
        cum.append(running)
    base = DATA[vs[0]][1]
    vs_nps = [v for v in vs if DATA[v][1] is not None]
    mult = [DATA[v][1] / base for v in vs_nps]

    # The main chart starts at the last version without the net (owner ask
    # 28.12.2026: the whole C era made one chart too big to show the net's
    # gains). ymax comes from the data: a fixed 380 once put v68 off the canvas.
    k = vs.index(LAST_HCE)
    open("docs/elo_progression.svg", "w").write(_chart(
        "Cumulative A/B Elo since the neural net",
        f"v{LAST_HCE}, the last version without it = 0",
        vs[k:], [c - cum[k] for c in cum[k:]], "#3fb950",
        lambda y: f"+{y:.0f}", y0=0, dots=True))
    open("docs/elo_c_era.svg", "w").write(_chart(
        "Cumulative A/B Elo before the neural net", "vs v31 baseline",
        vs[:k + 1], cum[:k + 1], "#3fb950", lambda y: f"+{y:.0f}", y0=0))
    open("docs/speed_progression.svg", "w").write(_chart(
        "Single-thread speed", "x v31", vs_nps, mult, "#58a6ff",
        lambda y: f"{y:.2f}x", y0=0.9, ymax=1.55))
    open("docs/mate_progression.svg", "w").write(_dual_line(
        "Mate-finding on mates2000.epd", "2,000 problems @ 0.25s each",
        [("any mate", "#f0883e", [(v, f) for v, f, _ in MATETRACK]),
         ("shortest mate", "#a371f7", [(v, b) for v, _, b in MATETRACK])],
        20, 57, fmt=lambda v: f"{v:.0f}%"))
    open("docs/odds_knight.svg", "w").write(_line_points(
        "Odds win% vs full-strength SF-18", "knight closed -> pawn active",
        [("knight", "#a371f7", ODDS_KNIGHT), ("pawn", "#3fb950", ODDS_PAWN)],
        74, 102))
    open("docs/odds_ladder.svg", "w").write(_bars(
        "Odds it can spot full-strength SF-18 and still win", "latest each",
        ODDS_LADDER, "#f0883e"))
    print("wrote 6 SVGs to docs/")
    print(f"  cumulative Elo v31->newest: +{cum[-1]:.0f}, "
          f"v31->v{LAST_HCE}: +{cum[k]:.1f}, since: +{cum[-1] - cum[k]:.1f}   "
          f"speed: {mult[-1]:.2f}x (peak {max(mult):.2f}x)")
    print(f"  mate-finding v31->newest: {MATETRACK[0][1]:.1f}% -> "
          f"{MATETRACK[-1][1]:.1f}% found, {MATETRACK[-1][2]:.1f}% shortest")
    print(f"  knight odds: {ODDS_KNIGHT[-1][1]}%   ladder: "
          + ", ".join(f"{l} {v}%" for l, v, _ in ODDS_LADDER))


if __name__ == "__main__":
    main()
