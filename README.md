<div align="center">

# Pygin

**A from-scratch chess engine in Python + C** with a hand-written search and its
own neural net. It never calls another engine at runtime;
[`python-chess`](https://pypi.org/project/chess/) is used only for board
representation, move generation and legality.

![Strength](https://img.shields.io/badge/placement-~3580_CCRL_Blitz-58a6ff)
![Chess960](https://img.shields.io/badge/Chess960-~3700_CCRL_FRC-58a6ff)
![Versions](https://img.shields.io/badge/versions-72-8b949e)
![C--era_gains](https://img.shields.io/badge/C--era_gains-%2B984_Elo-f0883e)
![Source](https://img.shields.io/badge/source-MIT-green)
&nbsp;·&nbsp; Built with **[Claude Code](https://claude.com/claude-code)**

</div>

### At a glance

<table>
<tr><td><b>~3580</b></td><td>CCRL Blitz placement of v72, &plusmn;25</td><td><b>~3700</b></td><td>CCRL Chess960 placement of v72, &plusmn;20</td></tr>
<tr><td><b>~+984 Elo</b></td><td>A/B-confirmed, v31&rarr;v72</td><td><b>24 ply</b></td><td>from startpos in 5 s (v72)</td></tr>
<tr><td><b>+117.63 Elo</b></td><td>v71&rarr;v72, over 10,000 games</td><td><b>34.2%</b></td><td>against full-strength Stockfish 19 minus one pawn (v71)</td></tr>
<tr><td><b>+678 Elo</b></td><td>since the net, v57&rarr;v72</td><td><b>1 dependency</b></td><td><code>python-chess</code> only</td></tr>
</table>

<table>
<tr>
<td><img src="docs/elo_progression.svg?v=72" width="100%" alt="Cumulative A/B Elo since the neural net came in, v57=0 climbing to +678 at v72"/></td>
</tr>
</table>

The chart starts at v57, the last version without the net.

## Strength

**About 3580 ±25 on the CCRL Blitz scale.** v72 played 480 games at 2'+1" against
each of four engines from that list on 30.12.2026 and 31.12.2026:

| Opponent | Score | Elo difference | Places v72 at |
|---|---|---|---|
| rated 3530 | 59.69% | +68 ±17 | 3598 |
| rated 3576 | 54.27% | +30 ±16 | 3606 |
| rated 3633 | 41.56% | -59 ±17 | 3574 |
| rated 3679 | 32.19% | -129 ±17 | 3550 |

This is our own placement, not a CCRL rating. v71 was at about 3500.

**Against Stockfish 19 at full strength, with Stockfish missing one pawn,** v71
scores 34.2% over 1,600 games at 50+0.5. Its best result is 43.25% without the
f2 pawn, its worst 26.00% without the h2 pawn.

[All tables and caveats](docs/DETAILS.md#placement-on-the-ccrl-blitz-scale)

## Versions

Every version is A/B-tested against the one before it.

| Version | What changed | Elo |
|---|---|---|
| **v72.1** | same search at a higher speed, UCI fix | **+81.15 ±5.2** at 10+0.1 on x86 |
| **v72** | net trained on more data, correction history, two tunes | **+117.63 ±3.7** |
| **v71** | wider net, new clock rule, 14 constants tuned | **+171.07 ±4.2** |
| **v70** | threat-aware history, no check extensions | **+43.38 ±4.0** |
| **v69** | the net scores quiescence too | **+78.05 ±7.7** |

[All 72 versions, the biggest jumps, and the speed and mate-finding charts](docs/VERSIONS.md)

## Features

**Search**

- PVS alpha-beta with iterative deepening and aspiration windows, all in C
- Quiescence search with delta pruning and check evasions
- Pruning: null move, futility and reverse futility, SEE for captures, ProbCut,
  and one late move limit for depth 1 to 10
- Late move reductions that read the continuation history, also at the root
- Singular extensions with multicut, and internal iterative reduction
- Move ordering: hash move, captures by MVV-LVA with bad ones last, killers,
  counter-moves, continuation history, and a main history split by threatened
  squares
- Correction history: the search learns by how much the static eval was wrong
  and corrects it
- Lazy SMP: all threads share one lockless hash table

**Evaluation**

- Neural net `(6144 → 384)×2 + 16 → 16 → 32 → 1` with 8 king buckets, updated
  incrementally, quantized to int8/int16, with NEON and AVX2 code
- The net is skipped where a cheap bound already decides
- A hand-crafted eval gives that bound: material, piece-square tables, pawn
  structure, king safety, mobility, threats and more. It takes over completely on
  CPUs without SIMD

**Hash table and draws**

- Entries that can no longer occur in the game are evicted first (our own idea)
- The table stays warm between moves, with a guard for the 50-move rule
- Upcoming repetitions are seen one ply early (cuckoo tables)

**Play**

- Its own clock rule, tuned together with the search for v71
- Chess960, pondering, MultiPV and win/draw/loss output
- Polyglot opening book, and Syzygy tablebases: local, or online for 6-7 men
- Skill Level 0 to 40 for human opponents

**Tried and switched off,** because no gain was confirmed: capture history,
pawn history, hindsight reductions and others.

[The full list](docs/DETAILS.md#features)

## Setup

```bash
git clone https://github.com/IchNukeDichWeg/Pygin.git
cd Pygin
./setup.sh
```

`setup.sh` installs what is missing, builds the C libraries and runs the
self-test. It needs Python 3.10+ and a C compiler. On Windows, use
[WSL](https://learn.microsoft.com/windows/wsl/install). A ready-made macOS arm64
binary is on the [releases page](https://github.com/IchNukeDichWeg/Pygin/releases).

## UCI options

`cuci.py` is the UCI engine (`setoption name <Option> value <x>`):

| Option | Type | Default | Range | Purpose |
|:-------|:-----|--------:|:------|:--------|
| `Threads` | spin | 1 | 1–512 | Lazy-SMP search threads. Above your **physical** core count they cost strength |
| `Hash` | spin | 192 | 2–24576 | TT size (MB), rounded **down** to a power of two. Raise it for long games or analysis: at 50+0.5 the default is about 90% full after 16 moves |
| `MultiPV` | spin | 1 | 1–20 | PV lines reported. >1 is an analysis mode that bypasses the book |
| `Skill Level` | spin | 40 | 0–40 | Weaker play for human opponents. **40 = full strength**. **Not an Elo scale** |
| `OwnBook` | check | false | -- | Play from the bundled Polyglot book |
| `Move Overhead` | spin | 40 | 0–5000 | Clock margin (ms) for GUI/network lag |
| `UCI_Chess960` | check | false | -- | Chess960 / Fischer random. See [Chess960](#chess960) |
| `SyzygyPath` | string |  | -- | Folder of local Syzygy `.rtbw`/`.rtbz` tables; the man-count is **detected from what is on disk** |
| `Ponder` | check | false | -- | Think on the opponent's clock; a ponderhit honours the soft-stop |

<details>
<summary><b>The other options</b></summary>

| Option | Type | Default | Range | Purpose |
|:-------|:-----|--------:|:------|:--------|
| `BookFile` | string |  | -- | Path to Polyglot `.bin` book (empty ⇒ bundled `Perfect2023.bin`) |
| `UseTB` | check | false | -- | Probe Syzygy at the root: **local `SyzygyPath` first**, then the online Lichess probe (needs network) |
| `Premove` | check | false | -- | Emit certified instant-reply premoves |
| `UCI_ShowWDL` | check | true | -- | Emit `wdl` on info lines |
| `Clear Hash` | button | -- | -- | Wipe the transposition table without `ucinewgame` |
| `Contempt` | spin | 50 | -100–100 | Draw score bias (cp) when ahead/behind |
| `SoftStop` | spin | 55 | 0–100 | Base soft-stop fraction (% of the move budget) |
| `SoftStopStable` | spin | 44 | 0–100 | Fraction once the best move is stable |
| `SoftStopUnstable` | spin | 80 | 0–100 | Fraction while the best move is changing |
| `SoftStopStableIters` | spin | 3 | 1–20 | Iterations the best move must hold to count as stable |

</details>

There is no `UCI_Elo`, because no Elo curve has been fitted.
[How `Skill Level` works](docs/DETAILS.md#skill-level)

### Chess960

Turn it on with `setoption name UCI_Chess960 value true`.

**About 3700 ±20 on CCRL's Chess960 list.** v72 played 400 games at 50+0.5 against
each of two engines from that list on 31.12.2026:

| Opponent | Score | Elo difference | Places v72 at |
|---|---|---|---|
| rated 3611 | 64.88% | +107 ±28 | 3718 |
| rated 3756 | 41.50% | -60 ±20 | 3696 |

This list has its own scale, so 3700 here does not compare with 3580 on the Blitz
list. The net was trained on standard chess only, but it helps in Chess960 just
as much. [Details](docs/DETAILS.md#chess960)

## Running a match

```bash
# the live engine vs the previous release: 100 positions, both colours = 200 games
python3 match.py cengine.py "Old Engine/70/engine70.py" 100 0 --workers 0
```

`stockfish_engine.py` as the second engine plays the Stockfish on your `PATH`
(`--sf-elo N` limits it, 0 = full strength). `odds.py` plays material and time
odds. [More on matches and tools](docs/DETAILS.md#matches-and-tools)

## License

- **Source:** MIT -- see [`LICENSE`](LICENSE).
- **Released binaries** bundle [`python-chess`](https://github.com/niklasf/python-chess)
  (GPL-3.0+), so the binary distribution is GPL-3.0 as a whole. Full text,
  source pointers and credits (Perfect2023 book -- Sedat Canbaz; UHO suites --
  Stefan Pohl) in [`THIRD_PARTY_LICENSES.md`](docs/THIRD_PARTY_LICENSES.md).
