"""python3 testing/check_core.py <repo> [section] -- rules, mates, generators and
stop handling of the C core, each section in a fresh process at SHIPPED defaults.
Reads node counts, scores and moves only; nothing depends on wall-clock time. No
section argument = run all. Called by selftest.py section 5n.

The two exact node pins (section bench, and KQK in section mate) hold on the Mac
only, like CE_LADDER: another CPU rounds the float LMR table differently and the
tree moves without a bug. Elsewhere they print SKIP, so a rented box does not
report a false failure. Re-pin both on every confirmed tree change."""
import ctypes, os, platform, random, struct, subprocess, sys, tempfile
clone = os.path.abspath(sys.argv[1]); os.chdir(clone); sys.path.insert(0, clone)
sys.dont_write_bytecode = True
SECT = ("bench perft movegen draws history r50 toggles stop smp tb_book softstop net options timeman mate newgame").split()
if len(sys.argv) < 3:
    rc = 0
    for s in SECT:
        rc |= subprocess.run([sys.executable, os.path.abspath(__file__), clone, s]).returncode
    print("== OK ==" if not rc else "== FAILED =="); sys.exit(1 if rc else 0)
import chess, cengine
S = sys.argv[2]; bad = 0
PINNED = sys.platform == "darwin" and platform.machine() == "arm64"
def check(label, ok, detail=""):
    global bad; bad += not ok
    print(("PASS  " if ok else "FAIL  ") + f"[{S}] {label}" + (f"  ({detail})" if detail != "" and (not ok or S in ("bench","smp","movegen")) else ""), flush=True)
e = cengine.Engine(); e.use_book = e.use_tb = False; L = e._lib; U = ctypes.c_uint64; I = ctypes.c_int
A = [U]*8 + [I, I, U]
def ba(b): return e._bargs(b)
def fresh(fen, d, moves=()):
    b = chess.Board(fen)
    for m in moves: b.push_uci(m)
    e.new_game(); L.cs_tt_reset(); mv = e.get_best_move(b, d); return mv, e.last_score, e.nodes_searched
MID = "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10"
def pin(label, ok, detail=""):              # exact node count: reference machine only
    if PINNED: check(label, ok, detail)
    else: print(f"SKIP  [{S}] {label}  (pins hold on the Mac only; got {detail})", flush=True)
if S == "bench":
    import cuci; got = []; cuci.out = got.append; cuci.run_bench(e, 11)
    pin("depth-11 bench signature at shipped defaults is 250810", got[0].split()[0] == "250810", got[0])
if S == "perft":
    L.cs_perft.restype = U; L.cs_perft.argtypes = A + [I]
    for fen, d, n in ((chess.STARTING_FEN, 4, 197281),
        ("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", 4, 4085603),
        ("8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", 5, 674624),
        ("r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1", 4, 422333),
        ("rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8", 4, 2103487)):
        g = L.cs_perft(*ba(chess.Board(fen)), d)
        check(f"csearch perft {fen.split()[0][:18]} d{d}", g == n, f"{g} != {n}")
if S == "movegen":
    L.cs_gen_legal_list.restype = I; L.cs_gen_legal_list.argtypes = A + [ctypes.POINTER(ctypes.c_uint32*256)]
    buf = (ctypes.c_uint32*256)(); random.seed(6); b = chess.Board(); n = chk = ep = cas = 0; div = ""
    while n < 3000 and not div:
        if b.is_game_over() or b.fullmove_number > 90: b = chess.Board()
        k = L.cs_gen_legal_list(*ba(b), ctypes.byref(buf))
        a = sorted(buf[i] & 0x7FFF for i in range(k))
        w = sorted(m.from_square | m.to_square << 6 | (m.promotion or 0) << 12 for m in b.legal_moves)
        if a != w: div = b.fen()
        n += 1; chk += b.is_check(); ep += b.has_legal_en_passant(); cas += any(b.is_castling(m) for m in b.legal_moves)
        mv = list(b.legal_moves)            # half the time a pawn move: more en passant
        pm = [m for m in mv if b.piece_type_at(m.from_square) == chess.PAWN]
        b.push(random.choice(pm if pm and random.random() < 0.5 else mv))
    check(f"gen_legal == python-chess on {n} positions ({chk} in check, {ep} with ep, {cas} with a castle)",
          not div and chk > 50 and ep > 5 and cas > 20, div)
