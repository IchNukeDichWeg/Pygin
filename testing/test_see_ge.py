#!/usr/bin/env python3
"""The search's own SEE against eval_c.c's see().

csearch.c asks "is this capture worth at least thr?" (see_ge) and, where the
order needs it, "how much?" (see_val). Both must agree with see(), which
engine.py uses too, on every legal capture of random positions: random walks
from the start and from capture-rich and promotion-rich starts, and random
piece scatters with more attackers per square than games have.

    python3 testing/test_see_ge.py [positions]
"""
import ctypes
import os
import random
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [REPO, os.path.join(REPO, "lib")]
import chess  # noqa: E402

U64 = ctypes.c_uint64
INT_MIN = -2 ** 31
STARTS = [chess.STARTING_FEN,
          "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
          "8/PPP4k/8/2pPp3/2PpP3/8/4Kppp/8 w - - 0 1",
          "r1bq1rk1/pp2bppp/2n1pn2/3p4/2PP4/2N1PN2/PP2BPPP/R1BQ1RK1 w - - 0 9"]


def scatter(rng):
    """kings plus 10 to 24 random pieces, nobody's king capturable"""
    while True:
        b = chess.Board(None)
        sq = rng.sample(range(64), rng.randint(12, 26))
        b.set_piece_at(sq[0], chess.Piece(chess.KING, True))
        b.set_piece_at(sq[1], chess.Piece(chess.KING, False))
        for s in sq[2:]:
            pt = rng.choice([1, 1, 1, 2, 3, 3, 4, 4, 5])
            if pt == 1 and chess.square_rank(s) in (0, 7):
                pt = 5
            b.set_piece_at(s, chess.Piece(pt, rng.random() < .5))
        b.turn = rng.random() < .5
        if not b.status() & chess.STATUS_OPPOSITE_CHECK:
            return b


def main():
    want = int(sys.argv[1]) if len(sys.argv) > 1 else 6000
    lib = ctypes.CDLL(os.path.join(REPO, "csearch.so"))
    if not hasattr(lib, "cs_see_probe"):
        print("test_see_ge SKIPPED (csearch.so is older than the test)")
        return 0
    lib.see.argtypes = [U64] * 8 + [ctypes.c_int] * 4
    lib.cs_see_probe.argtypes = ([U64] * 8 + [ctypes.c_int] * 2
                                 + [ctypes.c_uint32, ctypes.c_int])
    rng = random.Random(20270101)
    n = bad = neg = ep = 0
    pos = 0
    b = chess.Board()
    while pos < want:
        if pos % 3 == 0:
            b = scatter(rng)
        elif pos % 3 == 1 or b.is_game_over() or b.fullmove_number > 70:
            b = chess.Board(rng.choice(STARTS))
            for _ in range(rng.randint(0, 60)):
                ms = list(b.legal_moves)
                if not ms:
                    break
                b.push(rng.choice(ms))
        pos += 1
        bb = (b.pawns, b.knights, b.bishops, b.rooks, b.queens, b.kings,
              b.occupied_co[True], b.occupied_co[False])
        for mv in b.legal_moves:
            if not b.is_capture(mv):
                continue
            is_ep = b.is_en_passant(mv)
            victim = 1 if is_ep else b.piece_type_at(mv.to_square)
            word = (mv.from_square | mv.to_square << 6
                    | (mv.promotion or 0) << 12
                    | b.piece_type_at(mv.from_square) << 15
                    | victim << 18 | (1 << 21 if is_ep else 0))
            ref = lib.see(*bb, int(b.turn), mv.from_square, mv.to_square,
                          int(is_ep))
            eps = b.ep_square if b.ep_square is not None else -1

            def probe(t):
                return lib.cs_see_probe(*bb, int(b.turn), eps, word, t)
            got = probe(INT_MIN)
            ts = {0, ref - 1, ref, ref + 1, -10, 100, rng.randint(-1000, 1000),
                  *(-69 * d for d in range(1, 7))}
            wrong = [t for t in ts if probe(t) != (ref >= t)]
            n += 1
            neg += ref < 0
            ep += is_ep
            if got != ref or wrong:
                bad += 1
                if bad <= 5:
                    print("  FAIL", b.fen(), mv, "see", ref, "see_val", got,
                          "wrong at thr", wrong)
    print(f"  {n:,} captures ({neg:,} losing, {ep} en passant), "
          f"{bad} mismatches")
    ok = bad == 0 and neg > 1000 and ep > 5
    print("test_see_ge", "OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
