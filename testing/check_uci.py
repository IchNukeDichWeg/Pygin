"""python3 testing/check_uci.py <repo> -- drives cuci.main() in-process through a fake
stdin and checks what `go` really hands to the search. Reads state, no timing:
clock_budget_ms and cs_search_begin are wrapped to record their arguments."""
import os, re, subprocess, sys, threading, time
clone = os.path.abspath(sys.argv[1]); os.chdir(clone); sys.path.insert(0, clone)
sys.dont_write_bytecode = True
import chess, cuci, cengine
bad = []
def check(label, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + label + (f"  ({detail})" if detail and not ok else ""), flush=True)
    if not ok: bad.append(label)
lines, cv = [], threading.Condition()
def out(line):
    with cv: lines.append(line); cv.notify_all()
cuci.out = out
tm_calls, begins, eng = [], [], []
_ctm = cengine.Engine.clock_budget_ms
def ctm(self, board, my, opp, inc=0, overhead_ms=None, movestogo=None):
    kw = {} if overhead_ms is None else {"overhead_ms": overhead_ms}
    r = _ctm(self, board, my, opp, inc, movestogo=movestogo, **kw)
    tm_calls.append((my, opp, inc, overhead_ms, movestogo, r)); return r
cengine.Engine.clock_budget_ms = ctm
class LibProxy:                                   # records cs_search_begin
    def __init__(s, lib): s.__dict__["_l"] = lib
    def __getattr__(s, k):
        f = getattr(s._l, k)
        if k == "cs_search_begin":
            def g(a, n, sec): begins.append((n, float(sec))); return f(a, n, sec)
            return g
        return f
_E = cengine.Engine
class Eng(_E):
    def __init__(s, *a, **k):
        super().__init__(*a, **k); s._lib = LibProxy(s._lib); eng.append(s)
cuci.cengine.Engine = Eng
def go(cmd, limit=90):
    """send `cmd`, wait for its bestmove, return the lines it produced"""
    n = len(lines); yield cmd
    with cv:
        cv.wait_for(lambda: any(l.startswith("bestmove") for l in lines[n:]), limit)
    go.out = lines[n:]
def best(): return next((l.split()[1] for l in go.out if l.startswith("bestmove")), None)
def scores(): return [l for l in go.out if " score " in l]
eng_jobs = []                                     # every SearchJob, to wait for an idle engine
class _Job(cuci.SearchJob):
    def __init__(s, t): super().__init__(t); eng_jobs.append(s)