if S == "draws":
    L.cs_insufficient_material.restype = I; L.cs_insufficient_material.argtypes = A   # all 11: with 8 the C side read turn, ep and castling from stale registers
    random.seed(9); wrong = {}; n = 0
    for w in ("", "N", "B", "NN", "BB", "BN"):
        for bl in ("", "n", "b", "nn", "bb", "bn"):
            for _ in range(60):
                b = chess.Board(None)
                for s, p in zip(random.sample(range(64), 2+len(w)+len(bl)), "Kk"+w+bl): b.set_piece_at(s, chess.Piece.from_symbol(p))
                n += 1; g = L.cs_insufficient_material(*ba(b)); x = b.is_insufficient_material()
                if bool(g) != x: wrong[f"K{w}/k{bl}"] = b.board_fen()
    check(f"insufficient material == python-chess on {n} boards", not wrong, wrong)
    # CYCLE_PV (audit L2b2-01): after Ra1 Black repeats with Kg7, a draw worth +50 to
    # Black. Root alpha -51 gives that PV child the window [50, 51); it must still
    # return the draw, like the wider window of alpha -52 does. Through the class
    # attribute, so each arm is its own process. The OFF arm is the control: when it
    # stops showing the defect, the position no longer tests anything.
    CYC = """
import sys, ctypes; sys.path.insert(0, "."); import chess, cengine
class E(cengine.Engine): CYCLE_PV = int(sys.argv[1])
e = E(); L = e._lib; b = chess.Board("8/6k1/8/8/8/8/8/R5K1 w - - 0 1"); got = []
for u in ("a1a2", "g7g8"): b.push_uci(u)
h = b.copy(); H = []
while h.move_stack: h.pop(); H.append(L.cs_board_key(*e._bargs(h)))
arr = (ctypes.c_uint64 * len(H))(*H); k1 = chess.A2 | chess.A1 << 6
for a in (-52, -51):
    L.cs_tt_reset(); L.cs_search_begin(arr, len(H), ctypes.c_double(0.0)); L.root_exclude_clear()
    for m in b.legal_moves:
        if (m.from_square | m.to_square << 6) != k1: L.root_exclude_add(m.from_square | m.to_square << 6)
    got.append(e._root(e._bargs(b), 2, a, 30000, k1, b.halfmove_clock)[1])
L.cs_tt_reset(); L.cs_search_begin(arr, len(H), ctypes.c_double(0.0))     # LEAD-01: that child at depth 0
got.append(e._root(e._bargs(b), 1, -60, 30000, k1, b.halfmove_clock)[1])
print(got)
"""
    arm = lambda v: subprocess.run([sys.executable, "-B", "-c", CYC, str(v)], capture_output=True, text=True).stdout.strip()
    off, on, on2 = [eval(arm(v) or "[]") for v in (0, 1, 2)]
    check("CYCLE_PV = 1: a PV node bounded by an upcoming repetition returns that draw", on[:2] == [-50, -50], on)
    check("CYCLE_PV = 0 still shows the defect on that position (control)", off[:1] == [-50] and off[1:2] != [-50], off)
    check("CYCLE_PV = 2: the same node at depth 0 returns the draw too", on2 == [-50, -50, -50], on2)
    check("CYCLE_PV = 0 and 1 still show the depth-0 defect (control)", len(on) == 3 and on[2] > 0 and off[2:] == on[2:], (off, on))
    # LAZY_CANTWIN (audit L1b2-01, L2b2-02): Rxd5 Nxd5 leaves K+N+N v K, a dead draw by
    # CANTWIN. The lazy eval exits read it as +680, so the search never took the pawn.
    # With a7 the weak side keeps a pawn: a sign error in the clamp test would leave
    # that case unfixed. The third arm has the qsearch exit off, so only the negamax
    # exit can move its tree.
    LCW = """
import sys; sys.path.insert(0, "."); import chess, cengine
class E(cengine.Engine): QS_LAZY_NNUE = bool(int(sys.argv[1])); LAZY_CANTWIN = bool(int(sys.argv[2]))
e = E(); e.use_book = e.use_tb = False; b = chess.Board(sys.argv[3])
e._lib.cs_tt_reset(); m = e.get_best_move(b, 8); print([m.uci(), e.last_score, e.nodes_searched])
"""
    lcw = lambda q, v, fen: eval(subprocess.run([sys.executable, "-B", "-c", LCW, str(q), str(v), fen], capture_output=True, text=True).stdout.strip() or "[0, 0, 0]")
    P1, P2 = "3r3k/8/8/3P4/8/1KN1N3/8/8 b - - 0 1", "3r3k/p7/8/3P4/8/1KN1N3/8/8 b - - 0 1"
    off, on = lcw(1, 0, P1), lcw(1, 1, P1)
    check("LAZY_CANTWIN on: the rook takes the pawn into the dead draw, score 0", on[:2] == ["d8d5", 0], on)
    check("LAZY_CANTWIN off still shows the defect on that position (control)", off[0] not in (0, "d8d5") and off[1] != 0, off)
    off, on = lcw(1, 0, P2), lcw(1, 1, P2)
    check("LAZY_CANTWIN on, the weak side keeps a pawn: takes into the draw, score near 0; off: does not (control)", on[0] == "d8d5" and abs(on[1]) <= 5 and off[0] not in (0, "d8d5"), (off, on))
    off, on = lcw(0, 0, P2), lcw(0, 1, P2)
    check("LAZY_CANTWIN moves the tree through the negamax exit alone", 0 < off[2] != on[2] > 0, (off, on))
