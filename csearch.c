/* csearch.c -- the C search core: the SHIPPED engine's entire per-node loop.
 * cengine.py is the Python root driver (iterative deepening, time policy,
 * book/TB, eval-param sync); cuci.py the UCI host. Everything per-node lives
 * here: the board layer (extracted from movegen.c, perft-verified), staged
 * move ordering, the lockless array TT (persistent + Lazy-SMP-shared),
 * pruning, quiescence and the FULL static eval -- a bit-exact port of
 * engine.py's _evaluate_static (differential-verified over 3M positions),
 * with every tunable synced from the live engine.py instance at startup.
 * Feature toggles carry their A/B verdicts inline below; the driver-side
 * summary is cengine.py's docstring.
 *
 * Build: ./setup.sh -- or directly (setup.sh picks -mcpu=native on ARM /
 * Apple Silicon, -march=native on x86):
 *   clang -O3 -mcpu=native -shared -fPIC -w -I. \
 *         -o csearch.so csearch.c eval_c.c Constants.c -lm -lpthread
 * (csearch.c single-TU-includes NNUE/nnue.c -- the FI-15 NNUE build-out,
 * dormant behind set_use_nnue/cengine.USE_NNUE, default 0 = byte-exact.)
 *
 * History: born 2026-07-08 as an isolated phase-1/2 prototype (roadmap
 * #29/#30) measuring the per-node NPS ceiling for the GO/NO-GO gate --
 * full-eval C alpha-beta ~13.5M nodes/s vs the Python engine's ~90k =
 * ~150x, GO -- and the shipped core ever since the phase-3 root driver
 * landed (Old Engine/31 on; strongest engine in the repo, 29-1-0 vs v30
 * on arrival). */

#include <stdint.h>
#include <stddef.h>   /* FI-66: offsetof for the layout assert */
#include <limits.h>
#include <stdlib.h>   /* FI-16: qsort for the movegen multiset check */
#include <stdio.h>
#include "Constants.h"   /* #2.1/#2.2: magic tables + INBETWEEN_BITBOARDS */

#define WHITE 1
#define BLACK 0

/* ---------- file masks (a1=bit0 .. h8=bit63) ----------------------------- */
static const uint64_t FILE_A = 0x0101010101010101ULL;
static const uint64_t FILE_H = 0x8080808080808080ULL;
static const uint64_t RANK_2 = 0x000000000000FF00ULL;
static const uint64_t RANK_7 = 0x00FF000000000000ULL;
static const uint64_t RANK_4 = 0x00000000FF000000ULL;
static const uint64_t RANK_5 = 0x000000FF00000000ULL;
static const uint64_t RANK_1 = 0x00000000000000FFULL;
static const uint64_t RANK_8 = 0xFF00000000000000ULL;

/* ---------- precomputed leaper tables ------------------------------------ */
/* W-15: knight/king tables are bit-identical to Constants.c's
 * KNIGHT_ATTACKS/KING_ATTACKS (verified), so alias those const tables; only
 * the PAWN table stays runtime-built (Constants' pawn tables use the
 * opposite "attacked-by" convention). */
#define KNIGHT_ATT KNIGHT_ATTACKS
#define KING_ATT   KING_ATTACKS
static uint64_t PAWN_ATT[2][64];   /* [WHITE]/[BLACK] */
static int tables_ready = 0;

/* FI-01: Zobrist randoms -- the position key is maintained INCREMENTALLY on
 * the Board through apply_move/make_null (O(1) XORs) instead of the old
 * 9-MIX full-state hash recomputed at every node. Seeded once (splitmix64,
 * fixed seed => reproducible keys across runs/machines). */
static uint64_t Z_PSQ[2][7][64];   /* [color][pt 1..6][sq] */
static uint64_t Z_EP[65];          /* [ep+1]; Z_EP[0] (no ep) = 0 */
static uint64_t Z_CR[64];          /* per castling-rights rook-home square */
static uint64_t Z_TURN;

static uint64_t splitmix64(uint64_t* x)
{
    uint64_t z = (*x += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

/* --- step-5 eval masks (built once alongside PAWN_ATT; ports of
 * engine.py's _build_pawn_masks) ------------------------------------------ */
static uint64_t FILE_BB8[8], ADJ_FILES[8];
static uint64_t PASSED_MASK[2][64];    /* enemy pawns that stop/guard a passer */
static uint64_t SUPPORT_MASK[2][64];   /* own pawns adjacent, at-or-behind */
static uint64_t STOPATK_MASK[2][64];   /* enemy pawns attacking the stop square */
static int CENTER_MANH[64];            /* centre Manhattan distance, 0..6 */

static void cuckoo_build(void);        /* FI-29: defined with the repetition
                                        * machinery (needs the sliders below);
                                        * called once Z_PSQ/Z_TURN are set. */

/* C-06: runs once at .so load (constructor) -- see eval_c.c's note; the
 * exported generators no longer pay an init call + branch per invocation. */
__attribute__((constructor))
static void init_tables(void)
{
    if (tables_ready) return;
    for (int sq = 0; sq < 64; sq++) {
        uint64_t b = 1ULL << sq;
        /* W-15: knight/king aliased to Constants.c; only pawn stays here. */
        PAWN_ATT[WHITE][sq] = ((b << 9) & ~FILE_A) | ((b << 7) & ~FILE_H);
        PAWN_ATT[BLACK][sq] = ((b >> 7) & ~FILE_A) | ((b >> 9) & ~FILE_H);
    }
    for (int f = 0; f < 8; f++) FILE_BB8[f] = FILE_A << f;
    for (int f = 0; f < 8; f++)
        ADJ_FILES[f] = (f > 0 ? FILE_BB8[f - 1] : 0) | (f < 7 ? FILE_BB8[f + 1] : 0);
    static const int edge[8] = {3, 2, 1, 0, 0, 1, 2, 3};
    for (int sq = 0; sq < 64; sq++)
        CENTER_MANH[sq] = edge[sq & 7] + edge[sq >> 3];
    for (int sq = 0; sq < 64; sq++) {
        int f = sq & 7, r = sq >> 3;
        for (int color = 0; color < 2; color++) {
            uint64_t passed = 0, support = 0, stop = 0;
            int alo = (color == WHITE) ? r + 1 : 0;   /* ranks strictly ahead */
            int ahi = (color == WHITE) ? 8 : r;
            for (int nf = f - 1; nf <= f + 1; nf++) {
                if (nf < 0 || nf > 7) continue;
                for (int nr = alo; nr < ahi; nr++) passed |= 1ULL << (nr * 8 + nf);
            }
            int blo = (color == WHITE) ? 0 : r;       /* ranks at-or-behind */
            int bhi = (color == WHITE) ? r + 1 : 8;
            for (int nf = f - 1; nf <= f + 1; nf += 2) {
                if (nf < 0 || nf > 7) continue;
                for (int nr = blo; nr < bhi; nr++) support |= 1ULL << (nr * 8 + nf);
            }
            int stop_r = (color == WHITE) ? r + 1 : r - 1;
            if (stop_r >= 0 && stop_r < 8) {
                int atk_r = (color == WHITE) ? stop_r + 1 : stop_r - 1;
                if (atk_r >= 0 && atk_r < 8)
                    for (int nf = f - 1; nf <= f + 1; nf += 2)
                        if (nf >= 0 && nf <= 7) stop |= 1ULL << (atk_r * 8 + nf);
            }
            PASSED_MASK[color][sq] = passed;
            SUPPORT_MASK[color][sq] = support;
            STOPATK_MASK[color][sq] = stop;
        }
    }
    uint64_t seed = 0x50594749/*PYGI*/ + 0x4E;
    for (int c = 0; c < 2; c++)
        for (int pt = 1; pt <= 6; pt++)
            for (int sq = 0; sq < 64; sq++)
                Z_PSQ[c][pt][sq] = splitmix64(&seed);
    Z_EP[0] = 0;                        /* no-ep contributes nothing */
    for (int i = 1; i < 65; i++) Z_EP[i] = splitmix64(&seed);
    for (int i = 0; i < 64; i++) Z_CR[i] = splitmix64(&seed);
    Z_TURN = splitmix64(&seed);
    cuckoo_build();                     /* FI-29: reversible-move deltas */
    tables_ready = 1;
}

/* ---------- packed move word layout (#2.3) -------------------------------- *
 * Original layout (still readable -- no bits moved):
 *   bits  0- 5 : from          (6)
 *   bits  6-11 : to            (6)
 *   bits 12-14 : promo PT      (3)   0 = no promo, else 2..5 (N,B,R,Q)
 * Added in #2.3 (free, were unused):
 *   bits 15-17 : mover PT      (3)   1..6 (P,N,B,R,Q,K)
 *   bits 18-20 : victim PT     (3)   0 = none, else 1..6
 *                                    (victim != 0 IS the capture predicate)
 *   bit  21    : ep flag       (1)   en-passant capture
 *   bits 22-23 : FI-02.3 SEE-verdict tags (ordering computes, qsearch
 *                 reuses; every key consumer masks to 15 bits)
 *   bits 24-31 : reserved
 */
#define MV_SHIFT_MOVER   15
#define MV_SHIFT_VICTIM  18
#define MV_BIT_EP        (1U << 21)
#define MV_MASK_MOVER    (7U << MV_SHIFT_MOVER)
#define MV_MASK_VICTIM   (7U << MV_SHIFT_VICTIM)
#define MOVE_TAG(from,to,promo,mover,victim,ep) ((uint32_t)( \
        (from) | ((to)<<6) | ((promo)<<12) | \
        ((mover)<<MV_SHIFT_MOVER) | ((victim)<<MV_SHIFT_VICTIM) | \
        ((ep) ? MV_BIT_EP : 0U)))

/* Piece type IDs match python-chess: 1=P 2=N 3=B 4=R 5=Q 6=K. */
#define PT_PAWN   1
#define PT_KNIGHT 2
#define PT_BISHOP 3
#define PT_ROOK   4
#define PT_QUEEN  5
#define PT_KING   6

/* board_piece_type_at: defined right after the Board typedef below. */

/* ---------- slider attacks: magic bitboards (#2.2) ------------------------ *
 * Drop-in replacement for the previous Dumb7Fill bodies; same signature so
 * gen_legal / generate_captures / attacked / sq_attacked_by_them just get
 * faster. Verified byte-identical against the iterative version on random
 * occupancies before this swap landed; perft re-tested below in build.
 * Tables (ROOK_*, BISHOP_*) live in Constants.c.
 */
static inline uint64_t rook_attacks(int sq, uint64_t occ)
{
    occ &= ROOK_MASKS[sq];
    occ *= ROOK_MAGIC_NUMBERS[sq];
    occ >>= 64 - ROOK_REL_BITS[sq];
    return ROOK_ATTACKS[sq][occ];
}

static inline uint64_t bishop_attacks(int sq, uint64_t occ)
{
    occ &= BISHOP_MASKS[sq];
    occ *= BISHOP_MAGIC_NUMBERS[sq];
    occ >>= 64 - BISHOP_REL_BITS[sq];
    return BISHOP_ATTACKS[sq][occ];
}

/* ---------- board struct ------------------------------------------------- */
typedef struct {
    uint64_t pawns, knights, bishops, rooks, queens, kings;
    uint64_t occ[2];          /* occ[BLACK], occ[WHITE] */
    int turn;                 /* WHITE / BLACK */
    int ep;                   /* en-passant target square, or -1 */
    uint64_t castling;        /* bitboard of rook home squares with rights */
    uint64_t key;             /* FI-01: Zobrist, maintained by apply_move */
    /* FI-42: tapered-material/PST accumulator, maintained by apply_move on
     * exactly the squares FI-01's Zobrist update already touches. eval_white
     * used to rebuild these with 12 ctz loops over up to 32 pieces at EVERY
     * eval. Integer addition is order-independent, so the incremental sum is
     * bit-identical to the loop's -- see acc_from_scratch, which stays as the
     * oracle and is the differential gate. */
    int a_mg, a_eg, a_ph;
    uint64_t pkey;            /* Zobrist of the pawns alone (pawn_key) */
} Board;

/* FI-01: full-state key computation -- the ORACLE for the incremental
 * update (make_board entry points + the ZKEY differential); the search
 * itself never calls this per node. Raw ep convention (EP-01's FIDE
 * filter is applied as an O(1) fixup in board_key). */
static uint64_t key_from_scratch(const Board* b)
{
    uint64_t k = (b->turn == WHITE) ? Z_TURN : 0;
    const uint64_t* bbs[7] = {0, &b->pawns, &b->knights, &b->bishops,
                              &b->rooks, &b->queens, &b->kings};
    for (int c = 0; c < 2; c++)
        for (int pt = 1; pt <= 6; pt++)
            for (uint64_t t = *bbs[pt] & b->occ[c]; t; t &= t - 1)
                k ^= Z_PSQ[c][pt][__builtin_ctzll(t)];
    for (uint64_t t = b->castling; t; t &= t - 1)
        k ^= Z_CR[__builtin_ctzll(t)];
    k ^= Z_EP[b->ep + 1];
    return k;
}

/* the oracle for Board.pkey, same split as key_from_scratch */
static uint64_t pawn_key_from_scratch(const Board* b)
{
    uint64_t k = 0;
    for (int c = 0; c < 2; c++)
        for (uint64_t t = b->pawns & b->occ[c]; t; t &= t - 1)
            k ^= Z_PSQ[c][PT_PAWN][__builtin_ctzll(t)];
    return k;
}

static int g_mg_pst[7][64], g_eg_pst[7][64];        /* by PT 1..6 */
static int g_mg_val[7], g_eg_val[7], g_phase_w[7];

/* FI-42: the accumulator's ONE definition of a piece's contribution. White
 * adds and reads the mirrored square, Black subtracts and reads it straight;
 * phase always adds. eval_white's old loops and apply_move's incremental
 * update now both go through this, so they cannot drift apart. */
#define ACC_TERM(c, pt, sq, sign)                                             \
    do {                                                                      \
        int _i = ((c) == WHITE) ? ((sq) ^ 56) : (sq);                         \
        int _s = ((c) == WHITE) ? (sign) : -(sign);                           \
        _mg += _s * (g_mg_val[pt] + g_mg_pst[pt][_i]);                        \
        _eg += _s * (g_eg_val[pt] + g_eg_pst[pt][_i]);                        \
        _ph += g_phase_w[pt];                                                 \
    } while (0)

#define ACC_ADD(mg, eg, ph, c, pt, sq)                                        \
    do { int _mg = mg, _eg = eg, _ph = ph;                                    \
         ACC_TERM(c, pt, sq, +1);                                             \
         (mg) = _mg; (eg) = _eg; (ph) = _ph; } while (0)

#define ACC_REMOVE(mg, eg, ph, c, pt, sq)                                     \
    do { int _mg = mg, _eg = eg, _ph = ph;                                    \
         ACC_TERM(c, pt, sq, -1);                                             \
         _ph -= 2 * g_phase_w[pt];   /* ACC_TERM always adds phase */         \
         (mg) = _mg; (eg) = _eg; (ph) = _ph; } while (0)

/* FI-42: defined next to eval_white (it needs the g_*_pst tables, which are
 * declared far below); make_board is the ONE place a Board enters the C side
 * from Python, so seeding the accumulator here covers every entry -- and it
 * also re-reads the eval params, so a Texel retune between searches can never
 * leave a stale accumulator behind. */
static void acc_from_scratch(Board* b);

static Board make_board(uint64_t pawns, uint64_t knights, uint64_t bishops,
                        uint64_t rooks, uint64_t queens, uint64_t kings,
                        uint64_t occ_w, uint64_t occ_b,
                        int turn, int ep, uint64_t castling)
{
    Board b;
    b.pawns = pawns; b.knights = knights; b.bishops = bishops;
    b.rooks = rooks; b.queens = queens; b.kings = kings;
    b.occ[BLACK] = occ_b; b.occ[WHITE] = occ_w;
    b.turn = turn; b.ep = ep; b.castling = castling;
    b.key = key_from_scratch(&b);      /* FI-01: once per entry from Python */
    b.pkey = pawn_key_from_scratch(&b);
    acc_from_scratch(&b);              /* FI-42: same -- once per entry */
    return b;
}

/* #2.3: piece type at `sq`, or 0 if empty. Used to encode victim PT inside
 * the move word at emit time so the Python search loop never has to call
 * board.piece_type_at / board.is_capture again per move. No branches: what
 * stands on a capture square is close to random, so the old chain of tests
 * paid for wrong predictions. */
static inline int board_piece_type_at(const Board* b, int sq)
{
    return (int)(((b->pawns >> sq) & 1) | ((b->knights >> sq) & 1) * 2
               | ((b->bishops >> sq) & 1) * 3 | ((b->rooks >> sq) & 1) * 4
               | ((b->queens >> sq) & 1) * 5 | ((b->kings >> sq) & 1) * 6);
}

/* Is `sq` attacked by `them`, given occupancy `occ`?  `us` = colour of the
 * piece on sq (for the pawn-attack table lookup).  p/n/bq/rq/k are THEM's
 * pawns / knights / bishops+queens / rooks+queens / king bitboards. */
static inline int attacked(int sq, uint64_t occ, int us,
                    uint64_t p, uint64_t n, uint64_t bq, uint64_t rq, uint64_t k)
{
    if (KNIGHT_ATT[sq] & n)            return 1;
    if (KING_ATT[sq]   & k)            return 1;
    if (PAWN_ATT[us][sq] & p)          return 1;
    /* C-09: skip the magic lookups when no such sliders exist -- frequent
     * in endgames, and attacked() runs per candidate move via legal(). */
    if (bq && (bishop_attacks(sq, occ) & bq))  return 1;
    if (rq && (rook_attacks(sq, occ)   & rq))  return 1;
    return 0;
}

/* Would moving from->to (is_ep: en-passant) leave our king in check? */
static inline int legal(const Board* b, int from, int to, int is_ep)
{
    int us = b->turn, them = us ^ 1;
    uint64_t fb = 1ULL << from, tb = 1ULL << to;
    uint64_t occ = b->occ[0] | b->occ[1];
    uint64_t occ2 = (occ ^ fb) | tb;          /* mover leaves from, lands on to */
    uint64_t capmask = tb;                    /* enemy square removed by the move */
    if (is_ep) {
        int capsq = (us == WHITE) ? to - 8 : to + 8;
        capmask = 1ULL << capsq;
        occ2 &= ~capmask;                     /* the e.p.-captured pawn vanishes */
    }
    uint64_t themocc = b->occ[them] & ~capmask;
    uint64_t kbb = b->kings & b->occ[us];
    if (!(fb & b->kings) && !kbb)
        return 1;   /* kingless side (test positions): no king to expose; ctzll(0) is UB */
    int ksq = (fb & b->kings) ? to : __builtin_ctzll(kbb);
    uint64_t p  = b->pawns   & themocc;
    uint64_t n  = b->knights & themocc;
    uint64_t bq = (b->bishops | b->queens) & themocc;
    uint64_t rq = (b->rooks   | b->queens) & themocc;
    uint64_t k  = b->kings   & themocc;
    return !attacked(ksq, occ2, us, p, n, bq, rq, k);
}

/* Is `sq` attacked by the side NOT to move, on the current board? (castling) */
static inline int sq_attacked_by_them(const Board* b, int sq)
{
    int us = b->turn, them = us ^ 1;
    uint64_t occ = b->occ[0] | b->occ[1];
    uint64_t to = b->occ[them];
    uint64_t p  = b->pawns   & to;
    uint64_t n  = b->knights & to;
    uint64_t bq = (b->bishops | b->queens) & to;
    uint64_t rq = (b->rooks   | b->queens) & to;
    uint64_t k  = b->kings   & to;
    return attacked(sq, occ, us, p, n, bq, rq, k);
}

/* Is the side to move currently in check? */
static inline int in_check(const Board* b)
{
    int us = b->turn;
    uint64_t kbb = b->kings & b->occ[us];
    if (!kbb) return 0;   /* kingless side (test positions): ctzll(0) is UB */
    int ksq = __builtin_ctzll(kbb);
    return sq_attacked_by_them(b, ksq);
}

/* ---------- FI-11: pin-aware legality fast path -------------------------- */
/* legal() pays a full king-attack scan for EVERY pseudo-legal move. But out
 * of check, an ordinary move can only expose our own king if its mover is
 * ABSOLUTELY PINNED -- so one pinned mask per node makes legality free for
 * every unpinned ordinary mover, and legal() is left for the rest.
 *
 * The three exclusions are exact, and each one is load-bearing:
 *   - KING moves: the king itself relocates, so occ2 and the attacked square
 *     both differ; pins say nothing about them.
 *   - EN PASSANT: TWO pieces leave the board and they can leave the SAME
 *     RANK, so neither of them need be pinned for the capture to expose the
 *     king (8/8/8/K2pP2q/8/8/8/k -- the classic horror case).
 *   - IN CHECK an unpinned ordinary mover is legal iff it lands on the single
 *     checker or between it and the king (evmask); in double check only the
 *     king moves. A pinned mover can never help: the squares its pin allows
 *     lie on another line through the king.
 * Everything else keeps calling legal() unchanged, so the emitted move SET
 * and ORDER are identical by construction: this is a speed change only, and
 * it is gated by perft --deep plus the node-exact ladder. */
typedef struct {
    uint64_t pinned;      /* our pieces absolutely pinned to our king */
    uint64_t evmask;      /* landing squares that answer check; ~0 = no check */
    uint64_t kno;         /* with kno_set: every square the enemy attacks */
    int kno_set;          /* 1 = kno is filled. In check it is computed with
                           * our king lifted off the board, so only king steps
                           * may read it there, never the castling squares */
    int slow_all;         /* 1 = kingless: every move takes legal() */
} LegalCtx;

/* `free` = the caller already knows the side to move is not in check */
static inline LegalCtx legal_ctx_k(const Board* b, int free)
{
    LegalCtx c;
    c.pinned = 0;
    c.evmask = ~0ULL;
    c.kno = 0; c.kno_set = 0;
    c.slow_all = 1;
    int us = b->turn;
    uint64_t kbb = b->kings & b->occ[us];
    if (!kbb) return c;                   /* kingless test position */
    int ksq = __builtin_ctzll(kbb);
    uint64_t occ = b->occ[0] | b->occ[1];
    uint64_t them = b->occ[us ^ 1];
    if (!free && sq_attacked_by_them(b, ksq)) {
        uint64_t chk = (KNIGHT_ATT[ksq] & b->knights & them)
                     | (PAWN_ATT[us][ksq] & b->pawns & them)
                     | (KING_ATT[ksq] & b->kings & them)
                     | (bishop_attacks(ksq, occ) & (b->bishops | b->queens) & them)
                     | (rook_attacks(ksq, occ) & (b->rooks | b->queens) & them);
        if (chk & (chk - 1)) c.evmask = 0;          /* double: king moves only */
        else {
            c.evmask = chk;
            if (chk & (b->bishops | b->rooks | b->queens))
                c.evmask |= INBETWEEN_BITBOARDS[ksq][__builtin_ctzll(chk)];
        }
    }
    /* Snipers = enemy sliders that would hit the king on an EMPTY board
     * (magic lookup with occ=0 is the full ray). A sniper pins iff exactly
     * one piece stands between it and the king, and that piece is ours. */
    uint64_t snipers = (rook_attacks(ksq, 0)   & (b->rooks   | b->queens) & them)
                     | (bishop_attacks(ksq, 0) & (b->bishops | b->queens) & them);
    for (; snipers; snipers &= snipers - 1) {
        int s = __builtin_ctzll(snipers);
        /* INBETWEEN_BITBOARDS includes the far endpoint -- mask it off. */
        uint64_t between = INBETWEEN_BITBOARDS[ksq][s] & ~(1ULL << s) & occ;
        if (between && !(between & (between - 1)))
            c.pinned |= between & b->occ[us];
    }
    c.slow_all = 0;
    return c;
}

static inline LegalCtx legal_ctx(const Board* b) { return legal_ctx_k(b, 0); }

/* Drop-in for legal() inside the generators. `is_king`/`is_ep` are known for
 * free at every call site (the generator already branched on piece type). */
static inline int legal_q(const Board* b, const LegalCtx* c,
                          int from, int to, int is_ep, int is_king)
{
    if (!c->slow_all && !is_king && !is_ep) {
        if (!((1ULL << from) & c->pinned))
            return (int)((c->evmask >> to) & 1);   /* legal by construction */
        if (c->evmask != ~0ULL) return 0;          /* pinned while in check */
    }
    return legal(b, from, to, is_ep);
}

/* All legal moves of the pieces (N B R Q K) to squares in `mask`, from-squares
 * descending, targets descending: python-chess's order, shared by the four
 * generators below. Legality is settled once per piece: an unpinned piece has
 * no illegal move (in check: outside evmask). Out of check no slider looks
 * through our king, so with kno a king step is legal iff its target is not on
 * the enemy's attack map. tag_victims = 0 when mask holds empty squares only. */
static inline __attribute__((always_inline)) int gen_pieces(
        const Board* b, const LegalCtx* lc, uint32_t* out, int cnt,
        uint64_t mask, int tag_victims)
{
    const uint64_t own = b->occ[b->turn], occ = b->occ[0] | b->occ[1];
    int from, to;
    for (uint64_t t = own & ~b->pawns; t; t &= ~(1ULL << from)) {
        from = 63 - __builtin_clzll(t);
        const uint64_t fb = 1ULL << from;
        uint64_t a;
        int pt;
        if      (b->knights & fb) { a = KNIGHT_ATT[from];          pt = PT_KNIGHT; }
        else if (b->kings   & fb) { a = KING_ATT[from];            pt = PT_KING;   }
        else if (b->bishops & fb) { a = bishop_attacks(from, occ); pt = PT_BISHOP; }
        else if (b->rooks   & fb) { a = rook_attacks(from, occ);   pt = PT_ROOK;   }
        else { a = rook_attacks(from, occ) | bishop_attacks(from, occ); pt = PT_QUEEN; }
        a &= mask;
        int scan = lc->slow_all;                   /* ask legal() per target */
        if (pt == PT_KING) {
            if (lc->kno_set) a &= ~lc->kno;
            else scan = 1;
        } else if (!scan) {
            if (!(fb & lc->pinned)) a &= lc->evmask;
            else if (lc->evmask != ~0ULL) continue;
            else scan = 1;
        }
        const uint32_t base = MOVE_TAG(from, 0, 0, pt, 0, 0);
        for (; a; a &= ~(1ULL << to)) {
            to = 63 - __builtin_clzll(a);
            if (scan && !legal(b, from, to, 0)) continue;
            out[cnt++] = base | (uint32_t)to << 6
                       | (tag_victims ? (uint32_t)board_piece_type_at(b, to)
                                        << MV_SHIFT_VICTIM : 0);
        }
    }
    return cnt;
}
/* our pawns that attack a square of `s` */
static inline uint64_t pawns_onto(int us, uint64_t s)
{
    return us == WHITE ? ((s >> 9) & ~FILE_H) | ((s >> 7) & ~FILE_A)
                       : ((s << 7) & ~FILE_H) | ((s << 9) & ~FILE_A);
}
/* sq_attacked_by_them, answered from the map when the caller has one */
static inline int sq_hit(const Board* b, const LegalCtx* lc, int sq)
{
    return lc->kno_set ? (int)((lc->kno >> sq) & 1) : sq_attacked_by_them(b, sq);
}

/* ---------- Chess960 castling (UCI_Chess960) ------------------------------ *
 * OFF (0) is the shipped standard-chess engine, node-identical to before this
 * block existed: every standard path below is untouched and the 960 path is
 * reached only behind g_chess960. The driver sets it per search from
 * python-chess's board.chess960, so the two sides always agree on encoding.
 *
 * ENCODING: a 960 castle is the king "capturing" its own rook -- from = king
 * square, to = ROOK square, mover KING, victim 0. That is UCI_Chess960's wire
 * format and python-chess's internal representation on a chess960 board, so
 * the 15-bit key round-trips to the Python side with no translation. King-to-
 * destination (standard e1g1) cannot work here: with Kf1/Rh1 the castle and
 * the plain king step f1g1 would share one key, and with Kg1/Rh1 the king does
 * not move at all.
 *
 * RULES: python-chess's generate_castling_moves, line for line -- the king
 * lands on c/g and the rook on d/f; every square either piece passes over or
 * lands on must be empty apart from the king and that rook; the king's start,
 * every square strictly between start and destination (scanned with the king
 * lifted off, so an x-ray along the rank counts) and the destination (scanned
 * with the rook already on d/f) must be unattacked. Rights are the rook-square
 * bitboard python-chess's clean_castling_rights hands over, so a king move
 * clears the whole back rank and a rook move or capture clears its square --
 * apply_move does both for standard chess too, where only corners exist.
 * ------------------------------------------------------------------------- */
static int g_chess960 = 0;
void cs_set_chess960(int on) { g_chess960 = on ? 1 : 0; }
int cs_get_chess960(void) { return g_chess960; }

/* Squares strictly between a and b on one rank (0 when adjacent or equal). */
static inline uint64_t rank_span(int a, int b)
{
    int lo = a < b ? a : b, hi = a < b ? b : a;
    if (hi - lo < 2) return 0;
    return ((1ULL << hi) - 1) & ~((2ULL << lo) - 1);
}

/* Destination squares of a castle by `us` with the rook on `rsq`, king `ksq`. */
static inline void castle960_dest(int us, int ksq, int rsq, int* kto, int* rto)
{
    int r0 = (us == WHITE) ? 0 : 56;
    int a_side = rsq < ksq;
    *kto = r0 + (a_side ? 2 : 6);
    *rto = r0 + (a_side ? 3 : 5);
}

/* Is `sq` attacked by the side not to move, against occupancy `occ`? */
static inline int sq_attacked_occ(const Board* b, int sq, uint64_t occ)
{
    int us = b->turn, them = us ^ 1;
    uint64_t to = b->occ[them];
    return attacked(sq, occ, us, b->pawns & to, b->knights & to,
                    (b->bishops | b->queens) & to,
                    (b->rooks | b->queens) & to, b->kings & to);
}

/* Is castling with our rook on `rsq` legal for the king on `ksq`? Caller
 * guarantees: right present on rsq, our rook there, our king on ksq, same
 * back rank. */
static int castle960_legal(const Board* b, int ksq, int rsq)
{
    int us = b->turn, kto, rto;
    castle960_dest(us, ksq, rsq, &kto, &rto);
    uint64_t occ = b->occ[0] | b->occ[1];
    uint64_t kb = 1ULL << ksq, rb = 1ULL << rsq;
    uint64_t ktb = 1ULL << kto, rtb = 1ULL << rto;
    uint64_t kpath = rank_span(ksq, kto);
    uint64_t rpath = rank_span(rsq, rto);
    if ((occ ^ kb ^ rb) & (kpath | rpath | ktb | rtb)) return 0;
    uint64_t occ_nok = occ ^ kb;
    for (uint64_t t = kpath | kb; t; t &= t - 1)
        if (sq_attacked_occ(b, __builtin_ctzll(t), occ_nok)) return 0;
    return !sq_attacked_occ(b, kto, occ ^ kb ^ rb ^ rtb);
}

/* Emit every legal 960 castle in python-chess order: descending rook square,
 * i.e. h-side before a-side -- the same slot standard castling takes. */
static int gen_castle960(const Board* b, uint32_t* out)
{
    int us = b->turn, cnt = 0;
    uint64_t back = (us == WHITE) ? RANK_1 : RANK_8;
    uint64_t cand = b->castling & back & b->rooks & b->occ[us];
    if (!cand) return 0;
    uint64_t kbb = b->kings & b->occ[us] & back;
    if (!kbb) return 0;
    int ksq = __builtin_ctzll(kbb);
    while (cand) {
        int rsq = 63 - __builtin_clzll(cand);
        cand &= ~(1ULL << rsq);
        if (castle960_legal(b, ksq, rsq))
            out[cnt++] = MOVE_TAG(ksq, rsq, 0, PT_KING, 0, 0);
    }
    return cnt;
}

/* ---------- legal move generation (python-chess pseudo-legal order) ------- */
/* Emits in exactly generate_pseudo_legal_moves order, minus illegal moves.
 * Correct SET in every position; correct ORDER when not in check. */
static inline uint64_t opp_threats_occ(const Board* b, uint64_t occ);
static int gen_legal(const Board* b, uint32_t* out)
{
    int us = b->turn, them = us ^ 1, cnt = 0;
    uint64_t own = b->occ[us], enemy = b->occ[them], occ = own | enemy;
    uint64_t empty = ~occ;
    uint64_t t, a;
    int from, to;
    LegalCtx lc = legal_ctx(b);   /* FI-11 */
    const uint64_t ev = lc.evmask;       /* in check: the squares that help */
    if (ev != ~0ULL) {
        /* one map for all king steps, with our king lifted off the board: a
         * slider also attacks the squares behind it */
        lc.kno = opp_threats_occ(b, occ & ~(b->kings & own));
        lc.kno_set = 1;
    }

    /* 1. non-pawn piece moves: all of (N|B|R|Q|K), descending from-square;
     *    for each, targets descending. (King's normal moves included here.)
     *    #2.3: mover_pt comes free from the same if/else that picked the
     *    attack set; victim_pt is non-zero only when `to` hits enemy. */
    cnt = gen_pieces(b, &lc, out, cnt, ~own, 1);

    /* 2. castling: descending rook-square => king side before queen side.
     *    Mover is the king; never a capture. */
    if (g_chess960) {
        cnt += gen_castle960(b, out + cnt);
    } else {
        int e = (us == WHITE) ? 4 : 60;
        int ks_rook = (us == WHITE) ? 7 : 63;
        int qs_rook = (us == WHITE) ? 0 : 56;
        if (b->castling & (1ULL << ks_rook)) {
            int f = e + 1, g = e + 2;
            if (!(occ & ((1ULL << f) | (1ULL << g)))
                && !sq_attacked_by_them(b, e)
                && !sq_attacked_by_them(b, f)
                && !sq_attacked_by_them(b, g))
                out[cnt++] = MOVE_TAG(e, g, 0, PT_KING, 0, 0);
        }
        if (b->castling & (1ULL << qs_rook)) {
            int d = e - 1, c = e - 2, n2 = e - 3;
            if (!(occ & ((1ULL << d) | (1ULL << c) | (1ULL << n2)))
                && !sq_attacked_by_them(b, e)
                && !sq_attacked_by_them(b, d)
                && !sq_attacked_by_them(b, c))
                out[cnt++] = MOVE_TAG(e, c, 0, PT_KING, 0, 0);
        }
    }

    uint64_t pawns = b->pawns & own;

    /* 3. pawn captures (+ capture-promotions Q,R,B,N), descending from/to.
     *    Mover always PT_PAWN; victim is whatever sits on `to` (never
     *    empty here -- target was filtered by `& enemy`). */
    for (t = pawns & pawns_onto(us, enemy & ev); t; t &= ~(1ULL << from)) {
        from = 63 - __builtin_clzll(t);
        for (a = PAWN_ATT[us][from] & enemy & ev; a; a &= ~(1ULL << to)) {
            to = 63 - __builtin_clzll(a);
            int promo = (us == WHITE) ? (to >= 56) : (to < 8);
            if (promo) {
                if (legal_q(b, &lc, from, to, 0, 0)) {
                    int victim_pt = board_piece_type_at(b, to);
                    out[cnt++] = MOVE_TAG(from, to, 5, PT_PAWN, victim_pt, 0);
                    out[cnt++] = MOVE_TAG(from, to, 4, PT_PAWN, victim_pt, 0);
                    out[cnt++] = MOVE_TAG(from, to, 3, PT_PAWN, victim_pt, 0);
                    out[cnt++] = MOVE_TAG(from, to, 2, PT_PAWN, victim_pt, 0);
                }
            } else if (legal_q(b, &lc, from, to, 0, 0)) {
                int victim_pt = board_piece_type_at(b, to);
                out[cnt++] = MOVE_TAG(from, to, 0, PT_PAWN, victim_pt, 0);
            }
        }
    }

    /* 4. single pawn pushes (+ promotions Q,R,B,N), descending to-square. */
    uint64_t single = (us == WHITE) ? ((pawns << 8) & empty) : ((pawns >> 8) & empty);
    for (a = single & ev; a; a &= ~(1ULL << to)) {
        to = 63 - __builtin_clzll(a);
        from = (us == WHITE) ? to - 8 : to + 8;
        int promo = (us == WHITE) ? (to >= 56) : (to < 8);
        if (promo) {
            if (legal_q(b, &lc, from, to, 0, 0)) {
                out[cnt++] = MOVE_TAG(from, to, 5, PT_PAWN, 0, 0);
                out[cnt++] = MOVE_TAG(from, to, 4, PT_PAWN, 0, 0);
                out[cnt++] = MOVE_TAG(from, to, 3, PT_PAWN, 0, 0);
                out[cnt++] = MOVE_TAG(from, to, 2, PT_PAWN, 0, 0);
            }
        } else if (legal_q(b, &lc, from, to, 0, 0)) {
            out[cnt++] = MOVE_TAG(from, to, 0, PT_PAWN, 0, 0);
        }
    }

    /* 5. double pawn pushes, descending to-square. */
    uint64_t dbl = (us == WHITE) ? ((single << 8) & empty & RANK_4)
                                 : ((single >> 8) & empty & RANK_5);
    for (a = dbl; a; a &= ~(1ULL << to)) {
        to = 63 - __builtin_clzll(a);
        from = (us == WHITE) ? to - 16 : to + 16;
        if (legal_q(b, &lc, from, to, 0, 0)) out[cnt++] = MOVE_TAG(from, to, 0, PT_PAWN, 0, 0);
    }

    /* 6. en passant, descending capturer-square. Victim is always a pawn. */
    if (b->ep >= 0 && !((1ULL << b->ep) & occ)) {
        for (t = pawns & PAWN_ATT[them][b->ep]; t; t &= ~(1ULL << from)) {
            from = 63 - __builtin_clzll(t);
            if (legal_q(b, &lc, from, b->ep, 1, 0))
                out[cnt++] = MOVE_TAG(from, b->ep, 0, PT_PAWN, PT_PAWN, 1);
        }
    }
    return cnt;
}

/* P-22: noisy-only generation for quiescence -- exactly gen_legal's subset
 * of moves qsearch searches when NOT in check (victim || promotion), in the
 * same relative order, so the search tree is node-identical: section 1
 * restricted to `att & enemy`, castling skipped (never noisy), section 3
 * (pawn captures + capture-promos) unchanged, section 4 restricted to
 * promotion pushes, double pushes skipped, en passant unchanged. Only valid
 * when not in check (same caveat as gen_legal's ordering). */
/* `want`: only captures landing on these squares (capture-promotions always).
 * An ep capture's victim is a pawn, so it follows the pawns: `want_ep`. */
static inline __attribute__((always_inline)) int gen_noisy_to(
        const Board* b, uint32_t* out, uint64_t want, int want_ep)
{
    int us = b->turn, them = us ^ 1, cnt = 0;
    uint64_t own = b->occ[us], enemy = b->occ[them], occ = own | enemy;
    uint64_t empty = ~occ;
    uint64_t t, a;
    int from, to;
    LegalCtx lc = legal_ctx_k(b, 1);

    cnt = gen_pieces(b, &lc, out, cnt, enemy & want, 1);

    uint64_t pawns = b->pawns & own;
    uint64_t pwant = want | ((us == WHITE) ? RANK_8 : RANK_1);

    for (t = pawns & pawns_onto(us, enemy & pwant); t; t &= ~(1ULL << from)) {
        from = 63 - __builtin_clzll(t);                     /* pawn captures */
        for (a = PAWN_ATT[us][from] & enemy & pwant; a; a &= ~(1ULL << to)) {
            to = 63 - __builtin_clzll(a);
            int promo = (us == WHITE) ? (to >= 56) : (to < 8);
            if (promo) {
                if (legal_q(b, &lc, from, to, 0, 0)) {
                    int victim_pt = board_piece_type_at(b, to);
                    out[cnt++] = MOVE_TAG(from, to, 5, PT_PAWN, victim_pt, 0);
                    out[cnt++] = MOVE_TAG(from, to, 4, PT_PAWN, victim_pt, 0);
                    out[cnt++] = MOVE_TAG(from, to, 3, PT_PAWN, victim_pt, 0);
                    out[cnt++] = MOVE_TAG(from, to, 2, PT_PAWN, victim_pt, 0);
                }
            } else if (legal_q(b, &lc, from, to, 0, 0)) {
                out[cnt++] = MOVE_TAG(from, to, 0, PT_PAWN,
                                      board_piece_type_at(b, to), 0);
            }
        }
    }

    /* promotion pushes only: single pushes landing on the last rank */
    uint64_t last = (us == WHITE) ? 0xFF00000000000000ULL : 0xFFULL;
    uint64_t single = ((us == WHITE) ? ((pawns << 8) & empty)
                                     : ((pawns >> 8) & empty)) & last;
    for (a = single; a; a &= ~(1ULL << to)) {
        to = 63 - __builtin_clzll(a);
        from = (us == WHITE) ? to - 8 : to + 8;
        if (legal_q(b, &lc, from, to, 0, 0)) {
            out[cnt++] = MOVE_TAG(from, to, 5, PT_PAWN, 0, 0);
            out[cnt++] = MOVE_TAG(from, to, 4, PT_PAWN, 0, 0);
            out[cnt++] = MOVE_TAG(from, to, 3, PT_PAWN, 0, 0);
            out[cnt++] = MOVE_TAG(from, to, 2, PT_PAWN, 0, 0);
        }
    }

    if (want_ep && b->ep >= 0 && !((1ULL << b->ep) & occ)) {           /* en passant */
        for (t = pawns & PAWN_ATT[them][b->ep]; t; t &= ~(1ULL << from)) {
            from = 63 - __builtin_clzll(t);
            if (legal_q(b, &lc, from, b->ep, 1, 0))
                out[cnt++] = MOVE_TAG(from, b->ep, 0, PT_PAWN, PT_PAWN, 1);
        }
    }
    return cnt;
}
static int gen_noisy(const Board* b, uint32_t* out)
{
    return gen_noisy_to(b, out, ~0ULL, 1);
}
static int gen_noisy_some(const Board* b, uint32_t* out, uint64_t want, int want_ep)
{
    return gen_noisy_to(b, out, want, want_ep);
}

/* P-22: does the side to move have ANY legal quiet move? Early-exit; called
 * only when gen_noisy found nothing, to preserve qsearch's exact stalemate
 * semantics (full-gen n==0 -> draw score BEFORE stand-pat). Castling and
 * double pushes are deliberately skipped: castling legal implies the K->f
 * king step is legal (f empty + not attacked), and a legal double push
 * implies the single push is legal (same file, same pin ray, intermediate
 * square empty by definition) -- both are subsumed by the scans below. */
static int has_legal_quiet(const Board* b)
{
    int us = b->turn, cnt_from, to;
    uint64_t own = b->occ[us], occ = own | b->occ[us ^ 1];
    uint64_t empty = ~occ;
    uint64_t t, a;
    /* Almost every caller is a stand-pat cutoff that only needs "yes". Out of
     * check (every caller), a pawn or knight that is not on a queen line
     * through our king cannot be pinned, so its first pseudo-legal quiet is
     * legal: answer without building the pin context. */
    {
        uint64_t kbb = b->kings & own;
        if (kbb) {
            int ksq = __builtin_ctzll(kbb);
            uint64_t off = own & ~(rook_attacks(ksq, 0) | bishop_attacks(ksq, 0));
            uint64_t stop = (us == WHITE) ? empty >> 8 : empty << 8;
            if (b->pawns & off & stop) return 1;
            for (t = b->knights & off; t; t &= t - 1)
                if (KNIGHT_ATT[__builtin_ctzll(t)] & empty) return 1;
        }
    }
    LegalCtx lc = legal_ctx_k(b, 1);

    uint64_t nonpawns = (b->knights | b->bishops | b->rooks | b->queens | b->kings) & own;
    for (t = nonpawns; t; t &= ~(1ULL << cnt_from)) {
        cnt_from = 63 - __builtin_clzll(t);
        uint64_t fb = 1ULL << cnt_from, att;
        if      (b->knights & fb) att = KNIGHT_ATT[cnt_from];
        else if (b->kings   & fb) att = KING_ATT[cnt_from];
        else if (b->bishops & fb) att = bishop_attacks(cnt_from, occ);
        else if (b->rooks   & fb) att = rook_attacks(cnt_from, occ);
        else                      att = rook_attacks(cnt_from, occ)
                                      | bishop_attacks(cnt_from, occ);
        for (a = att & empty; a; a &= ~(1ULL << to)) {
            to = 63 - __builtin_clzll(a);
            if (legal_q(b, &lc, cnt_from, to, 0, (b->kings & fb) != 0)) return 1;
        }
    }
    uint64_t pawns = b->pawns & own;
    uint64_t single = (us == WHITE) ? ((pawns << 8) & empty) : ((pawns >> 8) & empty);
    for (a = single; a; a &= ~(1ULL << to)) {
        to = 63 - __builtin_clzll(a);
        int from = (us == WHITE) ? to - 8 : to + 8;
        if (legal_q(b, &lc, from, to, 0, 0)) return 1;
    }
    /* Chess960 breaks the castling subsumption above: with Kg1/Rh1 the king
     * never steps, and with f1 attacked O-O can be the ONLY quiet move (the
     * king's destination is checked, the square beside it is not). Reached
     * only once every other quiet failed, so it costs standard chess nothing. */
    if (g_chess960) {
        uint32_t c960[2];
        if (gen_castle960(b, c960)) return 1;
    }
    return 0;
}

/* P-23: the capture / quiet halves of gen_legal for staged ordering, each
 * emitting its subset in gen_legal's exact relative order (the ordering
 * sort is stable, so tie order IS generation order and the split must
 * preserve it). Note the split differs from P-22's noisy/quiet split:
 * v35 ordering scores NON-CAPTURE promotions as quiets (by history), so
 * gen_captures excludes promotion pushes and gen_quiets includes them.
 * Only valid when not in check (same caveat as gen_legal's ordering). */
static int gen_captures(const Board* b, uint32_t* out,
                      const LegalCtx* lc)
{
    int us = b->turn, them = us ^ 1, cnt = 0;
    uint64_t own = b->occ[us], enemy = b->occ[them], occ = own | enemy;
    uint64_t t, a;
    int from, to;

    cnt = gen_pieces(b, lc, out, cnt, enemy, 1);
    uint64_t pawns = b->pawns & own;
    for (t = pawns & pawns_onto(us, enemy); t; t &= ~(1ULL << from)) {
        from = 63 - __builtin_clzll(t);                     /* pawn captures */
        for (a = PAWN_ATT[us][from] & enemy; a; a &= ~(1ULL << to)) {
            to = 63 - __builtin_clzll(a);
            int promo = (us == WHITE) ? (to >= 56) : (to < 8);
            if (promo) {
                if (legal_q(b, lc, from, to, 0, 0)) {
                    int victim_pt = board_piece_type_at(b, to);
                    out[cnt++] = MOVE_TAG(from, to, 5, PT_PAWN, victim_pt, 0);
                    out[cnt++] = MOVE_TAG(from, to, 4, PT_PAWN, victim_pt, 0);
                    out[cnt++] = MOVE_TAG(from, to, 3, PT_PAWN, victim_pt, 0);
                    out[cnt++] = MOVE_TAG(from, to, 2, PT_PAWN, victim_pt, 0);
                }
            } else if (legal_q(b, lc, from, to, 0, 0)) {
                out[cnt++] = MOVE_TAG(from, to, 0, PT_PAWN,
                                      board_piece_type_at(b, to), 0);
            }
        }
    }
    if (b->ep >= 0 && !((1ULL << b->ep) & occ)) {           /* en passant */
        for (t = pawns & PAWN_ATT[them][b->ep]; t; t &= ~(1ULL << from)) {
            from = 63 - __builtin_clzll(t);
            if (legal_q(b, lc, from, b->ep, 1, 0))
                out[cnt++] = MOVE_TAG(from, b->ep, 0, PT_PAWN, PT_PAWN, 1);
        }
    }
    return cnt;
}

static int gen_quiets(const Board* b, uint32_t* out,
                      const LegalCtx* lc)
{
    int us = b->turn, cnt = 0;
    uint64_t own = b->occ[us], occ = own | b->occ[us ^ 1];
    uint64_t empty = ~occ;
    uint64_t t, a;
    int from, to;

    cnt = gen_pieces(b, lc, out, cnt, empty, 0);
    if (g_chess960) {                                       /* castling */
        cnt += gen_castle960(b, out + cnt);
    } else {
        int e = (us == WHITE) ? 4 : 60;
        int ks_rook = (us == WHITE) ? 7 : 63;
        int qs_rook = (us == WHITE) ? 0 : 56;
        if (b->castling & (1ULL << ks_rook)) {
            int f = e + 1, g = e + 2;
            if (!(occ & ((1ULL << f) | (1ULL << g)))
                && !sq_hit(b, lc, e)
                && !sq_hit(b, lc, f)
                && !sq_hit(b, lc, g))
                out[cnt++] = MOVE_TAG(e, g, 0, PT_KING, 0, 0);
        }
        if (b->castling & (1ULL << qs_rook)) {
            int d = e - 1, c = e - 2, n2 = e - 3;
            if (!(occ & ((1ULL << d) | (1ULL << c) | (1ULL << n2)))
                && !sq_hit(b, lc, e)
                && !sq_hit(b, lc, d)
                && !sq_hit(b, lc, c))
                out[cnt++] = MOVE_TAG(e, c, 0, PT_KING, 0, 0);
        }
    }
    uint64_t pawns = b->pawns & own;
    uint64_t single = (us == WHITE) ? ((pawns << 8) & empty) : ((pawns >> 8) & empty);
    for (a = single; a; a &= ~(1ULL << to)) {   /* pushes INCLUDING promos */
        to = 63 - __builtin_clzll(a);
        from = (us == WHITE) ? to - 8 : to + 8;
        int promo = (us == WHITE) ? (to >= 56) : (to < 8);
        if (promo) {
            if (legal_q(b, lc, from, to, 0, 0)) {
                out[cnt++] = MOVE_TAG(from, to, 5, PT_PAWN, 0, 0);
                out[cnt++] = MOVE_TAG(from, to, 4, PT_PAWN, 0, 0);
                out[cnt++] = MOVE_TAG(from, to, 3, PT_PAWN, 0, 0);
                out[cnt++] = MOVE_TAG(from, to, 2, PT_PAWN, 0, 0);
            }
        } else if (legal_q(b, lc, from, to, 0, 0)) {
            out[cnt++] = MOVE_TAG(from, to, 0, PT_PAWN, 0, 0);
        }
    }
    uint64_t dbl = (us == WHITE) ? ((single << 8) & empty & RANK_4)
                                 : ((single >> 8) & empty & RANK_5);
    for (a = dbl; a; a &= ~(1ULL << to)) {
        to = 63 - __builtin_clzll(a);
        from = (us == WHITE) ? to - 16 : to + 16;
        if (legal_q(b, lc, from, to, 0, 0)) out[cnt++] = MOVE_TAG(from, to, 0, PT_PAWN, 0, 0);
    }
    return cnt;
}

/* P-23: reconstruct + validate a 15-bit move key (from|to<<6|promo<<12)
 * against the CURRENT position, without generating. Returns the full
 * tagged move word iff gen_legal would emit exactly this move, else 0 --
 * the acceptance set must match gen_legal branch-for-branch, because the
 * staged stream replaces membership-in-the-generated-array as the
 * legality filter for TT/killer/counter moves. */
static uint32_t move_from_key(const Board* b, uint32_t key)
{
    if (!key) return 0;
    int from = key & 63, to = (key >> 6) & 63, promo = (key >> 12) & 7;
    if (from == to) return 0;
    int us = b->turn, them = us ^ 1;
    uint64_t fb = 1ULL << from, tb = 1ULL << to;
    uint64_t own = b->occ[us], enemy = b->occ[them], occ = own | enemy;
    if (g_chess960 && (own & fb) && (own & tb)) {   /* king takes own rook */
        uint64_t back = (us == WHITE) ? RANK_1 : RANK_8;
        uint64_t kbb = b->kings & own & back;
        if (promo || !(b->kings & fb) || !kbb
                || from != __builtin_ctzll(kbb)
                || !(b->castling & b->rooks & back & tb))
            return 0;
        if (!castle960_legal(b, from, to)) return 0;
        return MOVE_TAG(from, to, 0, PT_KING, 0, 0);
    }
    if (!(own & fb) || (own & tb)) return 0;
    int mover = board_piece_type_at(b, from);
    int victim = (enemy & tb) ? board_piece_type_at(b, to) : 0;
    if (promo && mover != PT_PAWN) return 0;

    if (mover != PT_PAWN) {
        uint64_t att;
        if      (mover == PT_KNIGHT) att = KNIGHT_ATT[from];
        else if (mover == PT_KING)   att = KING_ATT[from];
        else if (mover == PT_BISHOP) att = bishop_attacks(from, occ);
        else if (mover == PT_ROOK)   att = rook_attacks(from, occ);
        else                         att = rook_attacks(from, occ)
                                         | bishop_attacks(from, occ);
        if (att & tb) {
            if (!legal(b, from, to, 0)) return 0;
            return MOVE_TAG(from, to, 0, mover, victim, 0);
        }
        if (mover != PT_KING || victim) return 0;
        if (g_chess960) return 0;   /* 960 castles are king-takes-rook only */
        {                                           /* castling two-step */
            int e = (us == WHITE) ? 4 : 60;
            if (from != e) return 0;
            if (to == e + 2) {
                int ks_rook = (us == WHITE) ? 7 : 63;
                int f = e + 1, g = e + 2;
                if (!(b->castling & (1ULL << ks_rook))) return 0;
                if (occ & ((1ULL << f) | (1ULL << g))) return 0;
                if (sq_attacked_by_them(b, e) || sq_attacked_by_them(b, f)
                        || sq_attacked_by_them(b, g)) return 0;
                return MOVE_TAG(e, g, 0, PT_KING, 0, 0);
            }
            if (to == e - 2) {
                int qs_rook = (us == WHITE) ? 0 : 56;
                int d = e - 1, c = e - 2, n2 = e - 3;
                if (!(b->castling & (1ULL << qs_rook))) return 0;
                if (occ & ((1ULL << d) | (1ULL << c) | (1ULL << n2))) return 0;
                if (sq_attacked_by_them(b, e) || sq_attacked_by_them(b, d)
                        || sq_attacked_by_them(b, c)) return 0;
                return MOVE_TAG(e, c, 0, PT_KING, 0, 0);
            }
            return 0;
        }
    }

    /* pawn */
    int last = (us == WHITE) ? (to >= 56) : (to < 8);
    if (last ? (promo < 2 || promo > 5) : (promo != 0)) return 0;
    if (PAWN_ATT[us][from] & tb) {
        if (victim) {
            if (!legal(b, from, to, 0)) return 0;
            return MOVE_TAG(from, to, promo, PT_PAWN, victim, 0);
        }
        if (to == b->ep && !(tb & occ)) {           /* en passant */
            if (!legal(b, from, to, 1)) return 0;
            return MOVE_TAG(from, to, 0, PT_PAWN, PT_PAWN, 1);
        }
        return 0;
    }
    int fwd = (us == WHITE) ? from + 8 : from - 8;
    if (to == fwd) {
        if (occ & tb) return 0;
        if (!legal(b, from, to, 0)) return 0;
        return MOVE_TAG(from, to, promo, PT_PAWN, 0, 0);
    }
    int dbl2 = (us == WHITE) ? from + 16 : from - 16;
    int start = (us == WHITE) ? (from >= 8 && from < 16)
                              : (from >= 48 && from < 56);
    if (to == dbl2 && start) {
        if ((occ & (1ULL << fwd)) || (occ & tb)) return 0;
        if (!legal(b, from, to, 0)) return 0;
        return MOVE_TAG(from, to, 0, PT_PAWN, 0, 0);
    }
    return 0;
}

/* Chess960 castle: king `ksq` takes own rook `rsq` (see the 960 block above
 * gen_legal). Cold path, out of apply_move's body. Every Zobrist XOR pairs
 * with an FI-42 accumulator term on the same square, as in apply_move, and
 * the four terms are applied as remove-both-then-add-both so the squares may
 * coincide (Kg1/Rh1: king stays; Kf1/Rg1: the two swap; Rf1: rook stays). */
static void apply_castle960(Board* b, int ksq, int rsq)
{
    int us = b->turn, them = us ^ 1, kto, rto;
    castle960_dest(us, ksq, rsq, &kto, &rto);
    uint64_t kb = 1ULL << ksq, rb = 1ULL << rsq;
    uint64_t ktb = 1ULL << kto, rtb = 1ULL << rto;
    uint64_t zkey = b->key ^ Z_TURN;
    zkey ^= Z_PSQ[us][PT_KING][ksq] ^ Z_PSQ[us][PT_ROOK][rsq]
          ^ Z_PSQ[us][PT_KING][kto] ^ Z_PSQ[us][PT_ROOK][rto];
    int acc_mg = b->a_mg, acc_eg = b->a_eg, acc_ph = b->a_ph;
    ACC_REMOVE(acc_mg, acc_eg, acc_ph, us, PT_KING, ksq);
    ACC_REMOVE(acc_mg, acc_eg, acc_ph, us, PT_ROOK, rsq);
    ACC_ADD(acc_mg, acc_eg, acc_ph, us, PT_KING, kto);
    ACC_ADD(acc_mg, acc_eg, acc_ph, us, PT_ROOK, rto);
    b->kings = (b->kings & ~kb) | ktb;
    b->rooks = (b->rooks & ~rb) | rtb;
    b->occ[us] = (b->occ[us] & ~(kb | rb)) | ktb | rtb;
    uint64_t cr = b->castling & ~((us == WHITE) ? RANK_1 : RANK_8);
    for (uint64_t crx = b->castling ^ cr; crx; crx &= crx - 1)
        zkey ^= Z_CR[__builtin_ctzll(crx)];
    b->castling = cr;
    zkey ^= Z_EP[b->ep + 1] ^ Z_EP[0];
    b->ep = -1;
    b->turn = them;
    b->key = zkey;
    b->a_mg = acc_mg; b->a_eg = acc_eg; b->a_ph = acc_ph;
}

/* ---------- exported: generate_legal ------------------------------------- */
/* Returns move count, or -1 if the side to move is in check (caller should
 * fall back to python-chess to preserve the evasion move order). */
static void apply_move(Board* b, uint32_t mv)
{
    int from = mv & 63, to = (mv >> 6) & 63, promo = (mv >> 12) & 7;
    int us = b->turn, them = us ^ 1;
    uint64_t fb = 1ULL << from, tb = 1ULL << to;

    /* FI-02.2: the mover PT is already packed in every move word this
     * function ever sees (gen_* and move_from_key all pack it; the three
     * call sites pass their words through) -- the old 5-branch bitboard
     * probe re-derived it per child, millions of times per second. */
    int movpt = (mv >> MV_SHIFT_MOVER) & 7;     /* 1=P 2=N 3=B 4=R 5=Q 6=K */

    /* Chess960: a king landing on its OWN piece is a castle (king takes own
     * rook). Never true in standard chess, so this costs one test on king
     * moves and changes nothing there. */
    if (__builtin_expect(movpt == PT_KING && (b->occ[us] & tb), 0)) {
        apply_castle960(b, from, to);
        return;
    }

    uint64_t capmask = tb;
    if (movpt == 1 && to == b->ep && !(b->occ[them] & tb))
        capmask = 1ULL << ((us == WHITE) ? to - 8 : to + 8);

    /* FI-01: incremental Zobrist -- mirror every state mutation below with
     * its XOR. The victim PT rides in the move word (bits 18-20, packed by
     * every generator); the ZKEY differential is the correctness gate. */
    uint64_t zkey = b->key ^ Z_TURN;
    int victim = (mv >> MV_SHIFT_VICTIM) & 7;
    /* FI-42: the accumulator rides the SAME squares as the Zobrist update
     * below -- every ACC_ADD/ACC_SUB here pairs with a Z_PSQ XOR. `us` adds
     * with the mirrored index and `them` subtracts (or the reverse for
     * Black), exactly as eval_white's two loops do; phase always adds. */
    int acc_mg = b->a_mg, acc_eg = b->a_eg, acc_ph = b->a_ph;
    if (victim) {
        int vsq = (capmask == tb) ? to : (int)__builtin_ctzll(capmask);
        ACC_REMOVE(acc_mg, acc_eg, acc_ph, them, victim, vsq);
        zkey ^= Z_PSQ[them][victim][vsq];
        if (victim == PT_PAWN) b->pkey ^= Z_PSQ[them][PT_PAWN][vsq];
    }

    /* FI-66: targeted single-board updates instead of blanket sweeps.
     * The first six Board members are declared in exact PT order, so
     * bb[pt-1] indexes them (1=P 2=N 3=B 4=R 5=Q 6=K); the _Static_assert
     * locks that layout. The resulting Board is byte-identical to the
     * sweep version, so keys, the node stream and the PV are identical by
     * construction -- this is an NPS change only. A quiet move used to do
     * 12 read-modify-writes of which ~9 were no-ops. */
    uint64_t* bb = &b->pawns;

    if (victim) {                    /* capmask is already the ep-pawn square */
        uint64_t ncap = ~capmask;
        bb[victim - 1]  &= ncap;
        b->occ[them]    &= ncap;
    }

    uint64_t nfrom = ~fb;
    bb[movpt - 1] &= nfrom;

    int finalpt = promo ? promo : movpt;
    zkey ^= Z_PSQ[us][movpt][from] ^ Z_PSQ[us][finalpt][to];   /* FI-01 */
    if (movpt == PT_PAWN)
        b->pkey ^= Z_PSQ[us][PT_PAWN][from]
                 ^ (promo ? 0 : Z_PSQ[us][PT_PAWN][to]);
    ACC_REMOVE(acc_mg, acc_eg, acc_ph, us, movpt, from);       /* FI-42 */
    ACC_ADD(acc_mg, acc_eg, acc_ph, us, finalpt, to);
    bb[finalpt - 1] |= tb;
    b->occ[us] = (b->occ[us] & nfrom) | tb;

    if (movpt == 6 && (to - from == 2 || from - to == 2)) {
        int rf, rt;
        if (to > from) { rf = (us == WHITE) ? 7 : 63; rt = (us == WHITE) ? 5 : 61; }
        else           { rf = (us == WHITE) ? 0 : 56; rt = (us == WHITE) ? 3 : 59; }
        uint64_t rfb = 1ULL << rf, rtb = 1ULL << rt;
        b->rooks   = (b->rooks   & ~rfb) | rtb;
        b->occ[us] = (b->occ[us] & ~rfb) | rtb;
        zkey ^= Z_PSQ[us][4][rf] ^ Z_PSQ[us][4][rt];           /* FI-01 */
        ACC_REMOVE(acc_mg, acc_eg, acc_ph, us, PT_ROOK, rf);   /* FI-42 */
        ACC_ADD(acc_mg, acc_eg, acc_ph, us, PT_ROOK, rt);
    }

    uint64_t cr = b->castling;
    /* A king move clears its whole back rank: in standard chess rights only
     * ever sit on the corners, so this is bit-identical to clearing a1/h1
     * (a8/h8) -- and in Chess960 it reaches rooks on any file. */
    if (movpt == 6)
        cr &= (us == WHITE) ? ~RANK_1 : ~RANK_8;
    cr &= ~fb;
    cr &= ~capmask;
    for (uint64_t crx = b->castling ^ cr; crx; crx &= crx - 1)
        zkey ^= Z_CR[__builtin_ctzll(crx)];                    /* FI-01 */
    b->castling = cr;

    int new_ep = (movpt == 1 && (to - from == 16 || from - to == 16))
               ? (from + to) / 2 : -1;
    zkey ^= Z_EP[b->ep + 1] ^ Z_EP[new_ep + 1];                /* FI-01 */
    b->ep = new_ep;
    b->turn = them;
    b->key = zkey;
    b->a_mg = acc_mg; b->a_eg = acc_eg; b->a_ph = acc_ph;      /* FI-42 */
}


/* ====================================================================== *
 * Phase-2 prototype eval + fixed-depth alpha-beta (GO/NO-GO measurement).
 *
 * Eval here is MATERIAL ONLY -- deliberately the cheapest possible per-node
 * eval, so this measures the OPTIMISTIC NPS ceiling. The real static eval
 * (mobility / king safety / pawns) is strictly heavier, so if even this
 * material-only C search does not clear the Python engine by a wide margin,
 * the full core cannot either. Move ordering: MVV-LVA from the victim tag
 * already packed into the move word by gen_legal (bits 18-20).
 * ====================================================================== */
/* FB-41: classic-scale piece values, by PT. Consumers: qsearch delta
 * (g_score_hyg=0 pin path), draw_score margin, mop-up npm, simplify _npm.
 * Retuning this array moves contempt/draw-avoidance and mop-up thresholds
 * too. NOT the real eval scale (that's the Texel g_mg_val/g_eg_val);
 * DELTA_VAL is a third, deliberately separate scale -- see FB-33 note
 * there. engine.py's _draw_score/_npm mirrors hand-type the same numbers:
 * keep them in lockstep or the bit-exact eval oracle splits. */
static const int PIECE_VAL[7] = {0, 100, 320, 330, 500, 900, 0};  /* by PT */


static int eval_material_stm(const Board* b)
{
    int us = b->turn, them = us ^ 1;
    uint64_t mine = b->occ[us], theirs = b->occ[them];
    int score = 0;
    score += 100 * __builtin_popcountll(b->pawns   & mine);
    score += 320 * __builtin_popcountll(b->knights & mine);
    score += 330 * __builtin_popcountll(b->bishops & mine);
    score += 500 * __builtin_popcountll(b->rooks   & mine);
    score += 900 * __builtin_popcountll(b->queens  & mine);
    score -= 100 * __builtin_popcountll(b->pawns   & theirs);
    score -= 320 * __builtin_popcountll(b->knights & theirs);
    score -= 330 * __builtin_popcountll(b->bishops & theirs);
    score -= 500 * __builtin_popcountll(b->rooks   & theirs);
    score -= 900 * __builtin_popcountll(b->queens  & theirs);
    return score;
}

/* Honest-gate eval: material + the expensive mobility/king-safety term --
 * the SAME eval_c.c function the real engine calls per node, here linked
 * directly (no ctypes crossing). Its O(pieces) attack-generation loops are
 * where per-node eval cost concentrates, so including it makes the NPS
 * number representative rather than optimistic. (Compiled-in default params;
 * even a zero weight still runs the loops, so the COST the gate measures is
 * real regardless of the returned value.) */
extern int mobility_king_safety(uint64_t occ_w, uint64_t occ_b,
    uint64_t knights, uint64_t bishops, uint64_t rooks, uint64_t queens,
    uint64_t wp, uint64_t bp, uint64_t kings, int phase);

static int game_phase(const Board* b)
{
    int ph = __builtin_popcountll(b->knights | b->bishops)
           + 2 * __builtin_popcountll(b->rooks)
           + 4 * __builtin_popcountll(b->queens);
    return ph > 24 ? 24 : ph;
}

/* ====================================================================== *
 * Phase-3 step 5: FULL static eval -- port of engine.py's _evaluate_static.
 *
 * White-perspective terms, stm sign applied at the end:
 *   base  : tapered material + PST (White reads sq^56, Black reads sq) +
 *           tempo; the mg/eg blend truncates toward zero exactly like the
 *           Python original (C integer division IS trunc-toward-zero).
 *   mopup : lone-loser strong mop-up SHORTCUT -- when one side is a bare
 *           king(+pawns) and the other leads by >= MOPUP_MIN_ADV non-pawn
 *           material, it REPLACES all positional terms (engine.py returns
 *           early the same way, so the weak mop-up folded into
 *           mobility_king_safety can never double-count).
 *   pawns : doubled / isolated / backward / passed (tapered passer bonus,
 *           V-06-style precomputed [phase][rel] table).
 *   mks   : eval_c.c's mobility_king_safety, linked in -- mobility, king
 *           safety, rook files, bishop pair, rook-on-7th, threats and the
 *           weak mop-up. Its params are process globals: the host must sync
 *           them through the same exported set_* calls engine.py uses
 *           (csearch.so carries its OWN copy of those globals).
 *
 * Tables/params arrive via csearch_set_eval so engine.py stays the single
 * source of truth (a retune cannot desync this copy). Until it is called,
 * eval_full_stm falls back to the phase-2 gate eval (material + mks) so
 * the earlier NPS harnesses keep working unchanged.
 * ====================================================================== */
static int g_eval_ready = 0;
/* declared above apply_move (FI-42's accumulator macros read them) */
static int g_tempo, g_doubled, g_isolated, g_backward;
/* FI-86: EG halves of the three pawn-structure scalars (MG halves are the
 * g_* above). Defaulted equal by csearch_set_eval, so a host that never
 * calls csearch_set_pawn_eg keeps the pre-FI-86 flat behaviour. The blend
 * is precomputed per phase into g_pawn_taper -- pawn_structure runs at
 * every eval node, so it must not do three divisions per call. */
static int g_doubled_eg, g_isolated_eg, g_backward_eg;
static int g_pawn_taper[25][3];        /* [phase][doubled|isolated|backward] */

/* FI-86: same blend and the same PHASE_MAX clamp as the FB-17 passer taper
 * right below -- keeping the two identical is what makes "MG == EG is
 * byte-exact" true for BOTH tables at once. */
static void build_pawn_taper(void)
{
    extern int PHASE_MAX;
    int pm = (PHASE_MAX > 0 && PHASE_MAX <= 24) ? PHASE_MAX : 24;
    const int mg[3] = {g_doubled, g_isolated, g_backward};
    const int eg[3] = {g_doubled_eg, g_isolated_eg, g_backward_eg};
    for (int ph = 0; ph <= 24; ph++) {
        int p = ph > pm ? pm : ph;
        for (int i = 0; i < 3; i++)
            g_pawn_taper[ph][i] = (mg[i] * p + eg[i] * (pm - p)) / pm;
    }
}
static int g_passed_taper[25][8];                   /* [phase][rel rank] */
static int g_mopup_min, g_mopup_scmd, g_mopup_sking;

void csearch_set_eval(const int* mg_pst, const int* eg_pst,  /* [6*64] P,N,B,R,Q,K */
                      const int* mg_val, const int* eg_val,  /* [7] by PT, [0] unused */
                      const int* phase_w,                    /* [7] by PT */
                      int tempo, int doubled, int isolated, int backward,
                      const int* passed_mg, const int* passed_eg,  /* [8] by rel rank */
                      int mopup_min, int mopup_strong_cmd, int mopup_strong_king)
{
    for (int pt = 1; pt <= 6; pt++)
        for (int sq = 0; sq < 64; sq++) {
            g_mg_pst[pt][sq] = mg_pst[(pt - 1) * 64 + sq];
            g_eg_pst[pt][sq] = eg_pst[(pt - 1) * 64 + sq];
        }
    for (int pt = 0; pt < 7; pt++) {
        g_mg_val[pt] = mg_val[pt];
        g_eg_val[pt] = eg_val[pt];
        g_phase_w[pt] = phase_w[pt];
    }
    g_tempo = tempo; g_doubled = doubled;
    g_isolated = isolated; g_backward = backward;
    /* FI-86: default the EG halves to the MG values -- flat, i.e. exactly
     * the pre-FI-86 eval. csearch_set_pawn_eg overrides them afterwards and
     * rebuilds the taper; engine.py's sync calls it right after this. */
    g_doubled_eg = doubled; g_isolated_eg = isolated; g_backward_eg = backward;
    g_mopup_min = mopup_min;
    g_mopup_scmd = mopup_strong_cmd; g_mopup_sking = mopup_strong_king;
    /* FB-17: build the taper against the SYNCED PHASE_MAX (sync order
     * guarantees set_mobility_params already ran) -- a retune below 24 no
     * longer desyncs the blend from engine.py's `// _pm`; above 24 is
     * clamped here AND at the read (the [25] table is the hard bound). */
    {
        extern int PHASE_MAX;
        int pm = (PHASE_MAX > 0 && PHASE_MAX <= 24) ? PHASE_MAX : 24;
        for (int ph = 0; ph <= 24; ph++) {
            int p = ph > pm ? pm : ph;
            for (int rel = 0; rel < 8; rel++)
                g_passed_taper[ph][rel] =
                    (passed_mg[rel] * p + passed_eg[rel] * (pm - p)) / pm;
        }
    }
    build_pawn_taper();                /* FI-86 (flat until set_pawn_eg) */
    g_eval_ready = 1;
}

/* FI-86: EG halves of doubled/isolated/backward, then rebuild the taper.
 * Must be called AFTER csearch_set_eval (which defaults them flat and sets
 * PHASE_MAX's dependants); engine.py's _sync_c_params does exactly that. */
void csearch_set_pawn_eg(int doubled_eg, int isolated_eg, int backward_eg)
{
    g_doubled_eg = doubled_eg;
    g_isolated_eg = isolated_eg;
    g_backward_eg = backward_eg;
    build_pawn_taper();
}

/* Doubled / isolated / backward / passed, White's perspective. */
static int pawn_structure(uint64_t wp, uint64_t bp, int phase)
{
    int s = 0;
    const int* taper = g_passed_taper[phase > 24 ? 24 : phase]; /* FB-17 */
    /* FI-86: phase-blended pawn scalars, same [phase] lookup as the passers */
    const int* pt = g_pawn_taper[phase > 24 ? 24 : (phase < 0 ? 0 : phase)];
    const int g_doubled = pt[0], g_isolated = pt[1], g_backward = pt[2];
    for (int f = 0; f < 8; f++) {
        int c = __builtin_popcountll(wp & FILE_BB8[f]);
        if (c > 1) s -= g_doubled * (c - 1);
        c = __builtin_popcountll(bp & FILE_BB8[f]);
        if (c > 1) s += g_doubled * (c - 1);
    }
    for (uint64_t t = wp; t; t &= t - 1) {
        int sq = __builtin_ctzll(t), f = sq & 7;
        if (!(wp & ADJ_FILES[f]))                    s -= g_isolated;
        else if (!(wp & SUPPORT_MASK[WHITE][sq])
                 && (bp & STOPATK_MASK[WHITE][sq]))  s -= g_backward;
        if (!(bp & PASSED_MASK[WHITE][sq]))          s += taper[sq >> 3];
    }
    for (uint64_t t = bp; t; t &= t - 1) {
        int sq = __builtin_ctzll(t), f = sq & 7;
        if (!(bp & ADJ_FILES[f]))                    s += g_isolated;
        else if (!(bp & SUPPORT_MASK[BLACK][sq])
                 && (wp & STOPATK_MASK[BLACK][sq]))  s += g_backward;
        if (!(wp & PASSED_MASK[BLACK][sq]))          s -= taper[7 - (sq >> 3)];
    }
    return s;
}

static int g_simp_thresh = 0, g_simp_weight = 10;   /* v30 simplify port;
                                                     * 0 = off (default) */
/* CW-01 (CONFIRMED into v42, tenth campaign: +3.27 +/-6.8 null KEPT as
 * correctness; driver default ON): cannot-win clamp. If the side the eval favors has no
 * pawns, no rooks/queens, and at most a lone minor (or two knights), it
 * cannot force mate -- the position's true upper bound is a draw, so the
 * score clamps to 0. Fixes the GUI/practical blindness where the engine
 * shuffles at "+2.6" with a lone bishop vs pawns, actively AVOIDING the
 * capture that would reveal the draw (horizon-effect draw-avoidance).
 * Mirrored bit-exactly in engine.py's _evaluate_static (use_cantwin) --
 * the oracle differential covers both. 0 = tip minus CW-01 (v41's eval). */
static int g_cantwin = 0;
void set_cantwin(int v) { g_cantwin = v; }
static inline int cantwin_clamp(const Board* b, int s)
{
    if (!g_cantwin || s == 0) return s;
    uint64_t strong = (s > 0) ? b->occ[WHITE] : b->occ[BLACK];
    if ((b->pawns | b->rooks | b->queens) & strong) return s;
    int nb = __builtin_popcountll(b->bishops & strong);
    int nn = __builtin_popcountll(b->knights & strong);
    if (nb + nn <= 1 || (nb == 0 && nn == 2)) return 0;
    return s;
}

/* FI-76 (wrong-bishop rook-pawn dead draw) was REMOVED 2026-07-24.
 * SCREEN-NULL at +0.17 +/-15.3, and the ptnml showed why: it engaged in ~9%
 * of pairs and went 46 up / 44 down inside them -- nearly vacuous from book
 * openings. It also never propagated to the ROOT of a bishop draw, so it
 * could not deliver CW-01's practical payoff. Leaving it gated cost per-node
 * work at both eval return sites for nothing (nps13.py: the dormant trio
 * measured -0.5% NPS vs v54). set_wrongbishop is kept as an accepted no-op;
 * the mechanism and its FEN gate are in git history (4b8717b).
 *
 * DO NOT RE-ADD without a condition that fires BEFORE the ending is already
 * on the board -- CW-01 works because its condition is king-position
 * INDEPENDENT, and that is the whole difference.
 */
void set_wrongbishop(int v) { (void)v; }

/* The ORACLE: the pre-FI-42 loop, kept verbatim. make_board seeds from it,
 * and cs_acc_check() re-derives it for the differential gate. */
static void acc_from_scratch(Board* b)
{
    uint64_t occ_w = b->occ[WHITE], occ_b = b->occ[BLACK];
    const uint64_t bbs[7] = {0, b->pawns, b->knights, b->bishops,
                             b->rooks, b->queens, b->kings};
    int mg = 0, eg = 0, phase = 0;
    for (int pt = 1; pt <= 6; pt++) {
        const int* mgt = g_mg_pst[pt];
        const int* egt = g_eg_pst[pt];
        int mv = g_mg_val[pt], ev = g_eg_val[pt], pw = g_phase_w[pt];
        for (uint64_t t = bbs[pt] & occ_w; t; t &= t - 1) {
            int i = __builtin_ctzll(t) ^ 56;         /* White reads mirrored */
            mg += mv + mgt[i]; eg += ev + egt[i]; phase += pw;
        }
        for (uint64_t t = bbs[pt] & occ_b; t; t &= t - 1) {
            int i = __builtin_ctzll(t);
            mg -= mv + mgt[i]; eg -= ev + egt[i]; phase += pw;
        }
    }
    b->a_mg = mg; b->a_eg = eg; b->a_ph = phase;
}

/* FI-42 differential: recompute from scratch and report any disagreement.
 * Exported so a test can walk a real tree and assert 0 mismatches -- the
 * same shape as FI-01's ZKEY gate, which is what caught its castling case. */
int cs_acc_check(const Board* b)
{
    Board t = *b;
    acc_from_scratch(&t);
    return (t.a_mg == b->a_mg && t.a_eg == b->a_eg && t.a_ph == b->a_ph
            && b->pkey == pawn_key_from_scratch(b));
}

/* Walk every legal line to `depth`, applying REAL moves, and count the nodes
 * where the incremental accumulator disagrees with the oracle. Castling,
 * promotion and en-passant trees are the ones that matter -- FI-01's Zobrist
 * bug was a castling case, and this is the same gate for the same reason. */
static uint64_t acc_walk(Board* b, int depth)
{
    uint64_t bad = cs_acc_check(b) ? 0 : 1;
    if (depth <= 0) return bad;
    uint32_t moves[256];
    int n = gen_legal(b, moves);
    for (int i = 0; i < n; i++) {
        Board c = *b;
        apply_move(&c, moves[i]);
        bad += acc_walk(&c, depth - 1);
    }
    return bad;
}

/* ---------------------------------------------------------------------- *
 * FI-16: movegen split-consistency gate.
 *
 * csearch.c carries FIVE generators that must agree by construction --
 * gen_legal, gen_noisy, gen_captures, gen_quiets, has_legal_quiet -- plus
 * movegen.c's independent gen_legal next door. A movegen change has to land
 * in all of them, and until now nothing checked that it did: perft.py drives
 * movegen.so, so it cannot see csearch.c's generators at all, and the ladder
 * and bench signature only catch a divergence INDIRECTLY, as a node-count
 * change. This turns "one stale variant plays a wrong move someday" into a
 * red selftest line naming the invariant that broke.
 *
 * Invariants, all checked at every node of a real tree walk:
 *   1 captures + quiets is exactly gen_legal, as a MULTISET
 *   2 gen_noisy is a subset of gen_legal
 *   3 has_legal_quiet agrees with "gen_quiets emitted something"
 *   4 move_from_key round-trips every generated move
 * 1-3 are only defined out of check (the split's own caveat), so in check
 * only 4 runs -- and the walk visits in-check nodes for it.
 * ---------------------------------------------------------------------- */
#define MGC_PARTITION  1
#define MGC_NOISY_SUB  2
#define MGC_QUIET_FLAG 4
#define MGC_KEY_RT     8
#define MGC_ORDER     16   /* FB-57: a split emitted out of gen_legal's order */
#define MGC_NOISY_SET 32   /* FB-57: gen_noisy != {victim || promo} exactly */

static int mgc_cmp_u32(const void* a, const void* b)
{
    uint32_t x = *(const uint32_t*)a, y = *(const uint32_t*)b;
    return (x > y) - (x < y);
}

/* The 15-bit key (from|to|promo) is the identity a split must preserve;
 * the ordering tags above it are per-generator by design. */
static int mgc_keys(const uint32_t* mv, int n, uint32_t* out)
{
    for (int i = 0; i < n; i++) out[i] = mv[i] & 0x7FFF;
    qsort(out, (size_t)n, sizeof(uint32_t), mgc_cmp_u32);
    return n;
}

static int movegen_check(const Board* b)
{
    uint32_t all[256], cap[256], qui[256], noi[256];
    uint32_t ka[256], kb[256], kn[256];
    int bad = 0;
    int n_all = gen_legal(b, all);

    /* 4: every generated move must survive a key round-trip. */
    for (int i = 0; i < n_all; i++) {
        uint32_t back = move_from_key(b, all[i] & 0x7FFF);
        if ((back & 0x7FFF) != (all[i] & 0x7FFF)) { bad |= MGC_KEY_RT; break; }
    }

    if (in_check(b)) return bad;          /* 1-3 are out-of-check only */

    LegalCtx lc = legal_ctx(b);
    int n_c = gen_captures(b, cap, &lc), n_q = gen_quiets(b, qui, &lc);
    if (n_c + n_q != n_all) {
        bad |= MGC_PARTITION;
    } else {
        mgc_keys(all, n_all, ka);
        for (int i = 0; i < n_c; i++) kb[i] = cap[i] & 0x7FFF;
        for (int i = 0; i < n_q; i++) kb[n_c + i] = qui[i] & 0x7FFF;
        qsort(kb, (size_t)(n_c + n_q), sizeof(uint32_t), mgc_cmp_u32);
        for (int i = 0; i < n_all; i++)
            if (ka[i] != kb[i]) { bad |= MGC_PARTITION; break; }
    }

    int n_n_raw = gen_noisy(b, noi);
    int n_n = mgc_keys(noi, n_n_raw, kn);
    mgc_keys(all, n_all, ka);
    for (int i = 0, j = 0; i < n_n; i++) {      /* subset: both sorted */
        while (j < n_all && ka[j] < kn[i]) j++;
        if (j >= n_all || ka[j] != kn[i]) { bad |= MGC_NOISY_SUB; break; }
        j++;
    }

    /* FB-57(a): gen_noisy characterised EXACTLY, not merely contained.
     * P-22 defines it as gen_legal's (victim || promotion) subset -- and it
     * is deliberately NOT the complement of gen_quiets, because P-23 scores
     * non-capture promotions as quiets and so emits them in BOTH lists. A
     * "partition complement" assertion would red-line on every quiet promo. */
    {
        int want = 0;
        for (int i = 0; i < n_all; i++)
            if (((all[i] >> MV_SHIFT_VICTIM) & 7) || ((all[i] >> 12) & 7))
                want++;
        if (want != n_n_raw) bad |= MGC_NOISY_SET;
    }

    /* FB-57(b): ORDER. Each split must emit its subset in gen_legal's exact
     * relative order -- P-23 states the requirement (the ordering sort is
     * stable, so tie order IS generation order). The shipped gate compared
     * SORTED keys and was blind to a permutation, which is precisely the
     * regression a future ordering change would introduce. */
    {
        int i = 0;
        for (int k = 0; k < n_c && i < n_all; k++) {   /* captures in order */
            while (i < n_all && (all[i] & 0x7FFF) != (cap[k] & 0x7FFF)) i++;
            if (i >= n_all) { bad |= MGC_ORDER; break; }
            i++;
        }
        i = 0;
        for (int k = 0; k < n_q && i < n_all; k++) {   /* quiets in order */
            while (i < n_all && (all[i] & 0x7FFF) != (qui[k] & 0x7FFF)) i++;
            if (i >= n_all) { bad |= MGC_ORDER; break; }
            i++;
        }
        i = 0;
        for (int k = 0; k < n_n_raw && i < n_all; k++) { /* noisy in order */
            while (i < n_all && (all[i] & 0x7FFF) != (noi[k] & 0x7FFF)) i++;
            if (i >= n_all) { bad |= MGC_ORDER; break; }
            i++;
        }
    }

    if ((has_legal_quiet(b) != 0) != (n_q > 0)) bad |= MGC_QUIET_FLAG;
    return bad;
}

/* Walk real moves to `depth`, OR-ing every node's violations into the high
 * bits and counting the offending nodes in the low 32. */
static uint64_t mgc_walk(Board* b, int depth)
{
    int bad = movegen_check(b);
    uint64_t acc = bad ? (1ull | ((uint64_t)bad << 32)) : 0;
    if (depth <= 0) return acc;
    uint32_t moves[256];
    int n = gen_legal(b, moves);
    for (int i = 0; i < n; i++) {
        Board c = *b;
        apply_move(&c, moves[i]);
        uint64_t r = mgc_walk(&c, depth - 1);
        acc = (acc & 0xFFFFFFFFull) + (r & 0xFFFFFFFFull)
            | ((acc | r) & 0xFFFFFFFF00000000ull);
    }
    return acc;
}

uint64_t cs_movegen_walk(uint64_t pawns, uint64_t knights, uint64_t bishops,
                         uint64_t rooks, uint64_t queens, uint64_t kings,
                         uint64_t occ_w, uint64_t occ_b,
                         int turn, int ep, uint64_t castling, int depth)
{
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    return mgc_walk(&b, depth);
}

/* csearch's OWN gen_legal, exported so the harness can diff it against
 * movegen.so's independent copy -- the "seven places" half of this item,
 * and the reason perft.py alone was never enough: it drives movegen.so. */
int cs_gen_legal_list(uint64_t pawns, uint64_t knights, uint64_t bishops,
                      uint64_t rooks, uint64_t queens, uint64_t kings,
                      uint64_t occ_w, uint64_t occ_b,
                      int turn, int ep, uint64_t castling, uint32_t* out)
{
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    uint32_t mv[256];
    int n = gen_legal(&b, mv);
    for (int i = 0; i < n; i++) out[i] = mv[i] & 0x7FFF;
    qsort(out, (size_t)n, sizeof(uint32_t), mgc_cmp_u32);
    return n;
}

uint64_t cs_acc_walk(uint64_t pawns, uint64_t knights, uint64_t bishops,
                     uint64_t rooks, uint64_t queens, uint64_t kings,
                     uint64_t occ_w, uint64_t occ_b,
                     int turn, int ep, uint64_t castling, int depth)
{
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    return acc_walk(&b, depth);
}

/* Perft over csearch's OWN gen_legal + apply_move. perft.py drives movegen.so,
 * which cannot see this copy; Chess960 is where the two first had to be
 * written separately, so the 960 gate counts nodes here directly. */
static uint64_t cs_perft_rec(const Board* b, int depth)
{
    uint32_t moves[256];
    int n = gen_legal(b, moves);
    if (depth <= 1) return depth == 1 ? (uint64_t)n : 1;
    uint64_t total = 0;
    for (int i = 0; i < n; i++) {
        Board c = *b;
        apply_move(&c, moves[i]);
        total += cs_perft_rec(&c, depth - 1);
    }
    return total;
}

uint64_t cs_perft(uint64_t pawns, uint64_t knights, uint64_t bishops,
                  uint64_t rooks, uint64_t queens, uint64_t kings,
                  uint64_t occ_w, uint64_t occ_b,
                  int turn, int ep, uint64_t castling, int depth)
{
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    return cs_perft_rec(&b, depth);
}

/* FI-01 ZKEY differential, re-exported: the incremental key apply_move keeps
 * vs key_from_scratch, at every node of a real tree. Counts mismatches. */
static uint64_t zkey_walk(const Board* b, int depth)
{
    uint64_t bad = (b->key == key_from_scratch(b)) ? 0 : 1;
    if (depth <= 0) return bad;
    uint32_t moves[256];
    int n = gen_legal(b, moves);
    for (int i = 0; i < n; i++) {
        Board c = *b;
        apply_move(&c, moves[i]);
        bad += zkey_walk(&c, depth - 1);
    }
    return bad;
}

uint64_t cs_zkey_walk(uint64_t pawns, uint64_t knights, uint64_t bishops,
                      uint64_t rooks, uint64_t queens, uint64_t kings,
                      uint64_t occ_w, uint64_t occ_b,
                      int turn, int ep, uint64_t castling, int depth)
{
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    return zkey_walk(&b, depth);
}

static int eval_white(const Board* b)
{
    uint64_t occ_w = b->occ[WHITE], occ_b = b->occ[BLACK];
    /* FI-42: was 12 ctz loops over up to 32 pieces, every eval. */
    int mg = b->a_mg, eg = b->a_eg, phase = b->a_ph;
    /* FB-06: PHASE_MAX is a synced eval tunable (eval_c.c, set_mobility_
     * params) -- the hardcoded 24 here would silently desync on a retune. */
    extern int PHASE_MAX;
    if (phase > PHASE_MAX) phase = PHASE_MAX;
    int score = PHASE_MAX > 0
              ? (mg * phase + eg * (PHASE_MAX - phase)) / PHASE_MAX : mg;
    score += (b->turn == WHITE) ? g_tempo : -g_tempo;

    /* lone-loser strong mop-up shortcut (replaces ALL positional terms).
     * Kingless test positions skip it (Python would index [-1]; C won't). */
    uint64_t wk = b->kings & occ_w, bk = b->kings & occ_b;
    int lone_w = (occ_w & ~b->kings & ~b->pawns) == 0;
    int lone_b = (occ_b & ~b->kings & ~b->pawns) == 0;
    if (lone_w != lone_b && wk && bk) {
        /* FB-41: same-integer PIECE_VAL substitution (classic scale). */
        int npm_w = PIECE_VAL[PT_KNIGHT] * __builtin_popcountll(b->knights & occ_w)
                  + PIECE_VAL[PT_BISHOP] * __builtin_popcountll(b->bishops & occ_w)
                  + PIECE_VAL[PT_ROOK]   * __builtin_popcountll(b->rooks   & occ_w)
                  + PIECE_VAL[PT_QUEEN]  * __builtin_popcountll(b->queens  & occ_w);
        int npm_b = PIECE_VAL[PT_KNIGHT] * __builtin_popcountll(b->knights & occ_b)
                  + PIECE_VAL[PT_BISHOP] * __builtin_popcountll(b->bishops & occ_b)
                  + PIECE_VAL[PT_ROOK]   * __builtin_popcountll(b->rooks   & occ_b)
                  + PIECE_VAL[PT_QUEEN]  * __builtin_popcountll(b->queens  & occ_b);
        int adv = npm_w - npm_b;
        if ((adv < 0 ? -adv : adv) >= g_mopup_min) {
            int wks = __builtin_ctzll(wk), bks = __builtin_ctzll(bk);
            int loser = (adv > 0) ? bks : wks;
            int df = (wks & 7) - (bks & 7), dr = (wks >> 3) - (bks >> 3);
            int md = (df < 0 ? -df : df) + (dr < 0 ? -dr : dr);
            int bonus = g_mopup_scmd * CENTER_MANH[loser]
                      + g_mopup_sking * (14 - md);
            return cantwin_clamp(b, score + ((adv > 0) ? bonus : -bonus));
        }
    }

    score += pawn_structure(b->pawns & occ_w, b->pawns & occ_b, phase);
    score += mobility_king_safety(occ_w, occ_b, b->knights, b->bishops,
                                  b->rooks, b->queens,
                                  b->pawns & occ_w, b->pawns & occ_b,
                                  b->kings, phase);
    /* simplify (port of _simplify_bb; NOT applied on the lone-loser path
     * above, matching Python's early return): FULL material diff incl.
     * pawns at the classic 100..900 values (_npm), reward the leader per
     * minor/major already traded off. */
    if (g_simp_thresh > 0) {
        /* FB-41: same-integer PIECE_VAL substitution (classic scale). */
        int mw = PIECE_VAL[PT_PAWN]   * __builtin_popcountll(b->pawns   & occ_w)
               + PIECE_VAL[PT_KNIGHT] * __builtin_popcountll(b->knights & occ_w)
               + PIECE_VAL[PT_BISHOP] * __builtin_popcountll(b->bishops & occ_w)
               + PIECE_VAL[PT_ROOK]   * __builtin_popcountll(b->rooks   & occ_w)
               + PIECE_VAL[PT_QUEEN]  * __builtin_popcountll(b->queens  & occ_w);
        int mb = PIECE_VAL[PT_PAWN]   * __builtin_popcountll(b->pawns   & occ_b)
               + PIECE_VAL[PT_KNIGHT] * __builtin_popcountll(b->knights & occ_b)
               + PIECE_VAL[PT_BISHOP] * __builtin_popcountll(b->bishops & occ_b)
               + PIECE_VAL[PT_ROOK]   * __builtin_popcountll(b->rooks   & occ_b)
               + PIECE_VAL[PT_QUEEN]  * __builtin_popcountll(b->queens  & occ_b);
        int diff = mw - mb;
        if ((diff < 0 ? -diff : diff) >= g_simp_thresh) {
            int pieces = __builtin_popcountll(b->knights | b->bishops
                                              | b->rooks | b->queens);
            score += (diff > 0 ? 1 : -1) * g_simp_weight * (14 - pieces);
        }
    }
    return cantwin_clamp(b, score);
}

static int eval_full_stm(const Board* b)
{
    if (!g_eval_ready) {                /* phase-2 gate eval (fallback) */
        int mat = eval_material_stm(b);
        uint64_t wp = b->pawns & b->occ[WHITE], bp = b->pawns & b->occ[BLACK];
        int white_pos = mobility_king_safety(b->occ[WHITE], b->occ[BLACK],
            b->knights, b->bishops, b->rooks, b->queens, wp, bp, b->kings,
            game_phase(b));
        return mat + ((b->turn == WHITE) ? white_pos : -white_pos);
    }
    int w = eval_white(b);
    return (b->turn == WHITE) ? w : -w;
}

/* Exported oracle entry for the differential test: White-perspective full
 * static eval of an arbitrary position (compare vs _evaluate_static). */
int csearch_eval_white(uint64_t pawns, uint64_t knights, uint64_t bishops,
                       uint64_t rooks, uint64_t queens, uint64_t kings,
                       uint64_t occ_w, uint64_t occ_b,
                       int turn, int ep, uint64_t castling)
{
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    return eval_white(&b);
}

#include <string.h>
#ifdef __AVX2__
#include <immintrin.h>
#endif

/* eval_white's first five lines: the FI-42 accumulator tapered against the
 * SYNCED PHASE_MAX, plus tempo, flipped to side-to-move POV like
 * eval_full_stm. Deliberately NOT a call to eval_white -- the whole premise
 * is that this is the part you can afford. */
static int cheap_eval_stm(const Board* b)
{
    extern int PHASE_MAX;
    int mg = b->a_mg, eg = b->a_eg, phase = b->a_ph;
    if (phase > PHASE_MAX) phase = PHASE_MAX;
    int s = PHASE_MAX > 0
          ? (mg * phase + eg * (PHASE_MAX - phase)) / PHASE_MAX : mg;
    s += (b->turn == WHITE) ? g_tempo : -g_tempo;
    return (b->turn == WHITE) ? s : -s;
}

/* LAZY_CANTWIN (24.12.2026, PENDING --nodes screen; audit findings L1b2-01 and
 * L2b2-02): the lazy exits of negamax (LAZY_NNUE) and of the qsearch stand-pat
 * (QS_LAZY_NNUE) return cheap_eval_stm, which has no CW-01 clamp, while the
 * net they stand in for ends in cantwin_clamp. The lazy margin
 * covers the net's distance from material, not a clamp from +680 to exactly 0,
 * so K+N+N v K read as won for every window 200 cp away. Reproduced:
 * 3r3k/8/8/3P4/8/1KN1N3/8/8 b, where Rxd5 Nxd5 is a dead draw: at depth 4 to
 * 12 the search scored the position +103 to +125 for White and never played
 * Rxd5; with both lazy toggles off it plays Rxd5 with 0 at every depth.
 * 1 = no lazy exit when the clamp would turn the cheap value into 0; the net
 * runs instead, with its own clamp. 0 = node-exact with the code before it. */
static int g_lazy_cantwin = 0;
void set_lazy_cantwin(int v) { g_lazy_cantwin = v ? 1 : 0; }
static inline int lazy_cw_zero(const Board* b, int cheap)
{   /* cheap is for the side to move, the clamp reads White's view */
    return cheap != 0
        && cantwin_clamp(b, b->turn == WHITE ? cheap : -cheap) == 0;
}

/* FI-106: lazy NNUE eval. When the free bound is already past a window edge
 * by more than the margin, the search's question is answered and the net --
 * the single most expensive thing at this node -- is never called.
 *
 * Default OFF and node-exact when off: the branch below is the only cost.
 *
 * FI-105 measured the opportunity (281,700 evals): median |net - cheap| 57cp,
 * and at margin 200 half of all NN evals become skippable for 1.72% landing
 * on the wrong side of the window. But that priced only the SAVING. The cost
 * it could not see is tree damage -- a lazy eval feeds RFP, null move and
 * futility, so a wrong one prunes the wrong branch and depth gets dearer.
 *
 * Time-to-depth, 40 positions from data/fen.txt at depth 12, best of 3
 * (node counts are deterministic, so the node column is exact):
 *
 *   margin     nodes vs off      NPS     time to depth 12
 *      off              --   3.57 Mn/s              5.61s
 *      100           -1.3%   4.11 Mn/s   -14.1%     4.82s
 *      150           -4.1%   4.00 Mn/s   -14.3%     4.81s
 *      200           -3.0%   3.95 Mn/s   -12.3%     4.92s
 *      300           -4.6%   3.86 Mn/s   -11.6%     4.96s
 *
 * The tree is a WASH across the whole range -- the nodes simply got cheaper.
 * Beware the small-sample version of this: 6 positions at depth 11 read
 * margin 200 as +18.6% nodes, which is pure chaos, and it reverses at 40.
 *
 * Time-to-depth cannot pick the margin, though, and it is important to see
 * why: margin 0 skips EVERY eval, which is the fastest possible engine and
 * also just the HCE, already measured 5.7 Elo weaker. Speed-to-depth is blind
 * to the strength being traded away, so the margin is an A/B question. 200 is
 * the screen point: conservative, still +10.6% NPS. */
static int g_lazy_nnue = 0;
static int g_lazy_margin = 200;
void set_lazy_nnue(int on)   { g_lazy_nnue = on ? 1 : 0; }
void set_lazy_margin(int cp) { g_lazy_margin = cp; }

#ifdef CS_LAZY_PROBE
/* ==================== FI-105: lazy-eval feasibility probe ==================
 * A MEASUREMENT INSTRUMENT, not a feature. Compile-time gated so the shipped
 * csearch.so carries not one extra branch: dormant toggles on the hot path
 * measured -0.5% NPS once already, and a probe is dormant by definition.
 * NNUE/tools/lazy_probe.py builds its own .so with -DCS_LAZY_PROBE.
 *
 * The question: how often could a cheap bound have answered the search's
 * question, so the net never had to run? Every NN static eval records
 * (nn, cheap, alpha, beta) and Python does the arithmetic offline -- which
 * keeps the gate DESIGN out of the C, so one run can be re-read against any
 * margin rule instead of hardcoding a guess.
 *
 * The cheap score is FI-42's incremental tapered material+PST accumulator,
 * already maintained by apply_move on every node. It costs a multiply and a
 * divide to read, which is the entire point: a bound that is not free buys
 * nothing when the thing it is racing is 96% one matmul. */
static int      g_lazy_probe = 0;
#define LZ_MAX 4000000
static int32_t* g_lz   = NULL;      /* 4 int32 per sample */
static long     g_lz_n = 0;

void set_lazy_probe(int on)
{
    if (on && !g_lz) g_lz = (int32_t*)malloc(sizeof(int32_t) * 4 * LZ_MAX);
    g_lazy_probe = (on && g_lz) ? 1 : 0;
    g_lz_n = 0;
}

long lazy_probe_dump(int32_t* out, long max)
{
    long n = (g_lz_n < max) ? g_lz_n : max;
    if (out && g_lz) memcpy(out, g_lz, sizeof(int32_t) * 4 * n);
    return n;
}

static inline void lazy_probe_record(int nn, int cheap, int alpha, int beta)
{
    if (g_lz_n >= LZ_MAX) return;
    int32_t* p = g_lz + 4 * g_lz_n++;
    p[0] = nn; p[1] = cheap; p[2] = alpha; p[3] = beta;
}
#endif  /* CS_LAZY_PROBE */

/* g_nodes: in SearchTLS */   /* per-thread; helpers aggregate on exit */
#define CS_INF    30000
#define CS_MAXPLY 64
#define HIST_MAX  16384

/* All per-thread search state in ONE __thread object. In a dlopen'd library
 * every __thread object costs its own resolver call per function (macOS
 * tlv_get_addr, ELF __tls_get_addr); 32 separate ones made negamax alone
 * resolve 4 before its first branch. One struct = one call per function.
 * (aarch64 Linux gains the same way; clang on x86-64 ELF already shares one
 * __tls_get_addr call among a function's objects, so expect little there.)
 * Scalars and per-ply slots first, big tables last. Zero-initialised per
 * thread, as before.
 *
 * An array of one, so that g_tls is a pointer. The functions below negamax
 * take a parameter of the SAME NAME, which hides the thread-local: they use
 * the pointer their caller already has and never ask the resolver. A new
 * function there should take it too (it also works without, only slower).
 * gcc 13 needs it most: it asked again after every call it made. */
#define CONT_N 768
#define PH_BITS 9
#define PH_SIZE (1 << PH_BITS)
#define CORR_BITS  14
#define CORR_SIZE  (1 << CORR_BITS)
#define PV_MAX (CS_MAXPLY + 62)
typedef struct {
    uint64_t nodes;
    int se_rdepth;
    int ng_seen;
    int node_pc;
    uint32_t node_sig;
    int is_helper;
    int seldepth;
    int cf_seen;
    int root_pv_len;
    int no_null;
    uint32_t killers[CS_MAXPLY + 8][2];
    uint16_t ctx[CS_MAXPLY + 8];
    int hs_red[CS_MAXPLY + 8];
    int hs_eval[CS_MAXPLY + 8];
    uint32_t excl[CS_MAXPLY + 8];
    int fh_cnt[CS_MAXPLY + 8];
    uint8_t pq[CS_MAXPLY + 8];
    uint64_t thr[CS_MAXPLY + 8];
    uint64_t path[CS_MAXPLY + 62];
    uint8_t pv_len[PV_MAX];
    int seval[CS_MAXPLY + 8];
    uint32_t counter[4096];
    int16_t thist[2][4][4096];   /* gravity keeps |v| <= HIST_MAX = 16384 */
    int16_t history[2][4096];
    int16_t cont[CONT_N][CONT_N];
    uint32_t root_pv[PV_MAX];
    uint32_t pv[PV_MAX][PV_MAX];
    int16_t capth[2][8][64][8];
    int16_t phist[PH_SIZE][CONT_N];
    int16_t corr[2][CORR_SIZE];
    int16_t cf_pawn[2][CORR_SIZE];
    int16_t cf_np[2][2][CORR_SIZE];
    struct NNThread* nn;         /* this thread's accumulators, set per root */
} SearchTLS;
static __thread SearchTLS g_tls[1];
/* The compiler must not see where the root's pointer comes from: gcc would
 * put the resolver calls back into the search ("it is always &g_tls"). */
#define HIDE_ORIGIN(p) __asm__("" : "+r"(p))
#define g_nodes (g_tls->nodes)
#define g_se_rdepth (g_tls->se_rdepth)
#define g_ng_seen (g_tls->ng_seen)
#define g_node_pc (g_tls->node_pc)
#define g_node_sig (g_tls->node_sig)
#define g_is_helper (g_tls->is_helper)
#define g_seldepth (g_tls->seldepth)
#define g_cf_seen (g_tls->cf_seen)
#define g_root_pv_len (g_tls->root_pv_len)
#define g_no_null (g_tls->no_null)
#define g_killers (g_tls->killers)
#define g_ctx (g_tls->ctx)
#define g_hs_red (g_tls->hs_red)
#define g_hs_eval (g_tls->hs_eval)
#define g_excl (g_tls->excl)
#define g_fh_cnt (g_tls->fh_cnt)
#define g_pq (g_tls->pq)
#define g_thr (g_tls->thr)
#define g_path (g_tls->path)
#define g_pv_len (g_tls->pv_len)
#define g_seval (g_tls->seval)
#define g_counter (g_tls->counter)
#define g_thist (g_tls->thist)
#define g_history (g_tls->history)
#define g_cont (g_tls->cont)
#define g_root_pv (g_tls->root_pv)
#define g_pv (g_tls->pv)
#define g_capth (g_tls->capth)
#define g_phist (g_tls->phist)
#define g_corr (g_tls->corr)
#define g_cf_pawn (g_tls->cf_pawn)
#define g_cf_np (g_tls->cf_np)

/* from eval_c.c; for captures the search has its own (see_ge, see_val) */
extern int see_quiet(uint64_t pawns, uint64_t knights, uint64_t bishops,
                     uint64_t rooks, uint64_t queens, uint64_t kings,
                     uint64_t occ_w, uint64_t occ_b, int turn, int from_sq,
                     int to_sq);                  /* FI-38 quiets half */

/* Phase-3 step 1: move-ordering state (reset per search). history is
 * [color][from<<6|to]; killers[ply] and counter[prev_from<<6|prev_to] hold a
 * move's 15-bit key (from|to<<6|promo<<12). A real move key is never 0
 * (from==to is illegal), so 0 doubles as the "empty" sentinel.
 * __thread (Lazy SMP): each search thread keeps its OWN ordering state --
 * only the TT is shared between threads. Zero-initialised per new thread;
 * the main thread's copy is reset by cs_search_begin exactly as before. */
/* g_history: in SearchTLS */
/* g_killers: in SearchTLS */  /* FB-26 headroom */
/* g_counter: in SearchTLS */

/* CONT_HIST: continuation history, re-added 2026-12-08 on the NNUE core.
 *
 * History of the idea: Q-01 (1-ply + 2-ply, colourless piece-to tables)
 * measured -0.87 +/-6.8 over 10k @50+0.20 vs Old Engine/36 on 10.07.2026 and
 * was deleted on 27.07.2026. That was the HCE engine ~130 Elo of ledger ago;
 * the verdict does not carry to the v67 tree, so this is a fresh screen.
 *
 * Form (the common modern one): ONE table g_cont[prev][cand], both indexed
 * by the COLOURED piece-to of a move, pc = (colour*6 + pt-1)*64 + to (768).
 * prev = the move that entered ply (1-ply: the opponent's last move) or
 * ply-1 (2-ply: our own previous move). Colour keeps the two offsets apart:
 * a 1-ply row has the opposite colour of the candidate, a 2-ply row the same.
 * g_ctx[ply] holds pc+1 of the move that ENTERED ply; 0 = none (root, null
 * move). Quiet ordering adds row1[cand] + row2[cand] to butterfly history in
 * order_moves and the stager's quiet stage; quiet beta cutoffs update both
 * rows with the butterfly rule (depth^2 bonus, gravity, malus sweep; with
 * HIST_BONUS on the bonus is hist_bonus(depth) here too).
 * Band: |history + 2 * cont| <= 3*16384, inside the quiet band (< the
 * counter's 700k, > ORD_BADCAP). Reads happen in negamax only; qsearch and
 * the root order without them (the root has no context: g_ctx[0] = 0).
 *
 * Lifecycle = butterfly history: wiped per game move (halved under FI-12).
 * Every write and wipe is gated on g_cont_hist, so 0 is v67 node-exact AND
 * costs no stores. 1.18 MB __thread per search thread. */
static int g_cont_hist = 0;
void set_cont_hist(int v) { g_cont_hist = v; }
/* CONT_HIST_46 (18.12.2026, NULL vs v69: +2.75 +/- 4.0 at 1.75M nodes over
 * 9,999 games, LLR +0.872; docs/null_bundle.md list 2; engine survey
 * matrix row 13): two more continuation rows, our own moves 4 and 6 plies back
 * (g_ctx[ply-3], g_ctx[ply-5]; same colour as the candidate, like the 2-ply
 * row). They join the quiet ORDERING sum and take the same bonus/malus as
 * rows 1 and 2; LMR_CHIST keeps reading rows 1 and 2 only. Same table, so
 * no new memory. Stockfish reads plies 1, 2, 3, 4 and 6. Needs CONT_HIST.
 * Band: history + 4 rows stays inside 5 * 16384, far from ORD_COUNTER and
 * ORD_BADCAP. 0 = v69 node-exact (the rows stay NULL). */
static int g_cont_46 = 0;
void set_cont_46(int v) { g_cont_46 = v ? 1 : 0; }
/* g_cont: in SearchTLS */
/* g_ctx: in SearchTLS */        /* pc+1, 0 = none */

/* coloured piece-to of move m played by `color` */
static inline int cont_pc(int color, uint32_t m)
{
    return ((color * 6 + (int)((m >> MV_SHIFT_MOVER) & 7) - 1) << 6)
           | (int)((m >> 6) & 63);
}

/* gravity update toward +-HIST_MAX, the hist_update rule (incl. its clamp) */
static inline void cont_update(int16_t* e, int bonus)
{
    if (bonus > HIST_MAX) bonus = HIST_MAX;
    else if (bonus < -HIST_MAX) bonus = -HIST_MAX;
    int h = *e, ab = bonus < 0 ? -bonus : bonus;
    *e = (int16_t)(h + bonus - h * ab / HIST_MAX);
}

/* PAWN_HIST: pawn-structure history, 08.12.2026, PENDING screen vs v67.
 * g_phist[pawn bucket][candidate coloured pc]: a quiet move's success under
 * THIS pawn structure, which outlives the move sequence that cont history
 * keys on. Bucket = the from-scratch pawn key (the CORR_HIST helper) masked
 * to PH_BITS; 512 buckets x 768 int16 = 768 KiB per thread. Read and
 * updated exactly like the cont
 * rows: summed into the quiet score in order_moves and the stager, depth^2
 * bonus / malus at quiet cutoffs (hist_bonus(depth) with HIST_BONUS on).
 * Band with both armed: |history + 2 * cont
 * + pawn| <= 4*16384, still inside the quiet band. Lifecycle = butterfly
 * history (wiped per
 * game move, halved under FI-12). 0 = v67 node-exact, and the pawn key is
 * only computed when armed. */
static int g_pawn_hist = 0;
void set_pawn_hist(int v) { g_pawn_hist = v; }
/* g_phist: in SearchTLS */

/* RFP_BLEND: 10.12.2026, PENDING screen vs v67 (engine survey 4.15).
 * Reverse futility returns (eval + beta) / 2 instead of the eval: the eval
 * cleared beta by at least the margin, but how far past beta it sits is the
 * least reliable part of a static guess, and the fail-soft value it returns
 * feeds the parent's bound and the TT. Simbelmyne and Obsidian return the
 * midpoint. Non-mate only (the RFP gate already requires |beta| below the
 * mate range and prune_eval is never a mate). 0 = v67 node-exact. */
static int g_rfp_blend = 0;
void set_rfp_blend(int v) { g_rfp_blend = v ? 1 : 0; }

/* FH_BLEND: 10.12.2026, PENDING screen vs v67 (engine survey 4.15).
 * A negamax node that fails high returns (best * depth + beta) / (depth + 1)
 * instead of best, before the TT store: the margin by which a cutoff clears
 * beta is the noisy part, and shallow nodes trust it least. Integral's form
 * (+7.57 STC / +2.04 LTC there). The result stays >= beta (a weighted mean of
 * two values >= beta; C's truncation never takes it below), so the bound
 * and the TT flag are unchanged. Mate scores and mate-range windows are left
 * alone. Runs before the FI-109 correction-history update, so with CORR_HIST
 * also armed that table would learn the blended gap (both are off in v67).
 * 0 = v67 node-exact. */
static int g_fh_blend = 0;
void set_fh_blend(int v) { g_fh_blend = v ? 1 : 0; }

/* NMP_CUT: 10.12.2026, PENDING screen vs v67 (engine survey 4.11). Null
 * move only at expected cut nodes, with the cut/all labels Stockfish uses
 * (see the move loop): v67's labels mark nearly every non-PV node as a cut
 * node (a first child inherits its parent's label and every scout is a cut
 * node), so a cut-node gate on them would be a no-op. Armed, the labels
 * alternate as in Stockfish and null move runs only where a cutoff is
 * expected. Stash's cut-node-only change: +9.74 STC / +2.99 LTC. The only
 * other reader of the label is CUTNODE_LMR (off). 0 = v67 node-exact. */
static int g_nmp_cut = 0;
void set_nmp_cut(int v) { g_nmp_cut = v ? 1 : 0; }

/* HINDSIGHT: 10.12.2026, NULL vs v67 in mode 1 (+1.29 +/- 4.3 over 10,000
 * games at 1.75M nodes; engine survey 4.12).
 * Hindsight depth adjustment. When the parent searched the move into this
 * node with a reduced scout (R plies), the two static evals now say whether
 * the reduction was fair: child eval + parent eval is the child's gain over
 * what the parent saw (both side-to-move relative). R >= 3 and a sum <= 0
 * (the move did not help its mover's opponent) gets one ply back; R >= 2 and
 * a sum >= g_hs_margin (both sides think the position is good for the side
 * to move: quiet, likely to cut) takes one more ply off. Stormphrax's form
 * (+4.33 STC / +11.92 LTC there, margin 202 in its units); Stockfish,
 * Berserk and others do the same. Needs a real static eval at both nodes
 * (not in check, not a PV node, not FI-106's lazy bound). The per-ply
 * reduction is set only around the reduced scout call and cleared after
 * it, so null-move, ProbCut, first-move and re-search children see 0.
 * 0 = v67 node-exact.
 * Mode 2 (23.12.2026, screen ACCEPT H1 vs v70: 7,419 games at 1.75M nodes,
 * stopped early, LLR +2.961; NOT CONFIRMED 24.12.2026: -1.60 +/- 3.8 over a
 * fixed 10,000 games at 50+0.5): the same rule with the sum centred. Both
 * evals favour their own side to move, so after a neutral
 * move the sum is about 161 and not 0 (see EVAL_SWING_HIST): in mode 1 the
 * ply back needed a clearly bad move, and the extra ply off came after a
 * nearly neutral one. */
#define HS_OFFSET 161   /* 2 * (65.5 for the v15 net + NNUE_TEMPO 15); the pawn-pair
                         * net's offset is within 2 cp of v15's */
static int g_hindsight = 0;
static int g_hs_margin = 200;
void set_hindsight(int v) { g_hindsight = v == 2 ? 2 : (v ? 1 : 0); }
/* g_hs_red: in SearchTLS */
/* g_hs_eval: in SearchTLS */

/* TUNE CONSTANTS (30.12.2026): search constants that were literals, settable
 * so that an SPSA tune can move them. Each has a class attribute of the same
 * name in cengine.py, which pushes all of them; a value outside the range is
 * refused here and raises there. The values below are the old literals of v71
 * (null move: the shipped ones); cengine.py pushes the v72 tune over them. Values are integers; "x100" and "/256" name the fixed point. */
enum { TN_LMR_BASE, TN_HIST_BONUS_SLOPE, TN_HIST_BONUS_CAP, TN_FUT_DECLINE,
       TN_NULL_EVAL_DIV, TN_LMP_BASE, TN_LMP_SLOPE, TN_CORR_WEIGHT,
       TN_CORR_GAIN, TN_IIR_MIN_DEPTH, TN_NULL_BASE, TN_NULL_DIV,
       TN_SE_MARGIN, TN_COUNT };
#define FUT_DECLINE_TIED (-1000)        /* FUT_DECLINE follows FUT_IMPROVING */
#define P26_NULL_BASE_X100 283          /* v72 tune; 200 and 400 in v71 */
#define P26_NULL_DIV_X100  273
static int g_tn[TN_COUNT] = {
    75,                 /* LMR_BASE x100: the 0.75 of the LMR table */
    170, 1500,          /* HIST_BONUS: min(slope * depth, cap) */
    FUT_DECLINE_TIED,   /* futility margin term of a not-improving node, cp */
    200,                /* NULL_EVALR: cp above beta per extra ply */
    300, 100,           /* LMP_FORMULA x100: base + slope * depth^2 */
    25,                 /* CORR_FULL 2 and 3: read-out weight, /1024 */
    32,                 /* CORR_FULL 2 and 3: update gain, /256 */
    4,                  /* IIR: smallest depth */
    P26_NULL_BASE_X100, P26_NULL_DIV_X100,   /* null move x100: R = base + depth / div */
    200,                /* SINGEXT_MARGIN x100: cp per ply */
};
static const int TN_RANGE[TN_COUNT][2] = {
    {0, 300}, {20, 1000}, {100, 8000}, {FUT_DECLINE_TIED, 400}, {50, 1000},
    {0, 2000}, {20, 400}, {1, 100}, {4, 256}, {2, 20}, {0, 800}, {100, 2000},
    {0, 800},
};
static void init_lmr(void);
/* 1 = set, 0 = unknown id or out of range (nothing changed) */
int set_tune(int id, int v)
{
    if (id < 0 || id >= TN_COUNT || v < TN_RANGE[id][0] || v > TN_RANGE[id][1])
        return 0;
    g_tn[id] = v;
    if (id == TN_LMR_BASE) init_lmr();
    return 1;
}

/* SINGULAR_EXT: 10.12.2026, PENDING screen vs v67 (engine survey 4.6).
 * Singular extensions as the modern package, not P-33's bare +1 (closed
 * 21.07.2026 on a mate-suite drop alone, never screened; deleted later).
 * At a non-root, not-in-check node of depth >= 7 whose TT entry is a
 * non-mate LOWER/EXACT bound at least depth-3 deep, search every move but
 * the TT move at (depth-1)/2 against sbeta = tt_value - SINGEXT_MARGIN*depth
 * (zero window, same ply, the TT move excluded). Then:
 *   all fail low (v < sbeta)  -> the TT move is singular: +1 ply for it
 *   v >= sbeta and sbeta >= beta, non-PV
 *                            -> multicut: several moves refute; return sbeta
 *   else tt_value >= beta    -> negative extension: TT move searched 1 ply
 *                               shallower
 * Multicut and the negative extension are the parts that save nodes; P-33
 * had neither and paid for every verification search.
 * The excluded node hashes the excluded move into its TT key (Stash's way),
 * so it neither takes the real node's cutoff nor overwrites its entry; it
 * skips null move, ProbCut, IIR, RFP and the FI-29 repetition bound (a
 * static or repetition cut is not "another move reaches sbeta"), and learns
 * no correction. Extensions stop past ply 2*root depth (Stockfish's bound)
 * and 16 plies short of CS_MAXPLY. Known deviation: the excluded node's
 * move index still counts the skipped move, so its LMR starts one move
 * earlier than Stockfish's. 0 = v67 node-exact. */
static int g_singext = 0;
void set_singular_ext(int v) { g_singext = v ? 1 : 0; }
static int g_se_mind = 7;           /* min depth for the test */
                                    /* sbeta drop, cp per ply of depth:
                                     * g_tn[TN_SE_MARGIN], x100 */
/* SINGEXT_MIN_DEPTH / SINGEXT_MARGIN (14.12.2026): the two SINGULAR_EXT
 * constants above as setoptions, for a sweep on the box. Values outside a
 * sane range keep the default, so 7 / 2 stay node-exact. */
void set_se_params(int mind, int margin)
{
    g_se_mind = (mind >= 4 && mind <= 16) ? mind : 7;
    set_tune(TN_SE_MARGIN, (margin >= 0 && margin <= 8) ? margin * 100 : 200);
}
/* g_excl: in SearchTLS */   /* 0 = no exclusion */
/* g_se_rdepth: in SearchTLS */               /* root depth, this iter */
/* SE_DOUBLE: 10.12.2026, PENDING screen, needs SINGULAR_EXT (survey 4.6).
 * A singular TT move whose alternatives fail far below sbeta gets +2 ply
 * (v < sbeta - g_se_dmargin) or +3 ply (v < sbeta - g_se_tmargin, quiet TT
 * move), non-PV nodes only. Weiss +11.52 STC / +11.18 LTC for double,
 * Simbelmyne +11.86. The ply bounds of SINGULAR_EXT (2*root depth, 16 short
 * of CS_MAXPLY) keep the stacked extensions finite. 0 = SINGULAR_EXT alone. */
static int g_se_double = 0;
void set_se_double(int v) { g_se_double = v ? 1 : 0; }
static int g_se_dmargin = 16;
static int g_se_tmargin = 100;

/* LMR_CHIST: 10.12.2026, PENDING screen (engine survey 4.8). The LMR of a
 * quiet move moves by its full history score: butterfly + both
 * continuation-history rows (move ordering adds PAWN_HIST too; this does
 * not), divided by g_lmrch_div and clamped to +-2 ply. Good history reduces less, bad
 * history more. FI-04's LMR_HIST read the butterfly table alone and moved
 * R by at most 1 (null, twice); 20 of 22 surveyed engines use the summed
 * form. Screened with CONT_HIST on, since without it only the butterfly
 * term is left. Overrides LMR_HIST for quiets. 0 = v67 node-exact.
 * Divisor 256, not Stockfish's ~8k: this engine's history bonus is depth^2,
 * so the sum stays small. Measured at the LMR site (CONT_HIST on, 2
 * positions, d12, 168,350 reads): |sum| < 64 60.5%, < 256 19.8%, < 1k 19.3%,
 * 1k+ 0.4%. At 8192 the toggle never fired; at 256 about a fifth of the
 * reduced quiets move by one or two plies. HIST_BONUS, when on, divides by
 * HIST_BONUS_CHIST_DIV (4096) instead, since its bonus is larger. */
static int g_lmr_chist = 0;
void set_lmr_chist(int v) { g_lmr_chist = v ? 1 : 0; }
static int g_lmrch_div = 256;

/* PRIOR_CM: 13.12.2026, PENDING screen vs v67 (engine survey 4.17).
 * When a node fails low (no move beat alpha), the opponent's move that led
 * here was a good one: its butterfly-history entry gains the cutter's own
 * bonus (depth^2, or hist_bonus(depth) with HIST_BONUS on). Only a quiet
 * prior move (Stockfish's rule: a capture
 * is ordered by MVV/SEE, not by this table), never after a null move or in
 * a singular exclusion search. g_pq[ply] = "the move into this ply was
 * quiet", written by the parent just before the call (root included).
 * 0 = v67 node-exact. */
static int g_prior_cm = 0;
void set_prior_cm(int v) { g_prior_cm = v ? 1 : 0; }
/* g_pq: in SearchTLS */

/* CAPT_HIST: capture history, 10.12.2026, mode 1 NULL vs v67 (survey 4.4,
 * the FI-05 idea, never built before); mode 2, 01.01.2027, UNMEASURED. g_capth[colour][mover PT][to][victim
 * PT]: how often this capture cut. Captures order on MVV plus the table
 * (victim * 1024 + h / 16, so a full-strength entry moves a capture by about
 * one victim class) with LVA as the last tie-break; the SEE split into good
 * and bad captures is unchanged. Updated at every beta cutoff in negamax: the
 * cutting capture gets a bonus, every other capture tried at the
 * node gets the malus (a quiet cutter too). Read by order_moves and the
 * stager alike (so VERIFY mode holds), and so by qsearch, ProbCut and the
 * root; only negamax cutoffs write it. As with quiet history, the stager
 * scores captures when its stage runs, after the TT move's subtree may have
 * updated the table, so the staged and array paths can order a node
 * differently in a live search (VERIFY compares at node entry). Capture
 * promotions share one slot per victim whatever the promotion piece.
 * 16 KiB __thread; wiped per game move like butterfly history (halved under
 * FI-12). The bonus: 1 = depth^2, 2 = hist_bonus(depth). With mode 1 a cutoff
 * at depth 10 adds 100 to the table, 6 points in the order against 1024 per
 * victim class, so it can hardly do more than sort captures of one victim;
 * mode 2 adds 1546 (97 points). 0 = v67 node-exact: no reads, no writes. */
static int g_capt_hist = 0;
void set_capt_hist(int v) { g_capt_hist = v == 2 ? 2 : (v ? 1 : 0); }
/* g_capth: in SearchTLS */

static inline int16_t* capth_slot(SearchTLS* const g_tls, int color, uint32_t m)
{
    return &g_capth[color][(m >> MV_SHIFT_MOVER) & 7][(m >> 6) & 63]
                   [(m >> MV_SHIFT_VICTIM) & 7];
}

/* per-game-move table policy, shared by cs_search_begin and the helpers */
static void cont_new_move(int keep)
{
    if (keep == 2) return;              /* HIST_KEEP_ALL: every table stays */
    if (g_capt_hist) {
        if (keep) {
            int16_t* e = &g_capth[0][0][0][0];
            for (int i = 0; i < 2 * 8 * 64 * 8; i++) e[i] /= 2;
        } else {
            memset(g_capth, 0, sizeof(g_capth));
        }
    }
    if (g_pawn_hist) {
        if (keep) {
            int16_t* e = &g_phist[0][0];
            for (int i = 0; i < PH_SIZE * CONT_N; i++) e[i] /= 2;
        } else {
            memset(g_phist, 0, sizeof(g_phist));
        }
    }
    if (!g_cont_hist) return;
    if (keep) {
        int16_t* e = &g_cont[0][0];
        for (int i = 0; i < CONT_N * CONT_N; i++) e[i] /= 2;
    } else {
        memset(g_cont, 0, sizeof(g_cont));
    }
    memset(g_ctx, 0, sizeof(g_ctx));
}

/* FI-12: history persistence across game moves (P-17, never tried in the C
 * era). cs_search_begin wipes the quiet-move ordering tables every move, but
 * consecutive positions share most of their quiet structure -- halving
 * instead of wiping starts the ordering warm exactly like the TT does, and
 * the TT-warm family is 2-for-2 (P-14 +23.5, P-44 +8.1). Counter-prior:
 * history refinements keep measuring null (Q-01, FI-04, FI-23). Killers and
 * countermoves stay wiped in this mode (killers are ply-indexed, a shifted
 * root makes them wrong; HIST_KEEP_ALL below keeps countermoves, which are
 * indexed by the previous move, not the ply). 0 = v53 node-exact. */
static int g_hist_keep = 0;
void set_hist_keep(int v) { g_hist_keep = (v == 2) ? 2 : (v ? 1 : 0); }
/* HIST_KEEP_ALL new-game generation: cs_new_game bumps it; each thread wipes
 * its own (__thread) tables once when it sees a new value. Modes 1 and 2 read
 * it, mode 0 wipes every move anyway. Without this a match worker carries
 * one game's tables into the next game (same opening, colours swapped). */
static int g_ng_gen = 0;
/* g_ng_seen: in SearchTLS */
void cs_new_game(void) { __atomic_fetch_add(&g_ng_gen, 1, __ATOMIC_RELAXED); }
static int hist_keep_now(void)
{
    if (!g_hist_keep) return 0;
    int gen = __atomic_load_n(&g_ng_gen, __ATOMIC_RELAXED);
    if (gen != g_ng_seen) { g_ng_seen = gen; return 0; }   /* new game: wipe */
    return g_hist_keep;
}
/* HIST_KEEP_ALL (set_hist_keep(2)), 10.12.2026, PENDING screen (engine
 * survey 4.7): keep EVERY move-ordering table across game moves -- main,
 * continuation, capture and pawn history and the countermove table -- with
 * no halving. Killers stay wiped (ply-indexed, a shifted root makes them
 * wrong). All 22 surveyed engines keep their histories; Simbelmyne gained
 * +6.85 by dropping its aging, +2.96 by keeping countermoves. FI-12's
 * halving of the main table alone read +1.74 +/-15 (null); this differs in
 * keeping all tables, which matters once CONT_HIST is on. The tables are
 * gravity-bounded (hist_update / cont_update), so they cannot overflow. */
/* 0 = plain MVV-LVA baseline (for value-identity verification), 1 = full. */
static int g_order_mode = 1;
void set_order_mode(int m) { g_order_mode = m; }

#define ORD_TT       2000000
#define ORD_CAPTURE  1000000
#define ORD_KILLER0   900000
#define ORD_KILLER1   800000
#define ORD_COUNTER   700000
#define ORD_BADCAP   (-900000)

/* out of line: inlined, the dormant CAPT_HIST read made stager_next resolve
 * g_capth's thread-local address on EVERY call (one per emitted move) */
static __attribute__((noinline)) int capt_order_hist(SearchTLS* const g_tls,
                                                     int color, uint32_t m,
                                                     int victim, int mover)
{
    return ORD_CAPTURE + victim * 1024 + *capth_slot(g_tls, color, m) / 16 - mover;
}
/* the capture ordering score: MVV-LVA, or MVV + capture history when armed */
static inline int capt_order(SearchTLS* const g_tls,
                             int color, uint32_t m, int victim, int mover)
{
    if (!g_capt_hist) return ORD_CAPTURE + victim * 100 - mover;
    return capt_order_hist(g_tls, color, m, victim, mover);
}

/* --- Phase-3 step 2: C-array transposition table ---------------------- *
 * Fixed-size, always-allocated, 24-byte entries; depth-preferred replace;
 * ply-relative mate encoding. Position key is an O(1) mix hash of the board
 * state (the 6 piece bitboards fully define piece placement; occ[WHITE]
 * splits colour; + castling/turn/ep). The full key is stored and checked on
 * probe, so a hash collision is rejected, never trusted. */
#include <stdlib.h>
#define TT_BITS 21              /* default: 2^21 x 24B = 48 MB */
/* FI-10: the table size is runtime-settable (UCI Hash). TT_SIZE/TT_MASK
 * became globals; set_tt_bits reallocates. Default 21 bits = the compiled
 * size the whole ledger was measured at (node-identical when untouched). */
static size_t   g_tt_size = (size_t)1 << TT_BITS;
static uint64_t g_tt_mask = ((uint64_t)1 << TT_BITS) - 1;
#define TT_SIZE g_tt_size
#define TT_MASK g_tt_mask
/* FI-116 (2026-08-28): GROWING TT. g_tt_size/g_tt_mask are now the ACTIVE
 * window; g_tt_alloc is what was actually calloc'd. With growth on, the
 * table starts at TT_GROW_BITS and doubles the active window whenever it
 * passes 75% full, up to the allocated size.
 *
 * WHY: a cold 192 MiB table scatters its few entries over 192 MiB, so every
 * probe is a TLB + LLC miss into cold DRAM. Indexing only the low bits keeps
 * the live set dense (and, since the OS maps pages lazily, keeps the RSS
 * small too) -- measured +11.2-12.3% NPS at 24 MiB vs 192 MiB on the
 * piece-count bench. A STATIC small table gives that back by evicting real
 * work: 24 MiB vs 192 MiB measured NULL over 10,000 games @10+0.1
 * (2026-08-28 campaign). Growing is the asymmetry -- while the table is
 * underfilled a smaller window costs NOTHING, because the entries all still
 * fit; the window only widens once they stop fitting.
 *
 * The window matters most at SHORT TC. The recorded hashfull curve in
 * cengine.py has 192 MiB at 833 permille by ply 8 at 1.4s/move, so at
 * 50+0.20 the ramp is over in ~2 moves; at 10+0.1 (~250k nodes/move) the
 * ramp spans a large part of the game, which is where the NPS is.
 *
 * REJECTED 2026-08-28 at 10+0.1, in the regime that most favoured it.
 * GSPRT[0,4] ACCEPT H0, LLR -2.960 over 6,725 pooled pairs. Tranche 1 ran
 * the full 10,000 games, so that number IS quotable: -2.88 +/- 4.4 Elo,
 * 49.59%, ptnml 239/1159/2270/1110/222, pair ratio 0.95, nElo -4.50.
 *
 * WHAT WAS REJECTED IS THE NO-REHASH VARIANT, which is the cheap half of
 * the original idea and not the whole of it. Growing without copying drops
 * every entry whose key wants the newly-exposed bit, and at 10+0.1 the
 * window widens TWICE mid-game (20 -> 21 at ply 23, -> 22 at ply 31), so it
 * throws away half the live table twice while the game is still being
 * decided. Roughly -3 Elo says the discarded entries were worth more than
 * the cache locality bought. That is the ceiling the tt_maybe_grow comment
 * named, now measured rather than assumed.
 *
 * The version with the COPY -- rehash old -> new in place on each widen --
 * is untested and is a different experiment: it keeps the entries and pays
 * a scattered walk instead. Whether that walk costs less than 3 Elo at
 * 10+0.1 is the open question, and the ~150ms it would add per game over
 * the whole ramp is the number to beat. Default stays OFF. */
#define TT_GROW_BITS 20         /* growth start: 2^20 x 24B = 24 MiB */
static int      g_tt_grow  = 0;                       /* visible switch, OFF */
static size_t   g_tt_alloc = (size_t)1 << TT_BITS;    /* allocated entries */

/* Put the active window back to its starting size. Called wherever the table
 * is wiped (ucinewgame, resize, bench) -- a fresh table is cold again, so the
 * ramp restarts with it. */
static void tt_window_reset(void)
{
    size_t n = g_tt_alloc;
    if (g_tt_grow) {
        size_t start = (size_t)1 << TT_GROW_BITS;
        if (start < n) n = start;
    }
    g_tt_size = n;
    g_tt_mask = (uint64_t)n - 1;
}

/* Child Zobrist key from the move word alone, so the child's TT line can be
 * prefetched BEFORE apply_move instead of after it -- the probe sits at the
 * very top of the child, and apply_move's own work is the only thing that
 * can still overlap the miss. Exact for ordinary moves, captures and
 * promotions; castling-right, new-ep and ep-capture changes are ignored (a
 * prefetch is only a hint), and the call sites re-prefetch c.key in the rare
 * case it differs. Node-identical by construction. Measured +3.2% +/- 1.3%
 * bench search-only NPS (40 concurrent pairs, x86 Linux VM). */
static inline uint64_t key_after_approx(const Board* b, uint32_t m)
{
    int from = m & 63, to = (m >> 6) & 63, promo = (m >> 12) & 7;
    int us = b->turn;
    int mov = (m >> MV_SHIFT_MOVER) & 7, vic = (m >> MV_SHIFT_VICTIM) & 7;
    uint64_t k = b->key ^ Z_TURN ^ Z_PSQ[us][mov][from]
               ^ Z_PSQ[us][promo ? promo : mov][to]
               ^ Z_EP[b->ep + 1] ^ Z_EP[0];
    if (vic) k ^= Z_PSQ[us ^ 1][vic][to];
    return k;
}

void set_tt_grow(int v) { g_tt_grow = v ? 1 : 0; tt_window_reset(); }
/* FI-17/FI-26a (P-45 re-arm, ADOPTED 2026-07-12): prefetch the child's TT
 * line right after apply_move. P-45 measured null because computing the
 * child key ate the gain; FI-01 made c.key free -- re-benched at +4.9% NPS
 * median, 3/3 pairs positive. Node-identical (a prefetch is a hint; raw
 * key is fine, the EP-01 fixup diverges only on rare phantom-ep nodes).
 * Timed Elo measured as part of the FI-26a batch A/B. */
#define TT_PREFETCH(k) do { if (g_tt) { const char* _p = (const char*)&g_tt[(k) & TT_MASK \
        & (g_tt_ways == 2 ? ~(uint64_t)1 : ~(uint64_t)0)];   /* TT_WAYS: pair base */ \
    __builtin_prefetch(_p, 0, 3); __builtin_prefetch(_p + 23, 0, 3); \
    if (g_tt_ways == 2) __builtin_prefetch(_p + 47, 0, 3); } } while (0)
/* FI-113 (2026-08-27): prefetch BOTH cache lines, keep-in-cache hint.
 * 24-byte entries mean 2 of every 8 straddle a 64-byte line, and the old
 * single prefetch with hint 0 (non-temporal) covered only the first line
 * and asked for early eviction of an entry the probe reads ~100ns later.
 * _p+23 touches the entry's last byte, so the second prefetch lands on the
 * next line exactly when the entry straddles and is a same-line no-op
 * otherwise. Node-identical (prefetches are hints; 90/90 positions exact,
 * nps13 pair nodes identical). Measured arm64 M-series: nps13 +1.09%
 * median, 31/39, p=0.000 (40 rounds); a 90-position 3-32-men sweep read
 * +1.6-2.5% median, positive at 27 of 30 piece counts. x86 UNMEASURED
 * (NPS gains do not travel between architectures -- see nps13.py). */
#define TT_EXACT 0
#define TT_LOWER 1
#define TT_UPPER 2
#define MATE_THRESH (CS_INF - 1000)

/* Lockless-SMP entry format (24 bytes): the stored key is XOR-folded with
 * both data words, so a TORN write from a racing thread (Lazy SMP shares
 * this table with no locks) fails the probe's key reconstruction and reads
 * as a miss instead of corrupt data -- the classic Stockfish scheme. In
 * single-thread use the encoding is transparent (same semantics as the
 * plain struct it replaced). */
typedef struct {
    uint64_t key_x;     /* key ^ d1 ^ d2 */
    uint64_t d1;        /* value (low 32, signed) | move15 << 32 */
    uint64_t d2;        /* depth (low 16, signed) | flag << 16 | gen << 32 */
} TTEntry;

#define TT_VALUE(e)  ((int)(int32_t)(uint32_t)((e).d1))
#define TT_MOVE(e)   ((uint32_t)((e).d1 >> 32) & 0x7FFF)   /* bits 47-62: TT_DEADSIG */
#define TT_DEPTH(e)  ((int)(int16_t)(uint16_t)((e).d2))
/* FI-104: the flag word is 16 bits carrying a 2-bit BOUND (0/1/2) plus, from
 * bit 2, the ttPv marker. TT_FLAG MASKS TO THE BOUND -- deliberately, so that
 * every existing `TT_FLAG(e) == TT_LOWER` comparison in the file keeps working
 * with no edit. Packing a bit into a field that ~15 sites compare against
 * constants is otherwise exactly the kind of change where one missed site
 * silently corrupts bound semantics; masking at the single definition makes
 * that class of mistake impossible rather than merely unlikely. */
#define TT_FLAG(e)   ((int)(uint16_t)((e).d2 >> 16) & 3)
#define TT_ISPV(e)   ((int)(((e).d2 >> 18) & 1))
#define TT_GEN(e)    ((int)(uint16_t)((e).d2 >> 32))
/* FI-03: the static eval cached in d2's spare high 16 bits. The eval is
 * deterministic per position (params fixed per process -- FB-04 guards
 * that), so a cached value is EXACT, never approximate: reusing it is
 * node-identical and skips the most expensive per-node call on TT hits.
 * TT_EVAL_NONE marks entries stored without one (in-check nodes, root). */
#define TT_EVAL(e)     ((int)(int16_t)(uint16_t)((e).d2 >> 48))
#define TT_EVAL_NONE   (-32768)

/* FI-115: dead-entry tag for TT replacement (the owner's idea, 2026-08-27).
 * Piece count is IRREVERSIBLE: once the game passes a capture, no position
 * with MORE material can ever recur, so an entry whose stored count exceeds
 * the root's is provably unreachable -- garbage with certainty, not a guess.
 *
 * Measured in a self-play game with a 12 MB table kept across moves: by ply
 * 56-64, 53-72% of the table was provably dead. Crucially, old-generation
 * entries supplied 39-82% of ALL hits, so today's "different generation ->
 * overwrite" rule is clobbering the treasure along with the garbage. The tag
 * separates them: overwrite a DEAD incumbent always, and protect a
 * REACHABLE old one unless the newcomer is deeper.
 *
 * Nothing is ever cleared. A dead entry cannot produce a hit (its position
 * cannot recur), so it only occupies a slot -- this is purely a better
 * victim choice, checked at store time, no sweep. 6 spare bits in d2.
 *
 * CONFIRMED 2026-08-28 at 10+0.1 AND AT 24 MiB, WHICH IS NOT WHAT SHIPS.
 * GSPRT[0,4] ACCEPT H1, LLR +2.957 past +2.944 over 6,160 pooled pairs
 * (deadtag_on vs deadtag_off, same v12 net, only the victim rule differs).
 * No Elo quoted: the test stopped AT a bound, so its magnitude is biased
 * upward by construction.
 *
 * READ THE TABLE SIZE BEFORE READING THE VERDICT. Both arms ran TT_BITS 20
 * = 24 MiB. That was a deliberate screening choice -- a victim rule can only
 * pay where entries are actually being evicted, and the A/B shim says so in
 * as many words: "the tag matters most under replacement pressure, and a
 * 192 MiB table has little". So this is a confirmation in the regime built
 * to maximise the effect, and the design note itself predicts LESS at the
 * shipped size. It does not transfer on its own.
 *
 * WHAT DECIDES SHIPPING is deadtag at the shipped 192 MiB, at 50+0.5
 * (scripts/ab_ltc_deadtag.sh).
 * Not 192 MiB at 10+0.1: the FI-116 ramp measurement showed a 192 MiB table
 * only reaching about a 22-bit working set by ply 40 at 0.15s/move, so it
 * never fills, nothing is evicted, and a null there would mean "no pressure
 * to relieve" rather than "rule does not work". At 1.4s/move the recorded
 * hashfull curve has 192 MiB at 833 permille by ply 8 and saturated from
 * ply 16 -- real eviction, the shipped size, and the TC the ledger is
 * denominated in. Default stays OFF until that run reports. */
static int g_tt_deadtag = 0;                  /* visible switch, default OFF */
void set_tt_deadtag(int v) { g_tt_deadtag = v ? 1 : 0; }
/* g_node_pc: in SearchTLS */            /* piece count at this node */
static int g_root_pc = 32;                    /* piece count at the root */
void cs_set_root_pc(int n) { g_root_pc = n; }
#define TT_PC(e) ((int)(((e).d2 >> 19) & 63))
/* DEADTAG_PC_FIX (bug hunt 07.11.2026, REJECTED 24.11.2026): g_node_pc is set at
 * node entry, but a store that runs after ANY child search (the move loop,
 * null move, ProbCut, the qsearch pre-loop TT move) packs the LAST
 * descendant's count instead: 47,253 of 71,100 negamax stores over the
 * bench (66%). The tag is then at most the true count, so it never kills a
 * live entry but leaves truly dead ones depth-protected, weakening FI-115.
 * On, every such store site recounts the node's own pieces first. Bench is
 * 593,598 either way (one cold generation, the tag never decides there).
 * Timed 50+0.5 SPRT on x86: -7.87 +/- 5.3 Elo, ACCEPT H0 at 6,046 games.
 * FI-115 won with the low tag; the true count evicts too much. Stays 0. */
static int g_tt_pcfix = 0;
void set_tt_pcfix(int v) { g_tt_pcfix = v ? 1 : 0; }
/* TT_DEADSIG (31.12.2026, owner's idea, UNMEASURED, default 0): the FI-115
 * proof with more facts. Men per side, pawns per side and castling rights per
 * side never go up in a game either, so an old entry with more of ANY of them
 * than the root cannot recur. FI-115 only sees the total: a line where White
 * won a pawn and one where Black did have the same count, and only one of them
 * can still happen after the pawn is gone. Replayed over 4 rating games at depth 19, share of
 * the used table proven dead at moves 10-19 / 20-29 / 30-39: 3 / 31 / 60% by
 * the count, 32 / 60 / 84% by the signature.
 * What it can change is narrow: negamax stores take any old entry anyway, so
 * the proof only frees slots for QSEARCH stores (and the TT_WAYS victim).
 * The signature is taken from the storing node's own board at every store, so
 * it is exact, unlike the low FI-115 count that DEADTAG_PC_FIX describes.
 * Needs TT_DEADTAG. Layout: d1 bits 47-62 = men-1 and pawns, 4 bits each,
 * White then Black; d2 bits 25-28 = rights per side, 2 bits each. All-zero
 * bits (an entry stored with the switch off) are never dead.
 * Not in the FIXED list, so a match with the switch on keeps the fast search.
 * Ceiling: pawn advance is irreversible too and is not in the signature. */
static int g_tt_deadsig = 0;
static uint32_t g_root_sig = 0xFFFFF;         /* nothing exceeds it */
static inline uint32_t tt_sig_of(uint64_t pawns, uint64_t occ_w, uint64_t occ_b,
                                 uint64_t castling)
{
#define SIG_MIN(x, m) ((uint32_t)((x) > (m) ? (m) : (x)))
    int mw = __builtin_popcountll(occ_w), mb = __builtin_popcountll(occ_b);
    int pw = __builtin_popcountll(pawns & occ_w), pb = __builtin_popcountll(pawns & occ_b);
    int cw = __builtin_popcountll(castling & occ_w), cb = __builtin_popcountll(castling & occ_b);
    return SIG_MIN(mw > 0 ? mw - 1 : 0, 15) | SIG_MIN(pw, 15) << 4
         | SIG_MIN(mb > 0 ? mb - 1 : 0, 15) << 8 | SIG_MIN(pb, 15) << 12
         | SIG_MIN(cw, 3) << 16 | SIG_MIN(cb, 3) << 18;
#undef SIG_MIN
}
void set_tt_deadsig(int v) { g_tt_deadsig = v ? 1 : 0; }
void cs_set_root_sig(uint64_t pawns, uint64_t occ_w, uint64_t occ_b, uint64_t castling)
{ g_root_sig = tt_sig_of(pawns, occ_w, occ_b, castling); }
#define TT_SIG(e) ((uint32_t)(((e).d1 >> 47) & 0xFFFF) | (uint32_t)(((e).d2 >> 25) & 15) << 16)
static inline int tt_sig_dead(uint32_t s, uint32_t r)      /* any field above the root's? */
{
    return (s & 0xF) > (r & 0xF) || (s & 0xF0) > (r & 0xF0)
        || (s & 0xF00) > (r & 0xF00) || (s & 0xF000) > (r & 0xF000)
        || (s & 0x30000) > (r & 0x30000) || (s & 0xC0000) > (r & 0xC0000);
}
/* Called where TT_PC(e) is known to be set, i.e. TT_DEADTAG is on. */
#define TT_DEAD(e) (TT_PC(e) > g_root_pc \
                    || (g_tt_deadsig && tt_sig_dead(TT_SIG(e), g_root_sig)))
#define SIG_SYNC(bd) do { if (g_tt_deadsig) g_node_sig = \
        tt_sig_of((bd)->pawns, (bd)->occ[1], (bd)->occ[0], (bd)->castling); } while (0)
#define PC_RESYNC(bd) do { if (g_tt_pcfix) g_node_pc = \
        __builtin_popcountll((bd)->occ[0] | (bd)->occ[1]); SIG_SYNC(bd); } while (0)

/* Large randomly-accessed tables on 2 MiB transparent huge pages (Linux).
 * The TT probe pattern is a random walk over the whole table, so with 4 KiB
 * pages nearly every probe and prefetch also misses the TLB and pays a page
 * walk on top of the DRAM miss; 192 MiB is 49,152 small pages against 96
 * huge ones, which fit the second-level TLB outright. Many distros ship THP
 * in `madvise` mode, where a plain malloc/calloc never gets huge pages --
 * hence the explicit hint. Measured on a Linux x86 VM: bench search-only NPS
 * ~+13% for the TT, node-identical (only the backing pages change). macOS
 * has no equivalent and keeps malloc. aligned_alloc memory is released with
 * free(), like malloc's, so every existing free() stays correct.
 * hp_alloc does NOT zero; tt_calloc does. */
#if defined(__linux__)
#include <sys/mman.h>
#endif
static void* hp_alloc(size_t bytes)
{
#if defined(__linux__) && defined(MADV_HUGEPAGE)
    const size_t huge = (size_t)2 << 20;
    if (bytes >= huge) {
        size_t rounded = (bytes + huge - 1) & ~(huge - 1);
        void* p = aligned_alloc(huge, rounded);
        if (p) {
            madvise(p, rounded, MADV_HUGEPAGE);   /* a hint; failure is fine */
            return p;
        }
    }
#endif
    return malloc(bytes);
}

static TTEntry* tt_calloc(size_t n)
{
    size_t bytes = n * sizeof(TTEntry);
    TTEntry* p = (TTEntry*)hp_alloc(bytes);
    if (p) memset(p, 0, bytes);
    return p;
}

static TTEntry* g_tt = NULL;
static int g_tt_ways = 1;   /* TT_WAYS: 1 = direct-mapped (v69), 2 = pairs */
static int g_use_tt = 1;
static int g_gen = 0;       /* step 6: bumped per root search; old-gen entries
                             * are freely replaceable (TT now PERSISTS across
                             * ID iterations and moves; see cs_tt_reset). */
void set_use_tt(int v) { g_use_tt = v; }

void cs_tt_reset(void)
{
    /* FI-116: wipe the whole ALLOCATION, not just the active window -- the
     * window grows into the tail later and must not find last game's entries. */
    if (g_tt) memset(g_tt, 0, g_tt_alloc * sizeof(TTEntry));
    tt_window_reset();
    g_gen = 0;
}

/* FI-10: resize the TT (UCI Hash). Frees + re-callocs; entries are lost by
 * design (a resize is a config event, like ucinewgame). NEVER call during a
 * search (the host guards; csearch has no internal lock for this). */
void set_tt_bits(int bits)
{
    if (bits < 16) bits = 16;
    /* 24B entries: 28 = 6.4 GB, 29 = 12.9 GB, 30 = 25.8 GB. Raised to 30 on
     * 2026-07-30 so a 20 GB Hash request has somewhere to land. NOTE the size
     * math is size_t/uint64_t throughout -- 2^30 * 24 exceeds 2^31, so an int
     * here would overflow and calloc a fraction of the table. */
    if (bits > 30) bits = 30;
    size_t n = (size_t)1 << bits;
    if (n == g_tt_alloc && g_tt) return;
    size_t old_size = g_tt_alloc;            /* FB-26: the comment promised */
    uint64_t old_mask = g_tt_mask;           /* "the OLD size" -- keep it   */
    free(g_tt);
    g_tt = tt_calloc(n);
    if (g_tt == NULL) {                      /* degrade like Q-13: retry at
                                              * the old size next move */
        g_tt_alloc = old_size;
        g_tt_size = old_size;
        g_tt_mask = old_mask;
        return;
    }
    g_tt_alloc = n;
    tt_window_reset();                       /* FI-116: ramp restarts */
    g_gen = 0;
}

/* FI-13a: TT utilization in permille (UCI `hashfull`) -- samples 1000
 * evenly-spaced slots; an all-zero entry image means never written. */
/* FB-12: THE snapshot primitive. `TTEntry e = *t;` on a slot another thread
 * may be writing is a data race, and the danger is not the hardware -- it is
 * that the compiler may legally re-read a field at the point of use instead
 * of reusing the copy, which would validate one version of the entry and
 * consume another, silently defeating the XOR check. Three relaxed atomic
 * loads make the snapshot real. Every reader of a live slot goes through
 * here. */
static inline TTEntry tt_snapshot(const TTEntry* t)
{
    TTEntry e;
    e.key_x = __atomic_load_n(&t->key_x, __ATOMIC_RELAXED);
    e.d1    = __atomic_load_n(&t->d1,    __ATOMIC_RELAXED);
    e.d2    = __atomic_load_n(&t->d2,    __ATOMIC_RELAXED);
    return e;
}

int cs_hashfull(void)
{
    if (g_tt == NULL) return 0;
    int used = 0;
    for (int i = 0; i < 1000; i++) {
        const TTEntry* t = &g_tt[(uint64_t)i * (TT_SIZE - 1) / 999];  /* FB-32:
                                     * spans 0..TT_SIZE-1; the old TT_SIZE/1000
                                     * stride never sampled the table tail */
        TTEntry e = tt_snapshot(t);        /* FB-12 */
        if (e.key_x | e.d1 | e.d2) used++;
    }
    return used;
}

/* FI-116: widen the active window one bit once it passes 75% full.
 * ponytail: this does NOT rehash. An entry whose key wants the newly-exposed
 * high bit stays where it is and becomes unreachable, then gets recycled by
 * the generation scheme like any stale entry. Copying them would mean a
 * scattered walk of the whole table at exactly the moment the engine is busy
 * thinking; the window only ever doubles, so at most half the live entries
 * are dropped per step and occupancy lands at ~37.5% (no runaway growth).
 * Upgrade path if a bench ever shows the dropped entries cost more than the
 * walk: rehash old -> new in place here, high bit first. */
/* The oracle for FI-116: how wide the active window is right now. Without it
 * growth is invisible from outside and can only be inferred from node counts. */
int cs_tt_active_bits(void)
{
    int b = 0;
    for (size_t n = g_tt_size; n > 1; n >>= 1) b++;
    return b;
}

static void tt_maybe_grow(void)
{
    if (!g_tt_grow || g_tt == NULL) return;
    if (g_tt_size >= g_tt_alloc) return;
    if (cs_hashfull() < 750) return;         /* permille */
    g_tt_size <<= 1;
    g_tt_mask = (uint64_t)g_tt_size - 1;
}

/* g_is_helper: in SearchTLS */    /* set at helper-thread entry;
                                         * declared here because FI-96's
                                         * oracle build tests it inside
                                         * tt_store_raw below */

static inline void tt_store_raw(SearchTLS* const g_tls,
                                TTEntry* t, uint64_t key, int value,
                                uint32_t move, int depth, int flag, int ev,
                                int pv)
{
#ifdef FI96_HELPER_MUTE
    /* FI-96 ORCHESTRATION ORACLE -- a differential BUILD, never the shipped
     * engine (hence #ifdef, not a runtime flag: a branch here would sit in
     * the hottest path in the search for a test that runs once).
     *
     * With helpers muted they still search but publish NOTHING, so the shared
     * TT sees only main-thread stores and the 4-thread MAIN search must be a
     * node-for-node replay of the 1-thread one. That is a real, checkable
     * invariant about ORCHESTRATION -- signals, generations, joins -- which
     * TSan cannot see (it finds races, not wrong sequencing). Any divergence
     * means a helper leaked state into the main search by some path other
     * than the TT. */
    if (g_is_helper) return;
#endif
    /* FB-26: the int16 eval pack -- unreachable in legal play, enforced.
     * NEVER touch the TT_EVAL_NONE sentinel (-32768): clamping it to
     * -32767 would turn "no cached eval" into a fake real one. */
    if (ev != TT_EVAL_NONE) {
        if (ev > 32767) ev = 32767;
        else if (ev < -32767) ev = -32767;
    }
    uint64_t d1 = (uint64_t)(uint32_t)value | ((uint64_t)move << 32);
    uint64_t sig = g_tt_deadsig ? g_node_sig : 0;          /* TT_DEADSIG */
    d1 |= (sig & 0xFFFF) << 47;
    uint64_t d2 = (uint64_t)(uint16_t)depth
                | ((uint64_t)(uint16_t)(flag | ((pv & 1) << 2)) << 16)
                | ((uint64_t)(g_node_pc & 63) << 19)   /* FI-115 */
                | ((sig >> 16) << 25)
                | ((uint64_t)(uint16_t)g_gen << 32)
                | ((uint64_t)(uint16_t)(int16_t)ev << 48);   /* FI-03 */
    /* FB-12: relaxed ATOMIC stores. The table is shared by every Lazy-SMP
     * thread with no lock (by design), so these were a plain data race --
     * UB, which licenses the compiler to assume no other thread writes.
     * Relaxed atomics compile to the same str on arm64 and x86-64 (no
     * fence, no cost) and take that licence away. Ordering is deliberately
     * NOT requested: the XOR check below is order-INDEPENDENT -- any mix of
     * words from two different stores fails it unless the mismatched words
     * are bit-identical anyway, so a release/acquire pair would buy nothing
     * the checksum does not already give. */
    __atomic_store_n(&t->d1, d1, __ATOMIC_RELAXED);
    __atomic_store_n(&t->d2, d2, __ATOMIC_RELAXED);
    __atomic_store_n(&t->key_x, key ^ d1 ^ d2, __ATOMIC_RELAXED);
}

/* Snapshot the slot and reconstruct its key; 0 = miss (or torn write). */
static inline int tt_load(const TTEntry* t, uint64_t key, TTEntry* out)
{
    TTEntry e = tt_snapshot(t);
    if ((e.key_x ^ e.d1 ^ e.d2) != key) return 0;
    *out = e;
    return 1;
}

/* TT_WAYS (18.12.2026, NULL 20.12.2026: -0.87 +/- 4.3 at 10+0.1 vs v69;
 * engine survey 4.9): a 2-way
 * bucketed table. The table has always been direct-mapped: one 24-byte
 * slot per index, so two hot positions that share an index evict each other
 * even while the table has room. With 2 ways, a key maps to an aligned PAIR
 * of slots; a probe returns the slot holding the key, and on a miss it
 * returns the pair's weaker slot as the store target: a dead FI-115 entry
 * (more men than the root, can never recur) first, then an entry from an
 * older search, then the shallower one. Every caller keeps its own per-slot
 * replacement rule on the slot it is handed, so only the choice of slot is
 * new. Same memory, same entry format. 17 of 22 surveyed engines bucket
 * (Simbelmyne's smaller entries +16.38). The gain only shows when the table
 * is under pressure, so the screen runs a SMALL table on both sides (24 MiB
 * at 10+0.1, like the FI-115 screen) and the confirm at the shipped size.
 * TT_PREFETCH takes the pair base and adds a third line (a 48-byte pair can
 * span three). Stores re-pick their slot (tt_slot again) when the subtree
 * may have refilled the pair since the probe. The victim score mirrors the
 * callers' replacement rule (depth + the FI-48 exact bonus), and a slot
 * never written goes first.
 * 1 = v69 node-exact (the pair base is never computed). */
void set_tt_ways(int w) { g_tt_ways = (w == 2) ? 2 : 1; }
static inline int tt_exact_bonus(TTEntry cur);     /* defined with FI-48 */
static inline int tt_worth(TTEntry e)
{
    if (!e.key_x && !e.d1 && !e.d2) return -8192;      /* never written */
    int w = TT_DEPTH(e) + tt_exact_bonus(e);           /* the callers' rule */
    if (TT_GEN(e) == (int)(uint16_t)g_gen) w += 1024;   /* this search */
    if (g_tt_deadtag && TT_PC(e) && TT_DEAD(e)) w -= 4096;
    return w;
}
static inline TTEntry* tt_slot(uint64_t key)
{
    if (g_tt_ways != 2) return &g_tt[key & TT_MASK];
    TTEntry* b0 = &g_tt[key & TT_MASK & ~(uint64_t)1];
    TTEntry e0 = tt_snapshot(b0), e1 = tt_snapshot(b0 + 1);
    if ((e0.key_x ^ e0.d1 ^ e0.d2) == key) return b0;
    if ((e1.key_x ^ e1.d1 ^ e1.d2) == key) return b0 + 1;
    return tt_worth(e1) < tt_worth(e0) ? b0 + 1 : b0;   /* miss: the victim */
}

/* EP-01: FIDE-exact ep in the position hash -- CONFIRMED into v40
 * (2026-07-11, +4.31 +/-6.8 @10k, a null KEPT as correctness; the driver
 * pushes EP_FILTER=True, this compiled default stays 0 as the ladder pin).
 * Raw-ep hashing set a key component after EVERY double push; per FIDE
 * (and python-chess's _transposition_key, which the match arbiter's
 * threefold claims use) the ep right is part of the position only if an ep
 * capture is actually LEGAL. A phantom ep therefore split one real
 * position across two keys: repetitions could be MISSED and TT sharing was
 * needlessly split (merging the entries even saves nodes). With the filter
 * on, ep hashes only when some own pawn can legally play the capture --
 * exactly has_legal_en_passant; since FI-01 an O(1) board_key fixup.
 * cs_board_key shares this path, so the driver's game-history keys stay
 * consistent with the search either way. set_ep_filter(0) = tip minus
 * EP-01 (= v39's hashing). */
static int g_ep_filter = 0;
void set_ep_filter(int v) { g_ep_filter = v; }

/* Does the ep right grant at least one LEGAL move? Mirrors gen_legal's ep
 * block exactly (same occupancy guard, same capturer set, same legal()). */
static int ep_grants_move(const Board* b)
{
    if (b->ep < 0 || ((1ULL << b->ep) & (b->occ[0] | b->occ[1]))) return 0;
    int us = b->turn, them = us ^ 1;
    for (uint64_t t = b->pawns & b->occ[us] & PAWN_ATT[them][b->ep];
         t; t &= t - 1)
        if (legal(b, __builtin_ctzll(t), b->ep, 1)) return 1;
    return 0;
}

static inline uint64_t board_key(const Board* b)
{
    /* FI-01: O(1) -- the key lives on the Board (apply_move maintains it).
     * EP-01's FIDE filter is a fixup, not a re-hash: a phantom ep square
     * (no legal ep capture) is XORed back out, so set_ep_filter stays a
     * runtime toggle at zero steady-state cost (ep squares are rare). */
    if (g_ep_filter && b->ep >= 0 && !ep_grants_move(b))
        return b->key ^ Z_EP[b->ep + 1];     /* == swap to Z_EP[0] == 0 */
    return b->key;
}

/* FI-02.4: sc_out != NULL defers the sort -- scores are written there and
 * the caller draws moves lazily via pick_next (identical emission order:
 * strict-> max pick, shift-to-front keeps gen-order ties stable). Most
 * nodes cut on move 1-3 and never pay for sorting the tail. sc_out == NULL
 * keeps the classic sort (root, VERIFY reference). */
/* FI-90: qsearch's losing-capture skip runs at a SEE threshold of exactly 0,
 * where Stockfish runs a NEGATIVE margin. A marginally-losing capture at a
 * horizon node can still be the best move: the SEE chain prices one square and
 * cannot see the follow-up.
 *
 * The population is exactly ONE motif. Enumerating every `mover > victim`
 * single-recapture SEE against SEE_VALUES {0,100,320,330,500,900,20000}:
 *
 *   NxP -220   BxP -230   **BxN -10**   RxP -400  RxN -180  RxB -170
 *   QxP -800   QxN -580   QxB -570      QxR -400
 *
 * (KxX cannot reach the list defended -- legal() filters it.) Defended BxN at
 * -10 is the ONLY capture class in the whole open interval (-100, 0); every
 * other losing capture is at least 170cp under water and deserves the skip.
 *
 * And -10 is not a value-table artifact, which is what the mining pass first
 * claimed: the engine's own Texel fit prices bishop above knight by a LARGER
 * margin than SEE does -- MG_VALUES N 306 / B 322 (gap 16), EG_VALUES N 342 /
 * B 356 (gap 14) -- against SEE's 320/330 (gap 10). A defended BxN really is
 * marginally losing by the engine's own reckoning. The defect is the
 * threshold, not the table.
 *
 * 0 = v55 node-exact. Armed value: 100 (admits BxN-defended, still skips every
 * other losing class, all of which sit at -170 or worse).
 *
 * (The FI-18 interaction this used to warn about is gone: g_see_prune read
 * the same bits-22-23 tag and was deleted in FI-91 wave 2.) */
static int g_qs_see_margin = 0;
void set_qs_see_margin(int v) { g_qs_see_margin = v; }

/* FI-90's engagement dead-gate, and it is deliberately PER-NODE.
 *
 * FI-89 died partly on a bad engagement number: its rate was counted by
 * replaying GAME POSITIONS (0.733% changed answer) and quoted as evidence the
 * change was narrow, but the screen came back at 99.90% engagement because the
 * rule ran at every NODE and fired hardest at shallow plies whose subtrees are
 * the whole search. A per-position rate does not bound a per-node one.
 *
 * So this counts inside a real search: how many capture admissions the SEE
 * gate judges at all, and how many the margin FLIPS from skip to admit
 * (SEE in [-margin, 0)). Build with -DQS_MARGIN_COUNT; not in the shipped .so.
 * Since 21.12.2026 qsearch does not generate captures that delta pruning
 * would drop, so they are not counted: do not compare with older counts. */
#ifdef QS_MARGIN_COUNT
static long g_qsm_seen = 0, g_qsm_flip = 0;
void cs_qsm_stats(long* seen, long* flip) { *seen = g_qsm_seen; *flip = g_qsm_flip; }
void cs_qsm_reset(void) { g_qsm_seen = g_qsm_flip = 0; }
#endif

/* THREAT_HIST (18.12.2026, screen ACCEPT +24.57 +/- 7.5 at 1.75M nodes,
 * CONFIRMED +22.48 +/- 3.9 over 10,000 games at 50+0.5 vs v69, armed by
 * v70; engine survey 4.13): the main (butterfly) history split by threats. A quiet move's value
 * depends on whether its from square is attacked (moving away from a
 * threat) and whether its to square is attacked (stepping into one), so
 * the table gets four planes, [from attacked][to attacked], chosen by the
 * squares the side not to move attacks at the node. Every read and write
 * of the main history goes through hist_ref; armed, g_history is unused
 * and g_thist (64 KB per thread) takes its place, same lifecycle. The map
 * is one attack union per negamax node (g_thr[ply], kept per ply for
 * PRIOR_CM's parent credit); probcut orders captures only and reads plane 0,
 * and so does qsearch, which in check also orders quiet evasions: see
 * THREAT_HIST_QS. Ethereal, Berserk and Stockfish index history this way.
 * 0 = v69 node-exact. */
static int g_threat_hist = 0;
void set_threat_hist(int v) { g_threat_hist = v ? 1 : 0; }
/* THREAT_HIST_QS (21.12.2026, NULL 23.12.2026 vs v70: +1.60 +/- 4.1 over 10,000
 * games at 1.75M nodes, LLR +0.22, null bundle list 2): qsearch in
 * check reads the quiet evasions' history from the plane they belong to.
 * v70 reads "from safe, to safe" for all of them, and that plane is never
 * right there: a king move starts on an attacked square, a block lands on
 * the checker's line. The right plane changes the order at 74% of the
 * in-check nodes with two quiets or more; one attack union per in-check
 * qsearch node (1.2% of nodes). Bench 683,814 -> 735,764, but -1.7% over 60
 * positions at d12. Needs THREAT_HIST. 0 = v70 node-exact. */
static int g_threat_hist_qs = 0;
void set_threat_hist_qs(int v) { g_threat_hist_qs = v ? 1 : 0; }
/* g_thist: in SearchTLS */
/* g_thr: in SearchTLS */
static inline uint64_t opp_threats_occ(const Board* b, uint64_t occ)
{
    int them = b->turn ^ 1;
    uint64_t o = b->occ[them], a = 0;
    uint64_t p = b->pawns & o;
    if (them == WHITE) a = ((p << 7) & ~FILE_H) | ((p << 9) & ~FILE_A);
    else               a = ((p >> 9) & ~FILE_H) | ((p >> 7) & ~FILE_A);
    for (uint64_t t = b->knights & o; t; t &= t - 1)
        a |= KNIGHT_ATT[__builtin_ctzll(t)];
    for (uint64_t t = b->kings & o; t; t &= t - 1)
        a |= KING_ATT[__builtin_ctzll(t)];
#ifdef __AVX2__
    /* All sliders at once, one lane per ray direction (north, east and the two
     * diagonals, then their opposites): no loop over the pieces and no attack
     * tables, which miss the cache here. */
#define SLIDE(SH, m1) do {                                                   \
        const __m256i M = (m1);                                              \
        __m256i g = src, p = _mm256_and_si256(emp, M);                       \
        g = _mm256_or_si256(g, _mm256_and_si256(p, SH(g, s1)));              \
        p = _mm256_and_si256(p, SH(p, s1));                                  \
        g = _mm256_or_si256(g, _mm256_and_si256(p, SH(g, s2)));              \
        p = _mm256_and_si256(p, SH(p, s2));                                  \
        g = _mm256_or_si256(g, _mm256_and_si256(p, SH(g, s4)));              \
        all = _mm256_or_si256(all, _mm256_and_si256(M, SH(g, s1))); } while (0)
    const long long rq = (long long)((b->rooks | b->queens) & o);
    const long long bq = (long long)((b->bishops | b->queens) & o);
    const long long nA = (long long)~FILE_A, nH = (long long)~FILE_H;
    const __m256i src = _mm256_setr_epi64x(rq, rq, bq, bq);
    const __m256i emp = _mm256_set1_epi64x((long long)~occ);
    const __m256i s1 = _mm256_setr_epi64x(8, 1, 9, 7);
    const __m256i s2 = _mm256_add_epi64(s1, s1), s4 = _mm256_add_epi64(s2, s2);
    __m256i all = _mm256_setzero_si256();
    SLIDE(_mm256_sllv_epi64, _mm256_setr_epi64x(-1, nA, nA, nH));
    SLIDE(_mm256_srlv_epi64, _mm256_setr_epi64x(-1, nH, nH, nA));
#undef SLIDE
    __m128i h = _mm_or_si128(_mm256_castsi256_si128(all),
                             _mm256_extracti128_si256(all, 1));
    h = _mm_or_si128(h, _mm_unpackhi_epi64(h, h));
    return a | (uint64_t)_mm_cvtsi128_si64(h);
#else
    for (uint64_t t = (b->bishops | b->queens) & o; t; t &= t - 1)
        a |= bishop_attacks(__builtin_ctzll(t), occ);
    for (uint64_t t = (b->rooks | b->queens) & o; t; t &= t - 1)
        a |= rook_attacks(__builtin_ctzll(t), occ);
    return a;
#endif
}
static inline uint64_t opp_threats(const Board* b)
{
    return opp_threats_occ(b, b->occ[0] | b->occ[1]);
}
static inline int16_t* hist_ref(SearchTLS* const g_tls, int color, int fromto, uint64_t thr)
{
    if (!g_threat_hist) return &g_history[color][fromto];
    int t = (int)((((thr >> (fromto >> 6)) & 1) << 1)
                  | ((thr >> (fromto & 63)) & 1));
    return &g_thist[color][t][fromto];
}
static inline void hist_age(int hk)      /* the per-move wipe / halving */
{
    if (!g_threat_hist) return;
    if (hk == 2) return;
    if (hk) {
        int16_t* e = &g_thist[0][0][0];
        for (int i = 0; i < 2 * 4 * 4096; i++) e[i] /= 2;
    } else {
        memset(g_thist, 0, sizeof(g_thist));
    }
}

/* --- the search's own SEE -------------------------------------------------
 * eval_c.c's see() answers "how much" and scans for x-rays from scratch after
 * every capture. The search mostly asks "at least thr?", and the usual answer
 * is one look at the defending pawns: more than half of these captures die on
 * a pawn. Same swap, same values (SEE_V), same king rule as see():
 * see_ge(b, m, thr) == (see(...) >= thr) and see_val(b, m) == see(...), which
 * testing/test_see_ge.py checks on random positions. */
static const int SEE_V[7] = {0, 100, 320, 330, 500, 900, 20000};

/* the cheapest of `own` leaves `occ`; slider lines through its square open */
static inline __attribute__((always_inline)) int see_take(
        const Board* b, int to, uint64_t own, uint64_t* occ, uint64_t* att)
{
    uint64_t s;
    int pt;
    if      ((s = own & b->pawns))   pt = PT_PAWN;
    else if ((s = own & b->knights)) pt = PT_KNIGHT;
    else if ((s = own & b->bishops)) pt = PT_BISHOP;
    else if ((s = own & b->rooks))   pt = PT_ROOK;
    else if ((s = own & b->queens))  pt = PT_QUEEN;
    else { s = own; pt = PT_KING; }
    *occ ^= s & -s;
    if (pt != PT_KNIGHT && pt != PT_ROOK)
        *att |= bishop_attacks(to, *occ) & (b->bishops | b->queens);
    if (pt >= PT_ROOK)
        *att |= rook_attacks(to, *occ) & (b->rooks | b->queens);
    *att &= *occ;
    return pt;
}
static inline __attribute__((always_inline)) uint64_t see_att(
        const Board* b, int to, uint64_t occ)
{
    return occ & ((KNIGHT_ATT[to] & b->knights) | (KING_ATT[to] & b->kings)
         | (PAWN_ATT[BLACK][to] & b->pawns & b->occ[WHITE])
         | (PAWN_ATT[WHITE][to] & b->pawns & b->occ[BLACK])
         | (bishop_attacks(to, occ) & (b->bishops | b->queens))
         | (rook_attacks(to, occ) & (b->rooks | b->queens)));
}
/* m: a tagged capture (mover, victim and e.p. bits set) */
static int see_ge(const Board* b, uint32_t m, int thr)
{
    int from = m & 63, to = (m >> 6) & 63, side = b->turn;
    int swap = SEE_V[(m >> MV_SHIFT_VICTIM) & 7] - thr;
    if (swap < 0) return 0;                      /* not even for free */
    swap = SEE_V[(m >> MV_SHIFT_MOVER) & 7] - swap;
    if (swap <= 0) return 1;                     /* the mover may be lost */
    uint64_t occ = (b->occ[0] | b->occ[1]) ^ (1ULL << from);
    if (m & MV_BIT_EP) occ ^= 1ULL << (side == WHITE ? to - 8 : to + 8);
    if (swap > SEE_V[PT_PAWN]
            && (PAWN_ATT[side][to] & b->pawns & b->occ[side ^ 1]))
        return 0;                                /* a pawn takes and is ahead */
    uint64_t att = see_att(b, to, occ);
    int res = 1;
    for (;;) {
        side ^= 1;
        uint64_t own = att & b->occ[side];
        if (!own) return res;
        res ^= 1;
        swap = SEE_V[see_take(b, to, own, &occ, &att)] - swap;
        if (swap < res) return res;
    }
}
static int see_val(const Board* b, uint32_t m)
{
    int from = m & 63, to = (m >> 6) & 63, side = b->turn, d = 0;
    int gain[34], v = SEE_V[(m >> MV_SHIFT_MOVER) & 7];
    uint64_t occ = (b->occ[0] | b->occ[1]) ^ (1ULL << from);
    if (m & MV_BIT_EP) occ ^= 1ULL << (side == WHITE ? to - 8 : to + 8);
    uint64_t att = see_att(b, to, occ);
    gain[0] = SEE_V[(m >> MV_SHIFT_VICTIM) & 7];
    for (;;) {
        side ^= 1;
        uint64_t own = att & b->occ[side];
        if (!own) break;
        d++;
        gain[d] = v - gain[d - 1];
        v = SEE_V[see_take(b, to, own, &occ, &att)];
    }
    for (; d > 0; d--)
        if (-gain[d] < gain[d - 1]) gain[d - 1] = -gain[d];
    return gain[0];
}
/* the test's way in: thr = INT_MIN asks for see_val */
int cs_see_probe(uint64_t pawns, uint64_t knights, uint64_t bishops,
                 uint64_t rooks, uint64_t queens, uint64_t kings,
                 uint64_t occ_w, uint64_t occ_b, int turn, int ep,
                 uint32_t m, int thr)
{
    if (!tables_ready) init_tables();
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, 0);
    return thr == INT_MIN ? see_val(&b, m) : see_ge(&b, m, thr);
}

static void order_moves(SearchTLS* const g_tls,
                        const Board* b, uint32_t* mv, int n, int ply,
                        uint32_t counter_key, uint32_t tt_move,
                        int* sc_out, const int16_t* ch1, const int16_t* ch2,
                        const int16_t* ph, const int16_t* ch4,
                        const int16_t* ch6, uint64_t thr, int drop_neg)
{
    int color = b->turn, full = g_order_mode;
    uint32_t k0 = g_killers[ply][0], k1 = g_killers[ply][1];
    int sc_local[256];
    int* sc = sc_out ? sc_out : sc_local;
    for (int i = 0; i < n; i++) {
        uint32_t m = mv[i];
        int from = m & 63, to = (m >> 6) & 63;
        int victim = (m >> MV_SHIFT_VICTIM) & 7;
        int mover  = (m >> MV_SHIFT_MOVER) & 7;
        int s;
        if (full && tt_move && (m & 0x7FFF) == tt_move) {
            s = ORD_TT;                                /* TT move first */
        } else if (victim) {
            s = capt_order(g_tls, color, m, victim, mover);  /* MVV-LVA (+ CAPT_HIST) */
            if (full && mover > victim) {              /* maybe losing -> SEE */
                /* how much it loses matters only where such captures are
                 * searched, not to a caller that drops them (drop_neg), and
                 * a legal king capture is never recaptured. A margin below 0
                 * compares winning values too, so it needs them */
                int sv = g_qs_see_margin < 0 ? see_val(b, m)
                       : mover == PT_KING || see_ge(b, m, 0) ? 0
                       : drop_neg && !g_qs_see_margin ? -1 : see_val(b, m);
                if (sv < 0) s = ORD_BADCAP + sv;   /* FI-90: band keeps the
                                                    * honest sign, so here
                                                    * the margin moves no
                                                    * ordering. The stager
                                                    * (negamax) does go by
                                                    * the margin, so a screen
                                                    * of it measures both */
                /* FI-02.3: tag the verdict into the move word's reserved
                 * bits (22-23: 0 unknown, 1 SEE>=0, 2 SEE<0) -- the sort
                 * carries it, and qsearch's losing-capture skip reads the
                 * tag instead of recomputing the same SEE. Every consumer
                 * of these words masks to 15 bits before comparing/storing. */
#ifdef QS_MARGIN_COUNT
                g_qsm_seen++;
                if (sv < 0 && sv >= -g_qs_see_margin) g_qsm_flip++;
#endif
                mv[i] = (m & ~(3u << 22))
                        | ((sv < -g_qs_see_margin ? 2u : 1u) << 22);   /* FI-90 */
            }
        } else if (!full) {
            s = 0;                                     /* baseline: gen order */
        } else {
            uint32_t key = m & 0x7FFF;
            if      (key == k0)          s = ORD_KILLER0;
            else if (key == k1)          s = ORD_KILLER1;
            else if (key == counter_key) s = ORD_COUNTER;
            else {
                s = *hist_ref(g_tls, color, (from << 6) | to, thr);  /* THREAT_HIST */
                if (ch1 || ch2 || ph || ch4) {   /* CONT_HIST / PAWN_HIST
                                                  * (NULL = off; ch6 is set
                                                  * only with ch4) */
                    int ck = cont_pc(color, m);
                    if (ch1) s += ch1[ck];
                    if (ch2) s += ch2[ck];
                    if (ph)  s += ph[ck];
                    if (ch4) s += ch4[ck];       /* CONT_HIST_46 */
                    if (ch6) s += ch6[ck];
                }
            }
        }
        sc[i] = s;
    }
    if (sc_out) return;             /* FI-02.4: caller picks lazily */
    for (int i = 1; i < n; i++) {   /* stable insertion sort, score desc */
        uint32_t xm = mv[i]; int xs = sc[i], j = i - 1;
        while (j >= 0 && sc[j] < xs) { mv[j+1]=mv[j]; sc[j+1]=sc[j]; j--; }
        mv[j+1] = xm; sc[j+1] = xs;
    }
}

/* FI-02.4: bring the best remaining move to slot i. Strict > picks the
 * FIRST max (gen-order tie rule) and the shift preserves the relative
 * order of everything passed over -- the emitted stream is exactly the
 * stable full sort's. */
static inline uint32_t pick_next(uint32_t* mv, int* sc, int i, int n)
{
    int bi = i;
    for (int j = i + 1; j < n; j++)
        if (sc[j] > sc[bi]) bi = j;
    if (bi != i) {
        uint32_t bm = mv[bi]; int bs = sc[bi];
        memmove(&mv[i + 1], &mv[i], (size_t)(bi - i) * sizeof(uint32_t));
        memmove(&sc[i + 1], &sc[i], (size_t)(bi - i) * sizeof(int));
        mv[i] = bm; sc[i] = bs;
    }
    return mv[i];
}

/* TT_CUT_BONUS (18.12.2026, screen ACCEPT +5.56 +/- 3.7 at 1.75M nodes vs
 * v69 after one extension; CONFIRMED 23.12.2026 with KILLER_CLEAR and the
 * pawn-pair net, +4.45 +/- 3.9 vs v70 over 10,000 games at 50+0.5; engine survey
 * small items; ON in v71): a TT cutoff that fails high on a quiet TT move
 * credits that move's main history with the usual depth^2 bonus (the cutoff bonus,
 * hist_bonus(): HIST_BONUS scales this credit with it), as Stockfish does. The
 * history otherwise only learns from cutoffs found by searching, so a move
 * that keeps cutting through the TT never gains rank as a quiet elsewhere.
 * 0 = v69 node-exact. */
static int g_tt_cut_bonus = 0;
void set_tt_cut_bonus(int v) { g_tt_cut_bonus = v ? 1 : 0; }

/* KILLER_CLEAR (18.12.2026, PROMOTED 22.12.2026 by the cap rule:
 * +3.93 +/- 4.0 over 10,000 games at 1.75M nodes vs v70, LLR +1.56, no accept;
 * CONFIRMED 23.12.2026 in the same bundle as TT_CUT_BONUS; ON in v71;
 * engine survey small items): every negamax node clears the killers of ply+2, its
 * grandchildren (same side to move), on entry, as Stockfish did for years.
 * Killers are ply-indexed, so without this a node inherits the killers a
 * DIFFERENT subtree left at that ply; cleared, the grandchildren start
 * from this subtree's own cutoffs. 0 = v69 node-exact. */
static int g_killer_clear = 0;
void set_killer_clear(int v) { g_killer_clear = v ? 1 : 0; }

/* MALUS_SHRINK (18.12.2026, REJECTED 22.12.2026 vs v70: ACCEPT H0 after 3,636
 * games at 1.75M nodes, -13.10 +/- 6.6, LLR -2.97; engine survey small items): at a quiet cutoff the quiets tried before the cutter get a
 * malus that shrinks with their place in the order, bonus * 8 / (8 + q):
 * full for the first, half at the 9th, a quarter at the 25th. Moves the
 * ordering put first were the confident guesses, so their failure says
 * more than a late move's. Main history and the continuation rows alike;
 * the cutter's bonus is unchanged. 0 = v69 node-exact (flat malus). */
static int g_malus_shrink = 0;
void set_malus_shrink(int v) { g_malus_shrink = v ? 1 : 0; }

/* TT_EVAL_EARLY (18.12.2026, screen ACCEPT +14.68 +/- 6.6 at 10+0.1 vs v69,
 * CONFIRMED in the three-change bundle +24.60 +/- 4.0, 10,000 games at 50+0.5; armed by v70; survey second
 * pass, Hobbes +12.17, JustBot +4.66 / +5.30): a negamax node that missed
 * the TT writes its static eval into the slot as soon as it is computed,
 * as an eval-only entry (bound TT_NOBOUND, depth -1, no move), instead of
 * only at the node's final store. Every early exit in between (reverse
 * futility, null move, probcut, razoring) used to leave no entry, so the
 * next visit paid for the net again. Readers treat TT_NOBOUND as a miss for
 * every bound and depth test; only the FI-03 eval cache reads it. It takes
 * a slot only if that slot is empty, from an older search, dead (FI-115)
 * or depth <= 0, never a searched entry of this search. A lazy (FI-106)
 * value is never written. 0 = v69 node-exact. */
#define TT_NOBOUND 3
static int g_tt_eval_early = 0;
void set_tt_eval_early(int v) { g_tt_eval_early = v ? 1 : 0; }

/* FUT_BEST (18.12.2026, NULL 21.12.2026: -1.46 +/- 4.0 at 1.75M nodes vs
 * v69; survey second pass,
 * JustBot +7.85 / +2.18): when frontier futility prunes quiet moves at a
 * depth-1 node, the node's fail-soft best is raised to the futility value
 * (static eval + margin, below alpha) instead of staying at the best
 * searched score, as Stockfish does. The pruned moves are judged to score
 * at most that much, so the returned upper bound stops understating them.
 * All three prune sites raise: the XFUT pre-make `continue`, the post-make
 * `continue`, and the stager's own XFUT2 drops, which it counts; that raise
 * lands once the count is non-zero, so a node that pruned nothing keeps its
 * searched best. Mate-range values are left alone. 0 = v69 node-exact. */
static int g_fut_best = 0;
void set_fut_best(int v) { g_fut_best = v ? 1 : 0; }

/* Five quiet-move ideas (30.12.2026, PENDING, 10+0.1 on top of the v72
 * package; docs/engine_survey_next.md). Each 0 = node-exact with v71.
 *   LMR_TTCAP    late quiets get one ply more reduction when the TT move is a
 *                capture (Stockfish, Obsidian, Weiss).
 *   LMR_FAILHIGH one ply more when the child ply has had more than two
 *                cutoffs since this node's parent was entered. As in
 *                Stockfish's cutoffCnt that counts the children of earlier
 *                sibling nodes and of the singular search too.
 *   LMR_CHECK    late quiet checks enter LMR too, with one ply less.
 *   CONT_LMR     a reduced quiet that beat alpha and was searched again at
 *                full depth writes the continuation rows: + if it still
 *                holds, - if not (Stockfish, Obsidian).
 *   QUIET_HIST_PRUNE  K > 0: skip a quiet at depth <= 4 when its history plus
 *                both continuation rows is below -K * depth. FI-23 lost with
 *                one depth^2 table under the old eval; the tables are others
 *                now. Needs HIST_BONUS to reach such values. */
static int g_lmr_ttcap = 0;
void set_lmr_ttcap(int v) { g_lmr_ttcap = v ? 1 : 0; }
static int g_lmr_failhigh = 0;
void set_lmr_failhigh(int v) { g_lmr_failhigh = v ? 1 : 0; }
/* g_fh_cnt: in SearchTLS */                       /* cutoffs per ply */
static int g_lmr_check = 0;
void set_lmr_check(int v) { g_lmr_check = v ? 1 : 0; }
static int g_cont_lmr = 0;
void set_cont_lmr(int v) { g_cont_lmr = v ? 1 : 0; }
static int g_quiet_hist_prune = 0;
void set_quiet_hist_prune(int k) { g_quiet_hist_prune = k > 0 ? k : 0; }
#define QHP_DEPTH 4

/* RESEARCH_ADJ (20.12.2026, NULL 21.12.2026: +3.09 +/- 4.1 at 1.75M nodes
 * vs v69, null bundle list 2; engine survey
 * 4.17, JustBot PR 194: +7.29 at 8+0.08, +3.67 at 40+0.4): when a reduced
 * scout beats alpha, its score sets the depth of the re-search. Far above
 * the best score so far (more than 50 cp): one ply deeper. Barely above it
 * (less than 8 cp): one ply shallower, and no zero-window re-search at all
 * when that is the depth the scout already had. The PV re-search uses the
 * same depth. The extra ply needs room under CS_MAXPLY, the rule the
 * singular extension uses. Not at the root. 0 = v69 node-exact. */
#define RESEARCH_DEEPER  50
#define RESEARCH_SHALLOW 8
static int g_research_adj = 0;
void set_research_adj(int v) { g_research_adj = v ? 1 : 0; }

/* MULTICUT_SCORE (20.12.2026, REJECTED 23.12.2026 vs v70: ACCEPT H0 after
 * 5,879 games at 1.75M nodes, -8.22 +/- 5.3, LLR -2.96; engine survey 4.17,
 * Hobbes PR 454: +5.36 STC, +4.62 LTC): the multicut reads the
 * exclusion search's own score. v69 cuts when the singular BOUND reaches
 * beta and returns that bound; this cuts when the SCORE reaches beta (the
 * search is fail-soft, so it can pass a bound below beta) and returns the
 * midpoint of score and beta, as Hobbes does. 0 = v69 node-exact. */
static int g_multicut_score = 0;
void set_multicut_score(int v) { g_multicut_score = v ? 1 : 0; }

/* PROBCUT_STORE (20.12.2026, NULL 23.12.2026 vs v70: +3.40 +/- 4.0 over 10,000
 * games at 1.75M nodes, LLR +1.24, null bundle list 2; engine survey 4.17,
 * JustBot PR 169: +4.32): a ProbCut cut stores what it proved, a
 * LOWER bound at the verified depth (depth - red + 1) with the capture as
 * TT move. v69 returned without a store, so a later visit had neither the
 * move nor the eval. Same replacement rule as negamax's final store.
 * 0 = v69 node-exact. */
static int g_probcut_store = 0;
void set_probcut_store(int v) { g_probcut_store = v ? 1 : 0; }

/* EVAL_SWING_HIST (20.12.2026, REJECTED 23.12.2026 vs v70: ACCEPT H0 after
 * 3,021 games at 1.75M nodes, -49.67 +/- 7.3, LLR -7.55; spec in
 * docs/engine_survey_ports.md section 2, JustBot PR 196: +8.44 at 40+0.4,
 * Hobbes +1.63): the parent's quiet move is judged by how the static eval
 * moved. v = -(our eval + the parent's eval) is what the move gained for
 * its side; v / 2 clamped to [-3, 9] goes into its butterfly entry. The
 * clamp keeps JustBot's ratio of this bonus to a depth-6 cutoff bonus
 * (36 here). Depth below 7, both evals real (not in check, not lazy), not
 * after a null move or a capture. PRIOR_CM credits the same entry from
 * fail-lows and was REJECTED at -5.42, so the prior is mixed. Needs
 * IMPROVING (the eval stack). 0 = v69 node-exact.
 * FLAW, found during the screen: both evals favour their own side to move, so
 * the sum after a neutral move is not 0 but twice the net's offset (65.5 cp
 * for v15) plus twice NNUE_TEMPO (15) = 161. Over the bench the median v was
 * -161 and 98.7% of the updates sat on the -3 clamp, so the screen measured a
 * flat penalty on tried quiets. Adding 161 centres it, but the d11 bench then
 * grows 1.5x to 2.6x (683,814 nodes to 1.05M-1.79M over five clamp and scale
 * settings), so the corrected form was not screened. The cutoff bonus is only
 * depth^2, so a small bonus on every visit outweighs it. Retry only after a
 * larger history bonus. */
#define EVH_DEPTH 7
#define EVH_MIN   (-3)
#define EVH_MAX   9
static int g_eval_swing_hist = 0;
void set_eval_swing_hist(int v) { g_eval_swing_hist = v ? 1 : 0; }

/* ALPHA_RAISE (22.12.2026, NULL the same day: +0.90 +/- 4.0 over 10,000 games
 * at 1.75M nodes vs v70, LLR -0.16, null bundle list 2; v70 audit I-02):
 * once a move raises alpha at a PV node (depth 3 to 11), the moves after it
 * are searched one ply shallower, because a second raise in the same node is
 * rare. Each further raise takes another ply. negamax only, not the root.
 * The TT entry carries the lower depth and may still replace the entry the
 * null-window scout left at the full depth: without that the depth rule
 * dropped the exact result and kept the scout's bound. 0 = v70 node-exact. */
static int g_alpha_raise = 0;
void set_alpha_raise(int v) { g_alpha_raise = v ? 1 : 0; }

/* HIST_BONUS (25.12.2026, screen passed 30.12.2026: +23.35 +/- 6.6 over 3,010
 * games at 1.75M nodes vs v71, stopped early; ON in v72; v70 audit I-08): the bonus of a quiet cutoff is min(170 * depth, 1500) instead of depth^2, for the
 * main history (all four THREAT_HIST planes), both continuation rows, the
 * CONT_HIST_46 rows and the pawn history, bonus and malus alike.
 * Why: the update is h += bonus - h * |bonus| / 16384, and with depth^2 the
 * decay term is an integer division that is zero for most updates (the audit
 * counted 19.0% non-zero over 1,105,002 updates at depth 14). The tables are
 * then close to a plain sum and an old success weighs as much as a fresh one.
 * Five engines read give 113 to 714 at depth 3, against 9 here; this is
 * Obsidian's size (min(175d + 15, 1409)). Weiss gained +23.19 +/- 10.49 at
 * 8+0.08 and +14.72 +/- 8.05 at 40+0.4 when it left depth^2, and its depth^2
 * was already scaled by 32.
 * What else moves with it, so that the screen changes the bonus and as
 * little else as can be (hist_bonus() is the one place that knows the size):
 *   LMR_CHIST    divisor HIST_BONUS_CHIST_DIV instead of 256, default 4096.
 *                It is a cengine.py class attribute handed to set_hist_bonus,
 *                so a tune needs no rebuild. The sum it divides grows with
 *                the bonus; at 256 nearly every quiet would sit on the +-2
 *                clamp. Counted over the bench positions at depth 13
 *                (25.12.2026, a counting build of this file with the same
 *                node counts): the share of reduced quiets that the term
 *                moves, with mean R.
 *                               depth^2, 256  3072         4096         6144         8192
 *                  v70          21.4%  2.13   40.1% 2.26   23.5% 2.23   12.0% 2.21   5.5% 2.25
 *                  v71 toggles   7.7%  1.99   14.1% 2.08    9.0% 2.07    3.7% 2.05   2.1% 2.08
 *                4096 is the closest to today's share on both bases. The mix
 *                is not the same: more quiets are reduced one ply more and
 *                fewer two plies less, so mean R is 0.08 to 0.10 higher (v70,
 *                adj -2/-1/0/+1/+2 with R -= adj: 2.6/13.4/78.6/1.9/3.5%
 *                before, 2.1/18.5/76.5/1.8/1.1% at 4096). The first build
 *                used 6144, the audit's value. That moves about half as many
 *                quiets as the old rule on both bases, so the arm would have
 *                tested a larger bonus and a weaker LMR_CHIST term at once,
 *                and LMR_CHIST is a confirmed default. These are counts, not
 *                Elo results. Node counts cannot pick the divisor (1.62M to
 *                1.79M for 3072 to 8192 on the v71 toggles, no trend). A
 *                value outside 256..32768 keeps 4096 here; cengine.py raises
 *                on it first.
 *   TT_CUT_BONUS credits hist_bonus(depth), no longer depth^2. Its rule is
 *                "a TT cutoff is worth one searched cutoff at that depth".
 *                Left at depth^2 it would be 1/170 of a cutoff at depth 1,
 *                1/57 at depth 3, 1/28 at depth 6 and 1/15 at depth 10:
 *                switched off in all but name, and the screen would measure
 *                v71 without it. Counted on the v71 toggles (bench positions,
 *                depth 13): TT cutoffs give 24.0% of the cutter credit that
 *                the main history gets with depth^2, 23.6% with this toggle
 *                and the scaled credit, 0.6% if the credit stayed depth^2.
 *   THREAT_HIST  nothing to scale. It has no bonus and no constant of its
 *                own: every write lands in a plane through hist_update with
 *                the caller's bonus, so the planes grow with the bonus as the
 *                continuation rows do, and their share of the ordering sum
 *                and of the LMR sum stays what it was per update.
 *   PRIOR_CM     (off) hist_bonus(depth): its rule is the cutter's own bonus.
 *   QUIET_MALUS_ALL (off) hist_bonus(depth): the same malus as a quiet cut.
 * Not moved, on purpose:
 *   CAPT_HIST    (off) mode 1 keeps depth^2: its own table with its own scale
 *                (h / 16 against 1024 per victim class). Mode 2 takes
 *                hist_bonus(depth).
 *   EVAL_SWING_HIST (REJECTED, off) keeps its clamp of [-3, 9], which was
 *                sized against depth^2 at depth 6 (36). A retry under this
 *                toggle must re-size it (x28: 1020 / 36).
 *   LMR_HIST     (off, and unread while LMR_CHIST is on) keeps its divisor.
 * Range: |bonus| <= HIST_BONUS_CAP (8000 at most) and the cap of 16384 is unchanged, so the int16
 * rows stay in range.
 * Bench (depth 11): 683,814 -> 692,140. On top of the v71 toggles
 * (TT_CUT_BONUS, KILLER_CLEAR, LMP_DEEP): 726,943 -> 552,642, and
 * 1,836,192 -> 1,723,043 at depth 13. (At 6144: 609,438, 597,144 and
 * 1,617,347.)
 * Base: the v71 defaults, which have TT_CUT_BONUS on, so the scaled TT credit
 * is part of the screen.
 * Off = node-exact with the code before it. */
static int g_hist_bonus = 0;
static int g_histb_lmr_div = 4096;       /* HIST_BONUS_CHIST_DIV */
void set_hist_bonus(int v, int chist_div)
{
    g_hist_bonus = v ? 1 : 0;
    g_histb_lmr_div = (chist_div >= 256 && chist_div <= 32768) ? chist_div
                                                               : 4096;
}
static inline int hist_bonus(int depth)
{
    if (!g_hist_bonus) return depth * depth;
    int v = g_tn[TN_HIST_BONUS_SLOPE] * depth, cap = g_tn[TN_HIST_BONUS_CAP];
    return v > cap ? cap : v;
}

/* gravity update toward +-HIST_MAX (same shape as the Python history tables) */
static inline void hist_update(SearchTLS* const g_tls,
                               int color, int fromto, int bonus, uint64_t thr)
{
    int16_t *h = hist_ref(g_tls, color, fromto, thr);
    /* The gravity formula stays bounded only while |bonus| <= HIST_MAX. The
     * callers pass hist_bonus(depth). With HIST_BONUS off that is
     * depth*depth, which crosses HIST_MAX at depth 128 and makes
     * (*h) * ab signed-overflow UB from depth ~216 -- reachable with
     * `go depth 245` or near-free iterations at a high halfmove clock.
     * Clamped HERE so every caller is covered; below depth 128 it never
     * fires, so search is unchanged. With HIST_BONUS on the bonus is at most
     * HIST_BONUS_CAP (8000 at most) and the clamp never fires. */
    if (bonus > HIST_MAX) bonus = HIST_MAX;
    else if (bonus < -HIST_MAX) bonus = -HIST_MAX;
    int ab = bonus < 0 ? -bonus : bonus;
    *h += bonus - (*h) * ab / HIST_MAX;
}

/* --- P-23: staged move ordering ---------------------------------------- *
 * v35 generates + scores + sorts EVERY move at EVERY negamax node, but most
 * nodes cut off after the first move or two -- the rest of the generation,
 * SEE calls and sorting were pure waste. Staged emission produces the SAME
 * stream as order_moves' stable sort UNDER IDENTICAL STATE (class bands
 * never interleave: TT 2M > captures ~1M > killers 900k/800k > counter
 * 700k > quiet history |h|<=16384 > bad captures < -900k; ties break by
 * generation order, which each stage preserves -- proven by VERIFY mode
 * over ~1M nodes), but generates each class only when the search actually
 * reaches it: a TT-move cutoff never generates anything at all.
 * DELIBERATE TREE CHANGE vs v35: quiets are scored when their stage runs,
 * AFTER earlier subtrees mutated global history -- later stages see
 * FRESHER history than v35's node-entry snapshot, so live trees diverge
 * (often smaller). P-23 is therefore a search-behavior feature judged by
 * A/B, not a pure-speed change.
 * CONFIRMED into v36 (2026-07-10): +24.67 +/-6.8 over 10k @45+0.1 vs
 * Old Engine/35 (53.55%, pair ratio 1.39, norm +47.51) -- the second-
 * biggest single feature of the C era after P-14.
 * TT/killer/counter moves are validated by move_from_key (acceptance ==
 * gen_legal membership); killers/counter must reconstruct as QUIET, since
 * a capture with the same key was already emitted (and scored) as a
 * capture, exactly like v35's victim-first scoring.
 * set_staged: 0 = v35 monolithic path, 1 = staged (default),
 * 2 = VERIFY mode -- searches with the v35 path but builds the staged
 * stream at every eligible node and aborts on the first mismatch (the
 * strongest oracle: stream equality implies node identity). Staged engages
 * only at !in_chk, full-ordering, P-43-off nodes; others use v35's path. */
static int g_staged = 1;
void set_staged(int v) { g_staged = v; }

/* XFUT: squares from which a piece of the side to move checks the enemy
 * king directly (chk[PT]), and our pieces that might uncover a slider (dc,
 * conservative superset). A quiet non-king move with from not in dc gives
 * check iff to is in chk[mover].
 *
 * Speed audit 21.11.2026, node-identical (bench 593,598, d13 2,146,972,
 * 120 fen.txt positions at d10 same nodes and moves): 28% of negamax makes
 * on the bench were made only to be dropped by frontier futility. XFUT
 * proves "no check" without the make; XFUT2 drops those quiets before the
 * stager scores and sorts them; XTOPK sorted only the quiets LMP can
 * still reach (qt_pick replaced it: no sort at all). Together -5.78% instructions at d13, cycles -2 to -2.6% on a
 * loaded Mac (arm64); nps13 on an idle box and x86 are unmeasured. */
typedef struct { uint64_t chk[8]; uint64_t dc; int ok; } CheckInfo;
static void check_info(const Board* b, CheckInfo* ci)
{
    int us = b->turn, them = us ^ 1;
    uint64_t kbb = b->kings & b->occ[them];
    ci->ok = 0;
    if (!kbb) return;
    int eks = __builtin_ctzll(kbb);
    uint64_t occ = b->occ[0] | b->occ[1], mine = b->occ[us];
    uint64_t ra = rook_attacks(eks, occ), ba = bishop_attacks(eks, occ);
    ci->chk[0] = 0; ci->chk[7] = 0;
    ci->chk[PT_PAWN] = PAWN_ATT[them][eks];
    ci->chk[PT_KNIGHT] = KNIGHT_ATT[eks];
    ci->chk[PT_BISHOP] = ba; ci->chk[PT_ROOK] = ra; ci->chk[PT_QUEEN] = ra | ba;
    ci->chk[PT_KING] = 0;
    uint64_t dc = 0;
    uint64_t rq = (b->rooks | b->queens) & mine, bq = (b->bishops | b->queens) & mine;
    uint64_t rb = ra & mine, bb = ba & mine;
    if (rb && rq && (rook_attacks(eks, occ ^ rb) & ~ra & rq)) dc |= rb;
    if (bb && bq && (bishop_attacks(eks, occ ^ bb) & ~ba & bq)) dc |= bb;
    ci->dc = dc;
    ci->ok = 1;
}

/* LMP_CHECK (REJECTED 23.12.2026 vs v70: ACCEPT H0 after 7,997 games at 1.75M
 * nodes, -5.69 +/- 4.6, LLR -2.953; engine survey port 3, JustBot PR 60:
 * +2.18): late move pruning spares a quiet move that checks the
 * king directly. The test is JustBot's: the piece lands on a square from which
 * its type attacks the king, so discovered checks are still pruned. Wider than
 * JustBot, whose picker emits no quiet at all after the first pruned one: here
 * every late direct check is searched, and at full depth, since LMR spares
 * checks. Off = v70 node-exact. */
static int g_lmp_check = 0;
void set_lmp_check(int v) { g_lmp_check = v ? 1 : 0; }
static inline int direct_check(const CheckInfo* ci, uint32_t m)
{
    return ci->ok && ((ci->chk[(m >> MV_SHIFT_MOVER) & 7] >> ((m >> 6) & 63)) & 1);
}

typedef struct {
    const Board* b;
    int ply;
    int fut;                            /* XFUT2: drop provably non-checking quiets */
    int futdrop;                        /* FUT_BEST: quiets XFUT2 actually dropped */
    uint32_t counter_key, tt_key;
    LegalCtx lc;                        /* pins, built once at stage 1 */
    int stage;                          /* 0 tt, 1 caps, 2 k0, 3 k1, 4 cnt,
                                         * 5 quiets, 6 badcaps, 7 done */
    uint32_t k0, k1;                    /* killer keys snapshot */
    const int16_t* hist;                /* THREAT_HIST: g_thist[stm] (4 planes)
                                         * else g_history[stm]; read live at
                                         * quiet-scoring time as before --
                                         * only the TLS lookup moves to init */
    const int16_t* ch1;                 /* CONT_HIST rows (NULL = none) */
    const int16_t* ch2;
    const int16_t* ph;                  /* PAWN_HIST row (NULL = off) */
    const int16_t* ch4;                 /* CONT_HIST_46 rows (NULL = none) */
    uint64_t thr;                       /* THREAT_HIST: the node's map */
    const int16_t* ch6;
    uint32_t cap[192]; int csc[192]; int ncap, icap;   /* B-07: adversarial
    * gen_captures ceiling computes to ~128 exactly; 192 = headroom */
    uint32_t bad[192]; int bsc[192]; int nbad, ibad;
    uint32_t qt[256];  int qsc[256]; int nqt, iqt;    /* qsc: qt_pick's keys */
    int qn;                             /* keys to scan, padded to eights */
    uint32_t qnext;                     /* picked ahead for the prefetch */
    int sat, skipped, qpromo;
    int lmpchk;                         /* LMP_CHECK: qt[] holds checks only */
} Stager;

static void stager_init(SearchTLS* const g_tls, Stager* st, const Board* b, int ply,
                        uint32_t counter_key, uint32_t tt_move,
                        const int16_t* ch1, const int16_t* ch2,
                        const int16_t* ph, const int16_t* ch4,
                        const int16_t* ch6, uint64_t thr)
{
    st->b = b; st->ply = ply; st->thr = thr;
    st->ch1 = ch1; st->ch2 = ch2; st->ph = ph;
    st->ch4 = ch4; st->ch6 = ch6;
    st->counter_key = counter_key;
    st->tt_key = tt_move & 0x7FFF;
    st->stage = 0;
    st->k0 = g_killers[ply][0]; st->k1 = g_killers[ply][1];
    if (g_threat_hist) st->hist = g_thist[b->turn][0];
    else { st->hist = g_history[b->turn]; st->thr = 0; }   /* plane 0 only */
    st->ncap = st->icap = st->nbad = st->ibad = st->nqt = st->iqt = 0; st->fut = 0; st->futdrop = 0;
    st->sat = st->skipped = st->qpromo = 0; st->qn = 0; st->qnext = 0;
    st->lmpchk = 0;
}

/* Quiets are not sorted: most lists are left after a few moves. Each pick
 * takes the largest key, score * 256 + (255 - index), so equal scores leave
 * in generation order, exactly as the stable sort emitted them. |score| is at
 * most 16384 per table and six tables, which fits. The maximum of an int
 * array is a loop every compiler turns into SIMD. Replaces a full insertion
 * sort and its top-K shortcut: +3.5% (clang) and +4% (gcc) search speed. */
#define QKEY(s, i) ((s) * 256 + 255 - (i))
#define QKEY_GONE  INT_MIN
static inline uint32_t qt_pick(Stager* st)
{
    int best = QKEY_GONE;
    const int n = st->qn;
    const int* k = st->qsc;
    for (int i = 0; i < n; i++) best = k[i] > best ? k[i] : best;
    int i = 255 - (best & 255);
    st->qsc[i] = QKEY_GONE;
    return st->qt[i];
}

/* stable insertion sort of (mv, sc) pairs, score desc -- same comparator
 * and tie behavior as order_moves' sort, applied per class. */
static void stager_sort(uint32_t* mv, int* sc, int n)
{
    for (int i = 1; i < n; i++) {
        uint32_t xm = mv[i]; int xs = sc[i], j = i - 1;
        while (j >= 0 && sc[j] < xs) { mv[j+1]=mv[j]; sc[j+1]=sc[j]; j--; }
        mv[j+1] = xm; sc[j+1] = xs;
    }
}

/* The move stager_next will most likely return after this one, 0 = not known
 * yet. The search prefetches its child's table line while it searches the
 * current child: the prefetch before the make comes ~100 cycles ahead of a
 * probe that waits for memory, and that wait was the largest single item of
 * the profile (28% of negamax). A wrong guess costs one line, never a node.
 * Measured and left out: a second move ahead (-1.0% +/- 0.3), the killers
 * (-0.7% +/- 0.3), the TT move and the null child right after the probe (0). */
static inline uint32_t stager_peek(Stager* st)
{
    switch (st->stage) {
    case 1:  return st->icap < st->ncap ? st->cap[st->icap] : 0;
    case 5:  if (!st->qnext && st->iqt < st->nqt) st->qnext = qt_pick(st);
             return st->qnext;
    case 6:  return st->ibad < st->nbad ? st->bad[st->ibad] : 0;
    default: return 0;
    }
}

static uint32_t stager_next(SearchTLS* const g_tls, Stager* st)
{
    const Board* b = st->b;
    int color = b->turn;
    for (;;) {
        switch (st->stage) {
        case 0: {                                    /* TT move */
            st->stage = 1;
            uint32_t mv = move_from_key(b, st->tt_key);
            if (mv) return mv;
            break;
        }
        case 1: {                                    /* good captures */
            if (st->icap == 0 && st->ncap == 0) {    /* lazy generation */
                uint32_t raw[192];                   /* B-07 headroom */
                st->lc = legal_ctx_k(b, 1);          /* shared with stage 5 */
                if (g_threat_hist) {                 /* the node's own map */
                    st->lc.kno = st->thr; st->lc.kno_set = 1;
                }
                int n = gen_captures(b, raw, &st->lc);
                for (int i = 0; i < n; i++) {
                    uint32_t m = raw[i];
                    if ((m & 0x7FFF) == st->tt_key) continue;  /* emitted */
                    int victim = (m >> MV_SHIFT_VICTIM) & 7;
                    int mover  = (m >> MV_SHIFT_MOVER) & 7;
                    int s = capt_order(g_tls, color, m, victim, mover);
                    if (mover > victim                        /* maybe losing */
                            && (mover != PT_KING || g_qs_see_margin < 0)
                            && !see_ge(b, m, -g_qs_see_margin)) {    /* FI-90 */
                        st->bad[st->nbad++] = m;     /* scored in stage 6 */
                        continue;
                    }
                    st->cap[st->ncap] = m;
                    st->csc[st->ncap++] = s;
                }
                stager_sort(st->cap, st->csc, st->ncap);
            }
            if (st->icap < st->ncap) return st->cap[st->icap++];
            st->stage = 2;
            break;
        }
        case 2: {                                    /* killer 0 */
            st->stage = 3;
            uint32_t k = st->k0;
            if (k && k != st->tt_key) {
                uint32_t mv = move_from_key(b, k);
                if (mv && !((mv >> MV_SHIFT_VICTIM) & 7)) return mv;
            }
            break;
        }
        case 3: {                                    /* killer 1 */
            st->stage = 4;
            uint32_t k = st->k1;
            if (k && k != st->tt_key && k != st->k0) {
                uint32_t mv = move_from_key(b, k);
                if (mv && !((mv >> MV_SHIFT_VICTIM) & 7)) return mv;
            }
            break;
        }
        case 4: {                                    /* counter move */
            st->stage = 5;
            uint32_t k = st->counter_key;
            if (k && k != st->tt_key && k != st->k0 && k != st->k1) {
                uint32_t mv = move_from_key(b, k);
                if (mv && !((mv >> MV_SHIFT_VICTIM) & 7)) return mv;
            }
            break;
        }
        case 5: {                                    /* quiets by history */
            if (st->iqt == 0 && st->nqt == 0) {      /* lazy generation */
                uint32_t raw[256];
                int n = gen_quiets(b, raw, &st->lc);
                CheckInfo ci; ci.ok = 0;
                if (st->fut) check_info(b, &ci);
                /* locals: the qt/qsc stores below may alias every int and
                 * uint32_t field of *st, so reading them through st reloads
                 * ten fields per move */
                static const int16_t zrow[CONT_N];    /* a NULL row reads 0 */
                const uint32_t k_tt = st->tt_key, k0 = st->k0, k1 = st->k1;
                const uint32_t k_cm = st->counter_key;
                const int16_t* const H = st->hist;
                const uint64_t thr = st->thr;
                const int16_t* const c1 = st->ch1 ? st->ch1 : zrow;
                const int16_t* const c2 = st->ch2 ? st->ch2 : zrow;
                const int16_t* const ph = st->ph;
                const int16_t* const c4 = st->ch4;
                const int16_t* const c6 = st->ch6;
                const int rare = ph || c4;            /* PAWN_HIST / _46 */
                const int pc0 = color * 6 - 1;
                uint32_t promo = 0;
                int nq = 0;
                for (int i = 0; i < n; i++) {
                    uint32_t m = raw[i];
                    uint32_t key = m & 0x7FFF;
                    if (ci.ok && !((m >> 12) & 7)
                            && ((m >> MV_SHIFT_MOVER) & 7) != PT_KING
                            && !(ci.dc & (1ULL << (m & 63)))
                            && !(ci.chk[(m >> MV_SHIFT_MOVER) & 7] & (1ULL << ((m >> 6) & 63)))) {
                        st->futdrop++;               /* FUT_BEST */
                        continue;                    /* XFUT2 */
                    }
                    if (key == k_tt || key == k0 || key == k1 || key == k_cm)
                        continue;                    /* already emitted */
                    int from = m & 63, to = (m >> 6) & 63;
                    /* THREAT_HIST: hist_ref's plane (thr = 0 -> plane 0) */
                    int pl = (int)((((thr >> from) & 1) << 1) | ((thr >> to) & 1));
                    int ck = ((pc0 + (int)((m >> MV_SHIFT_MOVER) & 7)) << 6) | to;
                    int s = H[(pl << 12) | (from << 6) | to] + c1[ck] + c2[ck];
                    if (rare) {                      /* same sum as order_moves */
                        if (ph) s += ph[ck];
                        if (c4) s += c4[ck];
                        if (c6) s += c6[ck];
                    }
                    promo |= m;
                    st->qt[nq] = m;
                    st->qsc[nq] = QKEY(s, nq);
                    nq++;
                }
                st->nqt = nq;
                for (; nq & 7; nq++) st->qsc[nq] = QKEY_GONE;
                st->qn = nq;
                st->qpromo = (int)((promo >> 12) & 7);
            }
            if (st->sat && !st->qpromo && g_lmp_check) {
                if (!st->lmpchk) {           /* keep the direct checks only */
                    CheckInfo ci; check_info(b, &ci);
                    int drop = 0;
                    if (st->qnext && !direct_check(&ci, st->qnext)) {
                        st->qnext = 0; drop++;
                    }
                    for (int i = 0; i < st->qn; i++)
                        if (st->qsc[i] != QKEY_GONE && !direct_check(&ci, st->qt[i])) {
                            st->qsc[i] = QKEY_GONE; drop++;
                        }
                    st->skipped = drop;
                    st->nqt -= drop;
                    st->lmpchk = 1;
                }
            } else if (st->sat && !st->qpromo) {
                                             /* every remaining quiet would be
                                              * LMP-skipped: count, don't emit */
                st->skipped = st->nqt - st->iqt;
                st->iqt = st->nqt;
            }
            if (st->iqt < st->nqt) {
                uint32_t m = st->qnext ? st->qnext : qt_pick(st);
                st->qnext = 0; st->iqt++;
                return m;
            }
            st->stage = 6;
            break;
        }
        case 6: {                                    /* bad captures */
            if (st->ibad == 0 && st->nbad > 1) {
                for (int i = 0; i < st->nbad; i++)
                    st->bsc[i] = see_val(b, st->bad[i]);
                stager_sort(st->bad, st->bsc, st->nbad);
            }
            if (st->ibad < st->nbad) return st->bad[st->ibad++];
            st->stage = 7;
            break;
        }
        default:
            return 0;
        }
    }
}

/* --- Phase-3 step 6: root-driver support -------------------------------- *
 * Time abort, game-history repetition, 50-move clock, insufficient material
 * and contempt draws -- everything the search needs from ROOT/GAME state,
 * fed per move by the Python driver (cengine.py) via cs_search_begin. */
#include <time.h>

static inline uint64_t now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static uint64_t g_deadline = 0;         /* absolute ns; 0 = no time limit */
/* FB-12: plain ints accessed through relaxed atomics, NOT volatile. volatile
 * stops the compiler caching the value but promises nothing about atomicity,
 * so concurrent access was still formally a race; relaxed atomics are the
 * real contract and cost nothing (a bare ldr/str on both targets). Relaxed
 * is right here: these are one-way flags whose only requirement is that the
 * value eventually becomes visible, never that it orders other memory. */
static int g_abort = 0;                 /* deadline / cs_stop: unwinds ALL threads */
static int g_hstop = 0;                 /* main root finished: helpers unwind */
#define ABORT_GET()     __atomic_load_n(&g_abort, __ATOMIC_RELAXED)
#define ABORT_SET(v)    __atomic_store_n(&g_abort, (v), __ATOMIC_RELAXED)
#define HSTOP_GET()     __atomic_load_n(&g_hstop, __ATOMIC_RELAXED)
#define HSTOP_SET(v)    __atomic_store_n(&g_hstop, (v), __ATOMIC_RELAXED)

/* True while THIS thread must abandon its search: global abort (deadline /
 * cs_stop), or a Lazy-SMP helper whose main iteration finished. While
 * unwinding, every child value is garbage -- callers must discard it AND
 * must not store into the shared TT (a stopped helper that kept accepting
 * its children's 0s used to flood the TT with garbage entries at real
 * depths, poisoning every later search: 4-thread play missed forced mates
 * that 1-thread found instantly). */
#define CS_UNWINDING() (ABORT_GET() || (g_is_helper && HSTOP_GET()))

/* Node-entry poll (negamax + qsearch): every 4096 nodes check the clock.
 * At ~2.5M nps that is ~1.6 ms granularity -- finer than v30's poll.
 * Helpers additionally unwind when the main thread's iteration is done. */
/* FB-09: optional node budget (UCI `go nodes N`; 0 = unlimited). Checked in
 * the same rate-limited slot as the deadline; main thread only (helpers ride
 * g_hstop). Node-identical when 0. */
static uint64_t g_node_limit = 0;
void set_node_limit(uint64_t n) { g_node_limit = n; }

#define CS_TIME_CHECK() do { \
        if ((g_nodes & 4095) == 0) { \
            if (g_deadline && now_ns() >= g_deadline) ABORT_SET(1); \
            if (g_node_limit && !g_is_helper && g_nodes >= g_node_limit) \
                ABORT_SET(1); \
        } \
        if (CS_UNWINDING()) return 0; \
    } while (0)

/* Host-requested abort (UCI `stop`): same unwind path as the deadline. */
void cs_stop(void) { ABORT_SET(1); }

/* FI-13a: selective depth -- deepest ply touched since cs_search_begin
 * (main thread; extensions + qsearch included). For UCI `seldepth`. */
/* g_seldepth: in SearchTLS */
int cs_seldepth(void) { return g_seldepth; }

static uint64_t g_helper_nodes = 0;     /* Lazy-SMP helper node aggregate
                                         * (atomic adds on helper exit) */

/* Repetition state. g_path[ply] holds the board key of every negamax node on
 * the current line (g_path[0] = root); g_hist holds keys of game positions
 * BEFORE the root, most recent first, as far back as the root's halfmove
 * clock reaches (older positions can never recur). A position repeats if its
 * key appears an even number of plies back within the reversible window --
 * the first repetition scores as a contempt draw (v30's _path semantics).
 * g_path is per-thread (each SMP thread walks its own line); g_hist is
 * written once per move in cs_search_begin and read-only during search. */
#define CS_HIST_MAX 128
/* Sized past the qsearch recursion guard (CS_MAXPLY + 60): the CB-01
 * correctness batch writes qsearch keys here too (gated on g_score_hyg;
 * without hygiene only negamax plies are written, as before). */
/* g_path: in SearchTLS */
/* FB-12 rider (thread g_hist through cs_search_root with an abi bump):
 * NOT DONE, and deliberately -- 2026-07-25. The game history is written ONLY
 * by cs_search_begin and read-only for the whole search, so helpers racing it
 * is impossible by construction (ThreadSanitizer agrees: 0 reports at
 * Threads=4). The cross-INSTANCE hazard the rider names is real but already
 * closed twice over: cengine's _SEARCH_LOCK serialises every search in the
 * process, and FB-04 refuses a second differently-configured Engine outright.
 * So the rider would spend an abi bump and a wider C API to defend a case
 * two existing guards already cover -- and this project charges real NPS for
 * carrying complexity that buys nothing (FI-85/FI-76 cost 0.5%). Revisit only
 * if the search is ever entered concurrently from two instances. */
static uint64_t g_hist[CS_HIST_MAX];
static int g_nhist = 0;

static int g_contempt = 50, g_draw_margin = 200;
void csearch_set_draw(int contempt, int margin)
{
    /* Stalemates are stored at depth 200 EXACT with draw_score() -- i.e. with
     * the CURRENT contempt baked in -- and same-key replacement needs a depth
     * >= 200, so nothing ever refreshes them. A mid-session Contempt change
     * without ucinewgame kept scoring old stalemates at the old value. Wipe
     * the table only when the value actually changes, so repeated syncs of
     * the same setting (every Engine init, bench's set-and-restore) cost nothing. */
    if (contempt != g_contempt) cs_tt_reset();
    g_contempt = contempt; g_draw_margin = margin;
}

/* v30 ``use_simplify`` port, re-gated for the >=500cp re-test (the 200cp
 * original A/B'd -14 Elo in the Python era -- it traded into drawn endings;
 * at a decisive threshold that failure mode shrinks to nothing). threshold
 * 0 = off (the default; the term then cannot touch the eval). NOTE: mostly
 * invisible to ADJUDICATED matches (WDL calls wins near the same cp band);
 * its real surface is unadjudicated play -- odds vs Stockfish, GUI games. */
void csearch_set_simplify(int threshold, int weight)
{
    g_simp_thresh = threshold; g_simp_weight = weight;
}

/* Contempt-adjusted draw value, side-to-move view (port of _draw_score):
 * negative when stm is clearly ahead on material (avoid the draw), positive
 * when clearly behind (seek it). */
/* FB-48: stalemate is the only rule draw that does NOT route through
 * draw_score. Contempt is ON by default (g_contempt = 50, wired every
 * construction), and every other draw honours it -- insufficient material,
 * 50-move, repetition and FI-29's cycle gate in negamax, and all three
 * qsearch draws. So with a piece's difference on the board a repetition
 * scores -50 and is correctly avoided, while a stalemate -- the same half
 * point -- scores 0 and is not. FI-54 makes it persistent: tt_store_terminal
 * writes that 0 as a depth-200 TT_EXACT entry that outlives the search.
 *
 * `g_sm_contempt` routes the five IN-TREE stalemate returns through
 * draw_score. 0 = v55 node-exact. It ships as ONE edit across both searches
 * on purpose: a negamax-only or qsearch-only fix would create a NEW
 * inconsistency between them, which is exactly what the FB-40 note warns
 * about, and engine.py must move in lockstep or the hand-maintained mirror
 * splits silently.
 *
 * A SIXTH SITE IS DELIBERATELY EXCLUDED: root_search's
 * `*out_score = in_check(&b) ? -CS_INF : 0`. At the root n == 0 means the
 * GAME IS OVER -- there is no move to rank and the value is only reported to
 * the GUI. Reporting +/-50 for a finished, drawn game would be a regression.
 * Leave the root at 0. */
static int g_sm_contempt = 0;
void set_sm_contempt(int v) { g_sm_contempt = v; }

/* FB-48's engagement dead-gate, per-NODE (the FI-89 lesson). `fires` counts
 * in-tree stalemate returns; `nonzero` counts those where draw_score actually
 * differs from 0 -- a stalemate scored at material parity changes nothing, so
 * only the second number is real engagement. Build with -DSM_COUNT. */
#ifdef SM_COUNT
static long g_sm_fires = 0, g_sm_nonzero = 0;
void cs_sm_stats(long* fires, long* nonzero) { *fires = g_sm_fires; *nonzero = g_sm_nonzero; }
void cs_sm_reset(void) { g_sm_fires = g_sm_nonzero = 0; }
#define SM_TALLY(b) do { g_sm_fires++; if (draw_score(b)) g_sm_nonzero++; } while (0)
#else
#define SM_TALLY(b) ((void)0)
#endif

static int draw_score(const Board* b)
{
    int us = b->turn, them = us ^ 1;
    uint64_t mine = b->occ[us], theirs = b->occ[them];
    int diff = 0;
    /* FB-41: same-integer PIECE_VAL substitution (classic scale). */
    diff += PIECE_VAL[PT_PAWN]   * (__builtin_popcountll(b->pawns & mine)
                                  - __builtin_popcountll(b->pawns & theirs));
    diff += PIECE_VAL[PT_KNIGHT] * (__builtin_popcountll(b->knights & mine)
                                  - __builtin_popcountll(b->knights & theirs));
    diff += PIECE_VAL[PT_BISHOP] * (__builtin_popcountll(b->bishops & mine)
                                  - __builtin_popcountll(b->bishops & theirs));
    diff += PIECE_VAL[PT_ROOK]   * (__builtin_popcountll(b->rooks & mine)
                                  - __builtin_popcountll(b->rooks & theirs));
    diff += PIECE_VAL[PT_QUEEN]  * (__builtin_popcountll(b->queens & mine)
                                  - __builtin_popcountll(b->queens & theirs));
    if (diff >= g_draw_margin)  return -g_contempt;
    if (diff <= -g_draw_margin) return g_contempt;
    return 0;
}

/* Insufficient material; caller guarantees no pawns/rooks/queens anywhere
 * (v30's cheap pre-filter). Port of python-chess's per-colour rule under
 * that pre-filter. */
static int insufficient_material(const Board* b)
{
    const uint64_t DARK = 0xAA55AA55AA55AA55ULL;
    for (int c = 0; c < 2; c++) {
        uint64_t occ = b->occ[c];
        if (b->knights & occ) {              /* K+N max, vs bare king only */
            if (__builtin_popcountll(occ) > 2) return 0;
            if (b->occ[c ^ 1] & ~b->kings)     return 0;
        } else if (b->bishops & occ) {       /* all bishops one colour, no N */
            if (b->knights)                    return 0;
            if ((b->bishops & DARK) && (b->bishops & ~DARK)) return 0;
        }
    }
    return 1;
}

/* FI-89: the search's repetition rule vs the arbiter's.
 *
 * match.py adjudicates with python-chess's can_claim_threefold_repetition(),
 * which needs THREE occurrences. The scan below draws on the FIRST match at
 * any distance, so a node that repeats a PRE-ROOT game position once returns
 * draw_score(b) before movegen and cuts the whole subtree. Two costs, both in
 * the direction that loses half-points: the losing side banks a draw that is
 * not there (the opponent simply declines the second repetition), and the
 * winning side is blind past the repetition -- repeat-once-then-deviate is the
 * standard technique for winning clock time and for triangulation, and it is
 * structurally unavailable.
 *
 * Stockfish's Position::is_draw splits on WHERE the match sits. A match at
 * k < ply is strictly INSIDE the search tree, and drawing on it is correct:
 * both sides demonstrably chose those moves, so either can repeat again. A
 * match at k >= ply is the root itself (g_path[0]) or a pre-root game
 * position, which the opponent is under no obligation to walk into twice --
 * that needs a second match further back, i.e. this node is the THIRD
 * occurrence.
 *
 * g_rep_strict == 0 keeps v55 byte-exact: the first return fires on every
 * match and `seen` is dead. Nearest precedent is EP-01 (v40, +4.31 kept on a
 * null) -- the same class of disagreement between this detector and the FIDE
 * arbiter. EP-01 fixed the KEY; this fixes the COUNT. */
static int g_rep_strict = 0;
void set_rep_strict(int v) { g_rep_strict = v; }

/* Repetition scan for the node at `ply` with key `key` and halfmove clock
 * `hmc`: same-side positions 4, 6, ... plies back, first through the search
 * path, then on into the game history. */
static inline int is_repetition(SearchTLS* const g_tls, uint64_t key, int ply, int hmc)
{
    int seen = 0;
    for (int k = 4; k <= hmc; k += 2) {
        uint64_t past;
        if (k <= ply)                        past = g_path[ply - k];
        else if (k - ply - 1 < g_nhist)      past = g_hist[k - ply - 1];
        else                                 break;
        if (past == key) {
            if (!g_rep_strict || k < ply) return 1;   /* in-tree two-fold */
            if (++seen >= 2) return 1;                /* third occurrence */
        }
    }
    return 0;
}

/* FI-89(b): does the position matched at distance `k` itself repeat further
 * back? SF's has_game_cycle requires stp->repetition for a match at or before
 * the root; Pygin carries no per-state repetition flag, so the equivalent is
 * a second occurrence of that same key at the SAME parity (step 2 keeps the
 * side to move). Called only after a verified cuckoo delta match, so it is
 * off the hot path by construction. */
static inline int repeats_further_back(SearchTLS* const g_tls,
                                       uint64_t past, int k, int ply, int hmc)
{
    for (int j = k + 2; j <= hmc; j += 2) {
        uint64_t older;
        if (j <= ply)                        older = g_path[ply - j];
        else if (j - ply - 1 < g_nhist)      older = g_hist[j - ply - 1];
        else                                 break;
        if (older == past) return 1;
    }
    return 0;
}

/* --- FI-29: cuckoo upcoming-repetition (van Kervinck / SF has_game_cycle) --
 * is_repetition only sees repetitions already ON the path; this detects that
 * the side to move can FORCE one with a single reversible move, so the node
 * scores the contempt draw a full search earlier (prunes lost shuffle
 * subtrees, banks half points from perpetuals one ply sooner).
 *
 * Table: one Zobrist delta per unordered reversible non-pawn move
 * (Z_PSQ[c][pt][s1] ^ Z_PSQ[c][pt][s2] ^ Z_TURN), cuckoo-hashed into 8192
 * slots by two hash functions (SF's exact scheme; 3668 entries, 45% load).
 * Probe: at odd distances k = 3,5,... within the reversible window, if
 * key ^ past_key(k) equals a tabled delta AND the mover really sits on one
 * endpoint with the path between clear, playing that move recreates the
 * past key -> upcoming repetition. hmc bounds k, and a null move passes
 * hmc = 0 down, so the window never spans a null (no key continuity there).
 *
 * Soundness envelope (matches Stockfish, gated by the CYCLE_VERIFY
 * differential): the claimed move may be pin-illegal -- SF accepts this,
 * the key still repeats, and making the "move" on a copy reproduces the
 * past key exactly, so the differential stays clean. Two classes SF
 * accepts that would break KEY-level exactness are excluded here: probes
 * from in-check nodes are skipped at the call site (a quiet shuffle move
 * rarely answers check), and a match whose move would strip castling
 * rights is rejected below (the real key would gain Z_CR terms and NOT
 * repeat). ep never interferes: an ep right implies a just-played double
 * push, i.e. hmc == 0, and the probe needs hmc >= 3. */
static uint64_t g_cuckoo[8192];
static uint16_t g_cuckoo_mv[8192];     /* from | to<<6 | pt<<12 (pt 2..6) */
static int g_cycle = 0;                /* 0 = off = v48 node-exact */
void set_cycle(int v) { g_cycle = v ? 1 : 0; }
#define CUCKOO_H1(k) ((int)((k) & 0x1FFF))
#define CUCKOO_H2(k) ((int)(((k) >> 16) & 0x1FFF))

#ifdef CYCLE_VERIFY                    /* differential gate: every true     */
static long g_cyc_hits = 0;            /* return is re-proven by making the */
static long g_cyc_bad  = 0;            /* claimed move -- see selftest      */
void cs_cycle_stats(long* hits, long* bad) { *hits = g_cyc_hits; *bad = g_cyc_bad; }
#endif

static void cuckoo_build(void)
{
    int count = 0;
    for (int c = 0; c < 2; c++)
        for (int pt = PT_KNIGHT; pt <= PT_KING; pt++)
            for (int s1 = 0; s1 < 64; s1++) {
                uint64_t att =
                    pt == PT_KNIGHT ? KNIGHT_ATT[s1] :
                    pt == PT_KING   ? KING_ATT[s1]   :
                    pt == PT_BISHOP ? bishop_attacks(s1, 0) :
                    pt == PT_ROOK   ? rook_attacks(s1, 0)   :
                    bishop_attacks(s1, 0) | rook_attacks(s1, 0);
                /* s1 == 63 has no higher square; the old mask evaluated
                 * 1ULL << 64 (UB), which arm64/x86 happen to wrap into
                 * an all-ones mask that re-inserted the h8 moves as
                 * duplicate keys. Presence, not slots, is what probes
                 * read, so the fix is search-neutral. */
                uint64_t above = s1 < 63 ? ~((1ULL << (s1 + 1)) - 1) : 0;
                for (uint64_t t = att & above; t; t &= t - 1) {
                    int s2 = __builtin_ctzll(t);
                    uint64_t key = Z_PSQ[c][pt][s1] ^ Z_PSQ[c][pt][s2] ^ Z_TURN;
                    uint16_t mv = (uint16_t)(s1 | (s2 << 6) | (pt << 12));
                    int j = CUCKOO_H1(key);
                    for (int kick = 0; ; kick++) {   /* SF's insertion loop */
                        uint64_t tk = g_cuckoo[j]; g_cuckoo[j] = key; key = tk;
                        uint16_t tm = g_cuckoo_mv[j]; g_cuckoo_mv[j] = mv; mv = tm;
                        if (key == 0) break;
                        j = (j == CUCKOO_H1(key)) ? CUCKOO_H2(key) : CUCKOO_H1(key);
                        if (kick > 8192) { g_cuckoo[0] = 0; return; }  /* cannot
                            happen at 45% load; poisoning slot 0 keeps a
                            broken build fail-safe (probe never matches 0) */
                    }
                    count++;
                }
            }
    (void)count;                       /* 3668, the SF-identical census */
}

/* Can the side to move force a repetition with one reversible move?
 * Same walk as is_repetition (path first, then game history), but at ODD
 * distances (those positions had the OTHER side to move -- one move of
 * ours away): a delta match means playing the tabled move reproduces the
 * past key exactly. Call with hmc >= 3 and not in check. */
static inline int upcoming_repetition(SearchTLS* const g_tls,
                                      const Board* b, uint64_t key,
                                      int ply, int hmc)
{
    uint64_t occ = b->occ[0] | b->occ[1];
    uint64_t own = b->occ[b->turn];
    for (int k = 3; k <= hmc; k += 2) {
        uint64_t past;
        if (k <= ply)                        past = g_path[ply - k];
        else if (k - ply - 1 < g_nhist)      past = g_hist[k - ply - 1];
        else                                 break;
        uint64_t delta = key ^ past;
        int j = CUCKOO_H1(delta);
        if (g_cuckoo[j] != delta) {
            j = CUCKOO_H2(delta);
            if (g_cuckoo[j] != delta) continue;
        }
        int s1 = g_cuckoo_mv[j] & 63;
        int s2 = (g_cuckoo_mv[j] >> 6) & 63;
        int pt = g_cuckoo_mv[j] >> 12;
        uint64_t b1 = 1ULL << s1, b2 = 1ULL << s2;
        /* exactly one endpoint holds a piece -- ours, of the delta's type */
        uint64_t on = occ & (b1 | b2);
        if (!on || (on & (on - 1)) || !(on & own)) continue;
        int from = (on & b1) ? s1 : s2, to = (on & b1) ? s2 : s1;
        if (board_piece_type_at(b, from) != pt) continue;
        if (INBETWEEN_BITBOARDS[from][to] & occ & ~(1ULL << to)) continue;
        /* key-soundness: the move must not strip castling rights (the real
         * post-move key would differ from `past` by Z_CR terms) */
        uint64_t crh = b->castling & (b1 | b2);
        if (pt == PT_KING)          /* whole back rank: Chess960 rooks too */
            crh |= b->castling & (b->turn == WHITE ? RANK_1 : RANK_8);
        if (crh) continue;
#ifdef CYCLE_VERIFY
        {   /* differential: really make the claimed move; the child key
             * must equal the matched past key, byte for byte. apply_move
             * needs the mover PT packed (FI-02.2); victim 0 = quiet. */
            Board c2 = *b;
            apply_move(&c2, (uint32_t)(from | (to << 6)
                                       | (pt << MV_SHIFT_MOVER)));
            if (c2.key == past) g_cyc_hits++; else g_cyc_bad++;
        }
#endif
        /* FI-89(b), MANDATORY RIDER -- not optional. This gate runs at the
         * PARENT and raises alpha to draw_score(b) whenever the STM can force
         * a repetition of a pre-root position in ONE reversible move, on the
         * FIRST occurrence. Fixing is_repetition alone would leave that false
         * contempt floor standing, so the child would stop returning the false
         * draw and the parent would keep banking it -- the FI-67 lesson, where
         * an earlier exit shadows the mechanism into paying nothing.
         * SF's has_game_cycle returns immediately only for an in-tree match
         * (ply > i); at or before the root it additionally requires the
         * matched state to carry a repetition of its own. */
        if (g_rep_strict && k >= ply && !repeats_further_back(g_tls, past, k, ply, hmc))
            continue;
        return 1;
    }
    return 0;
}

/* --- Phase-3 step 3: pruning ------------------------------------------ */
#include <math.h>
static int g_prune = 1;                 /* 0 = no pruning (verification) */
void set_prune(int v) { g_prune = v; }

/* FI-103 (R10 wave 1): CUT-NODE awareness. A node is a *cut node* when it is
 * expected to fail high -- any zero-window child, and every non-first child of
 * a PV node. Stockfish reduces harder there, and the asymmetry is what makes
 * it safe: a cut node that really does cut costs nothing to have reduced, and
 * one that does not gets re-searched at full depth anyway.
 *
 * Pygin had NO notion of this. Measured 2026-07-27, `csearch.c` contained
 * cut-node: 0 refs, ttPv: 0 refs, correction history: 0 refs. LMR was indexed
 * on TWO dimensions (depth x move number) with three small adjustments
 * (is_pv, improving, a dormant history nudge) against Stockfish's ~eight
 * signals -- which is the R10 diagnosis for why nine individual selectivity
 * items went 2-for-9: the reductions lack the CONTEXT that makes aggressive
 * reduction safe, so every attempt to make them aggressive by PARAMETER hit
 * P-26's measured plateau.
 *
 * There is room for the parameter because [FI-91] wave 1 deleted P-33's `seb`
 * from negamax's eleven call sites, freeing an argument register on the
 * hottest function in the file.
 *
 * 0 = off = node-exact. Armed: +1 ply of reduction at non-PV cut nodes.
 *
 * PRICED +0 ALONE and first anyway: FI-104 (ttPv) is the counterweight that
 * lets this be aggressive without over-reducing lines that once mattered, and
 * FI-105/FI-107 cannot be honestly tested until the signal exists at all. */
static int g_cutnode_lmr = 0;
/* 2 (30.12.2026, PENDING) = the same term with the cut/all labels of NMP_CUT.
 * Under the old labels 96.1% of the zero-window nodes were "cut" nodes, so
 * value 1 only reduced everything by one ply more. */
void set_cutnode_lmr(int v) { g_cutnode_lmr = v == 2 ? 2 : (v ? 1 : 0); }
#define CUT_LABELS (g_nmp_cut || g_cutnode_lmr == 2)

/* FI-104 (R10 wave 1): ttPv -- remember which nodes were ever on a PV, and
 * reduce them LESS, permanently.
 *
 * It is the counterweight to FI-103, not an independent idea. Cut-node
 * reduction prunes hard everywhere; ttPv is what stops it pruning hard in
 * lines that once mattered. Stockfish runs both, and running the first
 * without the second is how over-reduction sinks a selectivity change --
 * which is the failure mode FI-55, FI-59 and FI-64 all share.
 *
 * A node is ttPv if it IS a PV node, or if the TT entry it hit was itself
 * marked ttPv. The marker is written back with the node's result, so it
 * propagates along lines that were once principal even after they stop being
 * searched with a full window.
 *
 * Storage was free: the TT flag word is 16 bits carrying a 2-bit bound, so
 * bit 2 was spare. TT_FLAG masks to the bound at the macro, which is what
 * keeps ~15 existing comparison sites correct without touching any of them.
 *
 * 0 = off = node-exact: the bit is still WRITTEN (harmless, it occupies dead
 * space) but never read, so the search is byte-identical. */
static int g_ttpv_lmr = 0;
void set_ttpv_lmr(int v) { g_ttpv_lmr = v ? 1 : 0; }

/* FI-106 (R10): RAZORING -- the fail-LOW side, which Pygin simply does not
 * have. RFP handles the fail-high case (eval so far above beta that the node
 * is assumed to cut) and frontier futility handles individual moves, but
 * nothing handles a node whose eval is so far BELOW alpha that no quiet move
 * plausibly rescues it. Measured 2026-07-29: `razor` appeared 0 times in
 * csearch.c.
 *
 * Rule: at a shallow non-PV node, not in check, if the pruning eval plus a
 * generous margin is still under alpha, verify with a qsearch at the same
 * window. If qsearch AGREES the node is below alpha, return its value.
 *
 * THE VERIFYING QSEARCH IS THE POINT, not an optimisation. Returning
 * prune_eval directly would be pure static pruning and would drop tactics
 * outright -- the failure mode that killed FI-18 and FI-23. Deferring to
 * qsearch means captures and checks still get their say, so what is skipped
 * is only the QUIET move list at a node that is already lost by a margin.
 *
 * The margin scales with depth: a deeper node has more chances to recover, so
 * it needs a wider gap before razoring is safe.
 *
 * Not in a singular exclusion search (SINGULAR_EXT, added 01.01.2027 before the
 * first game with razoring): the qsearch would search the excluded move too, so
 * its value says nothing about the other moves. The other cuts there skip it too.
 *
 * 0 = off = node-exact. Armed: 400 + 250*depth centipawns at depth <= 3. */
static int g_razor_margin = 0;              /* 0 = off; armed base 400 */
static int g_razor_depth  = 3;
void set_razor(int margin, int depth)
{
    g_razor_margin = margin < 0 ? 0 : margin;
    g_razor_depth  = depth  < 1 ? 1 : depth;
}

/* FI-109: CORRECTION HISTORY. The static eval is systematically wrong in
 * ways that repeat: for a given pawn structure it reliably reads high or low
 * against what the search then proves. Track that per (side, pawn key) and
 * correct prune_eval before every pruning decision that consumes it -- so RFP,
 * razoring, futility and the null-move gate all improve from one signal. This
 * is the "one signal, many consumers" shape, and prune_eval (FI-25) is already
 * the single place they all read.
 *
 * DISPUTED, and the dispute is the point: P-42 measured this idea at -16.4 in
 * the Python engine at depth ~8. The counter-argument is that FI-25 (+13.52)
 * since proved the prune_eval slot pays in the C core. The screen settles it.
 *
 * The pawn key is computed FROM SCRATCH inside the gate, not carried on Board.
 * FI-31's incremental key would add 8 bytes to a struct copied at every node,
 * i.e. an NPS cost paid even with this off. From-scratch costs exactly nothing
 * when dormant and is node-exact by construction; if the screen pays, the
 * incremental key is the obvious follow-up.
 *
 * 0 = off = node-exact. Armed: 1 (the divisor is CORR_GRAIN, not this). */
#define CORR_GRAIN 32                      /* stored in cp * CORR_GRAIN */
#define CORR_MAX   (512 * CORR_GRAIN)      /* clamp: +-512 cp */
static int g_corr_hist = 0;
static int g_corr_cap  = 64;   /* max cp the correction may move prune_eval */
/* g_corr: in SearchTLS */
void set_corr_hist(int v, int cap)
{
    g_corr_hist = v ? 1 : 0;
    g_corr_cap  = cap < 1 ? 1 : cap;
}

static inline uint64_t pawn_key(const Board* b) { return b->pkey; }

/* EWMA toward the observed (search - static) gap, weighted by depth: a
 * depth-12 disagreement is better evidence than a depth-4 one. */
static inline void corr_update(SearchTLS* const g_tls,
                               const Board* b, int diff, int depth)
{
    int16_t* e = &g_corr[b->turn][pawn_key(b) & (CORR_SIZE - 1)];
    int w = depth > 16 ? 16 : depth;
    int v = ((int)*e * (256 - w * 8) + diff * CORR_GRAIN * (w * 8)) / 256;
    if (v >  CORR_MAX) v =  CORR_MAX;
    if (v < -CORR_MAX) v = -CORR_MAX;
    *e = (int16_t)v;
}

/* CORR_FULL (engine survey 4.5). Mode 1, 10.12.2026: REJECTED, -99.90 +/- 8.2
 * vs v67. The shipped form is mode 3, on since v72 (below).
 * Correction history in the common modern form, beside FI-109 (which stays
 * as it was): three tables per side to move -- pawn structure, White's
 * non-pawn pieces, Black's non-pawn pieces. The correction is
 * (2*pawn + np_white + np_black) / 4, clamped to +-g_cf_cap, and it is
 * applied to the pruning eval in negamax, and to the qsearch stand-pat only
 * when QS_NNUE puts the net there (the tables learn the net's gap; the
 * default HCE stand-pat is on another scale).
 * Learned at every depth (Stockfish's rules): not in check, best move not a
 * capture or promotion, the bound agreeing with the sign of the gap, the
 * weight min(depth+1, 16). Not learned in a singular exclusion search or
 * from FI-106's lazy bound. Wiped once per game (cs_new_game), or loaded
 * from CORR_START's file.
 * 18 of 22 surveyed engines; Sirius ablation ~104 for its full set.
 * The non-pawn keys are a cheap bitboard mix, not Zobrist: computed only
 * when this is on, so it costs nothing dormant. 0 = v67 node-exact. */
/* CORR_FULL mode 2 (13.12.2026, REJECTED, -66.63 +/- 8.1 vs v67): the same three
 * tables, learned with Stockfish's gravity rule instead of the EWMA above.
 * Mode 1 measured -99.90 +/- 8.2 on the box (12.12): its corrections were
 * too large (mean 64 cp, 47% at the 100 cp cap), because the EWMA moves an
 * entry up to half way to each new gap. Mode 2 adds
 * bonus = clamp(gap * depth / 8, +-256) and pulls the entry back by
 * entry * |bonus| / 1024, so entries live in +-1024; the correction is
 * (2*pawn + np_white + np_black) * 25 / 1024, at most 100 cp by
 * construction. Locally: mean 28 cp, 0.1% at the cap.
 * CORR_FULL mode 3 (29.12.2026, ON since v72, see cengine.py): mode 2's tables, gravity and
 * read-out, in the order every surveyed engine uses. Modes 1 and 2 differed
 * from them in three places (docs/engine_survey_corr.md, variant V1):
 *   - the raw eval is corrected FIRST and the TT value then replaces the
 *     corrected eval. The old modes add the correction on top of a value
 *     that is already a search result;
 *   - the tables learn best - CORRECTED eval. Gravity has no fixed point on
 *     the raw gap: a small one-sided gap reads out as about 40 cp;
 *   - a capture as best move blocks the update only when it raised alpha. At
 *     a fail-low node the "best" move is just the highest bound.
 * `improving` compares corrected evals. The TT stores the raw one. The three
 * keys are computed once per node. */
static int g_corr_full = 0;
static int g_cf_cap = 100;
/* g_cf_pawn: in SearchTLS */
/* g_cf_np: in SearchTLS */   /* [stm][owner] */
/* g_cf_seen: in SearchTLS */                  /* new-game generation */
void set_corr_full(int v)
{
    int m = (v == 2 || v == 3) ? v : (v ? 1 : 0);
    if (m != g_corr_full) {              /* the modes store on different
                                          * scales: never read one's table
                                          * with the other's rule (main
                                          * thread's tables; helpers wipe
                                          * at their next new game) */
        memset(g_cf_pawn, 0, sizeof(g_cf_pawn));
        memset(g_cf_np, 0, sizeof(g_cf_np));
    }
    g_corr_full = m;
}

/* CORR_START (31.12.2026, UNMEASURED in games, default off; see cengine.py): a
 * new game loads CORR_FULL's three tables from a file instead of zeros. */
static int16_t g_cf_start_pawn[2][CORR_SIZE], g_cf_start_np[2][2][CORR_SIZE];
static int g_cf_start = 0;
/* t = the pawn table, then the two non-pawn tables, `bytes` long; NULL = off.
 * Returns 0 when the size is wrong. Call it with no search running: the new
 * game it counts makes every thread load the tables at its next search. */
int set_corr_start(const void* t, int bytes)
{
    const int np = (int)sizeof(g_cf_start_pawn), nn = (int)sizeof(g_cf_start_np);
    if (t && bytes != np + nn) return 0;
    if (t && g_cf_start && !memcmp(g_cf_start_pawn, t, np)
            && !memcmp(g_cf_start_np, (const char*)t + np, nn))
        return 1;                        /* a second Engine() in one process:
                                          * the first one's game goes on */
    if (t) {
        memcpy(g_cf_start_pawn, t, np);
        memcpy(g_cf_start_np, (const char*)t + np, nn);
    }
    if (t || g_cf_start) cs_new_game();
    g_cf_start = t != NULL;
    return 1;
}
static void cf_new_game(void)
{
    if (g_cf_start) {
        memcpy(g_cf_pawn, g_cf_start_pawn, sizeof(g_cf_pawn));
        memcpy(g_cf_np, g_cf_start_np, sizeof(g_cf_np));
    } else {
        memset(g_cf_pawn, 0, sizeof(g_cf_pawn));
        memset(g_cf_np, 0, sizeof(g_cf_np));
    }
}

static inline uint64_t cf_mix(uint64_t x)
{
    x ^= x >> 33; x *= 0xff51afd7ed558ccdULL;
    x ^= x >> 33; x *= 0xc4ceb9fe1a85ec53ULL;
    x ^= x >> 33;
    return x;
}
static inline uint64_t np_key(const Board* b, int c)
{
    uint64_t o = b->occ[c];
    return cf_mix(b->knights & o) ^ cf_mix((b->bishops & o) ^ 0x9E3779B97F4A7C15ULL)
         ^ cf_mix((b->rooks & o) + 0x632BE59BD9B4E019ULL)
         ^ cf_mix((b->queens & o) ^ 0x85EBCA77C2B2AE63ULL)
         ^ cf_mix((b->kings & o) + 0xC2B2AE3D27D4EB4FULL);
}
/* the three table slots of a position: pawns, White's pieces, Black's */
typedef struct { uint32_t p, w, b; } CfKeys;
static inline CfKeys cf_keys(const Board* b)
{
    CfKeys k = { (uint32_t)(pawn_key(b) & (CORR_SIZE - 1)),
                 (uint32_t)(np_key(b, 0) & (CORR_SIZE - 1)),
                 (uint32_t)(np_key(b, 1) & (CORR_SIZE - 1)) };
    return k;
}
/* keys first, tables later: the three entries sit in 192 KB that the L1 does
 * not hold, so both searches ask for them BEFORE the net runs (~150 ns) and
 * read them after it */
static inline CfKeys cf_keys_touch(SearchTLS* const g_tls, const Board* b)
{
    CfKeys k = cf_keys(b);
    __builtin_prefetch(&g_cf_pawn[b->turn][k.p]);
    __builtin_prefetch(&g_cf_np[b->turn][0][k.w]);
    __builtin_prefetch(&g_cf_np[b->turn][1][k.b]);
    return k;
}
static inline int corr_full_read(SearchTLS* const g_tls, int t, CfKeys k)
{
    int v = 2 * g_cf_pawn[t][k.p] + g_cf_np[t][0][k.w] + g_cf_np[t][1][k.b];
    if (g_corr_full >= 2)
        return v * g_tn[TN_CORR_WEIGHT] / 1024;   /* |v| <= 4096: 100 cp at
                                                   * the default of 25 */
    v /= 4 * CORR_GRAIN;
    if (v >  g_cf_cap) v =  g_cf_cap;
    if (v < -g_cf_cap) v = -g_cf_cap;
    return v;
}
static inline int corr_full_get(SearchTLS* const g_tls, const Board* b)
{
    return corr_full_read(g_tls, b->turn, cf_keys(b));
}
static inline void cf_ewma(int16_t* e, int diff, int w)
{
    int v = ((int)*e * (256 - w * 8) + diff * CORR_GRAIN * (w * 8)) / 256;
    if (v >  CORR_MAX) v =  CORR_MAX;
    if (v < -CORR_MAX) v = -CORR_MAX;
    *e = (int16_t)v;
}
static inline void cf_gravity(int16_t* e, int bonus)
{
    int v = *e + bonus - (int)*e * (bonus < 0 ? -bonus : bonus) / 1024;
    if (v >  1024) v =  1024;
    if (v < -1024) v = -1024;
    *e = (int16_t)v;
}
static inline void corr_full_update(SearchTLS* const g_tls,
                                    int t, CfKeys k, int diff, int depth)
{
    int w = depth + 1 > 16 ? 16 : depth + 1;
    if (g_corr_full >= 2) {
        int bonus = diff * depth * g_tn[TN_CORR_GAIN] / 256;  /* 32 = 1/8 */
        if (bonus >  256) bonus =  256;
        if (bonus < -256) bonus = -256;
        cf_gravity(&g_cf_pawn[t][k.p], bonus);
        cf_gravity(&g_cf_np[t][0][k.w], bonus);
        cf_gravity(&g_cf_np[t][1][k.b], bonus);
        return;
    }
    cf_ewma(&g_cf_pawn[t][k.p], diff, w);
    cf_ewma(&g_cf_np[t][0][k.w], diff, w);
    cf_ewma(&g_cf_np[t][1][k.b], diff, w);
}

/* TT_KEEP_MOVE (29.12.2026; PASSED 30.12.2026 at 10+0.1 vs v71, +12.10
 * +/- 5.8 at an early stop; on with the next version). A fail-low node proves no move better
 * than another: its best_move is the one with the highest upper bound. With
 * this on, a fail-low store in negamax keeps the move the same position's
 * entry already holds and stores none when there is none, as Stockfish does.
 * Keeping without the second half would freeze the first fail-low move: in a
 * count at depth 14, 83% of the entries whose move a fail-low store replaces
 * were fail-low entries themselves. A node without a TT move then also gets
 * IIR, which is part of what the screen tests. Root and qsearch stores are
 * unchanged. */
static int g_tt_keep_move = 0;
void set_tt_keep_move(int v) { g_tt_keep_move = v ? 1 : 0; }

/* FI-107 (R10): ProbCut -- absent entirely, and one of Stockfish's biggest
 * node savers. The fail-HIGH mirror of FI-106: if a SHALLOW search at a
 * window well ABOVE beta still fails high, the full-depth search almost
 * certainly would too, so cut now and skip the deep node.
 *
 * Three things keep it honest, and all three are the parts that are usually
 * got wrong:
 *
 *   1. It never trusts a static score. A qsearch FILTERS, then a real
 *      reduced-depth negamax CONFIRMS. Static forward pruning is what sank
 *      FI-18 (-1.25) and FI-23 (-5.23); a two-stage verify is a different
 *      mechanism, not a wider-margin version of the same one.
 *   2. Captures only. The margin is deliberately large, so the only moves
 *      that can plausibly cross it are the ones that win material.
 *   3. The TT gets a veto. If a DEEPER stored search already said this node
 *      cannot reach the probe window, believing the shallow probe over it
 *      would be a strict downgrade of information.
 *
 * The reduced search runs at depth - PROBCUT_RED and is marked !cutnode: the
 * probe is trying to PROVE a fail-high, which is the all-node stance.
 *
 * LIVE CAMPAIGN 2026-07-29, not closed: LLR +2.190 of +2.944 under
 * GSPRT[0, 4] over 10,321 pairs / 20,642 games, point estimate +3.50 Elo,
 * monotone toward accept across three independent samples. The earlier
 * "SCREENED NULL" note here was wrong -- see cengine.py PROBCUT_MARGIN for
 * why (a screen gate is triage, and the LLR quoted was the BASELINE's).
 *
 * 0 = off = node-exact. Armed: beta + 200 at depth >= 5, reduction 4. */
static int g_probcut_margin = 0;            /* 0 = off; armed base 200 */
static int g_probcut_depth  = 5;
static int g_probcut_red    = 4;
/* PROBCUT_SENTINEL_FIX (bug hunt 07.11.2026, NULL 25.11.2026): stage 2 passes
 * prev12 = 0xFFFFFFFF after a REAL capture -- the null-move sentinel -- so
 * with NULL_NODOUBLE the child may never try null move (448 of 1,359 bench
 * stage-2 searches at child depth >= 3, all blocked) and its counter-move
 * update is skipped. On, the capture's from/to is passed, as the main move
 * loop does. Bench 593,597 on vs 593,598 off. --nodes 1.75M screen, full
 * 10,000 games: -0.31 +/- 4.3 Elo, no bound. Stays 0. */
static int g_probcut_cp = 0;
void set_probcut_cp(int v) { g_probcut_cp = v ? 1 : 0; }
/* PROBCUT_MATE_FIX (bug hunt 21.11.2026; cengine turns it ON since 21.11.2026): a confirmed ProbCut
 * returns v - (pbeta - beta); with v a mate score that is a fake mate
 * distance (29797 = "mate in 203 plies"), 2,376 such returns over 311 WAC
 * positions at 0.25 s. Still a valid lower bound, but it lands in parent TT
 * entries as a mate-range bound that TT_MATE_CUT and the FI-53 r50 filter
 * treat as a real mate. On, a mate score is returned unchanged. */
static int g_probcut_mate = 0;
void set_probcut_mate(int v) { g_probcut_mate = v ? 1 : 0; }
void set_probcut(int margin, int depth, int red)
{
    g_probcut_margin = margin < 0 ? 0 : margin;
    g_probcut_depth  = depth  < 2 ? 2 : depth;
    g_probcut_red    = red    < 1 ? 1 : red;
}

/* P-03: Internal Iterative Reduction. A node with meaningful depth but NO
 * TT move has poor ordering ahead of it -- search it one ply shallower;
 * the TT-fed revisit (same key, now with a move) gets the full depth.
 * Toggle for the A/B vs the frozen Old Engine/31 baseline. */
static int g_iir = 1;
void set_iir(int v) { g_iir = v; }

/* P-01: check extensions -- a move that gives check gets +1 ply, drawn from
 * a per-line budget so a perpetual-check line can't explode the tree (v30's
 * MAX_CHECK_EXT recipe; the budget flows down the line, spent only when an
 * extension fires). LMR never touches these moves (it requires
 * !gives_check), so extension and reduction are mutually exclusive.
 * set_check_ext(0) = tip minus check extensions (node-exact vs v33 at
 * INTRODUCTION; later confirmed features stack on top -- the selftest
 * ladder is the executable regression authority, not this comment). */
static int g_check_ext = 1;
void set_check_ext(int v) { g_check_ext = v; }
#define CHECK_EXT_MAX 5
/* P-47: the budget itself is runtime-settable. v70 sets 0 from cengine.py
 * (no check extensions: screen +15.71 +/- 6.7 at 1.75M nodes vs v69, then
 * confirmed in the three-change bundle). 5 (the v30/CHECK_EXT_MAX
 * recipe) reproduces v36 to v69 node-exactly. Raise-to-8 REJECTED (A/B vs v36
 * 2026-07-10, 10k @ 50+0.20: -4.59 +/-6.8, pair ratio 0.96) -- deeper
 * check lines cost more than they find; extensions vein confirmed thin
 * (P-01 +6.8, P-43 +3.5 marginal, P-47 -4.6). Don't re-try at this TC. */
static int g_check_ext_budget = CHECK_EXT_MAX;
void set_check_ext_budget(int v)
{
    g_check_ext_budget = v < 0 ? 0 : (v > 32 ? 32 : v);
}

/* CB-01 (correctness batch, one master toggle -- final_improvements.md
 * FB-05/FB-07/FB-08 + FI-07): score-hygiene fixes that individually sit
 * far under the +/-6.8 resolution and together form one "score draws as
 * draws, keep proven bounds" feature. OFF (0) restores v37 node-exactly:
 *   (a) FB-05 delta pruning budgets the TEXEL value of the victim (queen
 *       1150) instead of the classic 900 the synced eval outgrew,
 *   (b) FB-07 qsearch in-check nodes detect repetition (perpetual-check
 *       lines used to score as eval, and P-44 persisted the misscore),
 *   (c) FB-08 qsearch detects insufficient-material dead draws,
 *   (d) null-move returns/stores its fail-soft bound (unproven mate
 *       scores clamped to beta),
 *   (e) the qsearch TT probe narrows alpha from a LOWER bound,
 *   (f) mate-distance pruning,
 *   (g) deep-qsearch ordering reads killer slot CS_MAXPLY-1, not the
 *       ROOT's killers (the old ply>=64 clamp went to slot 0). */
static int g_score_hyg = 0;
void set_score_hygiene(int v) { g_score_hyg = v ? 1 : 0; }
/* (a): max(MG,EG) of the synced Texel values, rounded up -- must COVER the
 * eval swing of capturing the piece. (FB-33: MVV-LVA never reads PIECE_VAL;
 * its only live consumer is the !g_score_hyg delta arm -- dead in the
 * shipped config, kept as pin-support for set_score_hygiene(0).) */
static const int DELTA_VAL[7] = {0, 100, 360, 360, 520, 1150, 0};

/* PV-01: triangular PV table -- the PV is collected DURING the search (each
 * PV node prepends its best move to its child's line when the score lands
 * inside the window) instead of being reconstructed from the TT afterwards,
 * so the emitted PV can no longer be truncated/spliced by TT eviction.
 * Node-exact: pure bookkeeping at is_pv alpha-raises, zero search decisions
 * read it. Sized for qsearch's recursion guard (CS_MAXPLY + 60).
 *
 * PV-02 (set_pv_exact, CONFIRMED into v37): the remaining truncation source
 * is the TT itself, which cuts PV nodes off via EXACT hits and
 * bound-narrowing before their line is walked. pv_exact skips the whole
 * TT-cutoff block at PV nodes (the standard strong-engine rule; the TT move
 * is still used for ordering), making the collected PV complete end-to-end.
 * A/B vs v36 (2026-07-10, 10k @ 50+0.20): +0.17 +/-6.8 -- a clean null, so
 * the exact PV is FREE; the driver defaults it ON (cengine.PV_EXACT).
 * set_pv_exact(0) restores v36's search. */
/* g_pv: in SearchTLS */
/* g_pv_len: in SearchTLS */
/* g_root_pv: in SearchTLS */
/* g_root_pv_len: in SearchTLS */
static int g_pv_exact = 0;
void set_pv_exact(int v) { g_pv_exact = v ? 1 : 0; }

static inline void pv_store(SearchTLS* const g_tls, int ply, uint32_t m)
{
    int cl = (ply + 1 < PV_MAX) ? g_pv_len[ply + 1] : 0;
    if (cl > PV_MAX - 1) cl = PV_MAX - 1;
    g_pv[ply][0] = m;
    memcpy(&g_pv[ply][1], g_pv[ply + 1], (size_t)cl * sizeof(uint32_t));
    g_pv_len[ply] = (uint8_t)(cl + 1);
}

/* Driver-side PV fetch: the last completed in-window root search's line,
 * as 15-bit move keys. Returns the number of moves written. */
int cs_get_pv(uint32_t* out, int maxn)
{
    int n = g_root_pv_len < maxn ? g_root_pv_len : maxn;
    for (int i = 0; i < n; i++) out[i] = g_root_pv[i] & 0x7FFF;
    return n;
}

/* P-43: single-reply / forced-move extension -- a node with exactly one legal
 * move is forced, so search that move one ply deeper. Own per-line budget,
 * separate from the check budget so neither starves the other (v30 keeps
 * these budgets apart too). A forced node has width 1, so the extension
 * deepens a single line without widening the tree -- inherently cheap; it can
 * stack with a check extension on the same move (still just one line).
 * set_single_reply(0) = tip minus P-43 (node-exact vs v34 at introduction).
 * A/B vs v34 (2026-07-09, 20k games pooled @45+0.1): +3.5 +/-4.8 -- positive
 * on every secondary signal but sub-significant even at 20k. KEPT-MARGINAL,
 * DORMANT (default OFF, user call): the mechanism is monotone-safe and may be
 * re-enabled/re-tested at a longer TC, but it does not earn default-on now. */
static int g_single_reply = 0;
void set_single_reply(int v) { g_single_reply = v; }
#define SR_EXT_MAX 5

/* P-04: "improving" heuristic (v30's exact recipe, engine.py ~3986-4310).
 * A per-thread eval stack records each ply's static eval on the way down;
 * `improving` = the side to move's static eval beat their own eval two plies
 * ago. Three uses, all gated: set_improving(0) = tip minus P-04 (was
 * node-exact vs v34 at introduction):
 *   - RFP margin becomes rfp_margin(depth - improving): an improving node
 *     prunes one ply deeper for the same eval (not-improving == v34),
 *   - frontier futility margin widens by RFP_MARGIN/2 when NOT improving
 *     (improving == v34). v30 meant this to cut MORE quiets at a declining
 *     node; a wider margin cuts FEWER. See FUT_IMPROVING below,
 *   - LMR adds +1 to the reduction on quiets when NOT improving
 *     (improving == v34).
 * In-check plies record SEVAL_NONE; a missing ply-2 reference reads as
 * not-improving (v30's conservative default; its check-eval-proxy refinement
 * is NOT ported in v1 -- separate toggle if this pays). PV nodes compute the
 * static eval only while the toggle is on (v34 skips it there).
 * A/B vs v34 (2026-07-09, 10k @45+0.1): +0.38 +/-6.8, ptnml symmetric -- a
 * dead NULL despite -56% nodes / +1 ply of depth: at this TC the deeper
 * search saw nothing the shallower one didn't (the edge is the clock, not
 * the tree). DORMANT (default OFF); re-test only at a longer TC. */
static int g_improving = 0;
void set_improving(int v) { g_improving = v; }
#define SEVAL_NONE INT32_MIN

/* FUT_IMPROVING (21.12.2026; value 1 NULL 22.12.2026 vs v70: +0.49 +/- 4.0
 * over 9,958 games at 1.75M nodes, LLR -0.42; 2 not screened): what a
 * not-improving node does to the frontier futility margin.
 *   0 = v70 node-exact: + RFP_MARGIN/2, so 190 instead of 150 and FEWER
 *       quiets are cut -- the opposite of what P-04 was written to do.
 *   1 = the documented rule: - RFP_MARGIN/2 (110), a declining node cuts
 *       more. Bench 683,814 -> 686,012; 60 positions at d12 -3.6% nodes.
 *   2 = no term (150).
 * The shipped sign is inside the confirmed v68 bundle (IMPROVING), so this
 * is a search trade and not a free fix. "Not improving" is also what a lazy,
 * missing or in-check eval reads as: 32% of nodes in a d10 census, against
 * 14% that really decline. */
static int g_fut_imp = 0;
void set_fut_improving(int v) { g_fut_imp = v; }

/* FUT_LMR (23.12.2026, screen ACCEPT H1 vs v70: 8,034 games at 1.75M nodes,
 * stopped early, LLR +2.953; NOT CONFIRMED 24.12.2026: -0.63 +/- 3.8 over a
 * fixed 10,000 games at 50+0.5; engine survey 4.10 item 4): futility pruning
 * past depth 1. A quiet move that would be searched at
 * lmrDepth = depth - R is skipped when prune_eval + 100 + 120 * lmrDepth still
 * does not reach alpha. Gate on the REDUCED depth, up to 8, so that deep nodes
 * lose only their late moves. Same guards as the depth-1 rule: non-PV, not in
 * check, the move gives no check, a non-mated best already exists. A skip
 * raises the fail-soft best to the margin's value, as Stockfish does: without
 * it a node whose quiets are all skipped stores a far too low upper bound at
 * full depth.
 * Off = v70 node-exact. */
#define FUTL_BASE   100
#define FUTL_SLOPE  120
#define FUTL_DEPTH  8
static int g_fut_lmr = 0;
void set_fut_lmr(int v) { g_fut_lmr = v ? 1 : 0; }

/* LMP_DEEP (23.12.2026, screen ACCEPT H1 24.12.2026 vs v70: 6,436 games at
 * 1.75M nodes, stopped early, LLR +2.953; CONFIRMED 24.12.2026: +5.49 +/- 3.8
 * over a fixed 10,000 games at 50+0.5, ON in v71; engine survey 4.10
 * item 3): late move pruning at depth 4 to 8 too. The table for depth 1 to 3 (6, 10,
 * 14 quiets) stays. Tighter limits there were probed once (21.07.2026) and
 * read +8.8% nodes at fixed depth under the hand-crafted eval. No games were
 * played on them; LMP_FORMULA is that test. Past the table the limit is
 * 3 + depth^2, halved but never under 14 when the node is not
 * improving (which includes nodes with no eval to compare, see FUT_IMPROVING).
 * Stockfish used (3 + d*d) / (2 - improving) without the floor.
 * LMP_FORMULA, when on, replaces these limits (and the table).
 * Off = v70 node-exact. */
#define LMPD_DEPTH 8
static int g_lmp_deep = 0;
void set_lmp_deep(int v) { g_lmp_deep = v ? 1 : 0; }

/* LMP_FORMULA (25.12.2026, CONFIRMED 27.12.2026: +10.57 +/- 3.7 over a fixed
 * 10,000 games at 50+0.5 on top of TT_CUT_BONUS, KILLER_CLEAR, LMP_DEEP and a
 * 256-wide net; ON in v71; v70 audit I-04): ONE late move pruning limit for
 * depth 1 to 10, 3 + depth^2 quiets, halved when the node is not improving. This is (3 + d*d) / (2 - improving), the rule of
 * Stockfish and Obsidian, with no floor:
 *   depth            1   2   3   4   5   6   7   8   9   10
 *   improving        4   7  12  19  28  39  52  67  84  103
 *   not improving    2   3   6   9  14  19  26  33  42   51
 * It REPLACES both older rules at every depth it covers: the depth 1 to 3
 * table (6, 10, 14) and the limits of LMP_DEEP. With both toggles on LMP_DEEP
 * is never read, so "LMP_FORMULA on" is the same search whether LMP_DEEP is
 * on or off. Against LMP_DEEP (CONFIRMED, on in v71) three things change:
 *   depth 1 to 3  the table goes: 4, 7, 12 improving and 2, 3, 6 not
 *   depth 4       no floor: 9 instead of 14 when not improving
 *   depth 9, 10   new; LMP_DEEP stops at 8
 * Depth 5 to 8 give LMP_DEEP's numbers, since the floor of 14 does not bind
 * there. "Not improving" is LMP_DEEP's test: with IMPROVING off no limit is
 * halved; with it on, nodes with no eval to compare count as not improving.
 * Why: Pygin's table is the loosest of the engines read (they use 2 to 4
 * moves at depth 1, and count all moves where Pygin counts quiets). The audit
 * measured -31.6% nodes over its depth-14 set and 257 of 311 WAC positions at
 * 200,000 nodes against 261 for the table, so the risk is tactical. Stash
 * gained +2.99 +/- 2.44 and +4.10 +/- 3.08 from such a formula. The depth 1
 * to 3 table was never played against another one: the probe in LMP_DEEP's
 * note (21.07.2026, in the FI-24 parameter sweep) was a fixed-depth node
 * count under the hand-crafted eval (+8.8% nodes), no games.
 * Bench (depth 11): 683,814 -> 419,554, the same with LMP_DEEP on. On top of
 * the v71 toggles (TT_CUT_BONUS, KILLER_CLEAR, LMP_DEEP): 726,943 -> 581,262,
 * and 1,836,192 -> 1,460,816 at depth 13.
 * Off = node-exact with the code before it. */
#define LMPF_DEPTH 10
static int g_lmp_formula = 0;
void set_lmp_formula(int v) { g_lmp_formula = v ? 1 : 0; }

/* CYCLE_PV (24.12.2026, PENDING --nodes screen; audit finding L2b2-01): 1 = an
 * open window node at depth >= 1 stays a PV node when the FI-29
 * upcoming-repetition bound raises alpha to beta - 1. Without it the node turns
 * into a zero-window node, the TT cutoffs, LMP and frontier futility apply, the
 * one quiet move that forces the draw can be dropped, and the node returns less
 * than the draw it has just proved (reproduced: 8/6k1/8/8/8/8/8/R5K1 after Ra2
 * Kg8, root Ra1 at depth 2 with alpha -51 returns +626, with alpha -52 it
 * returns -50). It needs an exact 1 cp match of the parent's alpha with the
 * draw score, so it is rare. A depth-0 node is not covered: it goes to qsearch.
 * 2 (audit finding LEAD-01) = 1, and a depth-0 node with that raise never
 * returns less than the draw: qsearch tries captures and promotions only, so it
 * cannot find the quiet repeating move and returned its stand-pat or its best
 * capture instead (same position, root depth 1, alpha -60: +591 where -50 is
 * right). This needs no 1 cp match, any open window around the draw score will
 * do. Like the hard return of FI-29 it trusts upcoming_repetition, which does
 * not test for a pinned mover.
 * 0 = node-exact with the code before it. */
static int g_cycle_pv = 0;
void set_cycle_pv(int v) { g_cycle_pv = v < 0 ? 0 : v > 2 ? 2 : v; }
/* g_seval: in SearchTLS */            /* FB-26 headroom */

/* P-26: runtime-tunable selectivity constants. Defaults are the shipped v34
 * values (formerly #defines, verified node-exact after the conversion);
 * chess-tuning-tools drives them through cuci.py's UCI options. The setters
 * are meant for engine startup / setoption time, not mid-search. */
/* FB-56: ONE source of truth for the P-26 defaults. They were typed out
 * independently here, in cengine.py's class attributes and in cuci.py, and
 * P-26's own sweep concluded these sit on a PLATEAU -- so a drift between the
 * three would be invisible in play and would silently mean the A/B harness and
 * the UCI host were running different engines. The macros below feed BOTH the
 * mutable globals and the exported default table, so the two cannot diverge,
 * and cs_p26_default() lets Python assert against the compiled values rather
 * than re-typing them. */
#define P26_RFP_MARGIN   60             /* v72 tune, like the five below that
                                         * differ from v34; see cengine.py */
#define P26_RFP_DEPTH     6
#define P26_FUT_MARGIN  169
#define P26_DELTA_MARGIN 259
#define P26_LMP1          6
#define P26_LMP2         10
#define P26_LMP3         14
/* P26_NULL_BASE_X100 and P26_NULL_DIV_X100: above, with the tune constants */
#define P26_LMR_DIV_X100 163            /* g_lmr_div * 100, integer transport */

static int g_rfp_margin   = P26_RFP_MARGIN;   /* per ply, reverse-futility */
static int g_rfp_depth    = P26_RFP_DEPTH;    /* RFP fires at depth <= this */
static int g_fut_margin   = P26_FUT_MARGIN;   /* frontier futility */
static int g_delta_margin = P26_DELTA_MARGIN; /* qsearch delta pruning */
static int g_lmp[4]       = {0, P26_LMP1, P26_LMP2, P26_LMP3};  /* depth 1..3 */
static double g_lmr_div   = P26_LMR_DIV_X100 / 100.0;  /* 0.75+ln(d)ln(m)/div */

/* Compiled-in defaults, immutable: the setters move the globals above, never
 * this table, so a caller can read the shipped value at any time. */
static const int P26_DEFAULT[] = {
    P26_RFP_MARGIN, P26_RFP_DEPTH, P26_FUT_MARGIN, P26_DELTA_MARGIN,
    P26_LMP1, P26_LMP2, P26_LMP3, P26_NULL_BASE_X100, P26_NULL_DIV_X100,
    P26_LMR_DIV_X100,
};
int cs_p26_default(int i)
{
    return (i >= 0 && i < (int)(sizeof(P26_DEFAULT) / sizeof(P26_DEFAULT[0])))
           ? P26_DEFAULT[i] : -1;
}
int cs_p26_count(void)
{
    return (int)(sizeof(P26_DEFAULT) / sizeof(P26_DEFAULT[0]));
}

/* FI-24(a)+(b) (armed for the thirty-first 50+0.20-equivalent campaign, vs
 * Old Engine/51 -- the null-move refinement batch, two toggles one campaign
 * per the entry's pre-registration; both null-mechanism family):
 *  (a) g_null_nodouble -- forbid null-after-null: the parent's null is
 *      visible as the prev12==0xFFFFFFFF sentinel, and two stand-pats in a
 *      row prove nothing new while hiding zugzwang two plies deep.
 *  (b) g_null_evalr -- grow the null reduction R when the static eval is
 *      far above beta (R += (prune_eval-beta)/NULL_EVAL_DIV, capped +2): deep nulls
 *      only at clearly-winning nodes, so the shallow-null population is
 *      untouched (the measured NULL_BASE 2->3 cliff -- +17.5% fixed-depth
 *      nodes from losing shallow null coverage -- cannot recur here).
 * Both 0 = off = v51 node-exact. NOT correctness-class: revert on null. */
static int g_null_nodouble = 0;
void set_null_nodouble(int v) { g_null_nodouble = v ? 1 : 0; }
static int g_null_evalr = 0;
void set_null_evalr(int v) { g_null_evalr = v ? 1 : 0; }
void set_rfp(int margin, int depth)  { g_rfp_margin = margin; g_rfp_depth = depth; }
/* RFP_DEEP_STEP (31.12.2026, UNMEASURED in games; see cengine.py): the margin
 * grows by g_rfp_margin per ply for 2 plies, then by this. 0 = one slope. */
static int g_rfp_deep_step = 0;
void set_rfp_deep_step(int v) { g_rfp_deep_step = v; }
static inline int rfp_margin(int plies)          /* plies = depth - improving */
{
    if (g_rfp_deep_step && plies > 2)
        return 2 * g_rfp_margin + g_rfp_deep_step * (plies - 2);
    return g_rfp_margin * plies;
}
void set_fut_margin(int v)           { g_fut_margin = v; }
void set_delta_margin(int v)         { g_delta_margin = v; }
void set_lmp(int d1, int d2, int d3) { g_lmp[1] = d1; g_lmp[2] = d2; g_lmp[3] = d3; }

static int g_lmr[64][64];
static int g_lmr_ready = 0;
static void init_lmr(void)
{
    for (int d = 1; d < 64; d++)
        for (int m = 1; m < 64; m++)
            g_lmr[d][m] = (int)(g_tn[TN_LMR_BASE] / 100.0
                              + log((double)d) * log((double)m) / g_lmr_div);
    g_lmr_ready = 1;
}
void set_lmr_div(int x100) { if (x100 < 25) x100 = 25;   /* FB-26: /0 UB */
                             g_lmr_div = x100 / 100.0; init_lmr(); }

/* null move: pass the turn, clear the (single-move) ep right. */
static inline void make_null(Board* b)
{
    b->key ^= Z_TURN ^ Z_EP[b->ep + 1];      /* FI-01: Z_EP[0] == 0 */
    b->turn ^= 1; b->ep = -1;
}

/* side has a knight/bishop/rook/queen (null-move zugzwang guard). */
static inline int has_non_pawn(const Board* b, int side)
{
    return (b->knights | b->bishops | b->rooks | b->queens) & b->occ[side] ? 1 : 0;
}

/* FI-15 NNUE (Phases 1-5 BUILT-DORMANT 2026-07-18): the entire NNUE side --
 * weight loader, KA8T feature extraction, T16 threat encoding, F49-31
 * per-thread ply-indexed accumulator stack, NEON+scalar quantized forward --
 * lives in NNUE/nnue.c, single-TU-included here (no build change, full
 * cross-inlining; snapshots' csearch.c predates the include and is
 * untouched). Everything is behind g_use_nnue (set_use_nnue, default 0 =
 * v50 byte-exact; the driver attr is cengine.USE_NNUE). Hybrid rules and
 * the frozen architecture: DESIGN_nnue.md "Phase 1 spec".
 * The opt-ins below select code the Old Engine snapshots (which include
 * this same file) must NOT get: the lazy accumulator, the 512-wide
 * accumulator cap, the huge-page w1 and the pawn-pair inputs (N8, read only
 * when a feature-set-2 net is loaded). */
#define NN_LAZY_ACC 1
#define NN_H_MAX 512            /* accept accumulator widths up to 512 */
#define NN_HP_ALLOC 1
#define NN_PAIRS 1
#define NN_FAST_FWD 1           /* the fused forward pass (arm64 dotprod) */
#define NN_THREAD_ARG 1         /* thread state as a parameter */
#define NN_FAST_X86 1           /* the AVX2 kernels. Its own macro: snapshots
                                 * 71 and 72 define NN_FAST_FWD, and a match
                                 * against 72 must meet 72's speed */
#include "NNUE/nnue.c"

/* --- Phase-3 step 4: quiescence --------------------------------------- *
 * Resolve noisy moves (captures + promotions) at the leaves so the static
 * eval isn't fooled by a pending exchange. Stand-pat, SEE-pruned losing
 * captures, delta pruning; when in check, search ALL evasions (never
 * stand-pat out of a mate). Fail-soft. */
static int g_qsearch = 1;
void set_qsearch(int v) { g_qsearch = v; }

/* P-22: qsearch generates noisy moves only (gen_noisy) instead of all legal
 * moves and skipping the quiets -- the hottest loop in the engine stops
 * paying for moves it never searches. NODE-IDENTICAL by construction (same
 * noisy subset, same relative order, stalemate semantics preserved via
 * has_legal_quiet); set_qgen(0) restores the full-gen code path. */
static int g_qgen = 1;
void set_qgen(int v) { g_qgen = v; }

/* P-46: lazy qsearch generation -- eval + stand-pat run BEFORE movegen, so
 * the many nodes that exit at stand-pat never pay for generation at all.
 * Needs P-22's gen_noisy/has_legal_quiet split (hence gated on g_qgen too);
 * value-identical at every node => node-identical trees, pure speed.
 * set_qs_lazy(0) restores the v35 order (gen first). */
static int g_qs_lazy = 1;
void set_qs_lazy(int v) { g_qs_lazy = v; }

/* FI-67: TT-move-first stage in the lazy qsearch path. When the TT move
 * validates legal (move_from_key -- the negamax stager's filter), search it
 * BEFORE gen_noisy/order_moves; on a beta cutoff neither ever runs. The
 * savings population is only bound-mismatch TT hits: the depth-ungated value
 * cutoff above already returns before movegen on most cut-capable nodes.
 * Gates replicate the move loop VERBATIM (quiet-skip, Q-02 mover>victim SEE
 * with fresh SEE since the reconstructed word is untagged, delta prune on
 * pure captures ONLY -- promos are exempt in the loop, and FI-51's TT-move
 * exemption when armed), so toggled ON is node-identical: any bench-
 * signature drift is a bug. 0 = v53 byte-exact. */
static int g_qs_ttfirst = 0;
void set_qs_ttfirst(int v) { g_qs_ttfirst = v; }


/* P-44: quiescence TT probe/store. The node majority lives in qsearch, and
 * until now it never touched the transposition table: every qsearch node
 * recomputed the full static eval and re-resolved exchanges the warm P-14
 * table had already seen. Probe BEFORE movegen/eval (a hit skips the whole
 * node); any stored depth cuts here (negamax stores depth>=1, qsearch 0).
 * Stores go in at depth 0 with the gen-aware rule, so a qsearch entry can
 * never displace a same-key negamax entry (depth-preferred) -- it fills
 * empty/stale slots. The TT move also seeds qsearch ordering. Same
 * ply-relative mate encoding as negamax. set_qs_tt(0) = tip minus P-44's
 * search node-exactly.
 * CONFIRMED into v35 (2026-07-10): isolation A/B vs the P-22 base (both
 * sides equally fast) +8.06 +/-6.8 over 10k @45+0.1, CI clear of zero --
 * the persistent warm table across a game delivered what the flat
 * cold-ladder time-to-depth bench could not show. */
static int g_qs_tt = 1;
void set_qs_tt(int v) { g_qs_tt = v; }

/* FI-08 (Q-03, LIVE CANDIDATE): P-14 proved the warm cross-move table is
 * the engine's most valuable asset (+23.5); P-44's depth-0 qsearch stores
 * erode it a little every move, because a different-key OLD-GENERATION
 * entry is freely replaceable no matter how deep it is -- a depth-12
 * entry from the previous move's search can be evicted by a stand-pat
 * cutoff. Guard: old-gen entries are replaceable by a qsearch store only
 * up to this depth. -1 = off (v40's rule: old-gen always replaceable).
 * Cold-TT fixed-depth trees are UNAFFECTED either way (after a reset the
 * only old-gen entries are zeroed slots, depth 0). */
static int g_qs_evict_max = -1;
void set_qs_evict_max(int v) { g_qs_evict_max = v; }

/* CB-02 (LIVE CANDIDATE, ninth 50+0.20 campaign, A/B vs Old Engine/40
 * pending): correctness batch #4, keep-on-null class like CB-01 --
 *  (a) FB-22: the null-move TT store obeys the replacement policy instead
 *      of clobbering deeper entries (and keeps a same-key entry's move),
 *  (b) FI-27.1: qsearch applies the 50-move rule (completes CB-01's
 *      draw set; same !in_chk semantics as negamax),
 *  (c) FI-24c: deep null cutoffs (depth >= 10) are verified with a
 *      reduced NO-NULL search -- zugzwang/fortress insurance that
 *      has_non_pawn alone cannot provide (g_no_null suppresses null
 *      moves for the whole verification subtree, Heinz-style).
 * The driver half (FB-23, cengine.CB2) rides the same class attr:
 * root fail-high moves are adopted+promoted across aspiration calls.
 * 0 = v40 node-exact. */
static int g_cb2 = 0;
/* g_no_null: in SearchTLS */
void set_cb2(int v) { g_cb2 = v; }

/* NV-01 (LIVE CANDIDATE, eleventh 50+0.20 campaign): isolate CB-02(c).
 * The deep-null verification search is the only COSTLY component of the
 * CB-02 batch (~+47% d12 nodes, ~one ply of nodes-to-depth) and modern
 * top engines dropped verification years ago (has_non_pawn + TT cover
 * zugzwang well enough). The candidate is verification OFF (cengine
 * pushes NULL_VERIFY=False); 1 = v41/v42's verifying search exactly. */
static int g_null_verify = 1;
void set_null_verify(int v) { g_null_verify = v; }

/* FI-04 (LIVE CANDIDATE, twelfth 50+0.20 campaign): history-based LMR --
 * the one search-formula idea ALL FIVE v39+ audits proposed independently.
 * The quiet's own butterfly history (already maintained for ordering) nudges
 * its reduction: well-scoring quiets reduce one less, badly-scoring ones one
 * more. A move-QUALITY feature at fixed depth (P-23's paying family), not a
 * depth-chaser; the divisor is the runtime knob (adj = hist/div clamped to
 * +/-1; HIST_MAX=16384, div 8192 => adj != 0 only on strong signals).
 * 0 = off = v43 node-exact. */
static int g_lmr_hist = 0;
void set_lmr_hist(int v) { g_lmr_hist = v; }

/* FI-25 (armed for the fourteenth 50+0.20 A/B, vs Old Engine/44): use the
 * TT's SEARCH value as a pruning-eval sharpener. FI-03 reuses the cached
 * STATIC eval; the entry's search value is strictly better information
 * whenever its bound applies (LOWER above / UPPER below the static eval,
 * EXACT always) -- prunes both more accurately and less wrongly at the
 * same depth, Stockfish-family practice. Non-mate values only (mate scores
 * are ply-dependent); the sharpened value feeds RFP / null-move / frontier
 * futility ONLY -- static_eval itself stays raw for the FI-03 TT cache and
 * the P-04 eval stack (exactness invariants). 0 = off = v44 node-exact. */
static int g_tt_eval_sharpen = 0;
void set_tt_eval_sharpen(int v) { g_tt_eval_sharpen = v; }

/* FI-30 (armed for the twenty-second 50+0.20 A/B, vs Old Engine/47):
 * (a) qsearch TT-value stand-pat sharpener -- FI-25's exact rule applied at
 * the tree's most populous node type. When the qsearch TT probe hits but the
 * bound does not cut, the entry's SEARCH value replaces the static eval as
 * the stand-pat wherever the bound provably improves it (LOWER above /
 * UPPER below / EXACT always; non-mate values only). Feeds the stand-pat
 * beta cutoff, the best-init/alpha raise, and the delta-pruning base. The
 * FI-03 TT-eval cache keeps the RAW static eval (raw_stand -- the same
 * exactness split FI-25 uses for static_eval vs prune_eval).
 * (b) keep-move rider: a stand-pat cutoff stores move 0; the same-key
 * replace rule then deletes a stored best move for zero information gain --
 * FB-22's shipped keep-the-move rule (negamax null store) applied to
 * qs_tt_store. 0/0 = off = v47 node-exact. */
static int g_qs_tt_sharpen = 0;
void set_qs_tt_sharpen(int v) { g_qs_tt_sharpen = v; }
static int g_qs_keep_move = 0;
void set_qs_keep_move(int v) { g_qs_keep_move = v; }

/* FI-18 SEE-pruning of losing captures: DELETED 2026-07-27 (FI-91 wave 2).
 * REJECTED -1.25 and recorded do-not-retry -- FI-64's diagnosis explains why:
 * badcap subtrees already fail low fast on their own, so pruning them buys
 * nothing the search was not already getting. set_see_prune kept as an
 * accepted no-op; the mechanism is in git history. */
void set_see_prune(int v) { (void)v; }

/* FI-38, CAPTURES half (2026-09-10): depth-scaled SEE pruning. Where FI-18
 * pruned every SEE-losing capture on the sign alone and lost, this prunes
 * one only when the loss exceeds K cp per ply of remaining depth, and only at
 * depth <= 6 -- a shallow sacrifice survives, a hopeless one does not.
 * Audit scratch build, d12 at HEAD defaults: K=25 -19.4% nodes cold, -22.3%
 * retained. The quiets half is a separate toggle and a separate slot.
 * 0 = off = node-exact. */
static int g_see_scaled = 0;
void set_see_scaled(int k) { g_see_scaled = k > 0 ? k : 0; }

/* FI-38 QUIETS half: a quiet move at depth <= 4 is pruned when the mover
 * would lose more than K2 * depth^2 by landing on its square (see_quiet --
 * see() itself returns 0 for any non-capture, which is why this half needed
 * its own SEE). Separate toggle and separate slot from the captures half.
 * 0 = off = node-exact. */
static int g_see_quiet = 0;
void set_see_quiet(int k2) { g_see_quiet = k2 > 0 ? k2 : 0; }

/* FI-06 (armed for the sixteenth 50+0.20 A/B, vs Old Engine/45): root-move
 * ordering by prior-iteration subtree node counts + warm-TT seed for
 * iteration 1. Root-only bookkeeping, zero per-node cost: after a
 * completed iteration the MAIN thread records how many nodes each root
 * move's subtree ate; the next iteration (same root position) keeps the
 * PV/prev move first and orders the rest by those counts descending -- a
 * fail-low move that still ate a big tree is the likeliest refutation
 * candidate, so trying it earlier tightens alpha sooner and shrinks the
 * aspiration re-searches. When the driver has no prev_key yet (iteration
 * 1 of a fresh game move), the ordering seeds from the persistent TT's
 * stored best move (P-14's warm asset, one probe). Helpers never read or
 * write the tables (g_is_helper guard): no shared-state race, and their
 * deliberately-diverse ordering stays v45. 0 = off = v45 node-exact. */
static int g_root_order = 0;
static uint64_t g_ro_key = 0;              /* root position the data is for */
static int g_ro_n = 0;
static uint16_t g_ro_mv[256];              /* 15-bit move keys */
static uint64_t g_ro_cnt[256];             /* their subtree node counts */
void set_root_order(int v) { g_root_order = v; g_ro_key = 0; g_ro_n = 0; }

/* MultiPV support (host-level feature, abi 10): a root-move EXCLUSION list.
 * The driver finds line 1 normally, then re-searches with the better lines'
 * first moves excluded to get lines 2..k -- the warm TT makes those
 * re-searches cheap. Empty list (the default, and everything match play
 * ever uses) is a single `if (g_rx_n)` that never fires: node-exact, no
 * toggle needed. While exclusions are active the root TT store and the
 * FI-06 recorder are suppressed -- a 2nd-best result must never clobber
 * the root's real TT entry (P-14's warm asset / prev-iteration ordering).
 * Helpers see the same list (process-wide, set between searches): correct
 * for MultiPV, inert otherwise. */
static uint16_t g_rx[256];      /* FI-45: searchmoves inverts a whitelist,
                                 * so exclusions can approach the legal-move
                                 * count -- 16 was sized for MultiPV only */
static int g_rx_n = 0;

/* NODE_TM: the main thread's nodes per root move, summed over every
 * iteration of the current game move (reset by cs_search_begin). The
 * driver reads the share that went to the best move after each completed
 * iteration (cs_root_node_frac) and scales its soft stop with it. Pure
 * bookkeeping: the search never reads it, so it is node-exact always.
 * Helpers and MultiPV-excluded searches do not count. */
static uint16_t g_tm_mv[256];
static uint64_t g_tm_cnt[256];
static int g_tm_n = 0;
static uint64_t g_tm_total = 0;
static void tm_add(uint32_t m, uint64_t nodes)
{
    uint16_t k = (uint16_t)(m & 0x7FFF);
    g_tm_total += nodes;
    for (int i = 0; i < g_tm_n; i++)
        if (g_tm_mv[i] == k) { g_tm_cnt[i] += nodes; return; }
    if (g_tm_n < 256) { g_tm_mv[g_tm_n] = k; g_tm_cnt[g_tm_n++] = nodes; }
}
/* share of this game move's root nodes spent on move `key` (15-bit), or -1
 * when nothing was counted yet */
double cs_root_node_frac(uint32_t key)
{
    if (!g_tm_total) return -1.0;
    uint16_t k = (uint16_t)(key & 0x7FFF);
    for (int i = 0; i < g_tm_n; i++)
        if (g_tm_mv[i] == k) return (double)g_tm_cnt[i] / (double)g_tm_total;
    return 0.0;
}
void root_exclude_clear(void) { g_rx_n = 0; }
void root_exclude_add(int key15)
{
    if (g_rx_n < 256) g_rx[g_rx_n++] = (uint16_t)(key15 & 0x7FFF);
}

/* FI-23 history-driven quiet pruning: DELETED 2026-07-27 (FI-91 wave 2).
 * REJECTED -5.23. The history-refinement vein is 0-for-4 and closed, and the
 * armed threshold was itself a compromise: the spec's HIST_MAX/2 = 8192
 * measured as a DEAD GATE because cs_search_begin zeroes g_history every move,
 * so within one search it rarely swings past a few hundred. set_hist_prune
 * kept as an accepted no-op; mechanism in git history. */
void set_hist_prune(int v) { (void)v; }

/* FI-50/51/52 (qsearch-TT batch, armed for the twenty-fourth 50+0.20 A/B vs
 * Old Engine/49 -- the FI-30 lineage, three non-overlapping toggles ganged as
 * one campaign per the grouped-toggle precedent FI-30 set):
 *   FI-50 g_qs_beta_narrow -- narrow beta from a TT_UPPER qsearch hit, the
 *         CB-01(e) alpha-narrow's mirror (negamax has done both since 2597-98).
 *   FI-51 g_qs_ttm_exempt  -- the qsearch TT move is immune to the losing-SEE
 *         skip and delta pruning: a nonzero stored bm beat stand-pat at store
 *         time, so the search-proven refutation must not be statically tossed.
 *   FI-52 g_qs_chk_d1      -- in-check RESOLVED qsearch stores tagged depth 1
 *         (structurally the same node a depth-1 in-check negamax node searches),
 *         so negamax's TT_DEPTH>=depth gate can cut directly from them.
 * All three 0 = off = v49 node-exact. */
static int g_qs_beta_narrow = 0;
void set_qs_beta_narrow(int v) { g_qs_beta_narrow = v ? 1 : 0; }
static int g_qs_ttm_exempt = 0;
void set_qs_ttm_exempt(int v) { g_qs_ttm_exempt = v ? 1 : 0; }
static int g_qs_chk_d1 = 0;
void set_qs_chk_d1(int v) { g_qs_chk_d1 = v ? 1 : 0; }

/* FI-63 (armed for the thirty-second campaign, vs Old Engine/52): SF-style
 * quietCheckEvasions. In-check qsearch nodes are the last node population
 * with ZERO pruning -- they fan out through perpetual/spite-check lines
 * where the 3rd+ quiet evasion, ordered behind TT/killer-quality moves,
 * virtually never improves on the first two. After N fully-searched quiet
 * evasions, skip the rest; captures and promotion evasions are ALWAYS
 * searched. Mate guard: the cap never applies while every searched evasion
 * still loses to mate (best <= -MATE_THRESH), so a mate score can never be
 * concluded from a pruned move set. Known unsoundness (delta-pruning
 * class): a capped fail-low node stores TT_UPPER at the searched best,
 * which is a wrong-way bound if a skipped evasion was better -- paired
 * matetrack is the PRIMARY gate, not a formality. 0 = off = v52
 * node-exact (repo 0-means-off convention); armed value 2. */
static int g_qs_evasion_cap = 0;
void set_qs_evasion_cap(int v) { g_qs_evasion_cap = v < 0 ? 0 : v; }

/* FI-59 (killers/malus batch, armed for the thirty-second campaign vs Old
 * Engine/52): ply-2 killer reuse. Warm-start an untouched killer slot from
 * two plies up (same side to move) at first touch -- one bounded 8-byte
 * copy per node, no new table/stage/band, so the existing emission and
 * dedup machinery handles the inherited keys identically on BOTH the
 * staged and array paths (P-23 stream identity by construction). After a
 * null move ply-2 is the opponent's slot: ordering noise only, and
 * move_from_key re-validates legality at emission. The inherited write
 * persists for the rest of the search (later ply-2 updates do not
 * re-propagate) -- intended. 0 = off = v52 node-exact (no write occurs). */
static int g_killer_inherit = 0;
void set_killer_inherit(int v) { g_killer_inherit = v ? 1 : 0; }

/* FI-60 (same batch): quiet-history malus on ALL beta cutoffs. Today only a
 * QUIET cutter sweeps -depth*depth (-hist_bonus(depth) with HIST_BONUS on)
 * over the tried quiets; when a bad
 * capture or promotion cuts, the quiets that already failed keep their
 * history untouched. This extends the malus to those cutoffs (the cutter is
 * NOT in quiets[], so the bound is nq, not nq-1). No bonus to the cutter
 * (that is FI-05 capture history, separate), no killer/counter write --
 * those stay quiet-only. Ordering-only mutation: no TT/FI-03 exactness
 * exposure. Honest ceiling: staged ordering searches good captures at i=0
 * with nq==0, so this only fires on bad-cap/promo cutoffs AFTER quiets were
 * tried. 0 = off = v52 node-exact. */
static int g_quiet_malus_all = 0;
void set_quiet_malus_all(int v) { g_quiet_malus_all = v ? 1 : 0; }

/* P-33 singular extensions: DELETED 2026-07-27 (FI-91 wave 2).
 *
 * CLOSED pre-A/B 2026-07-21 on two independent matetrack failures, -34 both
 * times -- with AND without an independent extension budget, so the loss was
 * intrinsic: in mate lines the mating move often is NOT the TT move, and
 * extending the TT move steals depth from the move that mates. That
 * reproduced the Python-era null/negative verdict at depth ~19. Recorded
 * do-not-retry without a DIFFERENT extension rule.
 *
 * Deleting it takes a per-node `excluded` read, two `&& !excluded` conjuncts
 * off the TT-cutoff arms, a per-move exclusion skip, a CS_MAXPLY+8 __thread
 * array -- and the `seb` parameter off negamax at all eleven call sites,
 * which is an argument register back on the hottest function in the file.
 *
 * The three set_* below are kept as ACCEPTED NO-OPS so csearch_abi() does not
 * move and a stale .so cannot crash a caller (the set_xray_mob /
 * set_wrongbishop pattern). The mechanism, its sweep and both matetrack
 * failures are in git history.
 */
void set_singular(int v)                   { (void)v; }
void set_singular_params(int a, int b_)    { (void)a; (void)b_; }
void set_singular_budget(int v)            { (void)v; }

/* FI-48 (armed for the twenty-fifth 50+0.20 A/B, vs Old Engine/49):
 * flag-aware TT replacement. All three same-key store sites are flag-blind,
 * so an equal-depth bound-only store (qsearch stand-pat LOWERs, unproven
 * CB-02 null LOWERs, negamax UPPER/LOWER results) overwrites a fully
 * resolved EXACT entry of the same position -- FI-30(b) rescues only the
 * move, not the flag and value. Level 1: same-key shield -- keep the
 * incumbent when it is EXACT, at least as deep, and the incoming flag is a
 * bound. Level 2 rider (not armed): +2 effective-depth bonus for EXACT
 * incumbents in the cross-key current-gen replace test. Skipping a store
 * never changes a returned value, so 0 = off = v49 node-exact. NOT
 * correctness-class (SF's tuned policy is the opposite -- recency wins):
 * revert on null. */
static int g_tt_keep_exact = 0;
void set_tt_keep_exact(int v) { g_tt_keep_exact = v < 0 ? 0 : v; }

static inline int tt_exact_shield(TTEntry cur, int new_depth, int new_flag)
{   /* same-key path only */
    return g_tt_keep_exact && TT_FLAG(cur) == TT_EXACT
        && new_flag != TT_EXACT && TT_DEPTH(cur) >= new_depth;
}
static inline int tt_exact_bonus(TTEntry cur)
{   return (g_tt_keep_exact >= 2 && TT_FLAG(cur) == TT_EXACT) ? 2 : 0; }

/* FI-49 (armed for the twenty-fifth 50+0.20 A/B, vs Old Engine/49):
 * TT fail-high depth tightening, matching current Stockfish -- an
 * equal-depth TT_LOWER whose value would cut (v >= beta) needs one ply
 * more stored depth before the cutoff/narrowing block fires; fail-high
 * scores are unstable at equal depth. EXACT entries and narrowing-only
 * LOWER hits (v < beta) are untouched, PV nodes were already skipped
 * (PV-02). 0 = off = v49 node-exact. NOT correctness-class: revert on
 * null. */
static int g_tt_fh_tight = 0;
void set_tt_fh_tight(int v) { g_tt_fh_tight = v ? 1 : 0; }

/* FI-53 (BUILT-DORMANT, arm after the FI-49 verdict): rule50 TT staleness
 * guard. A decisive-but-non-mate TT value stored at a low halfmove clock is
 * stale near the 50-move horizon -- the win it promises may no longer be
 * convertible before the rule draw. At hmc >= 90 refuse the TT value
 * cutoff/narrowing (negamax block + qsearch bound-return block) for values
 * |v| >= 500cp below MATE_THRESH, falling through to real search. Mate
 * scores and quiet values still cut, so mate finds are never lost by
 * construction; TT-move ordering and the FI-03/FI-25/FI-30 field reads are
 * untouched. Pre-registered partial coverage: FI-25/FI-30 sharpening still
 * consumes stale values inside the window. 0 = off = v49 node-exact. */
static int g_tt_r50 = 0;
void set_tt_r50(int v) { g_tt_r50 = v ? 1 : 0; }

/* R50_CHECK_DRAW (bug hunt 07.11.2026; cengine turns it ON since
 * 20.11.2026, adopted as a rules fix without an A/B): at hmc >= 100 a node
 * in check with a legal evasion is a draw (FIDE, Stockfish, and match.py's
 * own arbiter), but both draw sites below skip in-check nodes, so a
 * capturing evasion resets the clock and the line is searched as if the
 * game went on. Measured with the fix in a scratch build:
 * r6k/6pp/7N/8/2Q5/8/8/6K1 w - - 99 80 d8 read "mate 2" (Qg8+ at hmc 100
 * is not mate) and becomes cp -50; r6k/p5pp/7N/8/2Q5/8/8/6K1 b - - 98 80
 * d14 played g7h6 at cp -1188 and plays a8f8 at cp +50. Bench never
 * reaches hmc 100, so it is 593,598 either way. 0 = the pre-fix rule. */
static int g_r50_chk = 0;
void set_r50_check_draw(int v) { g_r50_chk = v ? 1 : 0; }
static inline int r50_draw(const Board* b, int hmc, int in_chk)
{
    if (hmc < 100) return 0;
    if (!in_chk) return 1;
    if (!g_r50_chk) return 0;
    uint32_t mv[256];
    return gen_legal(b, mv) > 0;     /* checkmate still outranks the rule */
}
#define R50_TT_HMC   90                /* SF-classic window: hmc 90..99 */
#define R50_DECISIVE 500               /* decisive-but-non-mate filter */
static inline int tt_r50_stale(int hmc, int v)
{
    return g_tt_r50 && hmc >= R50_TT_HMC
        && v > -MATE_THRESH && v < MATE_THRESH        /* mates still cut */
        && (v >= R50_DECISIVE || v <= -R50_DECISIVE); /* quiet vals still cut */
}
/* TT_MATE_R50 (bug hunt 21.11.2026; cengine turns it ON since
 * 21.11.2026): the key carries no
 * 50-move clock and TT_KEEP_WARM keeps entries all game, so a "mated in k"
 * stored at a low clock was replayed where k plies no longer fit before the
 * draw. Repro: 8/7k/1p6/p6K/P7/8/8/4Q3 b - - 97 120 after the three king-move
 * children were searched at hmc 1 plays b6b5 (mate -3) instead of the draw
 * (h7g7, cold TT). On, a stored mate needing more plies than 100 - hmc does
 * not cut; the TT move is still used. raw = the stored, node-relative value.
 * Conservative: a mate that runs through a zeroing move is skipped too. */
static int g_tt_mate_r50 = 0;
void set_tt_mate_r50(int v) { g_tt_mate_r50 = v ? 1 : 0; }
/* NULL_R50_GATE (bug hunt 21.11.2026; screened 24.12.2026 vs v70: no gain,
 * -3.20 +/- 4.0 over 10,000 games at 1.75M nodes, LLR -2.484): the null move
 * passes
 * hmc 0 to its child (right for the repetition window, wrong for the
 * 50-move clock), so the 50-move draw is invisible inside null subtrees and
 * the side ahead nulls its way past a defender's drawing move. Repro:
 * 1kr5/8/7n/4p3/4P2p/1P5P/4B3/4K3 w - - 95 35 d14 plays e2c4 at -439, where
 * Kd2 holds the draw. On, no null move at hmc >= R50_TT_HMC (90). Ceiling:
 * the gate, not a second clock carried through the null; build that if the
 * A/B wants a principled version. */
static int g_null_r50 = 0;
void set_null_r50(int v) { g_null_r50 = v ? 1 : 0; }
static inline int tt_mate_r50_stale(int hmc, int raw)
{
    int a = raw < 0 ? -raw : raw;
    return g_tt_mate_r50 && a >= MATE_THRESH && (CS_INF - a) > 100 - hmc;
}

/* FI-54 (BUILT-DORMANT, arm after the FI-49 verdict): depth-independent TT
 * mate handling -- a forced mate/stalemate is depth-invariant. Store side
 * (set_term_store): the three terminal returns that today skip the TT store
 * (negamax staged-exhaust, negamax n==0, qsearch evasion checkmate) write a
 * TT_EXACT entry at sentinel depth 200 (> any real draft, wins every
 * depth-preferred replace), mate values ply-encoded, stalemate 0,
 * TT_EVAL_NONE (never a fake FI-03 eval). Probe side (set_tt_mate_cut): a
 * second negamax cutoff arm fires even when TT_DEPTH(e) < depth iff the
 * ply-adjusted value is mate-range and the bound proves it; PV nodes
 * skipped (PV-01 mate lines). Rule draws are decided before the probe in
 * both searches, so a permanent entry cannot mask a draw at the probing
 * node; the residual GHI exposure (a propagated mate resting on a
 * repetition claimable from the current path) lives only in the probe arm
 * and matches Stockfish's accepted tradeoff. Both 0 = off = v49
 * node-exact. */
static int g_term_store = 0;
void set_term_store(int v) { g_term_store = v ? 1 : 0; }
static int g_tt_mate_cut = 0;
void set_tt_mate_cut(int v) { g_tt_mate_cut = v ? 1 : 0; }

/* FI-56 (BUILT-DORMANT, arm after the FI-53/54 verdict): root-move LMR.
 * Deliberately overturns the long-standing "no reductions or pruning at
 * root" stance for LATE roots only: at depth >= 3, quiet non-promotion
 * root moves at index >= 4 that neither respond to check nor give check
 * are scouted at depth-1-R with R = g_lmr[depth][i]/2 (capped depth-2).
 * A reduced scout that beats alpha is re-searched at full depth
 * zero-window before the existing full-window re-search -- the standard
 * three-step cascade negamax already uses. Move 0 (PV move) is never
 * reduced; FB-23 adoption is untouched (best_move updates only after the
 * cascade completes at full depth). Known side effects (pre-registered):
 * FI-06 subtree counts shrink under reduction (dormant, relative order
 * only) and out_second becomes a shallower upper bound. 0 = off = v49
 * node-exact. NOT correctness-class: 2k screen mandatory before the 10k
 * (design-stance reversal), revert on null. */
static int g_root_lmr = 0;
void set_root_lmr(int v) { g_root_lmr = v ? 1 : 0; }

/* FI-55 (armed for the twenty-eighth 50+0.20 A/B, vs Old Engine/51): IIR
 * trigger extension. P-03 reduces only when there is NO TT move; this also
 * reduces when the TT move is WEAK ordering evidence -- a TT_UPPER entry
 * stored shallower than the current depth (the move is just whatever the
 * fail-low search last tried; it carries no cutoff evidence, so ordering
 * ahead is nearly as blind as a TT miss). Current-SF trigger form
 * (!ttMove || bound == UPPER); persistently-failing-low nodes re-fire the
 * reduction each visit (intended, matches SF). Existing IIR_MIN_DEPTH and
 * !in_chk gates kept. The F1 depth-gap sub-variant (tt_depth <= depth-4
 * regardless of flag) is deliberately NOT built -- follow-up slot only if
 * this form ships. 0 = off = v51 node-exact. NOT correctness-class:
 * revert on null. */
static int g_iir_weak = 0;
void set_iir_weak(int v) { g_iir_weak = v ? 1 : 0; }

/* FI-64 (armed for the twenty-ninth 50+0.20 A/B, vs Old Engine/51): LMR on
 * SEE-losing captures. Badcaps are ordered dead last (staged stage 6 /
 * ORD_BADCAP) and almost never best, yet each gets a full-depth zero-window
 * scout today; sharing the g_lmr reduction table trims the widest useless
 * subtrees. Reduction, NOT pruning (unlike the closed FI-18 vein): a
 * reduced badcap that fails high is re-searched at full depth by the
 * existing PVS ladder, so no move is ever lost -- deep sacrifices are seen
 * one iteration later at worst. Killer/history/counter updates stay
 * quiet-gated; the FI-04 history nudge is quiet-gated in the same edit
 * (butterfly history is quiet-only -- wrong on capture fromto squares if
 * FI-04 is ever armed). FI-18, which used to overlap at depth==3, is gone.
 * 0 = off = v51 node-exact. NOT correctness-class: revert on null. */
static int g_lmr_badcap = 0;
void set_lmr_badcap(int v) { g_lmr_badcap = v ? 1 : 0; }

static void tt_store_terminal(SearchTLS* const g_tls,
                              TTEntry* t, uint64_t key, int val, int ply)
{
    if (!g_term_store || !g_use_tt || t == NULL || CS_UNWINDING()) return;
    if (g_tt_ways == 2) t = tt_slot(key);   /* TT_WAYS: re-pick after the
                                             * subtree reshuffled the pair */
    int sv = val;
    if (sv >= MATE_THRESH) sv += ply;                /* node -> ply-relative */
    else if (sv <= -MATE_THRESH) sv -= ply;
    tt_store_raw(g_tls, t, key, sv, 0, 200, TT_EXACT, TT_EVAL_NONE, 0);
}

/* FB-12(c), the qsearch-store clobber, RESOLVED-AS-ACCEPTED 2026-07-25.
 *
 * Every TT store here is snapshot -> decide -> write, and under Lazy SMP
 * another thread can replace the slot between the decide and the write. So a
 * store can clobber an entry the replacement policy would have protected --
 * a deeper one, or a fresher generation. That is a LOGICAL race (TOCTOU),
 * not a data race: FB-12's atomics mean there is no UB and ThreadSanitizer
 * reports nothing (verified, testing/tsan_smp.c).
 *
 * ACCEPTED, deliberately. Closing it needs a compare-and-swap loop on key_x
 * in the hottest store path in the engine, and the damage it prevents is
 * bounded at "one TT entry lost" -- costing nodes, never correctness, since
 * a wrong entry cannot produce an illegal move (the TT move is matched
 * against generated moves, never played directly). Every strong engine makes
 * the same trade. g_qs_evict_max (FI-08) already bounds the worst case for
 * old-generation entries when it is armed.
 *
 * Written down so the next reader knows it was measured and chosen, not
 * missed -- and does not "fix" it with a CAS that costs NPS for nothing. */
static inline void qs_tt_store(SearchTLS* const g_tls,
                               TTEntry* t, uint64_t key, int val, int ply,
                               uint32_t move, int flag, int ev,
                               int depth)  /* FI-52: depth; FI-71: slot in */
{
    /* FI-71: the slot pointer is computed once at the probe and threaded
     * in -- every call site is inside `if (use_qtt ...)`, and g_tt cannot
     * change mid-search, so it is never NULL here. Byte-identical output. */
    if (g_tt_ways == 2) t = tt_slot(key);   /* TT_WAYS: the subtree may have
                                             * filled the pair since the probe */
    TTEntry cur = tt_snapshot(t);   /* FB-12 */
    uint64_t ck = cur.key_x ^ cur.d1 ^ cur.d2;
    int replace = (ck == key)
                ? (TT_DEPTH(cur) <= depth            /* was <= 0; == at depth 0 */
                   && !tt_exact_shield(cur, depth, flag))   /* FI-48 */
                : (TT_GEN(cur) != (int)(uint16_t)g_gen
                       ? (g_tt_deadtag && TT_PC(cur)
                          /* FI-115: an old entry with MORE men than the root
                           * is unreachable -- always take it. An old entry
                           * still reachable gets depth-protected instead of
                           * being clobbered on age alone. */
                          ? (TT_DEAD(cur)
                             || TT_DEPTH(cur) + tt_exact_bonus(cur) <= depth)
                          : (g_qs_evict_max < 0 || TT_DEPTH(cur) <= g_qs_evict_max))
                       : TT_DEPTH(cur) + tt_exact_bonus(cur) <= depth);
    if (!replace) return;
    int sv = val;
    if (sv >= MATE_THRESH) sv += ply;                /* node -> ply-relative */
    else if (sv <= -MATE_THRESH) sv -= ply;
    uint32_t mv = move & 0x7FFF;
    if (g_qs_keep_move && mv == 0 && ck == key)      /* FI-30(b): a move-0
                                                      * store must not delete
                                                      * a same-key entry's
                                                      * ordering asset */
        mv = TT_MOVE(cur) & 0x7FFF;
    tt_store_raw(g_tls, t, key, sv, mv, depth, flag, ev, 0);
}

/* FB-40: the FI-30(a) stand-pat sharpen rule, shared by both qsearch
 * branches (lazy P-46 path and the set_qs_lazy(0) ladder-pin path) -- the
 * two copies previously had to be edited in lockstep, and the non-lazy one
 * is exercised only in ladder node-exact runs, where a missed edit would
 * silently break value-identity instead of failing match play. */
static inline int qs_sharpen_stand(int stand, int qs_sh_flag, int qs_sh_val)
{
    /* FI-30(a): proven TT bound beats static eval for stand-pat. */
    if (g_qs_tt_sharpen && qs_sh_flag >= 0
            && qs_sh_val > -MATE_THRESH && qs_sh_val < MATE_THRESH) {
        if (qs_sh_flag == TT_EXACT
            || (qs_sh_flag == TT_LOWER && qs_sh_val > stand)
            || (qs_sh_flag == TT_UPPER && qs_sh_val < stand))
            return qs_sh_val;
    }
    return stand;
}

/* QS_NNUE (10.12.2026; cengine arms it by default since v69, +78.05 +/- 7.7
 * vs v68 over a fixed 3,200 games at 50+0.5): the net as qsearch's
 * stand-pat. Since FI-15 qsearch stood pat on the HCE: the net only shaped
 * negamax's pruning and the leaves were scored by a different eval. Armed,
 * qsearch's child sites record the accumulator delta (nn_push is a 16-byte
 * record, applied lazily, so a child that exits on the TT or a draw pays
 * nothing) and the stand-pat comes from nn_eval. The FI-03 eval cache then
 * holds one scale at every depth, so the F49-B02 origin gates step aside.
 * The old MLP project's -203/-273 came from a different, much weaker net.
 * Cost: one forward pass per evaluated qsearch node, the main NPS risk, so
 * the screen is TIMED. The FI-106 lazy bound is NOT applied here (one
 * variable); it is the obvious follow-up. 0 = off = v67 node-exact. */
static int g_qs_nnue = 0;
void set_qs_nnue(int v) { g_qs_nnue = v ? 1 : 0; }
static uint64_t g_qsv_evals = 0, g_qsv_bad = 0;
void qs_nnue_verify_stats(uint64_t* evals, uint64_t* bad)
{
    *evals = g_qsv_evals; *bad = g_qsv_bad;
}
static inline int qs_nn_on(void) { return g_qs_nnue && g_use_nnue; }
/* qsearch's static eval. In NNUE verify mode the slot this node reads is
 * compared with a full refresh of the board: nn_push's own check only proves
 * the deltas that were recorded, so this one catches a child site that
 * forgot to record one (the slot would silently hold a sibling's state). */
static int qs_static(SearchTLS* const g_tls, const Board* b, int ply)
{
    if (!qs_nn_on()) return eval_full_stm(b);
    NNThread* const g_nnt = g_tls->nn;
    int v = nn_eval(g_nnt, b, ply);
    if (g_nnue_verify) {
        NNAccum ref;
        int h = g_net.h;
        nn_acc_refresh_persp(b, &ref, WHITE);
        nn_acc_refresh_persp(b, &ref, BLACK);
        g_qsv_evals++;
        if (memcmp(ref.v[0], g_nn_acc[ply].v[0], (size_t)h * sizeof(int16_t))
            || memcmp(ref.v[1], g_nn_acc[ply].v[1], (size_t)h * sizeof(int16_t))
            || ref.mirror[0] != g_nn_acc[ply].mirror[0]
            || ref.mirror[1] != g_nn_acc[ply].mirror[1]
            || ref.bucket[0] != g_nn_acc[ply].bucket[0]
            || ref.bucket[1] != g_nn_acc[ply].bucket[1])
            g_qsv_bad++;
    }
    return v;
}

/* QS_LAZY (18.12.2026, screen ACCEPT +7.47 +/- 4.5 at 10+0.1 vs v69,
 * CONFIRMED in the three-change bundle +24.60 +/- 4.0, 10,000 games at 50+0.5; armed by v70): FI-106's lazy bound at the
 * qsearch stand-pat. v69 put the net there, so every evaluated qsearch node
 * now pays a forward pass; in negamax the same bound measured +13.84 +/- 6.4
 * (v59). When the free incremental eval (material + PST + tempo) is already
 * past beta or below alpha by the margin, the net is skipped and that value
 * stands pat. A lazy value only answers THIS window, so it is never written
 * to the FI-03 eval cache (raw_stand = TT_EVAL_NONE) and CORR_FULL does not
 * correct it. Only acts with QS_NNUE on (an HCE stand-pat is already cheap).
 * Margin 200 = the negamax default. 0 = off = v69 node-exact. */
static int g_qs_lazy_nnue = 0;
static int g_qs_lazy_margin = 200;
void set_qs_lazy_nnue(int on, int margin)
{
    g_qs_lazy_nnue = on ? 1 : 0;
    g_qs_lazy_margin = margin;
}
/* QS_LAZY_BOUND (21.12.2026, NULL 23.12.2026 vs v70: +1.32 +/- 3.9 over 10,000
 * games at 1.75M nodes, LLR +0.10, null bundle list 2): what the lazy
 * exit returns. The margin argues that the net is past the WINDOW, not past
 * `cheap`: over 111,136 lazy exits the net lay beyond the returned value in
 * 42% of the fail-lows and 12% of the fail-highs, and the parent stores that
 * value as a TT bound for later visits at other windows. 1 = return the bound
 * the margin supports, cheap - margin above beta and cheap + margin below
 * alpha (then false in 8.8% and 0.8%). A fail-low node goes on to its
 * captures, and delta pruning there reads the same value, so it prunes a
 * little less. Bench 683,814 -> 677,167. 0 = v70 node-exact. */
static int g_qs_lazy_bound = 0;
void set_qs_lazy_bound(int v) { g_qs_lazy_bound = v ? 1 : 0; }
static inline int qs_stand_eval(SearchTLS* const g_tls,
                                const Board* b, int ply, int alpha, int beta,
                                int* lazy, CfKeys* k)
{
    *lazy = 0;
    if (g_qs_lazy_nnue && qs_nn_on()) {
        int cheap = cheap_eval_stm(b);
        if ((cheap - g_qs_lazy_margin >= beta
                || cheap + g_qs_lazy_margin <= alpha)
                && !(g_lazy_cantwin && lazy_cw_zero(b, cheap))) {
            *lazy = 1;
            if (g_qs_lazy_bound)
                return cheap - g_qs_lazy_margin >= beta
                       ? cheap - g_qs_lazy_margin : cheap + g_qs_lazy_margin;
            return cheap;
        }
    }
    if (g_corr_full) *k = cf_keys_touch(g_tls, b);
    return qs_static(g_tls, b, ply);
}

/* FI-66: the PT-indexed piece array in apply_move requires pawns..kings
 * contiguous and in PT order. Fail the BUILD, not a match, if that moves. */
_Static_assert(offsetof(Board, kings) == offsetof(Board, pawns) + 5 * sizeof(uint64_t),
               "FI-66 PT-indexed piece array needs pawns..kings contiguous in PT order");
_Static_assert(offsetof(Board, knights) == offsetof(Board, pawns) + 1 * sizeof(uint64_t)
            && offsetof(Board, bishops) == offsetof(Board, pawns) + 2 * sizeof(uint64_t)
            && offsetof(Board, rooks)   == offsetof(Board, pawns) + 3 * sizeof(uint64_t)
            && offsetof(Board, queens)  == offsetof(Board, pawns) + 4 * sizeof(uint64_t),
               "FI-66 PT-indexed piece array needs exact PT order");

/* Two instances of the search. About 100 switches are read again and again in
 * qsearch and negamax, and each read is a load and a branch. Both bodies are
 * compiled twice: F = 0 reads the switches, F = 1 has the shipped values
 * below as constants. search_pick() takes F = 1 only when every switch has
 * its shipped value, so both instances search the same tree.
 * Measured with constants alone: +4.2% (clang 18), +4.6% (gcc 13).
 *
 * When a default changes in cengine.py, change it here too. Otherwise the
 * engine still plays the same moves, but in the slower instance;
 * testing/test_fast_search.py (part of selftest.py) reports it.
 *
 * A match that tests one of these switches must set FAST_SEARCH = False on
 * BOTH sides: only the side with the shipped values would be faster. */
static const int TN_SHIPPED[TN_COUNT] = {
    101, 223, 1546, 30, 177, 471, 104, 41, 51, 5, 283, 273, 151
};
#define FIXED(v, x) (F ? (v) : (x))
#define g_tn (F ? TN_SHIPPED : g_tn)
#define g_alpha_raise      FIXED(0, g_alpha_raise)
#define g_capt_hist        FIXED(0, g_capt_hist)
#define g_cb2              FIXED(1, g_cb2)
#define g_check_ext        FIXED(1, g_check_ext)
#define g_cont_46          FIXED(0, g_cont_46)
#define g_cont_hist        FIXED(1, g_cont_hist)
#define g_cont_lmr         FIXED(0, g_cont_lmr)
#define g_corr_cap         FIXED(64, g_corr_cap)
#define g_corr_full        FIXED(3, g_corr_full)
#define g_corr_hist        FIXED(0, g_corr_hist)
#define g_cutnode_lmr      FIXED(0, g_cutnode_lmr)
#define g_cycle            FIXED(1, g_cycle)
#define g_cycle_pv         FIXED(0, g_cycle_pv)
#define g_delta_margin     FIXED(259, g_delta_margin)
#define g_eval_swing_hist  FIXED(0, g_eval_swing_hist)
#define g_fh_blend         FIXED(0, g_fh_blend)
#define g_fut_best         FIXED(0, g_fut_best)
#define g_fut_imp          FIXED(0, g_fut_imp)
#define g_fut_lmr          FIXED(0, g_fut_lmr)
#define g_fut_margin       FIXED(169, g_fut_margin)
#define g_hindsight        FIXED(0, g_hindsight)
#define g_hist_bonus       FIXED(1, g_hist_bonus)
#define g_histb_lmr_div    FIXED(3927, g_histb_lmr_div)
#define g_iir              FIXED(1, g_iir)
#define g_iir_weak         FIXED(0, g_iir_weak)
#define g_improving        FIXED(1, g_improving)
#define g_killer_clear     FIXED(1, g_killer_clear)
#define g_killer_inherit   FIXED(0, g_killer_inherit)
#define g_lazy_cantwin     FIXED(0, g_lazy_cantwin)
#define g_lazy_margin      FIXED(407, g_lazy_margin)
#define g_lazy_nnue        FIXED(1, g_lazy_nnue)
#define g_lmp_check        FIXED(0, g_lmp_check)
#define g_lmp_deep         FIXED(1, g_lmp_deep)
#define g_lmp_formula      FIXED(1, g_lmp_formula)
#define g_lmr_badcap       FIXED(0, g_lmr_badcap)
#define g_lmr_check        FIXED(0, g_lmr_check)
#define g_lmr_chist        FIXED(1, g_lmr_chist)
#define g_lmr_failhigh     FIXED(0, g_lmr_failhigh)
#define g_lmr_hist         FIXED(0, g_lmr_hist)
#define g_lmr_ttcap        FIXED(0, g_lmr_ttcap)
#define g_malus_shrink     FIXED(0, g_malus_shrink)
#define g_multicut_score   FIXED(0, g_multicut_score)
#define g_nmp_cut          FIXED(0, g_nmp_cut)
#define g_null_evalr       FIXED(1, g_null_evalr)
#define g_null_nodouble    FIXED(1, g_null_nodouble)
#define g_null_r50         FIXED(0, g_null_r50)
#define g_null_verify      FIXED(0, g_null_verify)
#define g_order_mode       FIXED(1, g_order_mode)
#define g_pawn_hist        FIXED(0, g_pawn_hist)
#define g_prior_cm         FIXED(0, g_prior_cm)
#define g_probcut_cp       FIXED(0, g_probcut_cp)
#define g_probcut_depth    FIXED(5, g_probcut_depth)
#define g_probcut_margin   FIXED(182, g_probcut_margin)
#define g_probcut_mate     FIXED(1, g_probcut_mate)
#define g_probcut_red      FIXED(4, g_probcut_red)
#define g_probcut_store    FIXED(0, g_probcut_store)
#define g_prune            FIXED(1, g_prune)
#define g_pv_exact         FIXED(1, g_pv_exact)
#define g_qgen             FIXED(1, g_qgen)
#define g_qs_beta_narrow   FIXED(0, g_qs_beta_narrow)
#define g_qs_chk_d1        FIXED(0, g_qs_chk_d1)
#define g_qs_evasion_cap   FIXED(0, g_qs_evasion_cap)
#define g_qs_lazy          FIXED(1, g_qs_lazy)
#define g_qs_nnue          FIXED(1, g_qs_nnue)
#define g_qs_see_margin    FIXED(0, g_qs_see_margin)
#define g_qs_tt            FIXED(1, g_qs_tt)
#define g_qs_ttfirst       FIXED(0, g_qs_ttfirst)
#define g_qs_ttm_exempt    FIXED(0, g_qs_ttm_exempt)
#define g_qsearch          FIXED(1, g_qsearch)
#define g_quiet_hist_prune FIXED(0, g_quiet_hist_prune)
#define g_quiet_malus_all  FIXED(0, g_quiet_malus_all)
#define g_razor_depth      FIXED(3, g_razor_depth)
#define g_razor_margin     FIXED(0, g_razor_margin)
#define g_research_adj     FIXED(0, g_research_adj)
#define g_rfp_blend        FIXED(0, g_rfp_blend)
#define g_rfp_depth        FIXED(6, g_rfp_depth)
#define g_rfp_margin       FIXED(60, g_rfp_margin)
#define g_score_hyg        FIXED(1, g_score_hyg)
#define g_se_double        FIXED(0, g_se_double)
#define g_se_mind          FIXED(7, g_se_mind)
#define g_see_quiet        FIXED(0, g_see_quiet)
#define g_see_scaled       FIXED(69, g_see_scaled)
#define g_singext          FIXED(1, g_singext)
#define g_single_reply     FIXED(0, g_single_reply)
#define g_sm_contempt      FIXED(1, g_sm_contempt)
#define g_staged           FIXED(1, g_staged)
#define g_threat_hist      FIXED(1, g_threat_hist)
#define g_threat_hist_qs   FIXED(0, g_threat_hist_qs)
#define g_tt_cut_bonus     FIXED(1, g_tt_cut_bonus)
#define g_tt_deadtag       FIXED(1, g_tt_deadtag)
#define g_tt_eval_early    FIXED(1, g_tt_eval_early)
#define g_tt_eval_sharpen  FIXED(1, g_tt_eval_sharpen)
#define g_tt_fh_tight      FIXED(0, g_tt_fh_tight)
#define g_tt_keep_move     FIXED(1, g_tt_keep_move)
#define g_tt_mate_cut      FIXED(1, g_tt_mate_cut)
#define g_tt_ways          FIXED(1, g_tt_ways)
#define g_ttpv_lmr         FIXED(0, g_ttpv_lmr)
#define g_use_tt           FIXED(1, g_use_tt)

static int g_fast = 0;          /* the instance of the running search */
static int g_fast_allow = 1;
void set_fast_search(int v) { g_fast_allow = v ? 1 : 0; }
int get_fast_search(void) { return g_fast; }

#define CFG_MAX 160
static inline __attribute__((always_inline)) int cfg_vals(const int F, int* v)
{
    int n = 0;
#define C(x) v[n++] = x;
    C(g_alpha_raise) C(g_capt_hist) C(g_cb2) C(g_check_ext) C(g_cont_46)
    C(g_cont_hist) C(g_cont_lmr) C(g_corr_cap) C(g_corr_full) C(g_corr_hist)
    C(g_cutnode_lmr) C(g_cycle) C(g_cycle_pv) C(g_delta_margin)
    C(g_eval_swing_hist) C(g_fh_blend) C(g_fut_best) C(g_fut_imp) C(g_fut_lmr)
    C(g_fut_margin) C(g_hindsight) C(g_hist_bonus) C(g_histb_lmr_div) C(g_iir)
    C(g_iir_weak) C(g_improving) C(g_killer_clear) C(g_killer_inherit)
    C(g_lazy_cantwin) C(g_lazy_margin) C(g_lazy_nnue) C(g_lmp_check)
    C(g_lmp_deep) C(g_lmp_formula) C(g_lmr_badcap) C(g_lmr_check)
    C(g_lmr_chist) C(g_lmr_failhigh) C(g_lmr_hist) C(g_lmr_ttcap)
    C(g_malus_shrink) C(g_multicut_score) C(g_nmp_cut) C(g_null_evalr)
    C(g_null_nodouble) C(g_null_r50) C(g_null_verify) C(g_order_mode)
    C(g_pawn_hist) C(g_prior_cm) C(g_probcut_cp) C(g_probcut_depth)
    C(g_probcut_margin) C(g_probcut_mate) C(g_probcut_red) C(g_probcut_store)
    C(g_prune) C(g_pv_exact) C(g_qgen) C(g_qs_beta_narrow) C(g_qs_chk_d1)
    C(g_qs_evasion_cap) C(g_qs_lazy) C(g_qs_nnue) C(g_qs_see_margin)
    C(g_qs_tt) C(g_qs_ttfirst) C(g_qs_ttm_exempt) C(g_qsearch)
    C(g_quiet_hist_prune) C(g_quiet_malus_all) C(g_razor_depth)
    C(g_razor_margin) C(g_research_adj) C(g_rfp_blend) C(g_rfp_depth)
    C(g_rfp_margin) C(g_score_hyg) C(g_se_double) C(g_se_mind) C(g_see_quiet)
    C(g_see_scaled) C(g_singext) C(g_single_reply) C(g_sm_contempt)
    C(g_staged) C(g_threat_hist) C(g_threat_hist_qs) C(g_tt_cut_bonus)
    C(g_tt_deadtag) C(g_tt_eval_early) C(g_tt_eval_sharpen) C(g_tt_fh_tight)
    C(g_tt_keep_move) C(g_tt_mate_cut) C(g_tt_ways) C(g_ttpv_lmr) C(g_use_tt)
#undef C
    for (int i = 0; i < TN_COUNT; i++) v[n++] = g_tn[i];
    return n;
}
/* Called by the root entry points before any helper thread starts. */
static void search_pick(void)
{
    int now[CFG_MAX], ship[CFG_MAX];
    int n = cfg_vals(0, now);
    cfg_vals(1, ship);
    g_fast = g_fast_allow && !memcmp(now, ship, (size_t)n * sizeof(int));
}

static int qsearch_0(SearchTLS*, Board*, int, int, int, int, int);
static int qsearch_1(SearchTLS*, Board*, int, int, int, int, int);
static int negamax_0(SearchTLS*, Board*, int, int, int, int, uint32_t, int, int, int, int, int);
static int negamax_1(SearchTLS*, Board*, int, int, int, int, uint32_t, int, int, int, int, int);
#define qsearch(...) (F ? qsearch_1(g_tls, __VA_ARGS__) : qsearch_0(g_tls, __VA_ARGS__))
#define negamax(...) (F ? negamax_1(g_tls, __VA_ARGS__) : negamax_0(g_tls, __VA_ARGS__))

static inline __attribute__((always_inline))
int qsearch_body(SearchTLS* const g_tls,
                 const int F, Board* b, int alpha, int beta, int ply, int in_chk,
                 int hmc)
{
    g_node_pc = __builtin_popcountll(b->occ[0] | b->occ[1]);  /* FI-115 */
    g_nodes++;
    g_pv_len[ply] = 0;     /* PV-01: every exit path leaves a valid (empty)
                            * line -- a stale slot would splice wrong moves
                            * into the parent's PV. ply < PV_MAX: the guard
                            * below caps recursion at CS_MAXPLY + 60. */
    if (ply > g_seldepth) g_seldepth = ply;  /* FI-13a: UCI seldepth */
    CS_TIME_CHECK();
    if (in_chk < 0) in_chk = in_check(b);
    if (ply >= CS_MAXPLY + 60)                       /* hard recursion guard */
        return in_chk ? 0 : qs_static(g_tls, b, ply);
    int is_pv = (beta - alpha) > 1;

    /* P-44: TT probe -- before movegen AND eval, so a hit costs nothing.
     * CB-01 (b)/(c): game-state draws are decided BEFORE the probe (same
     * order negamax uses -- a TT hit must never mask a draw-by-rule). */
    uint64_t key = 0;
    uint32_t tt_move = 0;
    int use_qtt = g_use_tt && g_qs_tt && g_tt != NULL;
    TTEntry* qslot = NULL;               /* FI-71: hoisted TT slot pointer */
    if (g_score_hyg) {
        if (!(b->pawns | b->rooks | b->queens) && insufficient_material(b))
            return draw_score(b);            /* (c) dead-drawn exchanges */
        if (g_cb2 && r50_draw(b, hmc, in_chk))  /* CB-02(b): 50-move
                                              * rule -- same in-check
                                              * semantics as negamax */
            return draw_score(b);
        key = board_key(b);                  /* (b) every qsearch node logs
                                              * its key so in-check nodes can
                                              * see even-distance ancestors */
        g_path[ply] = key;
        if (in_chk && hmc >= 4 && is_repetition(g_tls, key, ply, hmc))
            return draw_score(b);            /* perpetual-check lines */
    }
    int tt_eval = TT_EVAL_NONE;      /* FI-03: cached static eval, if any */
    int qs_sh_flag = -1, qs_sh_val = 0;  /* FI-30(a): hit's flag+value */
    if (use_qtt) {
        if (!key) key = board_key(b);
        qslot = tt_slot(key);            /* FI-71; TT_WAYS */
        TTEntry e;
        if (tt_load(qslot, key, &e)) {
            tt_eval = TT_EVAL(e);
            if (g_use_nnue && !g_qs_nnue && TT_DEPTH(e) != 0)
                tt_eval = TT_EVAL_NONE;  /* F49-B02: depth>=1 store = NN
                                          * origin -- an HCE stand-pat must
                                          * not consume the NN scale */
            int v = TT_VALUE(e);                     /* ply-relative -> node */
            if (v >= MATE_THRESH) v -= ply;
            else if (v <= -MATE_THRESH) v += ply;
            int fl = TT_FLAG(e);
            qs_sh_flag = fl == TT_NOBOUND ? -1 : fl; /* FI-30(a); TT_EVAL_EARLY */
            qs_sh_val = v;
            if (!(g_pv_exact && is_pv)              /* PV-02: PV nodes walk on */
                    && !tt_r50_stale(hmc, v)
                    && !tt_mate_r50_stale(hmc, TT_VALUE(e))) {     /* FI-53: stale decisive
                                                     * values fall through */
                if (fl == TT_EXACT) return v;
                if (fl == TT_LOWER && v >= beta) return v;
                if (fl == TT_UPPER && v <= alpha) return v;
                if (g_score_hyg && fl == TT_LOWER && v > alpha)
                    alpha = v;               /* CB-01 (e): proven lower bound
                                              * sharpens delta pruning below */
                else if (g_qs_beta_narrow && fl == TT_UPPER && v < beta)
                    beta = v;                /* FI-50: proven ceiling, mirror of
                                              * (e); v > alpha here (2372
                                              * returned otherwise) so the
                                              * window never collapses */
            }
            tt_move = TT_MOVE(e);
        }
    }
    int alpha_orig = alpha;      /* FB-26: captured AFTER the CB-01(e)
                                  * narrowing, like negamax -- the store
                                  * below must never label a value that only
                                  * beat the PRE-narrow alpha as EXACT */

    int color = b->turn, best, stand = 0, raw_stand = 0;
    CfKeys cfk = { 0, 0, 0 };  /* set by qs_stand_eval when the net ran */
    int qlz = 0;               /* QS_LAZY: stand is the cheap bound, so no
                                * TT entry of this node may carry it */
    uint32_t moves[256];
    uint32_t bm = 0;           /* FI-67: hoisted -- the TT-first stage sets it */
    uint32_t qs_ttf = 0;       /* FI-67: validated TT move (0 = none/illegal) */
    uint32_t qs_ttdone = 0;    /* FI-67: nonzero => already searched pre-loop */
    int n;
    if (in_chk) {
        n = gen_legal(b, moves);                     /* full evasions */
        if (n == 0) {                                /* checkmate */
            if (use_qtt) {                           /* FI-54: permanent fact */
                SIG_SYNC(b);
                tt_store_terminal(g_tls, tt_slot(key), key,
                                  -CS_INF + ply, ply);
            }
            return -CS_INF + ply;
        }
        best = -CS_INF;
    } else if (g_qs_lazy && g_qgen) {
        /* P-46: eval + stand-pat BEFORE generation -- a large share of
         * qsearch nodes exit right here, and their movegen was pure waste.
         * Stalemate semantics preserved exactly: before returning stand we
         * confirm a legal move exists (early-exit quiet scan first -- the
         * common instant hit -- then the noisy list for locked positions);
         * no legal move at all is still a 0 draw, never an eval.
         * VALUE-IDENTICAL to the v35 path at every node => node-identical. */
        stand = (tt_eval != TT_EVAL_NONE) ? tt_eval    /* FI-03: exact cache */
                    : qs_stand_eval(g_tls, b, ply, alpha, beta, &qlz, &cfk); /* QS_NNUE */
        raw_stand = qlz ? TT_EVAL_NONE   /* QS_LAZY: never cached */
                        : stand;         /* FI-30: the FI-03 store stays RAW */
        if (g_corr_full && qs_nn_on() && !qlz    /* CORR_FULL: the tables */
                && stand > -MATE_THRESH && stand < MATE_THRESH)  /* learn the
                                                  * NET's gap; an HCE stand-pat
                                                  * is on another scale */
            stand += corr_full_read(g_tls, b->turn,     /* (raw stays raw) */
                                    tt_eval != TT_EVAL_NONE ? cf_keys(b) : cfk);
        stand = qs_sharpen_stand(stand, qs_sh_flag, qs_sh_val);   /* FB-40 */
        if (stand >= beta) {                         /* fail-soft stand-pat */
            if (has_legal_quiet(b) || gen_noisy(b, moves) > 0) {
                PC_RESYNC(b);
                if (use_qtt && !CS_UNWINDING() && !qlz)   /* P-44: cache the
                                                  * cutoff (QS_LAZY: not a
                                                  * cheap bound) */
                    qs_tt_store(g_tls, qslot, key, stand, ply, 0, TT_LOWER, raw_stand, 0);
                return stand;
            }
            SM_TALLY(b);
            return g_sm_contempt ? draw_score(b) : 0;  /* FB-48: stalemate */
        }
        if (stand > alpha) alpha = stand;        /* FI-67: baseline BEFORE the
                                                  * TT-first stage -- the loop
                                                  * raises alpha to stand before
                                                  * its first move too */
        best = stand;
        if (g_qs_ttfirst && tt_move
                && (qs_ttf = move_from_key(b, tt_move)) != 0) {
            uint32_t m = qs_ttf;
            int victim   = (m >> MV_SHIFT_VICTIM) & 7;
            int is_promo = (m >> 12) & 7;
            int go = (victim || is_promo);       /* quiets: not in qsearch */
            if (go && victim && !is_promo) {     /* pure capture: loop gates */
                int is_ttm = g_qs_ttm_exempt;    /* it IS the TT move (FI-51) */
                int mover = (m >> MV_SHIFT_MOVER) & 7;
                if (mover > victim && !is_ttm) { /* Q-02; word untagged (tag 0
                                                  * from move_from_key) so the
                                                  * loop would fresh-SEE too */
                    if (!see_ge(b, m, -g_qs_see_margin))       /* FI-90 */
                        go = 0;
                }
                if (go && !is_ttm
                    && stand + (g_score_hyg ? DELTA_VAL[victim]
                                            : PIECE_VAL[victim])
                             + g_delta_margin <= alpha)
                    go = 0;                      /* delta prune */
            }
            if (go) {
                qs_ttdone = m;                   /* loop dedup by 15-bit key */
                Board c = *b;
                apply_move(&c, m);
                TT_PREFETCH(c.key);              /* FI-17 */
                if (qs_nn_on()) nn_push(g_tls->nn, ply, b, &c, m);   /* QS_NNUE */
                int child_hmc = (victim
                                 || ((m >> MV_SHIFT_MOVER) & 7) == PT_PAWN
                                 || is_promo) ? 0 : hmc + 1;
                int v = -qsearch(&c, -beta, -alpha, ply + 1, in_check(&c),
                                 child_hmc);
                if (CS_UNWINDING()) return 0;
                if (is_pv && v > alpha && v < beta)
                    pv_store(g_tls, ply, m);            /* PV-01 */
                if (v > best) { best = v; bm = m; }
                if (v > alpha) alpha = v;
                if (alpha >= beta) {             /* cutoff: NO movegen at all.
                                                  * Store shape == the loop
                                                  * exit's (best>=beta =>
                                                  * TT_LOWER; !in_chk => raw
                                                  * eval kept, FI-52 tag 0) */
                    PC_RESYNC(b);
                    if (use_qtt && !CS_UNWINDING())
                        qs_tt_store(g_tls, qslot, key, best, ply, bm, TT_LOWER,
                                    raw_stand, 0);
                    return best;
                }
            }
        }
        /* Delta pruning before generation: the loop drops a pure capture when
         * stand + value + margin <= alpha, and alpha only rises, so a victim
         * class that fails here fails there too. Not generating it saves its
         * legality test, its SEE and its sort slot. (FI-51 exempts the TT
         * move from the loop's test: keep the full list then.) */
        uint64_t want = ~0ULL;
        int want_ep = 1;
        if (!g_qs_ttm_exempt && stand + (g_score_hyg ? DELTA_VAL[PT_PAWN]
                                 : PIECE_VAL[PT_PAWN]) + g_delta_margin <= alpha) {
            const int* dv = g_score_hyg ? DELTA_VAL : PIECE_VAL;
            int room = alpha - stand - g_delta_margin;   /* need value > room */
            want = b->kings;
            want_ep = 0;
            if (dv[PT_KNIGHT] > room) want |= b->knights;
            if (dv[PT_BISHOP] > room) want |= b->bishops;
            if (dv[PT_ROOK]   > room) want |= b->rooks;
            if (dv[PT_QUEEN]  > room) want |= b->queens;
        }
        n = want_ep ? gen_noisy(b, moves) : gen_noisy_some(b, moves, want, 0);
        if (n == 0 && !qs_ttf && !has_legal_quiet(b)
                && (want_ep || gen_noisy(b, moves) == 0)) {  /* FI-67: a validated
                                                  * TT move proves a legal
                                                  * move exists */
            SM_TALLY(b);                         /* FB-48: braces are LOAD-
                                                  * BEARING -- this `if` had
                                                  * none, and a second
                                                  * statement made the return
                                                  * unconditional */
            return g_sm_contempt ? draw_score(b) : 0;  /* FB-48: stalemate */
        }
    } else {
        /* P-22: noisy-only generation; stalemate still detected BEFORE the
         * stand-pat return (empty noisy list + no legal quiet = stalemate),
         * exactly like the full-gen n==0 test it replaces. */
        n = g_qgen ? gen_noisy(b, moves) : gen_legal(b, moves);
        if (n == 0 && (!g_qgen || !has_legal_quiet(b))) {
            SM_TALLY(b);                         /* FB-48: braces LOAD-BEARING */
            return g_sm_contempt ? draw_score(b) : 0;  /* FB-48: stalemate */
        }
        stand = (tt_eval != TT_EVAL_NONE) ? tt_eval    /* FI-03: exact cache */
                    : qs_stand_eval(g_tls, b, ply, alpha, beta, &qlz, &cfk); /* QS_NNUE */
        raw_stand = qlz ? TT_EVAL_NONE   /* QS_LAZY: never cached */
                        : stand;         /* FI-30: the FI-03 store stays RAW */
        if (g_corr_full && qs_nn_on() && !qlz    /* CORR_FULL: the tables */
                && stand > -MATE_THRESH && stand < MATE_THRESH)  /* learn the
                                                  * NET's gap; an HCE stand-pat
                                                  * is on another scale */
            stand += corr_full_read(g_tls, b->turn,     /* (raw stays raw) */
                                    tt_eval != TT_EVAL_NONE ? cf_keys(b) : cfk);
        stand = qs_sharpen_stand(stand, qs_sh_flag, qs_sh_val);   /* FB-40 */
        if (stand >= beta) {                         /* fail-soft stand-pat */
            PC_RESYNC(b);
            if (use_qtt && !CS_UNWINDING() && !qlz)  /* P-44: cache the cutoff
                                                  * (QS_LAZY: not a cheap bound) */
                qs_tt_store(g_tls, qslot, key, stand, ply, 0, TT_LOWER, raw_stand, 0);
            return stand;
        }
        if (stand > alpha) alpha = stand;
        best = stand;
    }

    /* P-44: bm (best move found) hoisted above for FI-67. */
    int quiet_evasions = 0;                          /* FI-63: cap counter */
    /* CB-01 (g): plies past the killer table read the LAST slot, not the
     * root's (the old clamp-to-0 ordered deep qsearch with root killers). */
    int msc[256];                    /* FI-02.4: lazy pick, no up-front sort */
    order_moves(g_tls, b, moves, n,
                ply < CS_MAXPLY ? ply : (g_score_hyg ? CS_MAXPLY - 1 : 0),
                0, tt_move, msc, NULL, NULL, NULL, NULL, NULL,
                (in_chk && g_threat_hist && g_threat_hist_qs)
                    ? opp_threats(b) : 0,                 /* THREAT_HIST_QS */
                !in_chk && !g_qs_ttm_exempt);   /* the loop skips SEE losers */
    int picked = 0;                  /* moves[0 .. picked-1] are in order */
    for (int i = 0; i < n; i++) {
        uint32_t m = i < picked ? moves[i] : pick_next(moves, msc, i, n);
        if (qs_ttdone && (m & 0x7FFF) == tt_move)
            continue;      /* FI-67: searched before the loop. Dedup only when
                            * actually searched -- a gate-out falls through to
                            * the loop's own canonical gates, so a replication
                            * drift can only cost savings, never nodes. */
        int victim   = (m >> MV_SHIFT_VICTIM) & 7;
        int is_promo = (m >> 12) & 7;
        /* FI-51: the search-proven TT move dodges the qsearch skips below. */
        int is_ttm = g_qs_ttm_exempt && tt_move && (m & 0x7FFF) == tt_move;
        if (in_chk && g_qs_evasion_cap && !victim && !is_promo) {
            /* FI-63: SF quietCheckEvasions -- cap fully-searched quiet
             * evasions, never while the node still reads mated. */
            if (quiet_evasions >= g_qs_evasion_cap && best > -MATE_THRESH)
                continue;
            quiet_evasions++;
        }
        if (!in_chk) {
            if (!victim && !is_promo) continue;      /* quiets: not in qsearch */
            if (victim && !is_promo) {               /* pure capture */
                /* Q-02: SEE only when the mover outranks the victim -- with
                 * mover <= victim the worst case after the recapture is
                 * victim - mover >= 0, so SEE can never be negative and the
                 * skip below can never fire. Node-identical; the ordering's
                 * SEE (order_moves / Stager) uses the same gate. */
                int mover = (m >> MV_SHIFT_MOVER) & 7;
                if (mover > victim && !is_ttm) {       /* FI-51: exempt TT move */
                    /* FI-02.3: ordering already ran this exact SEE -- read
                     * its tag (bits 22-23); fall back only if untagged. */
                    int tag = (m >> 22) & 3;
                    int neg = (tag == 2);
                    if (tag == 0) {
                        neg = !see_ge(b, m, -g_qs_see_margin);   /* FI-90 */
                    }
                    if (neg) continue;               /* skip losing captures */
                }
                /* CB-01 (a): the margin must cover the TEXEL value the
                 * synced eval actually awards (queen 1148), not the classic
                 * 900 -- else a saving queen recapture can be pruned. */
                if (!is_ttm                          /* FI-51: exempt TT move */
                    && stand + (g_score_hyg ? DELTA_VAL[victim]
                                            : PIECE_VAL[victim])
                             + g_delta_margin <= alpha)
                    continue;                        /* delta pruning */
            }
        }
        uint64_t pk = key_after_approx(b, m);        /* see negamax */
        TT_PREFETCH(pk);
        /* ... and the next move's: only one ahead. Prefetching every child was
         * tried and lost, most captures never get their turn. */
        if (i + 1 < n) {
            uint32_t nx = pick_next(moves, msc, i + 1, n);
            picked = i + 2;
            if (msc[i + 1] > 0) {                    /* not a SEE loser */
                uint64_t nk = key_after_approx(b, nx);
                TT_PREFETCH(nk);
            }
        }
        Board c = *b;
        apply_move(&c, m);
        if (c.key != pk) TT_PREFETCH(c.key);         /* FI-17 */
        if (qs_nn_on()) nn_push(g_tls->nn, ply, b, &c, m);      /* QS_NNUE */
        int child_hmc = (victim || ((m >> MV_SHIFT_MOVER) & 7) == PT_PAWN
                         || is_promo) ? 0 : hmc + 1;
        int v = -qsearch(&c, -beta, -alpha, ply + 1, in_check(&c), child_hmc);
        if (CS_UNWINDING()) return 0;                /* v is garbage: unwind */
        if (is_pv && v > alpha && v < beta)          /* PV-01: in-window best */
            pv_store(g_tls, ply, m);
        if (v > best) { best = v; bm = m; }
        if (v > alpha) alpha = v;
        if (alpha >= beta) break;
    }
    /* P-44: store the resolved node (bm==0 when stand-pat stayed best).
     * QS_LAZY: below beta the value or bound leans on the cheap stand-pat
     * (an upper bound that the net's stand could exceed), so only a capture
     * cutoff, a true lower bound, is stored. */
    if (use_qtt && !CS_UNWINDING() && !(qlz && best < beta)) {
        int flag = (best <= alpha_orig) ? TT_UPPER
                 : (best >= beta)       ? TT_LOWER : TT_EXACT;
        PC_RESYNC(b);
        qs_tt_store(g_tls, qslot, key, best, ply, bm, flag,
                    in_chk ? TT_EVAL_NONE : raw_stand,   /* FI-03: RAW eval */
                    (g_qs_chk_d1 && in_chk) ? 1 : 0);    /* FI-52: depth-1 tag */
    }
    return best;
}

static inline __attribute__((always_inline))
int negamax_body(SearchTLS* const g_tls,
                 const int F, Board* b, int depth, int alpha, int beta, int ply,
                   uint32_t prev12, int in_chk, int hmc, int chk, int srb,
                   int cutnode)
{
    g_node_pc = __builtin_popcountll(b->occ[0] | b->occ[1]);  /* FI-115 */
    /* FI-104: sticky ttPv. Set here rather than beside is_pv further down,
     * because the TT probe that ORs in a stored marker runs BEFORE that
     * declaration -- (beta - alpha) > 1 is the same test, just hoisted
     * (not after an FI-29 alpha raise to beta - 1: see CYCLE_PV). */
    int ttpv = (beta - alpha) > 1;
    g_nodes++;
    g_pv_len[ply] = 0;     /* PV-01: see qsearch -- every exit path must
                            * leave a valid (empty) line. ply <= CS_MAXPLY
                            * here, well inside PV_MAX. */
    if (ply > g_seldepth) g_seldepth = ply;  /* FI-13a: UCI seldepth */
    CS_TIME_CHECK();
    if (in_chk < 0) in_chk = in_check(b);

    /* Hard ply bound (BUG-03): memory safety must not depend on the
     * Python-side depth cap -- search_bench takes an uncapped depth, and
     * future extensions may push ply past the root depth. g_killers is
     * sized [CS_MAXPLY] and g_path [CS_MAXPLY+8]; stop strictly below. */
    if (ply >= CS_MAXPLY)
        return in_chk ? 0 : (g_use_nnue ? nn_eval(g_tls->nn, b, ply) : eval_full_stm(b));
    if (g_killer_clear)                  /* KILLER_CLEAR: ply+2 < CS_MAXPLY+8 */
        g_killers[ply + 2][0] = g_killers[ply + 2][1] = 0;

    /* --- step 6: game-state draws (v30 order: before the TT probe) --- */
    if (!(b->pawns | b->rooks | b->queens) && insufficient_material(b))
        return draw_score(b);
    if (r50_draw(b, hmc, in_chk))            /* 50-move (in check: play on --
                                              * the mate/stalemate result of
                                              * the position takes priority,
                                              * or with R50_CHECK_DRAW only a
                                              * mate does) */
        return draw_score(b);
    uint64_t key = board_key(b);
    g_path[ply] = key;
    if (hmc >= 4 && is_repetition(g_tls, key, ply, hmc))
        return draw_score(b);
    /* FI-29: the side to move can FORCE a repetition with one reversible
     * move -- bound the node by the contempt draw one search earlier.
     * In-tree only (never the root), never in check (the shuffle move
     * would rarely be a legal evasion), alpha-raise not hard return (a
     * PV node keeps searching for better than the draw). */
    uint32_t excluded = g_excl[ply];     /* SINGULAR_EXT (see below) */
    int cyc_pv = 0;                      /* CYCLE_PV: the window was open
                                          * before the raise below */
    if (g_cycle && ply > 0 && !in_chk && hmc >= 3 && !excluded) {
        /* (not in a singular exclusion search: the forcing move could be
         * the excluded one) */
        int d = draw_score(b);
        if (alpha < d && upcoming_repetition(g_tls, b, key, ply, hmc)) {
            cyc_pv = g_cycle_pv && (beta - alpha) > 1;
            alpha = d;
            if (alpha >= beta) return alpha;
        }
    }

    /* CB-01 (f): mate-distance pruning -- no line from here can beat a mate
     * already forced at a shallower ply; two compares, prunes whole
     * subtrees in mate-bearing positions (and never changes the result).
     * NON-PV nodes only: the fastest-mate score lands EXACTLY on the
     * clamped beta, so at PV nodes the in-window pv_store condition
     * (v < beta) could never record the mating line -- first matetrack run
     * with the clamp everywhere: 470 Bad PVs, all fastest-mate lines. The
     * node savings live in the zero-window bulk anyway. */
    if (g_score_hyg && beta - alpha <= 1) {
        if (alpha < -CS_INF + ply)     alpha = -CS_INF + ply;
        if (beta  >  CS_INF - ply - 1) beta  =  CS_INF - ply - 1;
        if (alpha >= beta) return alpha;
    }

    if (depth <= 0) {
        int v = g_qsearch ? qsearch(b, alpha, beta, ply, in_chk, hmc)
                          : qs_static(g_tls, b, ply);
        if (cyc_pv && g_cycle_pv > 1 && v < alpha)
            v = alpha;                   /* CYCLE_PV 2: alpha is the draw the
                                          * FI-29 raise claimed */
        return v;
    }


    /* SINGULAR_EXT: the move excluded at THIS node by its own singular
     * verification search (0 = a normal search). Its TT key is mixed so the
     * exclusion-relative results live apart from the real node's entry. */
    if (excluded) key ^= 0x9E3779B97F4A7C15ULL * (uint64_t)excluded;

    /* --- TT probe -------------------------------------------------- */
    uint32_t tt_move = 0;
    int tt_eval = TT_EVAL_NONE;      /* FI-03: cached static eval, if any */
    int tt_sh_flag = -1, tt_sh_val = 0;          /* FI-25: hit's flag+value */
    int tt_depth = -1;               /* FI-55: hoisted for the IIR-weak
                                      * trigger (read-only -- must not
                                      * perturb the cutoff gate below) */
    TTEntry* tte = NULL;
    if (g_use_tt && g_tt) {         /* FB-13b: g_tt may be NULL (failed alloc) */
        tte = tt_slot(key);                          /* TT_WAYS */
        TTEntry e;
        if (tt_load(tte, key, &e)) {
            tt_move = TT_MOVE(e);
            tt_eval = TT_EVAL(e);
            if (g_use_nnue && !g_qs_nnue && TT_DEPTH(e) < 1)
                tt_eval = TT_EVAL_NONE;  /* F49-B02: depth-0 store = HCE
                                          * origin -- negamax's NN static
                                          * eval must not consume it */
            tt_sh_flag = TT_FLAG(e);             /* FI-25: any-depth bound */
            tt_sh_val = TT_VALUE(e);
            tt_depth = TT_DEPTH(e);              /* FI-55 */
            if (tt_sh_flag == TT_NOBOUND) {      /* TT_EVAL_EARLY: eval only */
                tt_sh_flag = -1; tt_depth = -1;
            }
            if (TT_ISPV(e)) ttpv = 1;            /* FI-104: sticky marker */
            /* PV-02: at PV nodes skip the whole cutoff/narrowing block (the
             * EXACT return AND the bound-narrowing both truncate the
             * collected PV); the TT move above still orders. */
            /* FI-49: fail-high tightening -- an equal-depth LOWER that would
             * cut (v >= beta) must be one ply deeper (SF-standard: fail-high
             * scores are unstable at equal depth). Non-mate only: tt_sh_val
             * is the RAW stored value, and the mate guard is exactly what
             * makes the beta comparison node-exact. Deliberate deviation
             * kept: an equal-depth EXACT with v > beta still returns (exact
             * scores carry no fail-high instability). fh_extra is 0 with
             * the toggle off = v49 byte-identical. */
            int fh_extra = (g_tt_fh_tight && TT_FLAG(e) == TT_LOWER
                            && tt_sh_val > -MATE_THRESH
                            && tt_sh_val < MATE_THRESH
                            && tt_sh_val >= beta) ? 1 : 0;
            if (TT_DEPTH(e) >= depth + fh_extra
                    && !(g_pv_exact && ((beta - alpha) > 1 || cyc_pv))) {
                int v = TT_VALUE(e);                /* ply-relative -> node */
                if (v >= MATE_THRESH) v -= ply;
                else if (v <= -MATE_THRESH) v += ply;
                if (!tt_r50_stale(hmc, v)
                        && !tt_mate_r50_stale(hmc, TT_VALUE(e))) { /* FI-53: stale decisive
                                                     * values near the 50-move
                                                     * horizon fall through */
                    if (TT_FLAG(e) == TT_EXACT) return v;
                    if (TT_FLAG(e) == TT_LOWER && v > alpha) alpha = v;
                    else if (TT_FLAG(e) == TT_UPPER && v < beta) beta = v;
                    if (alpha >= beta) {
                        if (g_tt_cut_bonus && TT_FLAG(e) == TT_LOWER
                                && tt_move
                                && !excluded) {          /* TT_CUT_BONUS */
                            int f = tt_move & 63, t = (tt_move >> 6) & 63;
                            uint64_t occa = b->occ[0] | b->occ[1];
                            int pawnmv = (b->pawns >> f) & 1;
                            int quiet = !((tt_move >> 12) & 7)
                                     && !((occa >> t) & 1)
                                     && !(pawnmv && ((f ^ t) & 7));  /* ep */
                            if (quiet && ((b->occ[b->turn] >> f) & 1))
                                hist_update(g_tls, b->turn, (f << 6) | t,
                                            hist_bonus(depth),   /* HIST_BONUS */
                                            g_threat_hist ? opp_threats(b) : 0);
                        }
                        return v;
                    }
                }
            } else if (g_tt_mate_cut
                       && !(g_pv_exact && ((beta - alpha) > 1 || cyc_pv))) {
                /* FI-54 probe arm: mate-range values cut regardless of
                 * stored depth -- a forced mate is depth-invariant. */
                int v = TT_VALUE(e);                /* ply-relative -> node */
                if (v >= MATE_THRESH) v -= ply;
                else if (v <= -MATE_THRESH) v += ply;
                if ((v >= MATE_THRESH || v <= -MATE_THRESH)
                        && !tt_mate_r50_stale(hmc, TT_VALUE(e))) {
                    int fl = TT_FLAG(e);
                    if (fl == TT_EXACT) return v;
                    if (fl == TT_LOWER && v >= MATE_THRESH && v >= beta)
                        return v;
                    if (fl == TT_UPPER && v <= -MATE_THRESH && v <= alpha)
                        return v;
                }
            }
        }
    }
    int alpha_orig = alpha;                          /* AFTER the TT narrowing */
    int ar_cut = 0;                    /* ALPHA_RAISE: plies taken off depth */
    int is_pv = (beta - alpha) > 1 || cyc_pv;        /* cyc_pv: CYCLE_PV */

    /* P-03: IIR -- no TT move here, so ordering is blind; go shallower.
     * FI-55: an UPPER entry shallower than depth is weak evidence too
     * (SF trigger form: !ttMove || bound == UPPER).
     * (Not in check: reduced-depth evasion search is a tactical risk.) */
    {
        int tt_weak = g_iir_weak && tt_move
                      && tt_sh_flag == TT_UPPER && tt_depth < depth;
        if (g_iir && depth >= g_tn[TN_IIR_MIN_DEPTH] && (!tt_move || tt_weak)
                && !in_chk && !excluded)             /* SINGULAR_EXT */
            depth--;
    }

    /* static eval (for pruning); meaningless in check, unused at PV nodes
     * (P-04 additionally computes it at PV nodes to feed the eval stack). */
    int want_eval = !in_chk && (!is_pv || g_improving);
    int lazy_used = 0;                   /* FI-106: this eval is the BOUND */
    int static_eval;
    CfKeys cfk = { 0, 0, 0 };
    int cfk_set = 0;
    if (!want_eval) {
        static_eval = 0;
    } else if (tt_eval != TT_EVAL_NONE) {
        static_eval = tt_eval;                      /* FI-03: exact cache */
    } else if (g_use_nnue) {
        /* FI-15 hybrid: NN is negamax's static eval; qsearch stand-pat stays
         * HCE. FI-106: the bound gets first refusal -- if it already settles
         * which side of the window this node is on, nn_eval is never reached,
         * which is the entire saving. Must sit BEFORE the call, not override
         * its result: paying for the net and then discarding it is worse than
         * not having the feature. */
        int cheap;
        if (g_lazy_nnue
                && ((cheap = cheap_eval_stm(b)) - g_lazy_margin >= beta
                    || cheap + g_lazy_margin <= alpha)
                && !(g_lazy_cantwin && lazy_cw_zero(b, cheap))) {
            static_eval = cheap;
            lazy_used = 1;
        } else {
            if (g_corr_full == 3) { cfk = cf_keys_touch(g_tls, b); cfk_set = 1; }
            static_eval = nn_eval(g_tls->nn, b, ply);
        }
    } else {
        static_eval = eval_full_stm(b);
    }
#ifdef CS_LAZY_PROBE
    /* FI-105: only where the net ACTUALLY ran -- a TT-cached eval already
     * cost nothing, so counting it would inflate the skip rate with work
     * that was never done. */
    if (g_lazy_probe && want_eval && g_use_nnue && tt_eval == TT_EVAL_NONE)
        lazy_probe_record(static_eval, cheap_eval_stm(b), alpha, beta);
#endif

    /* FI-106: what the FI-03 cache is allowed to remember. A lazy eval is
     * only valid for THIS node's window -- it says "past the edge by 200",
     * not "the position is worth this". Storing it would hand a later visit
     * at a DIFFERENT window a number the net never produced, and that error
     * outlives the node that took the shortcut. TT_EVAL_NONE just costs the
     * next visitor a recompute, which it can take lazily again. */
    int store_eval = (want_eval && !lazy_used) ? static_eval : TT_EVAL_NONE;
    if (g_tt_eval_early && store_eval != TT_EVAL_NONE && tt_eval == TT_EVAL_NONE
            && tt_sh_flag < 0 && tte && !excluded && !CS_UNWINDING()) {
        if (g_tt_ways == 2) tte = tt_slot(key);
        TTEntry cur = tt_snapshot(tte);
        uint64_t ck = cur.key_x ^ cur.d1 ^ cur.d2;
        if (ck != key
                && ((!cur.key_x && !cur.d1 && !cur.d2)
                    || TT_GEN(cur) != (int)(uint16_t)g_gen
                    || (g_tt_deadtag && TT_PC(cur) && TT_DEAD(cur))
                    || TT_DEPTH(cur) <= 0)) {
            SIG_SYNC(b);                 /* no child ran yet: the count is right */
            tt_store_raw(g_tls, tte, key, 0, 0, -1, TT_NOBOUND, store_eval, ttpv);
        }
    }

    /* HINDSIGHT: the parent reduced the move into this node by R. Judge that
     * reduction now that both static evals exist (see set_hindsight). */
    if (g_hindsight) {
        int hv = (want_eval && !lazy_used && !is_pv) ? static_eval : SEVAL_NONE;
        int pr = g_hs_red[ply];
        g_hs_red[ply] = 0;     /* consumed: a same-ply re-entry (the CB-02
                                * null verify) must not adjust twice */
        if (pr && ply >= 1 && hv != SEVAL_NONE
                && g_hs_eval[ply - 1] != SEVAL_NONE) {
            int sum = hv + g_hs_eval[ply - 1]
                      - (g_hindsight == 2 ? HS_OFFSET : 0);
            if (pr >= 3 && sum <= 0) depth++;
            else if (pr >= 2 && depth >= 2 && sum >= g_hs_margin) depth--;
        }
        g_hs_eval[ply] = hv;
    }

    /* CORR_FULL mode 3: the corrected eval, before anything reads it.
     * static_eval stays raw for the TT; ceval is static_eval in every other
     * mode, so they are unchanged. */
    int ceval = static_eval;
    const int cf3 = g_corr_full == 3 && want_eval && !lazy_used && !in_chk
                    && static_eval > -MATE_THRESH && static_eval < MATE_THRESH;
    if (cf3) {
        if (!cfk_set) cfk = cf_keys(b);
        ceval += corr_full_read(g_tls, b->turn, cfk);
    }

    /* P-04: record this ply's eval and compare to our own two plies ago.
     * Every ancestor on the current path wrote its slot on the way down, so
     * ply-2 is always fresh; the root loop writes g_seval[0]. */
    int improving = 0;
    if (g_improving) {
        /* 13.12.2026: a FI-106 lazy eval is the cheap HCE bound, not the
         * net's number -- record none, as HINDSIGHT does (lazy_used is 0
         * without the net, so the HCE path is unchanged) */
        g_seval[ply] = (in_chk || lazy_used) ? SEVAL_NONE : ceval;
        if (g_seval[ply] != SEVAL_NONE && ply >= 2
                && g_seval[ply - 2] != SEVAL_NONE)
            improving = ceval > g_seval[ply - 2];
    }
    const int fut_imp = !(g_improving && !improving) ? 0        /* FUT_IMPROVING */
                        : g_tn[TN_FUT_DECLINE] != FUT_DECLINE_TIED
                          ? g_tn[TN_FUT_DECLINE]
                        : g_fut_imp == 1 ? -(g_rfp_margin / 2)
                        : g_fut_imp == 2 ? 0 : g_rfp_margin / 2;

    if (g_eval_swing_hist && g_improving && ply >= 1 && depth < EVH_DEPTH
            && want_eval && !lazy_used && !excluded
            && !g_no_null                /* the CB-02 verify re-enters THIS node */
            && prev12 != 0xFFFFFFFF && g_pq[ply]
            && g_seval[ply - 1] != SEVAL_NONE) {         /* EVAL_SWING_HIST */
        int sw = -(static_eval + g_seval[ply - 1]) / 2;
        sw = sw < EVH_MIN ? EVH_MIN : sw > EVH_MAX ? EVH_MAX : sw;
        hist_update(g_tls, b->turn ^ 1, (int)prev12, sw,
                    g_threat_hist ? g_thr[ply - 1] : 0);   /* parent's map */
    }

    /* FI-25: sharpen the PRUNING eval with the TT's search value when its
     * bound provably improves the estimate (after the seval stack recorded
     * the value without it; the FI-03 stores below also keep static_eval raw). */
    int prune_eval = ceval;
    if (g_tt_eval_sharpen && tt_sh_flag >= 0 && want_eval
            && tt_sh_val > -MATE_THRESH && tt_sh_val < MATE_THRESH) {
        if (tt_sh_flag == TT_EXACT
            || (tt_sh_flag == TT_LOWER && tt_sh_val > prune_eval)
            || (tt_sh_flag == TT_UPPER && tt_sh_val < prune_eval))
            prune_eval = tt_sh_val;
    }

    /* FI-109: correct the static eval with what the search has historically
     * proved about this pawn structure, BEFORE any consumer reads it. */
    if (g_corr_hist && prune_eval > -MATE_THRESH && prune_eval < MATE_THRESH) {
        int cv = g_corr[b->turn][pawn_key(b) & (CORR_SIZE - 1)] / CORR_GRAIN;
        /* Bound what a HISTORICAL average may do to a CONCRETE eval. The
         * stored EWMA is allowed to range far (it is a measurement), but
         * applying +-512cp to prune_eval hands the pruners a number the
         * position never earned -- and every consumer of prune_eval prunes on
         * it at once, so the error is amplified four ways. */
        if (cv >  g_corr_cap) cv =  g_corr_cap;
        if (cv < -g_corr_cap) cv = -g_corr_cap;
        prune_eval += cv;
    }
    if (g_corr_full && g_corr_full != 3 && want_eval && !lazy_used  /* CORR_FULL */
            && prune_eval > -MATE_THRESH && prune_eval < MATE_THRESH)
        prune_eval += corr_full_get(g_tls, b);

    /* --- pre-move pruning (non-PV, not in check) ------------------- */
    if (g_prune && !is_pv && !in_chk && abs(beta) < MATE_THRESH) {
        /* reverse futility / static null-move (P-04: an improving node
         * prunes one ply deeper for the same eval; off/not-improving = v34) */
        if (depth <= g_rfp_depth && !excluded          /* SINGULAR_EXT: a
                                                 * static cut is not "another
                                                 * move reaches sbeta" */
                && prune_eval - rfp_margin(depth - improving) >= beta)
            return g_rfp_blend ? (prune_eval + beta) / 2   /* RFP_BLEND */
                               : prune_eval;
        /* FI-106 razoring: hopeless by a wide margin -- let qsearch confirm
         * before believing it. Never returns a static score. */
        if (g_razor_margin && depth <= g_razor_depth && !excluded
                && prune_eval + g_razor_margin + 250 * depth <= alpha) {
            int rv = qsearch(b, alpha - 1, alpha, ply, in_chk, hmc);
            if (CS_UNWINDING()) return 0;
            if (rv < alpha) return rv;
        }
        /* null-move pruning (hmc 0 below the null: repetition/50-move
         * cannot be tracked across a non-move, so disable them there) */
        if (depth >= 3 && prune_eval >= beta && has_non_pawn(b, b->turn)
            && !(g_null_nodouble && prev12 == 0xFFFFFFFF)   /* FI-24(a) */
            && !(g_null_r50 && hmc >= R50_TT_HMC)          /* NULL_R50_GATE */
            && !(g_nmp_cut && !cutnode)                    /* NMP_CUT */
            && !excluded                              /* SINGULAR_EXT */
            && !(g_cb2 && g_no_null)) {      /* CB-02(c): verify subtree */
            /* base + depth / div in x100; whole numbers give the old value */
            int R = (g_tn[TN_NULL_BASE] * g_tn[TN_NULL_DIV] + 10000 * depth)
                    / (100 * g_tn[TN_NULL_DIV]);
            if (g_null_evalr) {              /* FI-24(b): eval-scaled R */
                int x = (prune_eval - beta) / g_tn[TN_NULL_EVAL_DIV];
                if (x > 2) x = 2;
                if (x > 0) R += x;
            }
            Board c = *b; make_null(&c);
            if (g_cont_hist) g_ctx[ply + 1] = 0;   /* CONT_HIST: none */
            if (g_use_nnue)                  /* FI-15: null moves no pieces --
                                              * propagate the slot; nn_eval
                                              * swaps perspectives via turn */
                nn_push_null(g_tls->nn, ply);           /* (lazy: copied on first read) */
            g_pq[ply + 1] = 0;               /* PRIOR_CM: no prior move */
            int ns = -negamax(&c, depth - 1 - R, -beta, -beta + 1, ply + 1,
                              0xFFFFFFFF, 0, 0, chk, srb,
                              CUT_LABELS ? 0 : 1);  /* FI-103; NMP_CUT: the
                                                     * null child is an
                                                     * expected ALL node */
            if (CS_UNWINDING()) return 0;            /* ns is garbage */
            if (ns >= beta) {
                int verified = 1;
                if (g_cb2 && g_null_verify && depth >= 10) {
                    /* CB-02(c): confirm the deep cutoff with a reduced
                     * no-null re-search at THIS node (same window). */
                    g_no_null = 1;
                    int vs = negamax(b, depth - 1 - R, beta - 1, beta, ply,
                                     prev12, in_chk, hmc, chk, srb, 1);
                    g_no_null = 0;
                    if (CS_UNWINDING()) return 0;
                    if (vs < beta) verified = 0;     /* zugzwang mis-cut */
                }
                if (verified) {
                    if (!g_score_hyg) return beta;   /* v37: fail-hard */
                    /* CB-01 (d): keep the fail-soft bound (tighter TT
                     * info); an unproven null-move MATE is never trusted
                     * -- clamp. */
                    if (ns >= MATE_THRESH) ns = beta;
                    PC_RESYNC(b);
                    if (g_use_tt && tte && ns < MATE_THRESH
                        && !CS_UNWINDING()) {
                        if (g_tt_ways == 2) tte = tt_slot(key);  /* TT_WAYS:
                                             * the null and verify searches
                                             * may have refilled the pair */
                        /* all three stores pass ttpv, like every other
                         * store of the node: a literal 0 here erased the
                         * FI-104 marker that the note calls sticky. The bit
                         * has a reader only with TTPV_LMR on. */
                        if (!g_cb2) {
                            tt_store_raw(g_tls, tte, key, ns, 0, depth, TT_LOWER,
                                         store_eval, ttpv);   /* FI-106 */
                        } else {
                            /* CB-02(a)/FB-22: obey the replacement policy;
                             * never clobber a DEEPER entry, and keep a
                             * same-key entry's move (ordering asset). */
                            TTEntry cur = tt_snapshot(tte);   /* FB-12 */
                            uint64_t ck = cur.key_x ^ cur.d1 ^ cur.d2;
                            if (ck == key) {
                                if (depth >= TT_DEPTH(cur)
                                    && !tt_exact_shield(cur, depth,
                                                        TT_LOWER))  /* FI-48 */
                                    tt_store_raw(g_tls, tte, key, ns,
                                                 TT_MOVE(cur) & 0x7FFF,
                                                 depth, TT_LOWER,
                                                 store_eval, ttpv);
                            } else if (TT_GEN(cur) != (int)(uint16_t)g_gen
                                       || depth >= TT_DEPTH(cur)
                                                   + tt_exact_bonus(cur)) {
                                tt_store_raw(g_tls, tte, key, ns, 0, depth,
                                             TT_LOWER, store_eval, ttpv);
                            }
                        }
                    }
                    return ns;
                }
            }
        }
    }

    /* FI-107 ProbCut. See set_probcut for why the qsearch filter and the TT
     * veto are the design and not optimisations. */
    if (g_probcut_margin && depth >= g_probcut_depth && !is_pv && !in_chk
            && !excluded                              /* SINGULAR_EXT */
            && beta > -MATE_THRESH && beta < MATE_THRESH) {
        int pbeta = beta + g_probcut_margin;
        /* TT veto: a DEEPER search already knows this node misses pbeta. */
        if (pbeta < MATE_THRESH
                && !(tt_sh_flag >= 0 && tt_depth >= depth - g_probcut_red
                     && tt_sh_val < pbeta)) {
            uint32_t pcm[256];
            int npc = gen_noisy(b, pcm);
            /* counter_key is not yet computed this far up the node, and 0 is
             * already its "none" sentinel -- captures order on MVV-LVA/SEE
             * (plus capture history under CAPT_HIST) anyway, so the counter
             * slot buys nothing here. */
            order_moves(g_tls, b, pcm, npc, ply, 0, tt_move, NULL, NULL, NULL, NULL,
                        NULL, NULL, 0, 0);
            for (int i = 0; i < npc; i++) {
                uint32_t m = pcm[i] & 0x3FFFFF;
                Board c = *b;
                apply_move(&c, m);
                int gc = in_check(&c);
                if (g_use_nnue) nn_push(g_tls->nn, ply, b, &c, m);
                /* stage 1: cheap filter */
                int v = -qsearch(&c, -pbeta, -pbeta + 1, ply + 1, gc, 0);
                if (CS_UNWINDING()) return 0;
                if (v < pbeta) continue;
                /* stage 2: a REAL search confirms before anything is cut */
                uint32_t pcp = 0xFFFFFFFF;       /* PROBCUT_SENTINEL_FIX */
                if (g_probcut_cp && ply + 1 < CS_MAXPLY)
                    pcp = (uint32_t)((m & 63) << 6 | ((m >> 6) & 63));
                if (g_cont_hist)                 /* CONT_HIST child context */
                    g_ctx[ply + 1] = (uint16_t)(cont_pc(b->turn, m) + 1);
                g_pq[ply + 1] = 0;               /* PRIOR_CM: a capture */
                v = -negamax(&c, depth - g_probcut_red, -pbeta, -pbeta + 1,
                             ply + 1, pcp, gc, 0, chk, srb,
                             CUT_LABELS ? !cutnode : 0);   /* NMP_CUT: SF label */
                if (CS_UNWINDING()) return 0;
                if (v >= pbeta && g_probcut_store && g_use_tt && tte) {
                    /* PROBCUT_STORE: v is a bound at the verified depth */
                    int pd = depth - g_probcut_red + 1;
                    if (g_tt_ways == 2) tte = tt_slot(key);   /* TT_WAYS */
                    TTEntry cur = tt_snapshot(tte);
                    uint64_t ck = cur.key_x ^ cur.d1 ^ cur.d2;
                    if (ck == key
                            ? (TT_DEPTH(cur) <= pd
                               && !tt_exact_shield(cur, pd, TT_LOWER))
                            : (TT_GEN(cur) != (int)(uint16_t)g_gen
                               || TT_DEPTH(cur) + tt_exact_bonus(cur) <= pd)) {
                        PC_RESYNC(b);
                        tt_store_raw(g_tls, tte, key,
                                     v >= MATE_THRESH ? v + ply : v,
                                     m & 0x7FFF, pd, TT_LOWER, store_eval,
                                     ttpv);
                    }
                }
                if (v >= pbeta)
                    return (g_probcut_mate && v >= MATE_THRESH) ? v
                           : v - (pbeta - beta);   /* still >= beta; do not
                                                  * report the inflated score */
            }
        }
    }

    /* FI-59: warm-start an untouched killer slot from two plies up, BEFORE
     * either ordering path snapshots g_killers[ply] -- so staged and array
     * see the same table (P-23 stream identity). */
    if (g_killer_inherit && ply >= 2 && ply < CS_MAXPLY
            && g_killers[ply][0] == 0) {
        g_killers[ply][0] = g_killers[ply - 2][0];
        g_killers[ply][1] = g_killers[ply - 2][1];
    }

    uint32_t counter_key = (prev12 != 0xFFFFFFFF) ? g_counter[prev12] : 0;

    /* CONT_HIST: the 1-ply and 2-ply context rows, looked up once per node
     * (NULL = no context, or the toggle is off -> v67 node-exact). */
    const int16_t* ch1 = NULL;
    const int16_t* ch2 = NULL;
    int16_t* ch1w = NULL;
    int16_t* ch2w = NULL;
    int16_t* ch4w = NULL;            /* CONT_HIST_46: ch6 only with ch4 */
    int16_t* ch6w = NULL;
    uint64_t thr = 0;                /* THREAT_HIST: one map per node */
    if (g_threat_hist) { thr = opp_threats(b); g_thr[ply] = thr; }
    if (g_cont_hist) {
        int p1 = g_ctx[ply], p2 = ply >= 1 ? g_ctx[ply - 1] : 0;
        if (p1) ch1 = ch1w = g_cont[p1 - 1];
        if (p2) ch2 = ch2w = g_cont[p2 - 1];
        if (g_cont_46 && ply >= 3 && g_ctx[ply - 3]) {
            ch4w = g_cont[g_ctx[ply - 3] - 1];
            if (ply >= 5 && g_ctx[ply - 5]) ch6w = g_cont[g_ctx[ply - 5] - 1];
        }
    }
    int16_t* phr = g_pawn_hist                       /* PAWN_HIST row */
                 ? g_phist[pawn_key(b) & (PH_SIZE - 1)] : NULL;

    /* P-23: staged ordering engages at not-in-check, full-ordering nodes
     * with P-43 off (single-reply needs the total move count up front);
     * everything else keeps the v35 generate-all path. */
    /* SINGULAR_EXT: is the TT move the only good move here? */
    int se_ext = 0;
    if (g_singext && tt_move && !excluded && ply > 0 && !in_chk
            && depth >= g_se_mind && tt_depth >= depth - 3
            && (tt_sh_flag == TT_LOWER || tt_sh_flag == TT_EXACT)
            && tt_sh_val > -MATE_THRESH && tt_sh_val < MATE_THRESH
            && !tt_r50_stale(hmc, tt_sh_val)  /* the cutoff ignores it too */
            && ply < 2 * g_se_rdepth && ply + 1 < CS_MAXPLY) {
        int sbeta = tt_sh_val - g_tn[TN_SE_MARGIN] * depth / 100;
        int sdepth = (depth - 1) / 2;
        /* the same-ply search rewrites these per-ply slots; the outer node
         * and its children must see the outer node's own values */
        int hs_save = g_hs_eval[ply], se_save = g_seval[ply];
        g_excl[ply] = tt_move;
        int sv = negamax(b, sdepth, sbeta - 1, sbeta, ply, prev12, 0, hmc,
                         chk, srb, cutnode);
        g_excl[ply] = 0;                 /* restored on every path */
        g_hs_eval[ply] = hs_save; g_seval[ply] = se_save;
        if (CS_UNWINDING()) return 0;
        /* +1 only while the line has room under the CS_MAXPLY bound (64,
         * which returns a static eval, or 0 in check): every singular node
         * keeps the depth, so a deep root could otherwise reach it */
        if (sv < sbeta) {
            se_ext = (ply + depth + 16 < CS_MAXPLY) ? 1 : 0;
            if (se_ext == 1 && g_se_double && !is_pv) {      /* SE_DOUBLE */
                /* tt_move is the 15-bit key (no victim bits): a quiet TT
                 * move lands on an empty square, does not promote, and is
                 * not a pawn's diagonal step (en passant) */
                int fr = tt_move & 63, to = (tt_move >> 6) & 63;
                int tt_quiet = !((b->occ[0] | b->occ[1]) & (1ULL << to))
                               && !((tt_move >> 12) & 7)
                               && !(((b->pawns >> fr) & 1) && ((fr ^ to) & 7));
                if (sv < sbeta - g_se_dmargin) se_ext = 2;
                if (tt_quiet && sv < sbeta - g_se_tmargin) se_ext = 3;
            }
        }
        else if (g_multicut_score && !is_pv && sv >= beta)   /* MULTICUT_SCORE */
            return sv >= MATE_THRESH ? beta : beta + (sv - beta) / 2;
        else if (!is_pv && sbeta >= beta) return sbeta;      /* multicut */
        else if (tt_sh_val >= beta) se_ext = -1;     /* negative extension */
    }

    int staged = (g_staged == 1 && g_order_mode == 1 && !in_chk
                  && !g_single_reply);
    Stager st;
    uint32_t moves[256];
    int msc[256];                    /* FI-02.4: lazy-pick scores */
    int n = 0, sr_ext = 0;
    if (staged) {
        stager_init(g_tls, &st, b, ply, counter_key, tt_move, ch1, ch2, phr,
                    ch4w, ch6w, thr);
    } else {
        n = gen_legal(b, moves);
        if (n == 0) {                                /* ply-relative mate */
            if (!in_chk) SM_TALLY(b);
            int tv = in_chk ? -CS_INF + ply
                            : (g_sm_contempt ? draw_score(b) : 0);   /* FB-48 */
            PC_RESYNC(b);
            tt_store_terminal(g_tls, tte, key, tv, ply);    /* FI-54 */
            return tv;
        }
        /* P-43: single-reply extension -- node-level, fires when this node
         * has exactly one legal move (spends from the srb budget). */
        sr_ext = (g_single_reply && n == 1 && srb > 0) ? 1 : 0;

        if (g_staged == 2 && g_order_mode == 1 && !in_chk && !g_single_reply
                && g_qs_see_margin == 0) {
            /* VERIFY mode: the staged stream must equal order_moves' sorted
             * array move-for-move at every eligible node. Not with an FI-90
             * margin: the stager sorts captures into good and bad by the
             * margin, order_moves by the sign of SEE. */
            uint32_t ref[256];
            for (int i = 0; i < n; i++) ref[i] = moves[i];
            order_moves(g_tls, b, ref, n, ply, counter_key, tt_move, NULL, ch1, ch2,
                        phr, ch4w, ch6w, thr, 0);
            Stager vs;
            stager_init(g_tls, &vs, b, ply, counter_key, tt_move, ch1, ch2, phr,
                        ch4w, ch6w, thr);
            for (int i = 0; i < n; i++) {
                uint32_t sm = stager_next(g_tls, &vs);
                /* FI-02.3 tags live in bits 22-23 of order_moves' output;
                 * the staged stream never sets them -- compare payload. */
                if ((sm & 0x3FFFFF) != (ref[i] & 0x3FFFFF)) {
                    fprintf(stderr, "P-23 VERIFY MISMATCH ply=%d i=%d/%d "
                            "staged=%08x ref=%08x\n", ply, i, n, sm, ref[i]);
                    abort();
                }
            }
            if (stager_next(g_tls, &vs) != 0) {
                fprintf(stderr, "P-23 VERIFY: staged stream longer than "
                        "gen_legal (n=%d)\n", n);
                abort();
            }
        }
        order_moves(g_tls, b, moves, n, ply, counter_key, tt_move, msc, ch1, ch2, phr,
                    ch4w, ch6w, thr, 0);
    }

    int color = b->turn, best = -CS_INF;
    uint32_t best_move = 0;
    uint32_t quiets[256]; int nq = 0;
    uint16_t quiets_ck[256];             /* CONT_HIST: their coloured pc */
    uint32_t caps_tried[64]; int nct = 0;    /* CAPT_HIST: searched captures */
    int lmp_lim = (g_prune && !is_pv && !in_chk && depth <= 3) ? g_lmp[depth] : 999;
    if (g_lmp_formula) {                             /* LMP_FORMULA: replaces
                                                      * the table above and
                                                      * LMP_DEEP below */
        if (g_prune && !is_pv && !in_chk && depth <= LMPF_DEPTH)
            lmp_lim = (g_tn[TN_LMP_BASE] + g_tn[TN_LMP_SLOPE] * depth * depth)
                      / 100 / ((g_improving && !improving) ? 2 : 1);
    } else if (g_lmp_deep && g_prune && !is_pv && !in_chk && depth > 3
            && depth <= LMPD_DEPTH) {                /* LMP_DEEP */
        lmp_lim = 3 + depth * depth;
        if (g_improving && !improving)
            lmp_lim = lmp_lim / 2 > 14 ? lmp_lim / 2 : 14;
    }
    if (g_lmr_failhigh) g_fh_cnt[ply + 2] = 0;       /* LMR_FAILHIGH */
    CheckInfo ci; int ci_state = 0;      /* XFUT: 0 not built, 1 built */
    for (int i = 0; ; i++) {
        uint32_t m;
        if (staged) {
            st.sat = (best > -MATE_THRESH && nq >= lmp_lim);
            st.fut = (g_prune && !is_pv && !in_chk && depth == 1
                && best > -MATE_THRESH
                && prune_eval + g_fut_margin
                   + fut_imp <= alpha);
            m = stager_next(g_tls, &st);
            /* FUT_BEST: raise only once the stager has really dropped a
             * futile quiet, as the unstaged path raises at its `continue`.
             * prune_eval, alpha and the margin are fixed at a depth-1
             * non-PV node, so the value is the same whenever it lands. */
            if (g_fut_best && st.futdrop && best > -MATE_THRESH) {
                int fv = prune_eval + g_fut_margin
                       + fut_imp;
                if (fv > best && fv < MATE_THRESH) best = fv;
            }
            if (!m) break;
            i += st.skipped; st.skipped = 0;
        } else {
            if (i >= n) break;
            m = pick_next(moves, msc, i, n);   /* FI-02.4 */
        }
        if (excluded && (m & 0x7FFF) == excluded)
            continue;                                /* SINGULAR_EXT */
        if (i == 0) best_move = m;
        int victim = (m >> MV_SHIFT_VICTIM) & 7;
        int mover  = (m >> MV_SHIFT_MOVER) & 7;
        int fromto = (m & 63) << 6 | ((m >> 6) & 63);
        int quiet  = !victim && !((m >> 12) & 7);    /* not capture/promo */
        int child_hmc = (victim || mover == PT_PAWN) ? 0 : hmc + 1;

        if (quiet && best > -MATE_THRESH && nq >= lmp_lim) {
            if (!g_lmp_check) continue;              /* late-move pruning */
            if (!ci_state) { check_info(b, &ci); ci_state = 1; }
            if (!direct_check(&ci, m)) continue;     /* LMP_CHECK */
        }

        /* FI-18: SEE-losing capture? (staged: stage 6 emits exactly the
         * SEE-negative captures; array path: FI-02.3 tag 2 = SEE < 0) */
        int badcap = staged ? (st.stage == 6) : (((m >> 22) & 3) == 2);

        if (g_prune && quiet && !is_pv && !in_chk && depth == 1
                && best > -MATE_THRESH && mover != PT_KING
                && prune_eval + g_fut_margin
                   + fut_imp <= alpha) {
            if (!ci_state) { check_info(b, &ci); ci_state = 1; }
            if (ci.ok && !(ci.dc & (1ULL << (m & 63)))
                    && !(ci.chk[mover] & (1ULL << ((m >> 6) & 63)))) {
                if (g_fut_best) {                        /* FUT_BEST */
                    int fv = prune_eval + g_fut_margin
                           + fut_imp;
                    if (fv > best && fv < MATE_THRESH) best = fv;
                }
                continue;          /* XFUT: provably no check => futility-pruned unmade */
            }
        }
        /* The check test without the make: an ordinary move (no promotion, no
         * ep, not the king, not a discovery candidate) checks iff it lands on
         * a checking square of its type. The first move takes the scan after
         * the make instead: many nodes cut on it. -1 = ask after the make. */
        int gives_check = -1;
        if (i >= 1 && !ci_state) { check_info(b, &ci); ci_state = 1; }
        if (ci_state && ci.ok && mover != PT_KING
                && !(m & (0x7000u | MV_BIT_EP)) && !(ci.dc & (1ULL << (m & 63))))
            gives_check = (int)((ci.chk[mover] >> ((m >> 6) & 63)) & 1);

        /* FI-38: prune a SEE-losing capture whose loss exceeds K per ply of
         * depth -- before its table line, its copy and its make are paid for,
         * whenever the check test needed none of them. */
        const int see_prune = g_see_scaled && badcap && !is_pv && !in_chk
                              && depth <= 6 && best > -MATE_THRESH;
        if (see_prune && gives_check == 0
                && !see_ge(b, m, -g_see_scaled * depth))
            continue;

        uint64_t pk = key_after_approx(b, m);        /* prefetch before the */
        TT_PREFETCH(pk);                             /* make, not after it  */
        uint32_t nx = staged ? stager_peek(&st) : 0;
        if (nx) {
            uint64_t nk = key_after_approx(b, nx);
            TT_PREFETCH(nk);
        }
        Board c = *b;
        apply_move(&c, m);
        if (c.key != pk) TT_PREFETCH(c.key);         /* FI-17 */
        if (gives_check < 0) {
            gives_check = in_check(&c);
            if (see_prune && !gives_check
                    && !see_ge(b, m, -g_see_scaled * depth))
                continue;
        }

        /* FI-38 quiets half: prune a quiet move that hangs more than
         * K2 * depth^2 on its destination square. A Chess960 castle (king
         * onto its own rook) is exempt: its `to` is the ROOK's square, so
         * see_quiet would price a king standing where the rook stood. */
        if (g_see_quiet && quiet && !is_pv && !in_chk && !gives_check
                && !(mover == PT_KING && (b->occ[b->turn] & (1ULL << ((m >> 6) & 63))))
                && depth <= 4 && best > -MATE_THRESH
                && see_quiet(b->pawns, b->knights, b->bishops, b->rooks,
                             b->queens, b->kings, b->occ[WHITE], b->occ[BLACK],
                             b->turn, m & 63, (m >> 6) & 63)
                   < -g_see_quiet * depth * depth)
            continue;

        if (g_quiet_hist_prune && quiet && !is_pv && !in_chk && !gives_check
                && depth <= QHP_DEPTH && best > -MATE_THRESH) {  /* QUIET_HIST_PRUNE */
            int hs = *hist_ref(g_tls, b->turn, ((m & 63) << 6) | ((m >> 6) & 63), thr);
            int ck = cont_pc(color, m);
            if (ch1) hs += ch1[ck];
            if (ch2) hs += ch2[ck];
            if (hs < -g_quiet_hist_prune * depth) continue;
        }

        if (g_prune && quiet && !is_pv && !in_chk && !gives_check && depth == 1
                && best > -MATE_THRESH
                && prune_eval + g_fut_margin
                   + fut_imp <= alpha) {
            if (g_fut_best) {                            /* FUT_BEST */
                int fv = prune_eval + g_fut_margin
                       + fut_imp;
                if (fv > best && fv < MATE_THRESH) best = fv;
            }
            continue;    /* frontier futility (fut_imp: FUT_IMPROVING) */
        }

        if (quiet) {
            if (g_cont_hist || g_pawn_hist)
                quiets_ck[nq] = (uint16_t)cont_pc(color, m);
            quiets[nq++] = fromto;
        } else if (g_capt_hist && victim && nct < 64) {
            caps_tried[nct++] = m;                   /* CAPT_HIST */
        }

        /* P-01 check extension (off since v70; with LMR_CHECK it can meet LMR)
         * + P-43 single-reply (node-level; can stack, but n==1 => one line). */
        int ext = (g_check_ext && gives_check && chk > 0) ? 1 : 0;
        int nd = depth - 1 + ext + sr_ext;
        if (se_ext && (m & 0x7FFF) == tt_move)
            nd += se_ext;                            /* SINGULAR_EXT */
        int child_chk = chk - ext;
        int child_srb = srb - sr_ext;

        /* late-move reduction on quiet, late moves; checks only with LMR_CHECK */
        int R = 0;
        if (g_prune && depth >= 3 && i >= 3 && !in_chk
                && (!gives_check || (g_lmr_check && quiet))
                && (quiet || (g_lmr_badcap && badcap))) {   /* FI-64 */
            R = g_lmr[depth < 64 ? depth : 63][i < 64 ? i : 63];
            if (is_pv && R) R--;
            if (g_cutnode_lmr && cutnode && !is_pv) R++;   /* FI-103 */
            if (g_lmr_ttcap && quiet && tt_move              /* LMR_TTCAP */
                    && ((b->occ[b->turn ^ 1] >> ((tt_move >> 6) & 63)) & 1))
                R++;
            if (g_lmr_failhigh && g_fh_cnt[ply + 1] > 2) R++; /* LMR_FAILHIGH */
            if (gives_check && R) R--;                       /* LMR_CHECK */
            if (g_ttpv_lmr && ttpv && R) R--;             /* FI-104 */
            if (g_improving && !improving) R++;      /* P-04: sharpen declining lines */
            if (g_lmr_chist && quiet) {              /* LMR_CHIST */
                int hs = *hist_ref(g_tls, b->turn, ((m & 63) << 6) | ((m >> 6) & 63), thr);
                if (ch1 || ch2) {
                    int ck = cont_pc(color, m);
                    if (ch1) hs += ch1[ck];
                    if (ch2) hs += ch2[ck];
                }
                int adj = hs / (g_hist_bonus ? g_histb_lmr_div /* HIST_BONUS */
                                             : g_lmrch_div);
                if (adj > 2) adj = 2; else if (adj < -2) adj = -2;
                R -= adj;
            } else if (g_lmr_hist && quiet) {        /* FI-04: history nudge --
                                                      * quiet-only butterfly
                                                      * table (FI-64 gate) */
                int adj = *hist_ref(g_tls, b->turn, ((m & 63) << 6) | ((m >> 6) & 63), thr)
                        / g_lmr_hist;
                if (adj > 1) adj = 1; else if (adj < -1) adj = -1;
                R -= adj;
            }
            if (R > depth - 2) R = depth - 2;
            if (R < 0) R = 0;
        }
        if (g_fut_lmr && g_prune && quiet && !is_pv && !in_chk && !gives_check
                && depth >= 2 && depth - R <= FUTL_DEPTH && best > -MATE_THRESH
                && alpha < MATE_THRESH       /* keep looking for a shorter mate */
                && prune_eval + FUTL_BASE + FUTL_SLOPE * (depth - R) <= alpha) {
            int fv = prune_eval + FUTL_BASE + FUTL_SLOPE * (depth - R);
            if (fv > best) best = fv;
            nq--;            /* never searched: no malus, no LMP count */
            continue;                                /* FUT_LMR */
        }

        if (g_use_nnue)      /* FI-15: child accumulator (after every prune
                              * gate above -- pruned moves never pay) */
            nn_push(g_tls->nn, ply, b, &c, m);
        if (g_cont_hist)     /* CONT_HIST: the move entering ply+1 (after
                              * the prune gates, like the accumulator) */
            g_ctx[ply + 1] = (uint16_t)(cont_pc(color, m) + 1);

        uint32_t cp = (ply + 1 < CS_MAXPLY) ? (uint32_t)fromto : 0xFFFFFFFF;
        g_pq[ply + 1] = (uint8_t)quiet;              /* PRIOR_CM */
        int v;
        /* NMP_CUT: Stockfish's expected-node labels. The first move of a
         * cut node leads to an ALL node and vice versa; a reduced scout
         * expects a cut; an unreduced scout and the re-search after a
         * reduced fail-high flip the parent's label. Off: v67's labels
         * (first child inherits, every scout is a cut node). */
        int cn_first = CUT_LABELS ? (!is_pv && !cutnode) : cutnode;
        int cn_scout = CUT_LABELS ? (R ? 1 : !cutnode) : 1;
        int cn_full  = CUT_LABELS ? !cutnode : 1;
        if (i == 0) {
            v = -negamax(&c, nd, -beta, -alpha, ply + 1, cp, gives_check, child_hmc, child_chk, child_srb, cn_first);
        } else {                                     /* PVS scout (reduced) */
            if (g_hindsight) g_hs_red[ply + 1] = R;  /* HINDSIGHT */
            v = -negamax(&c, nd - R, -alpha - 1, -alpha, ply + 1, cp, gives_check, child_hmc, child_chk, child_srb, cn_scout);
            if (g_hindsight) g_hs_red[ply + 1] = 0;
            int rd = nd - R;                         /* the scout's depth */
            if (g_research_adj && R && v > alpha) {  /* RESEARCH_ADJ */
                if (v > best + RESEARCH_DEEPER) {
                    if (ply + depth + 16 < CS_MAXPLY) nd++;
                } else if (v < best + RESEARCH_SHALLOW) nd--;
            }
            if (R && v > alpha && nd > rd) {         /* reduced scout beat alpha */
                v = -negamax(&c, nd, -alpha - 1, -alpha, ply + 1, cp, gives_check, child_hmc, child_chk, child_srb, cn_full);
                if (g_cont_lmr && quiet && !CS_UNWINDING()) { /* CONT_LMR */
                    int bb = v > alpha ? hist_bonus(depth) : -hist_bonus(depth);
                    int ck = cont_pc(color, m);
                    if (ch1w) cont_update(&ch1w[ck], bb);
                    if (ch2w) cont_update(&ch2w[ck], bb);
                }
            }
            if (v > alpha && v < beta)               /* full-window PV re-search */
                v = -negamax(&c, nd, -beta, -alpha, ply + 1, cp, gives_check, child_hmc, child_chk, child_srb, 0);
        }
        if (CS_UNWINDING()) return 0;                /* v is garbage: unwind */
        if (is_pv && v > alpha && v < beta)          /* PV-01: in-window best;
                                                      * the last (re)search was
                                                      * full-window, so the
                                                      * child line is fresh */
            pv_store(g_tls, ply, m);

        if (v > best) { best = v; best_move = m; }
        if (g_alpha_raise && is_pv && v > alpha && v < beta && depth > 2
                && depth < 12 && v > -MATE_THRESH && v < MATE_THRESH) {
            depth--;                                 /* ALPHA_RAISE */
            ar_cut++;
        }
        if (v > alpha) alpha = v;
        if (alpha >= beta) {                         /* fail-hard cutoff */
            if (g_lmr_failhigh) g_fh_cnt[ply]++;     /* LMR_FAILHIGH */
            if (g_capt_hist) {                       /* CAPT_HIST: the cutter
                                                      * (if a capture) gains,
                                                      * every other searched
                                                      * capture loses */
                int bonus = g_capt_hist == 2 ? hist_bonus(depth)
                                             : depth * depth;
                if (victim) cont_update(capth_slot(g_tls, color, m), bonus);
                for (int q = 0; q < nct; q++)
                    if ((caps_tried[q] & 0x7FFF) != (m & 0x7FFF))
                        cont_update(capth_slot(g_tls, color, caps_tried[q]), -bonus);
            }
            if (quiet) {
                int bonus = hist_bonus(depth);       /* HIST_BONUS */
                hist_update(g_tls, color, fromto, bonus, thr);
                for (int q = 0; q < nq - 1; q++)
                    hist_update(g_tls, color, quiets[q],
                                g_malus_shrink ? -(bonus * 8 / (8 + q))
                                               : -bonus, thr);   /* MALUS_SHRINK */
                if (ch1w || ch2w || phr || ch4w) {   /* CONT_HIST / PAWN_HIST:
                                                      * same rule; the cutter
                                                      * is quiets[nq-1] */
                    for (int q = 0; q < nq; q++) {
                        int bb = q == nq - 1 ? bonus
                               : g_malus_shrink ? -(bonus * 8 / (8 + q))
                               : -bonus;                         /* MALUS_SHRINK */
                        if (ch1w) cont_update(&ch1w[quiets_ck[q]], bb);
                        if (ch2w) cont_update(&ch2w[quiets_ck[q]], bb);
                        if (phr)  cont_update(&phr[quiets_ck[q]], bb);
                        if (ch4w) cont_update(&ch4w[quiets_ck[q]], bb);
                        if (ch6w) cont_update(&ch6w[quiets_ck[q]], bb);
                    }
                }
                uint32_t kk = m & 0x7FFF;
                if (ply < CS_MAXPLY && g_killers[ply][0] != kk) {
                    g_killers[ply][1] = g_killers[ply][0];
                    g_killers[ply][0] = kk;
                }
                if (prev12 != 0xFFFFFFFF) g_counter[prev12] = kk;
            } else if (g_quiet_malus_all && nq > 0) {
                /* FI-60: a bad-capture/promo cutoff still punishes the
                 * quiets that were tried and failed. Cutter is NOT in
                 * quiets[] -> sweep the full nq. No bonus, no killer or
                 * counter write (those stay quiet-only). */
                int bonus = hist_bonus(depth);       /* HIST_BONUS */
                for (int q = 0; q < nq; q++)
                    hist_update(g_tls, color, quiets[q], -bonus, thr);
                for (int q = 0; q < nq && (ch1w || ch2w || phr || ch4w); q++) {
                    if (ch1w) cont_update(&ch1w[quiets_ck[q]], -bonus);
                    if (ch2w) cont_update(&ch2w[quiets_ck[q]], -bonus);
                    if (phr)  cont_update(&phr[quiets_ck[q]], -bonus);
                    if (ch4w) cont_update(&ch4w[quiets_ck[q]], -bonus);
                    if (ch6w) cont_update(&ch6w[quiets_ck[q]], -bonus);
                }
            }
            break;
        }
    }

    /* P-23: on the staged path mate/stalemate is discovered by exhaustion --
     * no stage produced a single legal move. (best_move can only stay 0 with
     * zero moves streamed: the first streamed move is never skipped, since
     * LMP/futility both require best > -MATE_THRESH.) Return BEFORE the TT
     * store, exactly like the v35 n==0 path. */
    if (excluded && best == -CS_INF)
        return alpha;          /* SINGULAR_EXT: nothing but the excluded
                                * move -- "every other move fails low" */
    if (staged && best_move == 0) {
        if (!in_chk) SM_TALLY(b);
        int tv = in_chk ? -CS_INF + ply
                        : (g_sm_contempt ? draw_score(b) : 0);       /* FB-48 */
        PC_RESYNC(b);
        tt_store_terminal(g_tls, tte, key, tv, ply);        /* FI-54 */
        return tv;
    }

    /* PRIOR_CM: a fail-low node credits the quiet move that led here */
    if (g_prior_cm && best <= alpha_orig && !excluded && prev12 != 0xFFFFFFFF
            && ply < CS_MAXPLY && g_pq[ply] && !g_no_null  /* not inside a
                                * CB-02 null-verify re-search: it re-enters
                                * THIS node, which would credit twice */
            && !CS_UNWINDING())
        hist_update(g_tls, color ^ 1, (int)prev12, hist_bonus(depth),   /* HIST_BONUS */
                    g_threat_hist ? g_thr[ply - 1] : 0);   /* parent's map */

    /* FH_BLEND: pull a non-mate fail-high toward beta, weighted by depth */
    if (g_fh_blend && best >= beta
            && best > -MATE_THRESH && best < MATE_THRESH
            && beta > -MATE_THRESH && beta < MATE_THRESH)
        best = (best * depth + beta) / (depth + 1);

    /* --- TT store: gen-aware depth-preferred, ply-relative mates ---- *
     * Same key: deeper-or-equal wins. Different key: an entry from an older
     * search generation is freely replaceable, a current-gen one only for
     * deeper-or-equal depth (the TT persists across ID iterations/moves).
     * Never store while unwinding (belt-and-braces: the loop returns before
     * reaching here, but a garbage store would poison EVERY later search
     * through the shared, persistent table). */
    if (g_use_tt && tte && !CS_UNWINDING()) {   /* FB-13b: tte NULL when TT-less */
        if (g_tt_ways == 2) tte = tt_slot(key); /* TT_WAYS: re-pick after the
                                                  * subtree reshuffled the pair */
        TTEntry cur = tt_snapshot(tte);   /* FB-12 */
        uint64_t cur_key = cur.key_x ^ cur.d1 ^ cur.d2;
        /* FI-48: flag hoisted above the replace test (the shield needs it). */
        int flag = (best <= alpha_orig) ? TT_UPPER
                 : (best >= beta)       ? TT_LOWER : TT_EXACT;
        /* FI-109: this node just PROVED a value. Where it disagrees with the
         * static eval, that disagreement is the signal -- learn it against
         * this pawn structure. EXACT only: a bound is not a measurement. Depth
         * >= 4 so shallow noise is not learned. `want_eval` is required
         * because static_eval is a SENTINEL 0 when the node never evaluated
         * (in check, or a PV node without improving) -- learning from that
         * would poison the table with fake -eval-sized gaps. `lazy_used`
         * excludes FI-106's bound, which is also not a measurement.
         * Fires on resolution, not on winning the replacement race.
         *
         * NOT "EXACT stores only", which is what FI-36 specified: TT_EXACT
         * needs alpha_orig < best < beta, i.e. a full window, i.e. a PV node
         * -- and want_eval is (!is_pv || g_improving) with g_improving 0 by
         * default, so it is FALSE at exactly those nodes. The two conditions
         * are mutually exclusive under the shipped defaults and the spec's
         * version measured as a DEAD GATE (bench byte-identical). */
        if (g_corr_hist && depth >= 4 && want_eval && !lazy_used
                && !excluded                          /* SINGULAR_EXT */
                && best > -MATE_THRESH && best < MATE_THRESH
                /* The bound must be INFORMATIVE in the direction of the gap:
                 * a fail-high proves only a lower bound, so it cannot testify
                 * that the search came in BELOW the static eval, and vice
                 * versa. This is Stockfish's rule. */
                && ((best < static_eval && flag != TT_LOWER)
                    || (best > static_eval && flag != TT_UPPER)))
            corr_update(g_tls, b, best - static_eval, depth);
        if (g_corr_full && g_corr_full != 3 && want_eval && !lazy_used && !in_chk  /* CORR_FULL */
                && !excluded
                && !(best_move && (((best_move >> MV_SHIFT_VICTIM) & 7)
                                   || ((best_move >> 12) & 7)))
                && best > -MATE_THRESH && best < MATE_THRESH
                && ((best < static_eval && flag != TT_LOWER)
                    || (best > static_eval && flag != TT_UPPER)))
            corr_full_update(g_tls, b->turn, cf_keys(b), best - static_eval, depth);
        if (cf3 && !excluded                                   /* mode 3 */
                && best > -MATE_THRESH && best < MATE_THRESH
                && !(best > alpha_orig
                     && (((best_move >> MV_SHIFT_VICTIM) & 7)
                         || ((best_move >> 12) & 7)))
                && ((best < ceval && flag != TT_LOWER)
                    || (best > ceval && flag != TT_UPPER)))
            corr_full_update(g_tls, b->turn, cfk, best - ceval, depth);
        int replace = (cur_key == key)
                    ? (TT_DEPTH(cur) <= depth + ar_cut
                       && !tt_exact_shield(cur, depth, flag))   /* FI-48 */
                    : (TT_GEN(cur) != (int)(uint16_t)g_gen
                       || TT_DEPTH(cur) + tt_exact_bonus(cur) <= depth);
        if (replace) {
            int sv = best;
            if (sv >= MATE_THRESH) sv += ply;
            else if (sv <= -MATE_THRESH) sv -= ply;
            /* 0x7FFF, not 0xFFFF: bit 15 is the mover PT's low bit
             * (MV_SHIFT_MOVER = 15). Storing it made the probe-side
             * `(m & 0x7FFF) == tt_move` never match for odd mover PTs
             * (pawn/bishop/queen) -- TT-move ordering was silently dead
             * for those movers. */
            uint32_t sm = best_move & 0x7FFF;
            if (g_tt_keep_move && flag == TT_UPPER)  /* TT_KEEP_MOVE */
                sm = cur_key == key ? TT_MOVE(cur) & 0x7FFF : 0;
            PC_RESYNC(b);
            tt_store_raw(g_tls, tte, key, sv, sm, depth, flag,
                         store_eval, ttpv);                       /* FI-104 */
        }
    }
    return best;
}

static int qsearch_0(SearchTLS* g_tls, Board* b, int alpha, int beta, int ply,
                     int in_chk, int hmc)
{ return qsearch_body(g_tls, 0, b, alpha, beta, ply, in_chk, hmc); }
static int qsearch_1(SearchTLS* g_tls, Board* b, int alpha, int beta, int ply,
                     int in_chk, int hmc)
{ return qsearch_body(g_tls, 1, b, alpha, beta, ply, in_chk, hmc); }
#define NEGAMAX_INST(NAME, F)                                                 \
static int NAME(SearchTLS* g_tls, Board* b, int depth, int alpha, int beta,   \
                int ply, uint32_t prev12, int in_chk, int hmc, int chk,         \
                int srb, int cutnode)                                         \
{ return negamax_body(g_tls, F, b, depth, alpha, beta, ply, prev12, in_chk, hmc,     \
                      chk, srb, cutnode); }
NEGAMAX_INST(negamax_0, 0)
NEGAMAX_INST(negamax_1, 1)
#undef NEGAMAX_INST
/* the root and everything below read the switches again */
#undef qsearch
#undef negamax
#undef g_tn
#undef g_alpha_raise
#undef g_capt_hist
#undef g_cb2
#undef g_check_ext
#undef g_cont_46
#undef g_cont_hist
#undef g_cont_lmr
#undef g_corr_cap
#undef g_corr_full
#undef g_corr_hist
#undef g_cutnode_lmr
#undef g_cycle
#undef g_cycle_pv
#undef g_delta_margin
#undef g_eval_swing_hist
#undef g_fh_blend
#undef g_fut_best
#undef g_fut_imp
#undef g_fut_lmr
#undef g_fut_margin
#undef g_hindsight
#undef g_hist_bonus
#undef g_histb_lmr_div
#undef g_iir
#undef g_iir_weak
#undef g_improving
#undef g_killer_clear
#undef g_killer_inherit
#undef g_lazy_cantwin
#undef g_lazy_margin
#undef g_lazy_nnue
#undef g_lmp_check
#undef g_lmp_deep
#undef g_lmp_formula
#undef g_lmr_badcap
#undef g_lmr_check
#undef g_lmr_chist
#undef g_lmr_failhigh
#undef g_lmr_hist
#undef g_lmr_ttcap
#undef g_malus_shrink
#undef g_multicut_score
#undef g_nmp_cut
#undef g_null_evalr
#undef g_null_nodouble
#undef g_null_r50
#undef g_null_verify
#undef g_order_mode
#undef g_pawn_hist
#undef g_prior_cm
#undef g_probcut_cp
#undef g_probcut_depth
#undef g_probcut_margin
#undef g_probcut_mate
#undef g_probcut_red
#undef g_probcut_store
#undef g_prune
#undef g_pv_exact
#undef g_qgen
#undef g_qs_beta_narrow
#undef g_qs_chk_d1
#undef g_qs_evasion_cap
#undef g_qs_lazy
#undef g_qs_nnue
#undef g_qs_see_margin
#undef g_qs_tt
#undef g_qs_ttfirst
#undef g_qs_ttm_exempt
#undef g_qsearch
#undef g_quiet_hist_prune
#undef g_quiet_malus_all
#undef g_razor_depth
#undef g_razor_margin
#undef g_research_adj
#undef g_rfp_blend
#undef g_rfp_depth
#undef g_rfp_margin
#undef g_score_hyg
#undef g_se_double
#undef g_se_mind
#undef g_see_quiet
#undef g_see_scaled
#undef g_singext
#undef g_single_reply
#undef g_sm_contempt
#undef g_staged
#undef g_threat_hist
#undef g_threat_hist_qs
#undef g_tt_cut_bonus
#undef g_tt_deadtag
#undef g_tt_eval_early
#undef g_tt_eval_sharpen
#undef g_tt_fh_tight
#undef g_tt_keep_move
#undef g_tt_mate_cut
#undef g_tt_ways
#undef g_ttpv_lmr
#undef g_use_tt
#undef FIXED
#define negamax(...) (g_fast ? negamax_1(g_tls, __VA_ARGS__) : negamax_0(g_tls, __VA_ARGS__))

/* --- Phase-3 step 6: per-move / per-iteration entry points ------------- *
 * The Python driver (cengine.py) calls, per game move:
 *     cs_search_begin(history_keys, n, budget_seconds)     once
 *     cs_search_root(board..., depth, window, ...)         per ID iteration
 * cs_search_begin resets the per-move state exactly like v30 does (killers/
 * history/countermoves per move; TT persists -- the driver calls
 * cs_tt_reset() only after an irreversible root move), arms the deadline
 * and stores the game-history keys for repetition detection. */
/* FI-47 S-06: per-MOVE generation. A pooled helper compares it to what it
 * last saw and applies cs_search_begin's own table policy when it changes,
 * so persistence across ITERATIONS never becomes persistence across MOVES. */
static uint64_t g_move_gen = 0;

void cs_search_begin(const uint64_t* hist, int nhist, double budget_sec)
{
    g_nodes = 0;
    ABORT_SET(0);
    /* A budget past ~1.8e10 s overflows the uint64 conversion (UB); arm64
     * saturates it and now + UINT64_MAX wraps to the past, so
     * `go movetime 20000000000000` aborted at the first time check and played
     * a depth-1 move. Anything over 1e9 s (31 years) now means no deadline. */
    g_deadline = (budget_sec > 0.0 && budget_sec < 1e9)
               ? now_ns() + (uint64_t)(budget_sec * 1e9) : 0;
    g_nhist = 0;
    if (hist) {
        if (nhist > CS_HIST_MAX) nhist = CS_HIST_MAX;
        for (int i = 0; i < nhist; i++) g_hist[i] = hist[i];
        g_nhist = nhist;
    }
    int hk = hist_keep_now();            /* HIST_KEEP_ALL: 0 on a new game */
    if (hk == 2) {                           /* HIST_KEEP_ALL: keep */
    } else if (hk) {                         /* FI-12: halve, don't wipe */
        for (int c = 0; c < 2; c++)
            for (int i = 0; i < 4096; i++) g_history[c][i] /= 2;
    } else {
        memset(g_history, 0, sizeof(g_history));
    }
    hist_age(hk);                            /* THREAT_HIST table, same rule */
    memset(g_killers, 0, sizeof(g_killers));
    if (hk != 2) memset(g_counter, 0, sizeof(g_counter));
    cont_new_move(hk);                   /* CONT_HIST: same lifecycle */
    if (g_corr_full || g_corr_hist) {    /* wipe once per game */
        int gen = __atomic_load_n(&g_ng_gen, __ATOMIC_RELAXED);
        if (gen != g_cf_seen) {
            g_cf_seen = gen;
            if (g_corr_full) cf_new_game();
            if (g_corr_hist) memset(g_corr, 0, sizeof(g_corr));
        }
    }
    g_root_pv_len = 0;                   /* PV-01: fresh line per game move */
    __atomic_fetch_add(&g_move_gen, 1, __ATOMIC_RELAXED);  /* FI-47 S-06:
                                         * tells a pooled helper to apply the
                                         * same per-move table policy above */
    g_seldepth = 0;                      /* FI-13a: per-move seldepth */
    g_tm_n = 0; g_tm_total = 0;          /* NODE_TM: per game move */
    g_helper_nodes = 0;                  /* Lazy-SMP helper node aggregate */
    if (g_tt == NULL && g_use_tt) {
        /* Q-13 + FB-13b: degrade, don't segfault -- and RETRY each move
         * instead of latching g_use_tt=0 forever (a transient failure would
         * have permanently disabled the TT). Consumers guard on g_tt. */
        g_tt = tt_calloc(g_tt_alloc);
        if (g_tt == NULL)
            fprintf(stderr, "csearch: TT calloc(%zu) failed -- searching "
                    "without a transposition table this move\n",
                    (size_t)g_tt_alloc * sizeof(TTEntry));
        else
            tt_window_reset();           /* FI-116 */
    }
    if (!g_lmr_ready) init_lmr();
    tt_maybe_grow();                     /* FI-116: once per root search */
    g_gen = (g_gen + 1) & 0x7FFF;        /* old entries become replaceable */
}

/* Root PVS body, shared by the main thread and the Lazy-SMP helpers: full
 * width inside [alpha, beta), no pruning; the only reduction is FI-56's
 * opt-in late-quiet-move LMR scout (g_root_lmr, default off = the
 * historical no-reductions root). Returns the best move's 15-bit key;
 * *out_done counts root moves fully searched (a stop mid-move leaves it
 * short). */
static uint32_t root_search(const Board* rb, int depth, int alpha, int beta,
                            uint32_t prev_key, int hmc,
                            int* out_score, int* out_done, int* out_second)
{
    SearchTLS* self = g_tls;
    NNThread* nn = g_nnt;
    HIDE_ORIGIN(self);
    HIDE_ORIGIN(nn);
    SearchTLS* const g_tls = self;
    g_tls->nn = nn;
    Board b = *rb;
    uint64_t key = board_key(&b);
    g_path[0] = key;
    g_se_rdepth = depth;                 /* SINGULAR_EXT: ply < 2*depth */
    g_fh_cnt[1] = g_fh_cnt[2] = 0;       /* LMR_FAILHIGH: a node clears only
                                          * ply + 2, so the root clears these */
    if (g_use_nnue)          /* FI-15: seed the per-thread accumulator stack
                              * (root_search is the shared entry for the main
                              * thread AND every SMP helper -- __thread) */
        nn_refresh(&b, 0);
    /* PV-01: g_root_pv is NOT zeroed here -- at short TCs the final ID
     * iteration almost always aborts mid-search, and zeroing per iteration
     * wiped the exact line the last COMPLETED iteration collected (the
     * driver then fell back to the TT walk for the very emit that matters:
     * matetrack Bad-PVs stayed ~59%). The table is zeroed per game move in
     * cs_search_begin; within a move the last in-window result wins, and
     * the driver's first_move==pv[0] check catches any staleness. */
    /* P-04: seed the eval stack -- the ply-2 reference for ply-2 nodes.
     * Per-thread (__thread), and root_search is the shared entry for the
     * main thread and every SMP helper, so each thread seeds its own. */
    if (g_improving)        /* 13.12.2026: with the net on, the tree's evals
                             * are the net's, so an HCE root reference would
                             * compare two scales at every ply-2 node; record
                             * none (ply 2 reads as not improving) instead */
        g_seval[0] = (in_check(&b) || g_use_nnue) ? SEVAL_NONE
                                                  : eval_full_stm(&b);
    int alpha_orig = alpha;

    uint32_t moves[256];
    int n = gen_legal(&b, moves);
    *out_done = 0;
    *out_second = -CS_INF;               /* FI-09(b): no 2nd move yet */
    if (n == 0) {                        /* mate/stalemate at the root */
        *out_score = in_check(&b) ? -CS_INF : 0;
        return 0;
    }
    /* FI-06(b): no previous best yet (iteration 1 of a fresh game move)
     * -> seed the ordering from the persistent TT's stored best move. */
    if (g_root_order && !g_is_helper && !prev_key && g_use_tt && g_tt) {
        TTEntry e;
        if (tt_load(tt_slot(key), key, &e))
            prev_key = TT_MOVE(e);
    }
    uint64_t rthr = 0;                   /* THREAT_HIST: the root's map */
    if (g_threat_hist) { rthr = opp_threats(&b); g_thr[0] = rthr; }
    order_moves(g_tls, &b, moves, n, 0, 0, prev_key, NULL, NULL, NULL, NULL,
                NULL, NULL, rthr, 0);

    /* FI-06(a): same root position as the recorded iteration -> keep the
     * ordered-first move, stable-sort the rest by prior subtree node
     * counts descending (unknown moves count 0 and keep their v45
     * relative order behind the known ones). */
    if (g_root_order && !g_is_helper && g_ro_key == key && g_ro_n > 0) {
        uint64_t cnt[256];
        for (int i = 1; i < n; i++) {
            uint16_t mk = (uint16_t)(moves[i] & 0x7FFF);
            cnt[i] = 0;
            for (int j = 0; j < g_ro_n; j++)
                if (g_ro_mv[j] == mk) { cnt[i] = g_ro_cnt[j]; break; }
        }
        for (int i = 2; i < n; i++) {              /* stable insertion sort */
            uint32_t m = moves[i]; uint64_t c = cnt[i];
            int j = i - 1;
            while (j >= 1 && cnt[j] < c) {
                moves[j + 1] = moves[j]; cnt[j + 1] = cnt[j]; j--;
            }
            moves[j + 1] = m; cnt[j + 1] = c;
        }
    }

    int root_chk = in_check(&b);                   /* FI-56: LMR gate input */
    int best = -CS_INF, best2 = -CS_INF;           /* FI-09(b): best2 = 2nd-best
                                                    * root score (upper bound
                                                    * for the failing scouts) */
    uint32_t best_move = 0;                        /* first SEARCHED move below
                                                    * (== moves[0] unless the
                                                    * MultiPV list excludes it) */
    int record = g_root_order && !g_is_helper && !g_rx_n;  /* FI-06 bookkeeping */
    uint16_t l_mv[256]; uint64_t l_cnt[256];       /* FI-06: this iteration */
    for (int i = 0; i < n; i++) {
        uint32_t m = moves[i];
        if (g_rx_n) {                              /* MultiPV: skip excluded */
            int k15 = m & 0x7FFF, skip = 0;
            for (int j = 0; j < g_rx_n; j++)
                if (g_rx[j] == k15) { skip = 1; break; }
            if (skip) continue;
        }
        if (!best_move) best_move = m;             /* abort-fallback = first
                                                    * searched (= v46 exact
                                                    * when no exclusions) */
        uint64_t nodes0 = record ? g_nodes : 0;
        uint64_t tm0 = g_nodes;                      /* NODE_TM */
        int victim = (m >> MV_SHIFT_VICTIM) & 7;
        int mover  = (m >> MV_SHIFT_MOVER) & 7;
        int child_hmc = (victim || mover == PT_PAWN) ? 0 : hmc + 1;
        Board c = b;
        apply_move(&c, m);
        TT_PREFETCH(c.key);                          /* FI-17 */
        if (g_use_nnue) nn_push(nn, 0, &b, &c, m);       /* FI-15: slot 0 -> 1 */
        if (g_cont_hist) {                           /* CONT_HIST: root has
                                                      * no context; ply 1's
                                                      * is this move */
            g_ctx[0] = 0;
            g_ctx[1] = (uint16_t)(cont_pc(b.turn, m) + 1);
        }
        int gc = in_check(&c);
        uint32_t cp = (uint32_t)((m & 63) << 6 | ((m >> 6) & 63));
        g_pq[1] = (uint8_t)(!victim && !((m >> 12) & 7));   /* PRIOR_CM */
        int v;
        if (i == 0) {
            v = -negamax(&c, depth - 1, -beta, -alpha, 1, cp, gc, child_hmc, g_check_ext_budget, SR_EXT_MAX, 0);
        } else {
            /* FI-56: reduced zero-window scout for late quiet root moves;
             * a scout that beats alpha verifies at full depth before the
             * full-window re-search (negamax's three-step cascade). */
            int R = 0;
            if (g_root_lmr && depth >= 3 && i >= 4
                    && !root_chk && !gc
                    && !victim && !((m >> 12) & 7)) {  /* quiet, no promo */
                R = g_lmr[depth < 64 ? depth : 63][i < 64 ? i : 63] / 2;
                if (R > depth - 2) R = depth - 2;
            }
            v = -negamax(&c, depth - 1 - R, -alpha - 1, -alpha, 1, cp, gc, child_hmc, g_check_ext_budget, SR_EXT_MAX, 1);
            if (R && v > alpha && !ABORT_GET() && !(g_is_helper && HSTOP_GET()))
                v = -negamax(&c, depth - 1, -alpha - 1, -alpha, 1, cp, gc, child_hmc, g_check_ext_budget, SR_EXT_MAX, 1);
            if (v > alpha && v < beta)
                v = -negamax(&c, depth - 1, -beta, -alpha, 1, cp, gc, child_hmc, g_check_ext_budget, SR_EXT_MAX, 0);
        }
        if (!g_is_helper && !g_rx_n)                 /* NODE_TM: the work
                                                      * counts even when the
                                                      * search was cut */
            tm_add(m, g_nodes - tm0);
        if (ABORT_GET() || (g_is_helper && HSTOP_GET()))
            break;                                   /* v is garbage */
        (*out_done)++;
        if (record) {                                /* FI-06: subtree size */
            l_mv[*out_done - 1] = (uint16_t)(m & 0x7FFF);
            l_cnt[*out_done - 1] = g_nodes - nodes0;
        }
        if (v > alpha && v < beta) {                 /* PV-01: root prepend */
            int cl = g_pv_len[1];
            g_root_pv[0] = m;
            memcpy(&g_root_pv[1], g_pv[1], (size_t)cl * sizeof(uint32_t));
            g_root_pv_len = cl + 1;
        }
        if (v > best) { best2 = best; best = v; best_move = m; }  /* FI-09(b) */
        else if (v > best2) best2 = v;
        if (v > alpha) alpha = v;
        if (alpha >= beta) break;                    /* aspiration fail-high */
    }

    /* FI-06: publish this iteration's counts for the next one. A partial
     * record (aspiration fail-high cuts the loop early) never overwrites a
     * fuller one for the same position -- the widest recent picture wins. */
    if (record && *out_done > 0
            && (g_ro_key != key || *out_done >= g_ro_n)) {
        g_ro_key = key;
        g_ro_n = *out_done;
        memcpy(g_ro_mv, l_mv, (size_t)*out_done * sizeof(uint16_t));
        memcpy(g_ro_cnt, l_cnt, (size_t)*out_done * sizeof(uint64_t));
    }

    /* Root TT store (feeds the next iteration's ordering + the PV walk).
     * Suppressed during a MultiPV exclusion search: a 2nd-best line's move
     * must never replace the root's true best in the persistent table. */
    if (g_use_tt && g_tt && !ABORT_GET() && !(g_is_helper && HSTOP_GET())
            && *out_done > 0 && !g_rx_n) {
        int flag = (best <= alpha_orig) ? TT_UPPER
                 : (best >= beta)       ? TT_LOWER : TT_EXACT;
        PC_RESYNC(rb);
        tt_store_raw(g_tls, tt_slot(key), key, best,
                     best_move & 0x7FFF, depth, flag, TT_EVAL_NONE, 1);
    }
    *out_score = best;
    *out_second = best2;                             /* FI-09(b) */
    return best_move & 0x7FFF;   /* 15-bit move key: from|to<<6|promo<<12 */
}

/* --- Lazy SMP ----------------------------------------------------------- *
 * set_threads(N): each cs_search_root spawns N-1 helper pthreads running
 * the SAME root search (alternating depth / depth+1, full window), stopped
 * when the main thread's iteration completes. The only communication is
 * the shared lockless TT; every other piece of search state is __thread.
 * Helper results are discarded -- their value is the TT fill. */
#include <pthread.h>
/* Raised 256 -> 512 on 2026-07-30 (user request). The cap is load-bearing in
 * three places that MUST agree: this clamp and the two fixed-size pool arrays
 * below. A host asking for more than this gets clamped here rather than
 * writing past g_pool_tid[]. */
#define CS_MAX_THREADS 512
static int g_threads = 1;
void set_threads(int n)
{
    g_threads = (n < 1) ? 1 : (n > CS_MAX_THREADS ? CS_MAX_THREADS : n);
    /* The pool stays, parked, when n is 1: a single search on one thread (the
     * premove check, `go nodes`) is not a change of the Threads option. Until
     * 02.01.2027 it ended the helpers here, and with Threads and Premove on
     * they began every move with empty history tables. The host that really
     * goes back to one thread calls cs_pool_shutdown() (FB-51). */
}

typedef struct { Board b; int depth, hmc; uint32_t prev; } HelperArg;

/* ---------------------------------------------------------------------- *
 * FI-47 S-06: PERSISTENT helper pool.
 *
 * Helpers used to be pthread_create'd fresh inside every ID iteration, which
 * meant every iteration's helpers began with ZEROED history, killers, counter
 * and continuation tables -- while the main thread carried ~17 iterations of
 * accumulated ordering. Helpers therefore filled the shared TT with
 * near-unordered searches: the one channel Lazy SMP has, fed badly.
 *
 * The pool creates each helper ONCE and signals it per iteration, so its
 * ordering tables survive from one iteration to the next. Two properties are
 * preserved deliberately:
 *   * PER-MOVE semantics are unchanged. cs_search_begin clears the main
 *     thread's tables every move (or halves history under FI-12); helpers
 *     mirror that on the first iteration of each move via g_move_gen, so a
 *     helper never carries ordering ACROSS moves when the main thread does
 *     not. Only the within-move carry is new -- that is the whole item.
 *   * Node accounting is unchanged. g_nodes is __thread and now persists, so
 *     each helper contributes the DELTA it searched this iteration; the
 *     cumulative-per-move meaning of g_helper_nodes is identical to before.
 *
 * At Threads=1 no helper is ever created, so the shipped config is
 * node-identical by construction.
 * ---------------------------------------------------------------------- */
static pthread_mutex_t g_pool_mx = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t  g_pool_go = PTHREAD_COND_INITIALIZER;
static pthread_cond_t  g_pool_done = PTHREAD_COND_INITIALIZER;
static pthread_t g_pool_tid[CS_MAX_THREADS];
static HelperArg g_pool_arg[CS_MAX_THREADS];
static int      g_pool_n     = 0;   /* threads alive */
static int      g_pool_want  = 0;   /* helpers active this iteration */
static int      g_pool_busy  = 0;   /* still running this generation */
static int      g_pool_quit  = 0;
static uint64_t g_pool_gen   = 0;   /* bumped per iteration */

/* Mirror cs_search_begin's per-move table policy inside a helper. */
static void helper_new_move(void)
{
    int hk = hist_keep_now();            /* HIST_KEEP_ALL: 0 on a new game */
    if (hk == 2) {                           /* HIST_KEEP_ALL: keep */
    } else if (hk) {                         /* FI-12: halve, don't wipe */
        for (int c = 0; c < 2; c++)
            for (int i = 0; i < 4096; i++) g_history[c][i] /= 2;
    } else {
        memset(g_history, 0, sizeof(g_history));
    }
    hist_age(hk);                            /* THREAT_HIST table, same rule */
    memset(g_killers, 0, sizeof(g_killers));
    if (hk != 2) memset(g_counter, 0, sizeof(g_counter));
    cont_new_move(hk);                   /* CONT_HIST */
    if (g_corr_full || g_corr_hist) {    /* wipe once per game */
        int gen = __atomic_load_n(&g_ng_gen, __ATOMIC_RELAXED);
        if (gen != g_cf_seen) {
            g_cf_seen = gen;
            if (g_corr_full) cf_new_game();
            if (g_corr_hist) memset(g_corr, 0, sizeof(g_corr));
        }
    }
}

static void* helper_entry(void* p)
{
    int idx = (int)(intptr_t)p;
    uint64_t seen_iter = 0, seen_move = 0;
    g_is_helper = 1;
    g_nodes = 0;
    for (;;) {
        HelperArg a;
        pthread_mutex_lock(&g_pool_mx);
        while (!g_pool_quit && g_pool_gen == seen_iter)
            pthread_cond_wait(&g_pool_go, &g_pool_mx);
        if (g_pool_quit) { pthread_mutex_unlock(&g_pool_mx); break; }
        seen_iter = g_pool_gen;
        int active = (idx < g_pool_want);
        a = g_pool_arg[idx];
        uint64_t mgen = g_move_gen;
        pthread_mutex_unlock(&g_pool_mx);

        if (active) {
            if (mgen != seen_move) {         /* first iteration of a new move */
                helper_new_move();
                seen_move = mgen;
            }
            uint64_t before = g_nodes;
            int score, done, second;
            root_search(&a.b, a.depth, -CS_INF, CS_INF, a.prev, a.hmc,
                        &score, &done, &second);
            __atomic_fetch_add(&g_helper_nodes, g_nodes - before,
                               __ATOMIC_RELAXED);
        }
        pthread_mutex_lock(&g_pool_mx);
        if (--g_pool_busy == 0) pthread_cond_signal(&g_pool_done);
        pthread_mutex_unlock(&g_pool_mx);
    }
    return NULL;
}

/* Tear the pool down (Threads changed, or shutdown). Safe when empty. */
static void pool_stop(void)
{
    if (g_pool_n == 0) return;
    pthread_mutex_lock(&g_pool_mx);
    g_pool_quit = 1;
    g_pool_gen++;                            /* wake everyone to see the quit */
    pthread_cond_broadcast(&g_pool_go);
    pthread_mutex_unlock(&g_pool_mx);
    for (int i = 0; i < g_pool_n; i++) pthread_join(g_pool_tid[i], NULL);
    g_pool_n = 0;
    g_pool_quit = 0;
    g_pool_gen = 0;
}

/* Grow the pool to `n` helpers. Shrinking tears down and rebuilds -- Threads
 * changes happen between games, never inside a search. */
static int pool_start(int n)
{
    if (n == g_pool_n) return g_pool_n;
    pool_stop();
    pthread_attr_t attr;
    if (pthread_attr_init(&attr) != 0) return 0;
    pthread_attr_setstacksize(&attr, 8u << 20);   /* BUG-05: darwin's 512 KB */
    for (int i = 0; i < n; i++) {
        if (pthread_create(&g_pool_tid[i], &attr, helper_entry,
                           (void*)(intptr_t)i) != 0) {
            g_pool_n = i;                    /* run with what we got */
            pthread_attr_destroy(&attr);
            return g_pool_n;
        }
    }
    pthread_attr_destroy(&attr);
    g_pool_n = n;
    return n;
}

void cs_pool_shutdown(void) { pool_stop(); }

/* One ID iteration: root PVS inside [alpha, beta), plus Lazy-SMP helpers
 * when set_threads(N>1). Returns the best move's 15-bit key. Outputs:
 * *out_score = fail-soft root score, *out_nodes = nodes since
 * cs_search_begin (all threads), *out_done = root moves fully searched,
 * *out_aborted = deadline/stop hit (if so, the returned move/score cover
 * only the *out_done completed moves -- the PV move is searched first, so
 * *out_done >= 1 makes the result usable: v30's partial-iteration rule).
 * `prev_key` = previous iteration's best move (or 0), ordered first.
 * `hmc` = the root's halfmove clock. */
uint32_t cs_search_root(uint64_t pawns, uint64_t knights, uint64_t bishops,
                        uint64_t rooks, uint64_t queens, uint64_t kings,
                        uint64_t occ_w, uint64_t occ_b,
                        int turn, int ep, uint64_t castling,
                        int depth, int alpha, int beta,
                        uint32_t prev_key, int hmc,
                        uint64_t* out_nodes, int* out_score,
                        int* out_done, int* out_aborted, int* out_second)
{
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    search_pick();

    /* Helpers only pay off once the tree is non-trivial. */
    int nh = (g_threads > 1 && depth >= 4) ? g_threads - 1 : 0;
    HSTOP_SET(0);
    /* FI-47 S-06: the pool is created once and signalled per iteration, so a
     * helper keeps the ordering tables it built in the previous iteration
     * instead of restarting from zero. Sizing happens here because Threads
     * can change between games; it never changes inside a search. */
    if (nh) {
        nh = pool_start(nh);               /* may return fewer on failure */
        for (int i = 0; i < nh; i++) {
            g_pool_arg[i].b = b;
            g_pool_arg[i].depth = depth + (i & 1); /* half at depth, half deeper */
            g_pool_arg[i].hmc = hmc;
            g_pool_arg[i].prev = prev_key;
        }
    }

    int score, done, second;
    uint32_t mv;
    if (nh) {
        /* Helpers run WHILE the main thread searches: dispatch, search, then
         * stop them and collect. The wait below is the join this replaces. */
        pthread_mutex_lock(&g_pool_mx);
        g_pool_want = nh;
        g_pool_busy = g_pool_n;
        g_pool_gen++;
        pthread_cond_broadcast(&g_pool_go);
        pthread_mutex_unlock(&g_pool_mx);

        mv = root_search(&b, depth, alpha, beta, prev_key, hmc,
                         &score, &done, &second);

        HSTOP_SET(1);                      /* helpers unwind at their next poll */
        pthread_mutex_lock(&g_pool_mx);
        while (g_pool_busy > 0)
            pthread_cond_wait(&g_pool_done, &g_pool_mx);
        pthread_mutex_unlock(&g_pool_mx);
        HSTOP_SET(0);
    } else {
        mv = root_search(&b, depth, alpha, beta, prev_key, hmc,
                         &score, &done, &second);
    }
    *out_done = done;
    *out_aborted = ABORT_GET() ? 1 : 0;
    *out_nodes = g_nodes + __atomic_load_n(&g_helper_nodes, __ATOMIC_RELAXED);
    *out_score = score;
    *out_second = second;                    /* FI-09(b) */
    return mv;
}

/* Test export (BUG-06): the insufficient-material port decides DRAWS but
 * was outside the 3M eval oracle's coverage -- this exposes the exact
 * check negamax runs (pre-filter + port) for a differential vs
 * python-chess's is_insufficient_material. Not called by cengine (no abi
 * bump needed). */
int cs_insufficient_material(uint64_t pawns, uint64_t knights, uint64_t bishops,
                             uint64_t rooks, uint64_t queens, uint64_t kings,
                             uint64_t occ_w, uint64_t occ_b,
                             int turn, int ep, uint64_t castling)
{
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    if (b.pawns | b.rooks | b.queens) return 0;    /* negamax pre-filter */
    return insufficient_material(&b);
}

/* Board key export: the Python driver computes game-history keys with the
 * SAME hash the search uses (it cannot reproduce board_key itself). */
uint64_t cs_board_key(uint64_t pawns, uint64_t knights, uint64_t bishops,
                      uint64_t rooks, uint64_t queens, uint64_t kings,
                      uint64_t occ_w, uint64_t occ_b,
                      int turn, int ep, uint64_t castling)
{
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    return board_key(&b);
}

/* TT best-move probe (15-bit key, or 0): the driver's PV extraction. */
uint32_t cs_tt_probe_move(uint64_t pawns, uint64_t knights, uint64_t bishops,
                          uint64_t rooks, uint64_t queens, uint64_t kings,
                          uint64_t occ_w, uint64_t occ_b,
                          int turn, int ep, uint64_t castling)
{
    if (g_tt == NULL) return 0;
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    uint64_t key = board_key(&b);
    TTEntry e;
    return tt_load(tt_slot(key), key, &e) ? (TT_MOVE(e) & 0x7FFF) : 0;
}

/* The driver's whole PV walk in one call (it was one Python round trip and
 * one python-chess push per ply). Same line as before: the exact prefix from
 * cs_get_pv when its first move is `first`, else a pure TT walk; every move
 * legality-checked; past the prefix it stops at `max_len` or on the first
 * position it has already reached. Returns the number of 15-bit keys. */
int cs_pv_walk(uint64_t pawns, uint64_t knights, uint64_t bishops,
               uint64_t rooks, uint64_t queens, uint64_t kings,
               uint64_t occ_w, uint64_t occ_b,
               int turn, int ep, uint64_t castling,
               uint32_t first, int max_len, uint32_t* out, int outn)
{
    uint32_t pv[128];
    uint64_t seen[256];
    int n = cs_get_pv(pv, 128), len = 0;
    if (n == 0 || pv[0] != first) n = 0;
    Board b = make_board(pawns, knights, bishops, rooks, queens, kings,
                         occ_w, occ_b, turn, ep, castling);
    for (uint32_t key = first; key && len < outn && len < 256; ) {
        if (len >= n && len >= max_len) break;
        uint32_t m = move_from_key(&b, key);
        if (!m) break;
        out[len] = key;
        apply_move(&b, m);
        uint64_t k = board_key(&b);              /* ep filtered, as the TT is */
        int rep = 0;
        if (len >= n)
            for (int i = 0; i < len && !rep; i++) rep = seen[i] == k;
        seen[len++] = k;
        if (rep) break;
        if (len < n) { key = pv[len]; continue; }
        TTEntry e;
        key = (g_tt && tt_load(tt_slot(k), k, &e)) ? (TT_MOVE(e) & 0x7FFF) : 0;
    }
    return len;
}

/* Exported: fixed-depth alpha-beta (compat wrapper kept for the NPS/verify
 * harnesses: fresh TT + per-move state, full window, no deadline). Returns
 * the best root move's 15-bit key; nodes/score via out-params. */
uint32_t search_bench(uint64_t pawns, uint64_t knights, uint64_t bishops,
                      uint64_t rooks, uint64_t queens, uint64_t kings,
                      uint64_t occ_w, uint64_t occ_b,
                      int turn, int ep, uint64_t castling,
                      int depth, uint64_t* out_nodes, int* out_score)
{
    cs_search_begin(NULL, 0, 0.0);
    if (g_tt) {                                        /* fresh TT */
        memset(g_tt, 0, g_tt_alloc * sizeof(TTEntry));
        tt_window_reset();                             /* FI-116 */
    }
    int done, aborted, second;
    return cs_search_root(pawns, knights, bishops, rooks, queens, kings,
                          occ_w, occ_b, turn, ep, castling,
                          depth, -CS_INF, CS_INF, 0, 0,
                          out_nodes, out_score, &done, &aborted, &second);
}

/* FI-89 test door. is_repetition is static inline and reads thread-local
 * state that only a live search sets up, so the semantics gate cannot reach
 * it otherwise. Installs a path/history, answers, and restores -- the strict
 * flag included, so a probe can never leak a setting into a later search.
 * `path` is indexed as g_path is: path[0] = root, path[ply] = this node. */
int cs_rep_probe(const uint64_t* path, int ply, const uint64_t* hist,
                 int nhist, uint64_t key, int hmc, int strict)
{
    int save_strict = g_rep_strict, save_nhist = g_nhist;
    g_rep_strict = strict;
    for (int i = 0; i <= ply && i < CS_MAXPLY; i++) g_path[i] = path[i];
    g_nhist = nhist < CS_HIST_MAX ? nhist : CS_HIST_MAX;
    for (int i = 0; i < g_nhist; i++) g_hist[i] = hist[i];
    int r = is_repetition(g_tls, key, ply, hmc);
    g_rep_strict = save_strict;
    g_nhist = save_nhist;
    return r;
}

int csearch_abi(void) { return 100; } /* 100 = set_capt_hist(2);
                                       * 99 = set_fast_search, get_fast_search;
                                       * 98 = set_rfp_deep_step;
                                       * 97 = set_corr_start;
                                       * 96 = set_tt_deadsig, cs_set_root_sig;
                                       * 95 = set_lmr_ttcap, set_lmr_failhigh, set_lmr_check,
                                       *      set_cont_lmr, set_quiet_hist_prune,
                                       *      set_cutnode_lmr(2);
                                       * 94 = set_tune;
                                       * 93 = set_tt_keep_move, set_corr_full(3);
                                       * 92 = set_hist_bonus(2);
                                       * 91 = set_hist_bonus;
                                       * 90 = set_lmp_formula;
                                       * 89 = set_lazy_cantwin;
                                       * 88 = set_cycle_pv(2);
                                       * 87 = set_cycle_pv;
                                       * 86 = set_lmp_deep;
                                       * 85 = set_fut_lmr;
                                       * 84 = set_hindsight(2);
                                       * 83 = set_lmp_check;
                                       * 82 = set_alpha_raise;
                                       * 81 = set_threat_hist_qs;
                                       * 80 = set_qs_lazy_bound;
                                       * 79 = set_fut_improving;
                                       * 78 = cs_pv_walk; 77 = set_eval_swing_hist;
                                       * 76 = set_probcut_store;
                                       * 75 = set_multicut_score;
                                       * 74 = set_research_adj;
                                       * 73 = set_fut_best;
                                       * 72 = set_tt_eval_early;
                                       * 71 = set_malus_shrink;
                                       * 70 = set_killer_clear;
                                       * 69 = set_tt_cut_bonus;
                                       * 68 = set_threat_hist;
                                       * 67 = set_cont_46;
                                       * 66 = set_tt_ways;
                                       * 65 = set_nn_finny + nn_finny_stats;
                                       * 64 = set_qs_lazy_nnue;
                                       * 63 = set_se_params;
                                       * 62 = set_prior_cm;
                                       * 61 = set_lmr_chist;
                                       * 60 = set_corr_full;
                                       * 59 = set_se_double;
                                       * 58 = set_singular_ext;
                                       * 57 = set_hist_keep(2) keeps all;
                                       * 56 = cs_root_node_frac;
                                       * 55 = set_hindsight;
                                       * 54 = set_nmp_cut;
                                       * 53 = set_fh_blend;
                                       * 52 = set_rfp_blend;
                                       * 51 = set_capt_hist;
                                       * 50 = set_qs_nnue; 49 = set_pawn_hist;
                                       * 48 = set_cont_hist live again;
                                       * 47 = set_null_r50;
                                       * 46 = set_tt_mate_r50;
                                       * 45 = set_probcut_mate;
                                       * 44 = set_probcut_cp;
                                       * 43 = set_tt_pcfix;
                                       * 42 = set_r50_check_draw;
                                       * 41 = cs_set_chess960
                                       *      (+ cs_perft / cs_zkey_walk);
                                       * 40 = E-05 set_nn_tempo;
                                       * 39 = E-04 set_nn_matscale;
                                       * 38 = FI-38 set_see_quiet;
                                       * 37 = FI-38 set_see_scaled;
                                       * 36 = FI-109 set_corr_hist
                                       *      (correction history);
                                       * 35 = FI-103/104/106/107
                                       *      set_cutnode_lmr / set_ttpv_lmr /
                                       *      set_razor / set_probcut. ONE bump
                                       *      for four exports: none of them
                                       *      bumped it when it landed, so a
                                       *      stale .so would have reached an
                                       *      AttributeError instead of the
                                       *      clean abi message;
                                       * 34 = FI-106 set_lazy_nnue /
                                       *      set_lazy_margin (lazy NNUE eval,
                                       *      default OFF = node-exact);
                                       * 33 = FB-48 set_sm_contempt (stalemate
                                       *      routes through draw_score);
                                       * 32 = FI-90 set_qs_see_margin (qsearch
                                       *      losing-capture admission margin);
                                       * 31 = FI-89 set_rep_strict (repetition
                                       *      needs the THIRD occurrence at or
                                       *      before the root, both sites);
                                       * 30 = FI-85/FI-76 removed (set_xray_mob
                                       *      and set_wrongbishop are now no-ops);
                                       * 29 = FI-86 csearch_set_pawn_eg;
                                       * 28 = FI-76 set_wrongbishop;
                                       * 27 = FI-67 set_qs_ttfirst;
                                       * 26 = FI-12 set_hist_keep;
                                       * 25 = FI-59/60 set_killer_inherit/set_quiet_malus_all;
                                       * 24 = P-33 set_singular/set_singular_params (singular extensions);
                                       * 23 = FI-63 set_qs_evasion_cap (quiet check-evasion cap);
                                       * 22 = FI-24ab set_null_nodouble/set_null_evalr;
                                       * 21 = FI-64 set_lmr_badcap (badcap LMR);
                                       * 20 = FI-55 set_iir_weak (IIR weak-evidence trigger);
                                       * 19 = FI-15 NNUE build-out (set_use_nnue/
                                       * nnue_load/nnue_ready/set_nnue_verify/
                                       * nnue_verify_stats + nnue_* oracles);
                                       * 18 = FI-56 set_root_lmr (root-move LMR);
                                       * 17 = FI-53/54 set_tt_r50 + set_term_store/set_tt_mate_cut;
                                       * 16 = FI-49 set_tt_fh_tight (fail-high depth tightening);
                                       * 15 = FI-48 set_tt_keep_exact (flag-aware TT replacement);
                                       * 14 = FI-50/51/52 qsearch-TT batch
                                       * (set_qs_beta_narrow/set_qs_ttm_exempt/set_qs_chk_d1);
                                       * 13 = FI-29 set_cycle (cuckoo upcoming-repetition);
                                       * 12 = FI-30 set_qs_tt_sharpen/set_qs_keep_move; 11 = cs_search_root out_second
                                       * (FI-09b easy-move 2nd-best score);
                                       * 10 = root_exclude_* (MultiPV);
                                       * 9 = set_tt_bits (FI-10 Hash);
                                       * 8 = set_score_hygiene (CB-01);
                                       * 7 = set_node_limit + cs_seldepth +
                                       * cs_hashfull (FB-09/FI-13);
                                       * 6 = cs_get_pv (PV-01) + set_pv_exact
                                       * + set_check_ext_budget; 5 = Lazy SMP
                                       * (set_threads) + cs_stop */
