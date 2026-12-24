"""TrapDoor/trapdoor.py -- reference move generator for chess.com Trap Door Chess.

Pure Python, no dependencies. It is the ORACLE for any fast port (the C
search will be checked against it the way nnue_ref.py checks nnue.c), so it
is written for being obviously right, not for speed.

The rules, as chess.com's own rule engine applies them (every line below was
checked on its Trap Door analysis board on 17.12.2026; TrapDoor/PLAN.md has
the test positions). chess.com's rule string is "prm/p8$qrbn snk/12": normal
promotion plus its "Shrinking Board" rule with parameter 12.

  1. Standard chess until Black completes move 12 (fullmove 12, ply 24).
  2. Black's 12th move must be legal on the full 8x8 board: it may not ignore
     a check from a piece that is about to fall.
  3. Right after that move the outer ring (files a/h, ranks 1/8, 28 squares)
     drops. Every piece on it is removed, both colours.
  4. A king that falls loses. Both kings fall: draw ("Kings exploded").
     This is decided FIRST: Black mating on move 12 with its own king on the
     rim still loses.
  5. Check, mate and stalemate after the drop are judged on the 6x6 board
     b2-g7 (an 8x8 mate whose guard falls is only a check).
  6. On 6x6: no piece moves to or through a dropped square. The 6x6 board is
     convex, so "through" never happens: masking targets is enough.
  7. Promotion moves to the new last rank: rank 7 for White, rank 2 for
     Black, and it is mandatory (Q/R/B/N). A pawn standing on that rank when
     the floor drops stays a pawn and can never move again.
  8. Pawns on rank 2 / 7 keep the double step after the drop (d2-d4 is legal).
  9. En passant across the drop works: 12...d7-d5 allows 13.exd6.
 10. Castling is impossible after the drop (kings and rooks start on the rim).
 11. Threefold repetition counts positions WITHOUT the countdown (the plain
     Nf3/Ng1 shuffle is a draw after 4...Ng8, the start position counting
     as the first occurrence), stalemate is a draw.

Not verified (chess.com's analysis board does not adjudicate them): whether
the drop resets the 50-move clock (kept unchanged here), insufficient-material
draws (K vs K kept playing on the analysis board), and whether a post-drop
position can repeat a pre-drop one (counted equal here, placement-based).

Squares: a1 = 0, h1 = 7, a8 = 56, h8 = 63. A move is an int:
from | to << 6 | promo << 12 (promo is a piece index 1..4, 0 = none).
"""

DROP_MOVE = 12           # the floor drops after Black's move with this number

WHITE, BLACK = 0, 1
PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING = range(6)
PIECE_CHARS = "pnbrqk"

FULL = (1 << 64) - 1
RIM = 0xFF818181818181FF          # files a/h + ranks 1/8, 28 squares
INNER = FULL ^ RIM                # b2-g7, 36 squares
assert INNER == 0x007E7E7E7E7E7E00

RANK = [0xFF << (8 * r) for r in range(8)]

# promotion squares per colour, [pre-drop, post-drop]
PROMO_MASK = [[RANK[7], RANK[6] & INNER], [RANK[0], RANK[1] & INNER]]

# castling-right bits and the squares that clear them
WK, WQ, BK, BQ = 1, 2, 4, 8
CASTLE_CLEAR = {4: WK | WQ, 7: WK, 0: WQ, 60: BK | BQ, 63: BK, 56: BQ}


def sq_name(s):
    return "abcdefgh"[s & 7] + str((s >> 3) + 1)


def parse_sq(name):
    return "abcdefgh".index(name[0]) + 8 * (int(name[1]) - 1)


def _step_table(deltas):
    table = []
    for s in range(64):
        f, r = s & 7, s >> 3
        bb = 0
        for df, dr in deltas:
            if 0 <= f + df < 8 and 0 <= r + dr < 8:
                bb |= 1 << (s + df + 8 * dr)
        table.append(bb)
    return table