if S == "history":     # root = Black, a queen down; f8g8 repeats the pre-root start position
    MV = ("d1d2", "g8f8", "d2d1"); F = "6k1/5ppp/8/8/8/8/5PPP/3Q2K1 w - - 0 1"
    mv, sc, _ = fresh(F, 8, MV)
    check("game history reaches the search: the lost side repeats, score = contempt", (mv.uci(), sc) == ("f8g8", -50), (mv.uci(), sc))
    b = chess.Board(F); [b.push_uci(m) for m in MV]
    mv, sc, _ = fresh(b.fen(), 8)
    check("control: without the history the same position is lost", sc > 500, sc)
    L.csearch_set_draw(0, e._py.DRAW_AVOID_MARGIN); mv, sc, _ = fresh(F, 8, MV)
    check("Contempt 0 reaches the search (draw = 0)", sc == 0, sc)
if S == "r50":
    mv, sc, _ = fresh("7k/1R3Q2/8/8/6q1/8/8/7K b - - 0 1", 6)
    check("SM_CONTEMPT: a forced stalemate costs the side ahead contempt", sc == -50, (mv.uci(), sc))
    mv, sc, _ = fresh("4k3/8/8/8/8/8/8/R3K3 w - - 99 80", 6)
    check("hmc 99, no zeroing move: the side ahead scores -contempt", sc == -50, sc)
    mv, sc, _ = fresh("4k3/8/8/8/8/8/P7/R3K3 b - - 98 80", 6)
    check("hmc 98: a pawn move inside the tree resets the clock", sc > 300, sc)
    mv, sc, _ = fresh("r6k/6pp/7N/8/2Q5/8/8/6K1 w - - 99 80", 8)
    check("R50_CHECK_DRAW: a check at move 100 is a draw", abs(sc) <= 50, sc)
    # Clock 95: the stored mate in 6 plies ends on ply 101. Without the fix the root
    # reads 999994, with it about +980. (At 97, used up to v71, both read near 0 on v72.)
    r = chess.Board("8/7k/1p6/p6K/P7/8/8/4Q3 b - - 95 120"); e.new_game(); L.cs_tt_reset()
    for m in list(r.legal_moves):
        if r.piece_type_at(m.from_square) == chess.KING:
            c = r.copy(); c.push(m); c = chess.Board(c.fen().rsplit(" ", 2)[0] + " 1 120"); e.get_best_move(c, 12)
    e.get_best_move(r, 10)
    check("TT_MATE_R50: a warm mate that no longer fits the clock does not cut", abs(e.last_score) < e.MATE_THRESHOLD, e.last_score)
if S == "toggles":     # every live setter must move SOME tree
    FEN = ("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", MID)
    R5 = ("8/8/4k3/8/2R5/8/4K1P1/7r w - - 90 90", "8/8/4k3/8/2R5/8/4K1P1/7r w - - 94 90")
    for name, dflt, fens, d in (("set_pawn_hist", 0, FEN, 9), ("set_capt_hist", 0, FEN, 9), ("set_probcut_mate", 1, ("r5rk/2p1Nppp/3p3P/pp2p1P1/4P3/2qnPQK1/8/R6R w - - 0 1",), 10), ("set_tt_r50", 1, R5, 11), ("set_term_store", 1, ("8/8/8/8/1p6/1k6/8/K1Q5 b - - 0 1",), 10)):
        base = [fresh(f, d)[2] for f in fens]
        getattr(L, name)(1 - dflt); flip = [fresh(f, d)[2] for f in fens]
        getattr(L, name)(dflt); back = [fresh(f, d)[2] for f in fens]
        check(f"{name}: flipped moves the tree, restored is identical", flip != base and back == base, (base, flip, back))
