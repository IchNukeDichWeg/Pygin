"""The search is compiled twice (csearch.c, "Two instances of the search").
This checks the parts that a node count cannot show:
  1. every FIXED value is also in cfg_vals, else a changed switch would be ignored;
  2. the shipped configuration really runs the fast instance;
  3. a changed switch falls back to the slow one, and both search the same tree.
Run: python3 testing/test_fast_search.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import chess                                                    # noqa: E402

FENS = ("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
        "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
        "r1bq1rk1/pp2bppp/2n1pn2/3p4/2PP4/2N2N2/PP2BPPP/R1BQ1RK1 w - - 0 9")


def search(e, fen):
    e.new_game()                 # histories and correction tables
    e._lib.cs_tt_reset()
    mv = e.get_best_move(chess.Board(fen), 10)
    return mv, e.nodes_searched, e._lib.get_fast_search()


def main():
    src = open("csearch.c").read()
    fixed = re.findall(r"^#define (g_\w+)\s+FIXED\((-?\d+), (g_\w+)\)$", src, re.M)
    body = src[src.index("int cfg_vals("):]
    listed = re.findall(r"\bC\((g_\w+)\)", body[:body.index("#undef C")])
    ok = len(fixed) > 50 and all(a == b for a, _, b in fixed) \
        and sorted(listed) == sorted(a for a, _, _ in fixed)
    room = int(re.search(r"#define CFG_MAX (\d+)", src).group(1)) >= len(listed) + 20
    print(f"{'PASS' if ok and room else 'FAIL'}  {len(fixed)} fixed switches, "
          f"{len(listed)} compared before a search")
    bad = not (ok and room)

    from cengine import Engine
    e = Engine()
    e.use_book = e.use_tb = False
    e.smp_workers = 1
    search(e, FENS[0])           # so that both passes start after a search
    fast = [search(e, f) for f in FENS]
    e._lib.set_fast_search(0)
    slow = [search(e, f) for f in FENS]
    e._lib.set_fast_search(1)
    if not all(r[2] == 1 for r in fast):
        print("FAIL  the shipped configuration runs the slow instance: a default "
              "in cengine.py differs from its FIXED value in csearch.c")
        bad = True
    if any(r[2] for r in slow) or [r[:2] for r in fast] != [r[:2] for r in slow]:
        print("FAIL  the two instances differ", fast, slow)
        bad = True
    e._lib.set_iir(0)
    if search(e, FENS[0])[2]:
        print("FAIL  a changed switch still runs the fast instance")
        bad = True
    if not bad:
        print(f"PASS  fast instance used, same tree in both "
              f"({sum(r[1] for r in fast)} nodes)")
    return int(bad)


if __name__ == "__main__":
    sys.exit(main())