KNIGHT_ATT = _step_table([(1, 2), (2, 1), (2, -1), (1, -2),
                          (-1, -2), (-2, -1), (-2, 1), (-1, 2)])
KING_ATT = _step_table([(1, 0), (1, 1), (0, 1), (-1, 1),
                        (-1, 0), (-1, -1), (0, -1), (1, -1)])
PAWN_ATT = [_step_table([(-1, 1), (1, 1)]), _step_table([(-1, -1), (1, -1)])]

# rays per direction; the first four grow the square index, the last four shrink it
DIRS = [(0, 1), (1, 0), (1, 1), (-1, 1), (0, -1), (-1, 0), (1, -1), (-1, -1)]
RAYS = []
for _df, _dr in DIRS:
    _row = []
    for _s in range(64):
        _f, _r, _bb = _s & 7, _s >> 3, 0
        while 0 <= _f + _df < 8 and 0 <= _r + _dr < 8:
            _f += _df
            _r += _dr
            _bb |= 1 << (_f + 8 * _r)
        _row.append(_bb)
    RAYS.append(_row)
ROOK_DIRS = (0, 1, 4, 5)
BISHOP_DIRS = (2, 3, 6, 7)


def _slide(s, occ, dirs):
    att = 0
    for d in dirs:
        ray = RAYS[d][s]
        blockers = ray & occ
        if blockers:
            b = (blockers & -blockers).bit_length() - 1 if d < 4 \
                else blockers.bit_length() - 1
            ray ^= RAYS[d][b]
        att |= ray
    return att


def rook_att(s, occ):
    return _slide(s, occ, ROOK_DIRS)


def bishop_att(s, occ):
    return _slide(s, occ, BISHOP_DIRS)


def _bits(bb):
    while bb:
        low = bb & -bb
        yield low.bit_length() - 1
        bb ^= low


def make_move(frm, to, promo=0):
    return frm | (to << 6) | (promo << 12)


def move_uci(m):
    promo = m >> 12
    return sq_name(m & 63) + sq_name((m >> 6) & 63) + \
        (PIECE_CHARS[promo] if promo else "")