if S == "stop":
    b = chess.Board(MID); L.cs_tt_reset()
    e._go_pending = True; e.stop(); e.node_limit = 400000      # `go` then `stop` before the search armed
    mv = e.get_best_move(b, 60)
    check("a stop that lands before the search starts still stops it", mv in b.legal_moves and e.nodes_searched < 100000, e.nodes_searched)
    e._abort = False; L.cs_tt_reset(); at = {}
    def cb(r):
        if r["depth"] == 7 and not at: at["n"] = r["nodes"]; L.cs_stop()
    e.on_depth = cb; e.node_limit = 2000000; e.get_best_move(b, 60); e.on_depth = None; e.node_limit = None
    check("cs_stop unwinds a running C search within two polls", e.nodes_searched <= at["n"] + 8192, (at, e.nodes_searched))
    # a node limit that ends the depth-1 rescue too: the safety net must stay inside searchmoves
    b = chess.Board("N7/PPPPPPPP/K1k3rB/b1pnnb1p/8/1r6/pp3p2/7q w - - 0 1"); m = chess.Move.from_uci("h7h8q"); L.cs_tt_reset(); L.root_exclude_clear()
    for o in b.legal_moves:
        if o != m: L.root_exclude_add(o.from_square | o.to_square << 6 | (o.promotion or 0) << 12)
    e.search_moves = {m}; e.node_limit = 1; h0 = e.safety_net_hits; got = e.get_best_move(b, 60)
    L.root_exclude_clear(); e.search_moves = None; e.node_limit = None
    check("searchmoves: the safety net stays inside the list", got == m and e.safety_net_hits == h0 + 1, (got, e.safety_net_hits - h0))
    # an abort inside depth 1 after one finished root move (stub): no earlier depth exists
    b = chess.Board(MID); m = next(iter(b.legal_moves)); e._root = lambda *a: (m.from_square | m.to_square << 6, -200, 60, 1, 1, -30000)
    mv = e.get_best_move_timed(b, 5.0); del e._root
    check("an abort inside depth 1 reports the finished move with its depth and score, not 0 and 0", (mv, e.last_depth, e.last_score) == (m, 1, -200), (mv, e.last_depth, e.last_score))
    # a time limit of exactly 0 is a deadline, not "no limit": depth 1 of this position is over 1M nodes
    b = chess.Board("N7/PPPPPPPP/K1k3rB/b1pnnb1p/8/1r6/pp3p2/7q w - - 0 1"); L.cs_tt_reset(); mv = e.get_best_move_timed(b, 0.0)
    check("a time limit of 0 stops the search (depth-1 rescue cap, not a full depth 1)", mv in b.legal_moves and e.nodes_searched < 300000, e.nodes_searched)
    # aspiration: a fail high at a lopsided score goes straight to the full window; an abort there keeps the proven move
    seq = [(111, 9000, 1, 1, 0, -30000), (222, 0, 2, 0, 1, -30000)]; e._root = lambda *a: seq.pop(0)
    r = e._root_aspiration((), 10, 222, -4600, 0); del e._root
    check("aspiration: an abort in the full-window fallback keeps the move that failed high", not seq and r[0] == 111 and r[3] == 1 and r[4], r)
if S == "smp":
    n1 = fresh(MID, 11)[2]; e.smp_workers = 4; h0 = e.safety_net_hits
    mv, sc, n4 = fresh(MID, 11)
    check("4 threads: helpers run and their nodes are counted", n4 > 1.3*n1, f"T1 {n1}, T4 {n4}")
    check("4 threads: full depth, no safety-net move", e.last_depth == 11 and e.safety_net_hits == h0, (e.last_depth, e.safety_net_hits))