cuci.SearchJob = _Job
def dialog():
    yield "setoption name OwnBook value false"
    # 1. clock plumbing, Black to move, every field different
    yield "position startpos moves e2e4"
    yield "setoption name Move Overhead value 77"
    yield from go("go wtime 60000 btime 2000 winc 900 binc 30 movestogo 7")
    c = tm_calls[-1][:5] if tm_calls else None
    check("go clock (Black): my/opp/inc/overhead/movestogo reach the time manager",
          c == (2000, 60000, 30, 77, 7), f"got {c}")
    b = begins[-1][1] if begins else None
    want = tm_calls[-1][5] / 1000.0
    check("go clock: the C deadline is the time manager's budget",
          b is not None and 0 < b <= want + 1e-9, f"deadline {b}, budget {want}")
    # 2. score sign: side to move is a queen up / down, both colours
    for fen, sg in (("4k3/8/8/8/8/8/PPP5/3QK3 w - - 0 1", 1), ("4k3/8/8/8/8/8/PPP5/3QK3 b - - 0 1", -1),
                    ("3qk3/ppp5/8/8/8/8/8/4K3 b - - 0 1", 1), ("3qk3/ppp5/8/8/8/8/8/4K3 w - - 0 1", -1)):
        yield f"position fen {fen}"
        yield from go("go depth 6")
        m = re.search(r"score (cp|mate) (-?\d+)", scores()[-1])
        check(f"info score is side-to-move POV: {fen.split()[0][:12]} {fen.split()[1]}",
              m and int(m[2]) * sg > 0, scores()[-1][:80])
    # 3. searchmoves
    yield "position startpos"
    yield from go("go depth 6 searchmoves a2a3 h2h3")
    check("searchmoves: bestmove is in the list", best() in ("a2a3", "h2h3"), best())
    # 4. MultiPV
    yield "setoption name MultiPV value 3"
    yield "position startpos moves e2e4 e7e5"
    yield from go("go depth 8")
    last = {}
    for l in go.out:
        m = re.search(r"info depth 8 .*multipv (\d+) score cp (-?\d+) .* pv (\S+)", l)
        if m: last[int(m[1])] = (int(m[2]), m[3])
    fm = [last[i][1] for i in sorted(last)]
    check("MultiPV 3: three different first moves", len(set(fm)) == 3, fm)
    check("MultiPV 3: bestmove is line 1's move", fm and best() == fm[0], f"{best()} vs {fm}")
    yield "setoption name MultiPV value 4"
    blocks = []
    for fen in ("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
                "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3",
                "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10"):
        yield f"position fen {fen}"
        yield from go("go depth 9")
        v = [(int(m[2]) if m[1] == "cp" else (10**6 if int(m[2]) > 0 else -10**6) - int(m[2]), m[3])
             for m in (re.search(r" multipv \d .*score (cp|mate) (-?\d+) .* pv (\S+)", l) for l in go.out) if m]
        blocks += [v[i:i + 4] for i in range(0, len(v), 4)]
        check(f"MultiPV 4: bestmove is line 1's move, {fen[:12]}", best() == blocks[-1][0][1], (best(), blocks[-1]))
    off = sum([s for s, _ in b] != sorted((s for s, _ in b), reverse=True) for b in blocks)
    b0 = len(begins)
    yield from go("go movetime 250")
    check("MultiPV on a clock: every line has a C deadline", len(begins) > b0 and all(0 < s <= 0.251 for _, s in begins[b0:]), begins[b0:][:4])
    yield "setoption name MultiPV value 1"
    yield "setoption name Skill Level value 10"
    yield "position fen 7k/8/5K2/8/8/8/8/Q7 w - - 0 1"
    b0 = len(begins)
    yield from go("go movetime 20000")
    check("Skill Level on a clock keeps its candidates when one is a mate", len(begins) - b0 == cuci.SKILL_CANDIDATES, len(begins) - b0)
    yield "setoption name Skill Level value 40"
    yield "setoption name MultiPV value 2"       # a stop inside depth 6's second line
    calls, real_g = [], eng[0].get_best_move
    def cut_short(*a, **k):
        mv = real_g(*a, **k); calls.append(mv)
        if len(calls) == 12: eng[0].last_score, eng[0]._abort = 9000, True
        return mv
    eng[0].get_best_move = cut_short
    yield "ucinewgame"      # the correction history of the timed tests above must not reach this tree
    yield "position startpos"
    yield from go("go depth 8")
    del eng[0].get_best_move
    check("MultiPV: a line cut short by a stop is not ranked", len(calls) == 12 and best() == calls[8].uci()
          and not any(" cp 9000 " in l for l in go.out), (len(calls), best(), [m.uci() for m in calls[8:10]], go.out[-2:]))
    check("MultiPV 4: every depth lists its lines best first", len(blocks) == 27 and off == 0, f"{off} of {len(blocks)} out of order")
    # a wrapper that leaves before its first sub-search (a stop, a spent budget) returns None
    real_w = cuci._search_multipv, cuci._search_skill
    cuci._search_multipv = cuci._search_skill = lambda *a, **k: None
    yield "position startpos"
    yield from go("go depth 3"); none_mv = [best()]
    yield "setoption name MultiPV value 1"
    yield "setoption name Skill Level value 10"
    yield from go("go depth 3"); none_mv.append(best())
    seen_w = []; cuci._search_multipv = lambda *a, **k: seen_w.append("multipv"); cuci._search_skill = lambda *a, **k: seen_w.append("skill")
    yield "setoption name MultiPV value 3"       # Skill Level is still 10: the level must win, not the full-strength MultiPV search
    yield from go("go depth 3")
    yield "setoption name MultiPV value 1"
    yield "setoption name Skill Level value 40"
    cuci._search_multipv, cuci._search_skill = real_w
    check("Skill Level with MultiPV above 1: the skill search runs, not the full-strength one", seen_w == ["skill"], seen_w)
    check("MultiPV, Skill Level: a wrapper that searched nothing still gives a searched move, not 0000",
          all(m in {x.uci() for x in chess.Board().legal_moves} for m in none_mv), none_mv)
    # 4b. a tablebase hit must not answer for MultiPV or a skill level
    seen, real_tb = [], eng[0]._py._tb_probe_local
    eng[0]._py._tb_probe_local = lambda b: (seen.append(1), (2, next(iter(b.legal_moves))))[1]
    eng[0]._py.TB_LOCAL_MAX_PIECES = 5
    yield "setoption name UseTB value true"
    yield "position fen 8/8/8/4k3/8/8/4K2R/8 w - - 0 1"
    yield from go("go depth 6")
    check("UseTB: a plain go asks the table", len(seen) == 1 and best() is not None, len(seen))
    # a budget below the probe's own cost goes to the search
    yield from go("go movetime 20")
    check("UseTB: a 20 ms move does not probe", len(seen) == 1, len(seen))
    yield from go("go movetime 300")
    check("UseTB: a 300 ms move does", len(seen) == 2, len(seen))
    seen.clear(); yield "setoption name MultiPV value 3"
    yield from go("go depth 6")
    fm = {m[2] for m in (re.search(r" multipv (\d) .* pv (\S+)", l) for l in go.out) if m}
    check("UseTB: MultiPV 3 still searches three moves", not seen and len(fm) >= 3, (len(seen), fm))
    yield "go infinite"                          # an option sent during the search survives it
    yield "setoption name UseTB value false"
    yield from go("stop")
    for _ in range(100):
        if eng[0].use_tb is False: break
        time.sleep(0.01); yield "isready"
    check("UseTB off, sent during a MultiPV search: stays off", eng[0].use_tb is False)
    yield "setoption name UseTB value true"
    yield "setoption name MultiPV value 1"
    yield "setoption name Skill Level value 0"
    yield from go("go depth 6")
    check("UseTB: Skill Level 0 does not play the table's move", not seen, len(seen))
    yield "setoption name Skill Level value 40"
    check("UseTB is still on after both", eng[0].use_tb is True)
    yield "setoption name UseTB value false"
    eng[0]._py._tb_probe_local, eng[0]._py.TB_LOCAL_MAX_PIECES = real_tb, None
    # 4c. searchmoves takes either castling notation
    for v, ms, want in (("false", "e1g1", "e1g1"), ("false", "e1h1", "e1g1"), ("true", "e1h1", "e1h1"), ("true", "e1g1", "e1h1")):
        yield f"setoption name UCI_Chess960 value {v}"
        yield "position fen r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1"
        yield from go(f"go depth 4 searchmoves {ms}")
        check(f"searchmoves {ms}, UCI_Chess960 {v}: castles", best() == want, best())
    yield "setoption name UCI_Chess960 value false"
    # 4d. ponderhit releases a go with a limit of its own; without a limit it holds
    yield "position startpos"
    for lim in ("depth 5", "nodes 20000", "mate 1"):
        n = len(lines); yield f"go ponder {lim}"; yield "ponderhit"
        with cv: ok = cv.wait_for(lambda: any(l.startswith("bestmove") for l in lines[n:]), 20)
        check(f"go ponder {lim} + ponderhit answers", ok)
        if not ok: yield "stop"
    n = len(lines); yield "position fen 6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1"; yield "go ponder"; yield "ponderhit"
    with cv: early = cv.wait_for(lambda: any(l.startswith("bestmove") for l in lines[n:]), 0.7)
    yield from go("stop")
    check("bare go ponder + ponderhit holds until stop", not early and best() == "d1d8", (early, best()))
    # 4e. premove certification: every sub-search starts with a stop still live
    pend, real_t = [], eng[0].get_best_move_timed
    def timed(*a, **k): pend.append(eng[0]._go_pending); return real_t(*a, **k)
    eng[0].get_best_move_timed = timed
    yield "setoption name Premove value true"
    yield "position startpos"
    yield from go("go depth 14")
    yield "isready"
    for _ in range(300):
        if pend: break
        time.sleep(0.02)
    check("premove certification searches with _go_pending set", pend and all(pend), pend)
    yield "setoption name Premove value false"
    del eng[0].get_best_move_timed
    # 4c. after bestmove the premove check still runs; the GUI may send bench or Clear Hash
    real_c = cuci.certify_premoves
    cuci.certify_premoves = lambda e, b, m, stop: (stop.wait(20), [])[1]
    yield "setoption name Premove value true"
    for cmd in ("bench 1", "setoption name Clear Hash"):
        yield "position startpos"
        yield from go("go depth 2")
        n, resets, t = len(lines), [], time.time()
        real_r = eng[0].new_game
        eng[0].new_game = lambda: (resets.append(1), real_r())
        yield cmd
        del eng[0].new_game
        check(f"{cmd} during the premove check is carried out", resets and time.time() - t < 15, (resets, lines[n:]))
        yield "stop"
    cuci.certify_premoves = real_c
    yield "setoption name Premove value false"
    # 5. go nodes: honoured, and not leaked into the next go
    yield "position startpos"
    yield from go("go nodes 20000")
    n = eng[0].nodes_searched
    check("go nodes 20000 stops within one 4,096-node poll", 0 < n <= 20000 + 4096, n)
    check("go nodes is cleared after the go", eng[0].node_limit is None, eng[0].node_limit)
    li = ([l.split() for l in go.out if l.startswith("info") and " pv " in l] or [["nodes", "0", "pv", "none"]])[-1]
    check("go nodes: the last info line carries the cut-off iteration (its node total, and the move played)", int(li[li.index("nodes") + 1]) >= 20000 and li[li.index("pv") + 1] == best(), (li[li.index("nodes") + 1], li[li.index("pv") + 1], best()))
    # 6. options reach the engine
    yield "setoption name Threads value 3"
    for _ in range(100):            # sent while the last go is still winding
        if eng[0].smp_workers == 3: break   # down it is applied at the next
        time.sleep(0.01); yield "isready"   # idle command, by design
    check("Threads option reaches the engine", eng[0].smp_workers == 3, eng[0].smp_workers)
    # 6b. a 1-thread search in between (the premove check, go nodes) must not end the
    #     helper threads: they would come back with empty history tables at every move
    def os_threads():
        if os.path.isdir("/proc/self/task"): return len(os.listdir("/proc/self/task"))
        return len(subprocess.run(["ps", "-M", "-p", str(os.getpid())], capture_output=True, text=True).stdout.strip().splitlines()) - 1
    yield "position startpos"
    yield from go("go depth 6"); t3 = os_threads()
    yield from go("go nodes 3000"); t1 = os_threads()
    check("helper threads outlive a 1-thread search", t1 == t3, (t3, t1))
    for _ in range(100):
        if not any(j.is_alive() for j in eng_jobs): break
        time.sleep(0.01)
    yield "setoption name Threads value 1"
    check("Threads 1 ends the helper threads", os_threads() == t3 - 2, (t3, os_threads()))
    # 6c. the same when it comes during the premove check and a go follows; a bench there uses a Hash sent before it
    real_c, real_h, sizes = cuci.certify_premoves, cuci.apply_hash, []
    cuci.certify_premoves = lambda e, b, m, stop: (stop.wait(20), [])[1]
    yield "setoption name Threads value 3"; yield "setoption name Premove value true"; yield "position startpos"
    yield from go("go depth 6"); yield "setoption name Threads value 1"; yield "position startpos"
    yield from go("go depth 2")
    check("Threads 1 during the premove check ends the helper threads at the next go", os_threads() == t3 - 2, (t3, os_threads()))
    cuci.apply_hash = lambda e, mb: sizes.append(mb)
    yield "setoption name Hash value 2"; yield "bench 1"
    check("bench during the premove check uses the Hash sent before it", sizes == [2], sizes)
    cuci.certify_premoves, cuci.apply_hash = real_c, real_h
    yield "setoption name Premove value false"
    # 7. a rejected position is not searched
    yield "position startpos moves e2e5"
    yield from go("go depth 4")
    check("rejected position answers bestmove 0000", best() == "0000", best())
    yield "position startpos"
    yield "position moves e2e4"
    yield from go("go depth 4")
    check("a position command with neither startpos nor fen is rejected, not read as the start position", best() == "0000", best())
    yield "position fen 4k3/8/8/8/8/8/8/4K2R w K e6 0 1"
    yield from go("go depth 2")
    check("an en-passant square without a pawn is dropped, not the whole FEN", best() not in (None, "0000"), best())
    yield "quit"
# 8. a byte that is not UTF-8 must not end the host (its own process: a real stdin)
_r = subprocess.run([sys.executable, "-B", "cuci.py"], capture_output=True, timeout=60, env=dict(os.environ, LC_ALL="en_US.UTF-8", PYTHONIOENCODING="utf-8:strict"),
                    input=b"setoption name OwnBook value false\nsetoption name SyzygyPath value /nowhere/Schl\xfcssel\nposition startpos\ngo depth 3\n")
check("a non-UTF-8 byte on stdin does not end the host", _r.returncode == 0 and b"bestmove " in _r.stdout, (_r.returncode, _r.stderr[-200:]))
class In:
    def __iter__(s): return dialog()
sys.stdin = In(); sys.argv = ["cuci.py"]
cuci.main()
print("== OK ==" if not bad else f"== {len(bad)} FAILED ==", flush=True)
os._exit(1 if bad else 0)