class Position:
    """One Trap Door position. push() returns a new Position (copy-make)."""

    __slots__ = ("bb", "turn", "castling", "ep", "halfmove", "fullmove",
                 "result", "termination")

    def __init__(self, fen=None):
        self.bb = [[0] * 6, [0] * 6]
        self.turn = WHITE
        self.castling = 0
        self.ep = None
        self.halfmove = 0
        self.fullmove = 1
        self.result = None          # "1-0" / "0-1" / "1/2-1/2" once the drop decides it
        self.termination = None
        if fen is not None:
            self._set_fen(fen)

    # ---- state ------------------------------------------------------------
    @property
    def dropped(self):
        return self.fullmove > DROP_MOVE

    @property
    def mask(self):
        return INNER if self.dropped else FULL

    @property
    def countdown(self):
        """Plies until the floor drops; 0 once it has dropped."""
        if self.dropped:
            return 0
        return (DROP_MOVE - self.fullmove) * 2 + (2 if self.turn == WHITE else 1)

    def occ(self, color):
        b = self.bb[color]
        return b[0] | b[1] | b[2] | b[3] | b[4] | b[5]

    def piece_at(self, s):
        bit = 1 << s
        for c in (WHITE, BLACK):
            for p in range(6):
                if self.bb[c][p] & bit:
                    return c, p
        return None

    def king_sq(self, color):
        k = self.bb[color][KING]
        return k.bit_length() - 1 if k else None

    def copy(self):
        p = Position.__new__(Position)
        p.bb = [self.bb[0][:], self.bb[1][:]]
        p.turn = self.turn
        p.castling = self.castling
        p.ep = self.ep
        p.halfmove = self.halfmove
        p.fullmove = self.fullmove
        p.result = self.result
        p.termination = self.termination
        return p

    # ---- attacks ----------------------------------------------------------
    def attacked(self, s, by):
        """Is square s attacked by colour `by`? No mask is needed: after the
        drop there are no pieces on the rim, and a ray between two inner
        squares never leaves the 6x6 board."""
        b = self.bb[by]
        occ = self.occ(WHITE) | self.occ(BLACK)
        if KNIGHT_ATT[s] & b[KNIGHT] or KING_ATT[s] & b[KING]:
            return True
        if PAWN_ATT[by ^ 1][s] & b[PAWN]:
            return True
        if rook_att(s, occ) & (b[ROOK] | b[QUEEN]):
            return True
        return bool(bishop_att(s, occ) & (b[BISHOP] | b[QUEEN]))

    def in_check(self, color=None):
        color = self.turn if color is None else color
        k = self.king_sq(color)
        return k is not None and self.attacked(k, color ^ 1)

    # ---- move generation ----------------------------------------------------
    def pseudo_moves(self):
        us, them = self.turn, self.turn ^ 1
        mask = self.mask
        own, opp = self.occ(us), self.occ(them)
        occ = own | opp
        free = mask & ~own
        b = self.bb[us]
        out = []

        promo_mask = PROMO_MASK[us][1 if self.dropped else 0]
        up = 8 if us == WHITE else -8
        start_rank = RANK[1] if us == WHITE else RANK[6]
        ep_bit = (1 << self.ep) if self.ep is not None else 0
        for s in _bits(b[PAWN]):
            targets = []
            one = s + up
            if 0 <= one < 64 and (mask >> one) & 1 and not (occ >> one) & 1:
                targets.append(one)
                two = one + up
                if (1 << s) & start_rank and (mask >> two) & 1 \
                        and not (occ >> two) & 1:
                    targets.append(two)
            targets.extend(_bits(PAWN_ATT[us][s] & mask & (opp | ep_bit)))
            for t in targets:
                if (1 << t) & promo_mask:
                    for pr in (QUEEN, ROOK, BISHOP, KNIGHT):
                        out.append(make_move(s, t, pr))
                else:
                    out.append(make_move(s, t))

        for s in _bits(b[KNIGHT]):
            out.extend(make_move(s, t) for t in _bits(KNIGHT_ATT[s] & free))
        for s in _bits(b[BISHOP]):
            out.extend(make_move(s, t) for t in _bits(bishop_att(s, occ) & free))
        for s in _bits(b[ROOK]):
            out.extend(make_move(s, t) for t in _bits(rook_att(s, occ) & free))
        for s in _bits(b[QUEEN]):
            att = rook_att(s, occ) | bishop_att(s, occ)
            out.extend(make_move(s, t) for t in _bits(att & free))
        for s in _bits(b[KING]):
            out.extend(make_move(s, t) for t in _bits(KING_ATT[s] & free))

        # castling: only before the drop (castling is cleared when it happens)
        if self.castling and not self.dropped:
            home = 4 if us == WHITE else 60
            if b[KING] == 1 << home and not self.attacked(home, them):
                ks, qs = (WK, WQ) if us == WHITE else (BK, BQ)
                if self.castling & ks and b[ROOK] & (1 << (home + 3)) \
                        and not occ & (0b11 << (home + 1)) \
                        and not self.attacked(home + 1, them):
                    out.append(make_move(home, home + 2))
                if self.castling & qs and b[ROOK] & (1 << (home - 4)) \
                        and not occ & (0b111 << (home - 3)) \
                        and not self.attacked(home - 1, them):
                    out.append(make_move(home, home - 2))
        return out

    def _make(self, m):
        """Play m on the current board, no drop yet. Returns the new Position."""
        frm, to, promo = m & 63, (m >> 6) & 63, m >> 12
        us, them = self.turn, self.turn ^ 1
        p = self.copy()
        b, o = p.bb[us], p.bb[them]
        fbit, tbit = 1 << frm, 1 << to
        piece = next(pt for pt in range(6) if b[pt] & fbit)

        captured = False
        for pt in range(6):
            if o[pt] & tbit:
                o[pt] ^= tbit
                captured = True
                break
        if piece == PAWN and to == self.ep:
            o[PAWN] ^= 1 << (to - 8 if us == WHITE else to + 8)
            captured = True

        b[piece] ^= fbit
        b[promo if promo else piece] |= tbit
        if piece == KING and abs(to - frm) == 2:
            rf, rt = (frm + 3, frm + 1) if to > frm else (frm - 4, frm - 1)
            b[ROOK] ^= (1 << rf) | (1 << rt)

        p.castling &= ~(CASTLE_CLEAR.get(frm, 0) | CASTLE_CLEAR.get(to, 0))
        p.ep = (frm + to) // 2 if piece == PAWN and abs(to - frm) == 16 else None
        p.halfmove = 0 if piece == PAWN or captured else self.halfmove + 1
        p.turn = them
        return p

    def _finish(self, mover):
        """After `mover` moved: fullmove bookkeeping and the drop."""
        if mover == BLACK:
            if self.fullmove == DROP_MOVE:
                self._drop()
            self.fullmove += 1

    def _drop(self):
        for c in (WHITE, BLACK):
            for pt in range(6):
                self.bb[c][pt] &= INNER
        self.castling = 0
        # an e.p. square on the rim (after a7-a5 / h2-h4) points at a pawn
        # that just fell; drop it so the FEN never shows a dead target
        if self.ep is not None and not (INNER >> self.ep) & 1:
            self.ep = None
        # 50-move clock left unchanged: chess.com behaviour unverified
        w_gone = not self.bb[WHITE][KING]
        b_gone = not self.bb[BLACK][KING]
        if w_gone or b_gone:
            self.result = "1/2-1/2" if w_gone and b_gone else \
                ("0-1" if w_gone else "1-0")
            self.termination = "Kings exploded" if w_gone and b_gone \
                else "King exploded"

    def legal_children(self):
        """[(move, child)] for every legal move. Legality is judged on the
        board as it is when the move is played (8x8 for Black's 12th move),
        then the drop is applied to the child."""
        if self.result is not None:
            return []
        out = []
        us = self.turn
        for m in self.pseudo_moves():
            child = self._make(m)
            if child.in_check(us):
                continue
            child._finish(us)
            out.append((m, child))
        return out

    def legal_moves(self):
        return [m for m, _ in self.legal_children()]

    def push(self, m):
        for mv, child in self.legal_children():
            if mv == m:
                return child
        raise ValueError(f"illegal move {move_uci(m)} in {self.fen()}")

    def push_uci(self, uci):
        promo = PIECE_CHARS.index(uci[4]) if len(uci) > 4 else 0
        return self.push(make_move(parse_sq(uci[:2]), parse_sq(uci[2:4]), promo))

    # ---- game end -----------------------------------------------------------
    def status(self):
        """None while the game goes on, else (result, termination). Covers
        the drop, mate and stalemate; repetition and the 50-move rule need
        the game history (see Game)."""
        if self.result is not None:
            return self.result, self.termination
        if self.legal_children():
            return None
        if self.in_check():
            return ("0-1" if self.turn == WHITE else "1-0"), "Checkmate"
        return "1/2-1/2", "Stalemate"

    def rep_key(self):
        """Position identity for threefold repetition. No countdown in it:
        chess.com drew the Nf3/Ng1 shuffle after 4...Ng8. The e.p. square counts
        only when an e.p. capture is legal (FIDE / python-chess)."""
        ep = None
        if self.ep is not None:
            for m, _ in self.legal_children():
                if (m >> 6) & 63 == self.ep and \
                        self.bb[self.turn][PAWN] & (1 << (m & 63)):
                    ep = self.ep
                    break
        return (tuple(self.bb[0]), tuple(self.bb[1]), self.turn,
                self.castling, ep)

    def tt_key(self):
        """Search identity: the rep_key plus the countdown. Two positions
        with the same pieces but a different countdown are different games
        (a rim piece that is safe at countdown 9 is lost at countdown 1)."""
        return self.rep_key() + (self.countdown,)

    # ---- FEN ----------------------------------------------------------------
    def _set_fen(self, fen):
        parts = fen.split()
        rows = parts[0].split("/")
        if len(rows) != 8:
            raise ValueError("FEN needs 8 ranks")
        for i, row in enumerate(rows):
            f = 0
            for ch in row:
                if ch.isdigit():
                    f += int(ch)
                else:
                    c = WHITE if ch.isupper() else BLACK
                    self.bb[c][PIECE_CHARS.index(ch.lower())] |= 1 << ((7 - i) * 8 + f)
                    f += 1
        self.turn = WHITE if parts[1] == "w" else BLACK
        cr = parts[2] if len(parts) > 2 else "-"
        self.castling = (WK if "K" in cr else 0) | (WQ if "Q" in cr else 0) | \
            (BK if "k" in cr else 0) | (BQ if "q" in cr else 0)
        self.ep = parse_sq(parts[3]) if len(parts) > 3 and parts[3] != "-" else None
        if self.ep is not None:
            # A square with no enemy pawn behind it is not an e.p. square: the
            # capture removes that pawn with XOR and would create one instead.
            rank, step = (5, -8) if self.turn == WHITE else (2, 8)
            if self.ep >> 3 != rank or \
                    not (self.bb[self.turn ^ 1][PAWN] >> (self.ep + step)) & 1:
                self.ep = None
        self.halfmove = int(parts[4]) if len(parts) > 4 else 0
        self.fullmove = int(parts[5]) if len(parts) > 5 else 1
        # parts[6:] is chess.com's rule suffix ("- - prm/p8$qrbn snk/12"); ignored
        if self.dropped:
            if (self.occ(WHITE) | self.occ(BLACK)) & RIM:
                raise ValueError("fullmove > 12 means the floor has dropped, "
                                 "but there are pieces on the rim")
            self.castling = 0
            for c, tag in ((WHITE, "0-1"), (BLACK, "1-0")):
                if not self.bb[c][KING] and self.result is None:
                    self.result, self.termination = tag, "King exploded"
            if not self.bb[WHITE][KING] and not self.bb[BLACK][KING]:
                self.result, self.termination = "1/2-1/2", "Kings exploded"

    def fen(self):
        rows = []
        for r in range(7, -1, -1):
            row, empty = "", 0
            for f in range(8):
                pc = self.piece_at(r * 8 + f)
                if pc is None:
                    empty += 1
                    continue
                if empty:
                    row += str(empty)
                    empty = 0
                ch = PIECE_CHARS[pc[1]]
                row += ch.upper() if pc[0] == WHITE else ch
            rows.append(row + (str(empty) if empty else ""))
        cr = "".join(ch for bit, ch in ((WK, "K"), (WQ, "Q"), (BK, "k"), (BQ, "q"))
                     if self.castling & bit) or "-"
        ep = sq_name(self.ep) if self.ep is not None else "-"
        return (f"{'/'.join(rows)} {'w' if self.turn == WHITE else 'b'} {cr} "
                f"{ep} {self.halfmove} {self.fullmove}")


START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


class Game:
    """A position plus its history, for repetition and the 50-move rule."""

    def __init__(self, fen=START_FEN):
        self.pos = Position(fen)
        self.keys = [self.pos.rep_key()]

    def push_uci(self, uci):
        self.pos = self.pos.push_uci(uci)
        self.keys.append(self.pos.rep_key())
        return self.pos

    def status(self):
        st = self.pos.status()
        if st is not None:
            return st
        if self.keys.count(self.keys[-1]) >= 3:
            return "1/2-1/2", "Threefold repetition"
        if self.pos.halfmove >= 100:
            return "1/2-1/2", "50-move rule"
        return None


def perft(pos, depth):
    if depth == 0:
        return 1
    children = pos.legal_children()
    if depth == 1:
        return len(children)
    return sum(perft(child, depth - 1) for _, child in children)


if __name__ == "__main__":
    import sys
    import time
    fen = sys.argv[1] if len(sys.argv) > 1 else START_FEN
    depth = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    t = time.time()
    print(f"perft({depth}) = {perft(Position(fen), depth)}  "
          f"({time.time() - t:.1f} s)")