if S == "tb_book":     # fake probes: no tables or book file needed
    b = chess.Board("8/8/8/8/8/4k3/4p3/4K2R w - - 0 1"); want = {chess.Move.from_uci("h1h3")}
    e.use_tb = True; e._py._tb_probe_local = lambda _b: (0, chess.Move.from_uci("h1g1"))
    mv = e.get_best_move(b, 4)
    check("a tablebase move is played without a search", mv.uci() == "h1g1" and e.nodes_searched == 0, (mv, e.nodes_searched))
    e.search_moves = want; e.get_best_move(b, 4)
    check("a tablebase move outside searchmoves is not played", e.nodes_searched > 0, e.nodes_searched)
    # a table answer's score (2000) is not a search verdict: the next move must probe the online table again
    e.search_moves = None; e.last_score = 0; seen = []; rb = chess.Board("8/5k2/8/3r4/8/4PK2/4R1P1/8 w - - 0 1"); real_l, real_o = e._py._tb_probe_local, e._py._tb_probe
    e._py._tb_probe_local = lambda _b: None; e._py._tb_probe = lambda _b, _t: (seen.append(1), (2, next(iter(_b.legal_moves))))[1]
    for _ in range(3): e.get_best_move(rb, 4)
    e._py._tb_probe_local, e._py._tb_probe = real_l, real_o
    check("an online tablebase answer does not switch the probe off for the next move", len(seen) == 3 and e.last_score == 2000, (len(seen), e.last_score))
    e.last_score = 0; e._tb_carry = None
    # the online answer's other categories must not be read as a draw; "unknown" is no verdict
    import io, json as _json, tempfile, engine as _eng
    class _Resp(io.BytesIO):
        def __enter__(s): return s
        def __exit__(s, *a): return False
    real_u, got = _eng.urllib.request.urlopen, {}; e._py.use_tb = True
    for cat in ("maybe-win", "syzygy-loss", "unknown"):
        _eng.urllib.request.urlopen = lambda url, timeout=None, cat=cat: _Resp(_json.dumps({"category": cat, "moves": [{"uci": "e3e4"}]}).encode())
        e._py._tb_cache.clear(); r = e._py._tb_probe(rb, 1.0); got[cat] = r and r[0]
    _eng.urllib.request.urlopen = real_u; e._py._tb_cache.clear()
    check("online tablebase: maybe-win, syzygy-loss and unknown are not read as a draw", got == {"maybe-win": 1, "syzygy-loss": -2, "unknown": None}, got)
    with tempfile.TemporaryDirectory() as td:        # a folder name with glob characters
        os.makedirs(f"{td}/t [345]"); [open(f"{td}/t [345]/KQvK.{x}", "w").close() for x in ("rtbw", "rtbz")]
        check("a Syzygy folder with brackets in its name is still scanned", e._py._local_tb_max_men(f"{td}/t [345]") == 3, e._py._local_tb_max_men(f"{td}/t [345]"))
    e.use_tb = False; e.search_moves = None; e.use_book = True; b = chess.Board()
    e._py._book_move = lambda _b: chess.Move.from_uci("e2e4"); mv = e.get_best_move(b, 4)
    check("a book move is played without a search", mv.uci() == "e2e4" and e.nodes_searched == 0, (mv, e.nodes_searched))
    e.search_moves = {chess.Move.from_uci("a2a3")}; e.get_best_move(b, 4)
    check("a book move outside searchmoves is not played", e.nodes_searched > 0, e.nodes_searched)
if S == "softstop":    # virtual clock: 100 s pass per finished depth, budget 1000 s
    import types, time as _t
    clk = {"t": 0.0}; cengine.time = types.SimpleNamespace(**{k: getattr(_t, k) for k in dir(_t) if not k.startswith("__")})
    cengine.time.perf_counter = lambda: clk["t"]
    def cb(r): clk["t"] = 100.0 * r["depth"]
    e.on_depth = cb; L.cs_tt_reset()
    e.get_best_move_timed(chess.Board("6k1/5ppp/8/3q4/8/8/3Q1PPP/6K1 w - - 0 1"), 1000.0, 60); st = e.last_depth
    check("stable best move stops at SOFT_STOP_STABLE_FRAC of the budget (depth 5 of 10)", st == 5, st)
if S == "net":
    L.nnue_load.argtypes = [ctypes.c_char_p]; p = e.NNUE_FILE; raw = open(p if os.path.isabs(p) else os.path.join(clone, p), "rb").read()
    base = fresh(MID, 7)
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "x.nnue")
        def rc(data): open(f, "wb").write(data); return L.nnue_load(f.encode())
        mid = len(raw)//2
        check("net: one flipped payload byte is refused", rc(raw[:mid] + bytes([raw[mid] ^ 1]) + raw[mid+1:]) != 0)
        check("net: a truncated file is refused", rc(raw[:-1000]) != 0)
        check("net: a bad magic is refused", rc(b"XXXXXXXX" + raw[8:]) != 0)
        check("net: an unknown feature set is refused", rc(raw[:12] + struct.pack("<I", 7) + raw[16:]) != 0)
    check("net: after refused loads the old net still plays", fresh(MID, 7) == base)
if S == "options":
    import cuci
    L.cs_tt_active_bits.restype = I
    cuci.apply_hash(e, 24); e.get_best_move(chess.Board(), 4)
    check("Hash 24 MB gives a 2^20-entry table", L.cs_tt_active_bits() == 20, L.cs_tt_active_bits())
if S == "mate":        # the announced distance is the length of a PV that mates; warm TT between moves
    for fen, d in (("7k/8/8/8/8/8/1R6/K1R5 w - - 0 1", 8), ("2r3k1/p4p2/3Rp2p/1p2P1pK/8/1P4P1/P3Q2P/1q6 b - - 0 1", 8), ("r5rk/2p1Nppp/3p3P/pp2p1P1/4P3/2qnPQK1/8/R6R w - - 0 1", 11)):
        b = chess.Board(fen); L.cs_tt_reset(); why = ""; n = 0; last = None
        while not b.is_game_over() and n < 40 and not why:
            mv = e.get_best_move(b, d); p = e.MATE_SCORE - abs(e.last_score); c = b.copy()
            for u in e.last_pv.split(): c.push_uci(u)
            if p > 200: why = f"no mate at ply {n}: {e.last_score}"
            elif p != len(c.move_stack) - n or not c.is_checkmate(): why = f"ply {n}: says mate in {p} plies, PV has {len(c.move_stack) - n}, mates: {c.is_checkmate()}"
            elif last is not None and p > last - 1: why = f"ply {n}: distance went from {last} to {p}"
            last = p; b.push(mv); n += 1
        check(f"mate distance is exact and shrinks to checkmate: {fen[:22]}", not why and b.is_checkmate(), why)
    b = chess.Board("7k/8/8/8/8/3K4/3Q4/8 w - - 0 1"); L.cs_tt_reset(); e.get_best_move(b, 16); c = b.copy(); [c.push_uci(u) for u in e.last_pv.split()]
    # a PIN, like CE_LADDER (Syzygy's shortest mate is 9 plies): it moves with any
    # change to how mate scores enter or leave the TT. Re-pin on a confirmed tree change.
    pin("KQK d16 pinned: 17,545 nodes, announced mate = PV length = 9 plies", (e.nodes_searched, e.last_score, len(c.move_stack), c.is_checkmate()) == (17545, e.MATE_SCORE - 9, 9, True), (e.nodes_searched, e.last_score, len(c.move_stack)))
if S == "timeman":     # pure function: exact budgets, any machine
    from time_manager import calculate_move_time as f
    C = ((50000, 50000, 500, None), (50000, 50000, 0, None), (10000, 10000, 100, None), (1000, 60000, 2000, None), (1200, 30000, 0, None), (300, 30000, 0, None), (30000, 30000, 0, 2), (60000, 20000, 0, None))
    for fen, want in ((chess.STARTING_FEN, [1650, 1250, 330, 480, 24, 20, 15000, 1724]), ("8/2k5/3p4/p2P1p2/P2P1P2/8/8/4K3 w - - 0 1", [2818, 2396, 563, 480, 46, 20, 15818, 3307])):
        got = [f(chess.Board(fen), *c[:3], movestogo=c[3]) for c in C]
        check(f"time budgets are the pinned ones: {fen[:12]}", got == want, got)
if S == "newgame":     # a match game must not start with the hash of the game before it
    import threading, multiprocessing as mp, battle_worker as bw
    def nodes(*reqs):  # one match worker's life, in a thread of this process
        here, there = mp.Pipe(); bw._load_engine, keep = (lambda *a: e), bw._load_engine; out = []
        e.new_game(); L.cs_tt_reset(); t = threading.Thread(target=bw.engine_worker, args=(there, "cengine.py", False), daemon=True); t.start()
        ans = lambda: here.recv() if here.poll(30) else ("timeout", {})
        ans()
        for r in reqs: here.send(("move", r, "depth", 9, 99)); out.append(ans()[1]["nodes"])
        here.send(("quit",)); t.join(30); bw._load_engine = keep; return out
    G1, G2 = (MID, []), ("r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3", [])
    later = (G2[0], ["g8f6", "e1g1"])
    cold, warm = nodes(G2)[0], nodes(G1, G2, G2, later)
    check("match worker: a new game starts as in a fresh process, also after the same opening", warm[1:3] == [cold, cold], (cold, warm))
    check("match worker: the hash stays warm inside a game", warm[3] != nodes(later)[0], warm)
sys.exit(1 if bad else 0)
