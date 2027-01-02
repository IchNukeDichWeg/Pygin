"""python3 testing/check_match.py <repo> -- match.py's referee and book-keeping with
scripted movers: no engine, no search, no clock reads. The last section plays
2 x 2 one-move games between two 12-line stub engines through the real CLI."""
import json, os, re, signal, subprocess, sys, tempfile, time, types
clone = os.path.abspath(sys.argv[1]); os.chdir(clone); sys.path.insert(0, clone); sys.path.insert(0, clone + "/testing")
sys.dont_write_bytecode = True
import chess, match
bad = []
def check(label, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + label + (f"  ({detail})" if not ok else ""), flush=True)
    if not ok: bad.append(label)
class Mover:                                 # plays a script; reports a fixed time and score
    def __init__(s, name, moves, ms=0, cp=0): s.name, s.moves, s.ms, s.cp, s.path = name, list(moves), ms, cp, "cengine.py"; s.seen = []
    def request_move(s, pos, mode, value, timeout):
        s.seen.append(value); return {"uci": s.moves.pop(0), "time_ms": s.ms, "score_cp": s.cp, "mate": None, "wdl": None, "pv": "", "info": ""}
CLOCK = {"mode": "clock", "tc_seconds": 10, "tc_increment": 1, "adjudicate": False}
def shuffle(n): return ["g1f3", "f3g1"] * n, ["g8f6", "f6g8"] * n
START = chess.STARTING_FEN
# 1. checkmate goes to the side that mated, for both seatings of engine 1
for e1w in (True, False):
    w, b = Mover("W", ["f2f3", "g2g4"]), Mover("B", ["e7e5", "d8h4"]); e1 = w if e1w else b
    g = match.play_game(1, START, w, b, e1, dict(CLOCK))
    check(f"fool's mate: Black wins, E1 is {'White' if e1w else 'Black'}", g["result"] == "0-1" and match.game_score_e1(g, e1) == (0.0 if e1w else 1.0), (g["result"], g["error"]))
    r = match._unpack_result(match._pack_result(g, e1), "E1", "E2")
    check("  ... and survives the worker queue", (r["white"], r["black"], r["winner"], r["result"]) == (("E1", "E2", "E2", "0-1") if e1w else ("E2", "E1", "E1", "0-1")), (r["white"], r["winner"]))
# 2. the side that oversteps loses; the first move is not charged
wm, bm = shuffle(5)
w, b = Mover("W", wm, ms=20000), Mover("B", bm, ms=1)
g = match.play_game(1, START, w, b, w, dict(CLOCK))
check("White oversteps: 0-1 by TIME_FORFEIT", (g["result"], g["reason"]) == ("0-1", "TIME_FORFEIT"), (g["result"], g["reason"]))
wm, bm = shuffle(5)
w, b = Mover("W", wm, ms=1), Mover("B", bm, ms=20000)
g = match.play_game(1, START, w, b, w, dict(CLOCK))
check("Black oversteps: 1-0 by TIME_FORFEIT", (g["result"], g["reason"]) == ("1-0", "TIME_FORFEIT"), (g["result"], g["reason"]))
# 3. the increment is paid: 10 s + 1 s, 3 s per move, White's 3rd request sees 10 - 3 + 1
wm, bm = shuffle(5)
w, b = Mover("W", wm, ms=3000), Mover("B", bm, ms=3000)
match.play_game(1, START, w, b, w, dict(CLOCK))
check("clock after one charged move = start - used + increment", w.seen[2][1] == 8000, w.seen[2])
# 4. adjudication: both sides agree White is winning
cfg = dict(CLOCK, adjudicate=True); wm, bm = shuffle(20)
match._wdl_win_threshold = lambda *a, **k: 300
w, b = Mover("W", wm, cp=900), Mover("B", bm, cp=-900)
br = chess.Board.is_repetition; chess.Board.is_repetition = lambda s, c=3: False; chess.Board.outcome = lambda s, **k: None
g = match.play_game(1, START, w, b, w, cfg); chess.Board.is_repetition = br
check("adjudicated win goes to the side both engines call winning", (g["result"], g["reason"]) == ("1-0", "ADJUDICATION_WIN"), (g["result"], g["reason"]))
# 5. pentanomial buckets
check("buckets: LL LD DD WL WD WW = 0 1 2 2 3 4", [match.pentanomial_bucket(*p) for p in ((0, 0), (0, .5), (.5, .5), (1, 0), (1, .5), (1, 1))] == [0, 1, 2, 2, 3, 4])
# 5a0. the recorded core is the one the engine loads: engine_pgo.py names its own build (None while that is not built)
check("the state file does not name csearch.so for the PGO shim", match._core_md5("cengine.py") and match._core_md5("NNUE/shims/engine_pgo.py") != match._core_md5("cengine.py"))
# 5a. --push-state: git runs in the state file's folder, so a relative path with a folder in it must still name the file
import shutil
if shutil.which("git"):
    with tempfile.TemporaryDirectory() as d:
        g = lambda *a: subprocess.run(("git",) + a, cwd=d, capture_output=True, text=True)
        g("init", "-q"); g("config", "user.name", "t"); g("config", "user.email", "t@example.invalid"); g("config", "commit.gpgsign", "false")
        os.makedirs(f"{d}/a/b"); open(f"{d}/a/b/s.json", "w").write("{}\n")
        here = os.getcwd(); os.chdir(d); out, real = [], sys.stdout
        try:
            sys.stdout = types.SimpleNamespace(write=out.append, flush=lambda: None); match.push_state_file("a/b/s.json")
        finally:
            sys.stdout = real; os.chdir(here)
        check("--push-state commits a state file named by a relative path with a folder", "s.json" in g("log", "--format=%s", "--", "a/b/s.json").stdout and "git add failed" not in "".join(out), "".join(out).strip())
# 5a2. SPRT: an absurd target no longer divides by zero; a mistyped bench line of the box queue does not turn the bench check off
import sprt, math
try: llr = sprt.evaluate([264, 1157, 2014, 1274, 291], elo0=0, elo1=600)["llr"]
except ZeroDivisionError as ex: llr = ex
check("SPRT: a target score that clamps to 1 gives a finite LLR, not a division by zero", isinstance(llr, float) and math.isfinite(llr), llr)
sys.path.insert(0, clone + "/scripts"); import box_queue
with tempfile.TemporaryDirectory() as d:
    said = []; real_say, box_queue.say = box_queue.say, said.append
    open(f"{d}/q.txt", "w").write("bench: 683'814\njob1: a b\n"); b1 = box_queue.read_queue(f"{d}/q.txt")[0]
    open(f"{d}/q.txt", "w").write("bench: 683,814\njob1: a b\n"); b2 = box_queue.read_queue(f"{d}/q.txt")[0]
    open(f"{d}/q.txt", "w").write("job1: a b\n"); b3 = box_queue.read_queue(f"{d}/q.txt")[0]
    open(f"{d}/q.txt", "w").write("rfp8 screen: a b\njob2: c d\n"); names = [j[0] for j in box_queue.read_queue(f"{d}/q.txt")[1]]
    box_queue.say = real_say
check("box queue: a job name with a space is skipped (the done file is split on spaces)", names == ["job2"], names)
check("box queue: a mistyped bench line matches no build; a good one and a missing one are as before", (b1, b2, b3) == (-1, 683814, None), (b1, b2, b3))
with tempfile.TemporaryDirectory() as d:          # an anchor job's files are collected; those of a ladder run by hand stay
    os.makedirs(f"{d}/tree"); real_repo, box_queue.REPO = box_queue.REPO, f"{d}/tree"
    names = ["sprt_cengine_vs_anchor_x_tc10+0.1.json", "cengine_vs_anchor_x_2027-01-02_01-02-03_7.txt", "sprt_cengine_vs_anchor_y_tc10+0.1.json", "sprt_cengine_vs_arm_n1750000.json"]
    for x in names: open(f"{d}/tree/{x}", "w").close()
    got = box_queue.collect(d, "lad", 0, "cengine.py opponents/anchor_x.py 240 0 --tc 10+0.1"); box_queue.REPO = real_repo
check("box queue: the state file and log of an anchor job are collected, another ladder's are not", sorted(got) == sorted(names[:2] + names[3:]), got)
with tempfile.TemporaryDirectory() as d:          # --sprt-resume: a second tranche must see the pairs of the first
    os.makedirs(f"{d}/tree/camp"); os.makedirs(f"{d}/res"); real_repo, box_queue.REPO = box_queue.REPO, f"{d}/tree"
    old, new = '{"runs": []}', '{"runs": [], "penta": 1}'; open(f"{d}/tree/camp/s.json", "w").write(old); a1 = ["m", "--sprt-resume", "camp/s.json"]; a2, a3 = list(a1), a1 + ["--push-state"]
    box_queue.own_resume(f"{d}/res", a1); moved_to = a1[2]; copied = open(moved_to).read(); open(moved_to, "w").write(new)
    box_queue.own_resume(f"{d}/res", a2); box_queue.own_resume(f"{d}/res", a3); box_queue.REPO = real_repo
    seen = (copied, moved_to.startswith(f"{d}/res/"), a2[2] == moved_to, open(a2[2]).read(), a3[2])
check("box queue: --sprt-resume works on one copy outside the tree, which git reset and collect() cannot touch", seen == (old, True, True, new, "camp/s.json"), seen)
with tempfile.TemporaryDirectory() as d:          # ... and never drops another run's pairs, nor sweeps a ladder run by hand
    os.makedirs(f"{d}/tree/camp"); os.makedirs(f"{d}/res"); real_repo, real_say, box_queue.REPO, box_queue.say = box_queue.REPO, box_queue.say, f"{d}/tree", lambda m: None
    src, cut = f"{d}/tree/camp/s.json", lambda job, pid: open(f"{d}/res/.{job}.pid", "w").write(f"{pid}\n")
    def save(p, *ids):                            # "a1:50": run a1 with 50 pairs; its process id is its name
        with open(p, "w") as f: json.dump({"runs": [{"run_id": i.split(":")[0], "pid": i.split(":")[0], "own_penta": [0, 0, int((i + ":1").split(":")[1]), 0, 0]} for i in ids]}, f)
    def start(job):
        av = ["m", "--sprt-resume", "camp/s.json"]
        return box_queue.own_resume(f"{d}/res", av) and box_queue.restore_resume(f"{d}/res", job, av), av[2]
    ids = lambda: set(box_queue._runs(cp))
    save(src, "p"); r1, cp = start("A"); save(cp, "p", "a1"); cut("A", "a1"); r2, _ = start("A"); own = ids()   # A is cut, and runs again
    save(cp, "p", "a2"); cut("A", "a2"); r3, _ = start("B"); save(cp, "p", "a2", "b"); r4, _ = start("A"); kept = ids()   # cut again, then B plays
    save(cp, "p", "b"); cut("A", "a3"); r7, _ = start("A"); early = ids()                                       # A was cut before its first save
    save(src, "p", "a2", "b", "other box"); r5, _ = start("C"); newer = ids()                                   # the tree moved on
    save(cp, "p", "here only"); r6, _ = start("D")
    save(cp, "p", "a:5000"); save(src, "p", "a:50", "c"); r8, _ = start("E"); far = box_queue._runs(cp)["a"][0]   # an old copy of run a in the tree
    open(cp, "w").write("{"); r9, _ = start("F")
    open(f"{d}/tree/sprt_x_vs_anchor_y_t100ms.json", "w").close(); hand = box_queue.collect(f"{d}/res", "j", 0, "a.py b.py 10 0")
    box_queue.REPO, box_queue.say = real_repo, real_say
check("box queue: a rerun drops its own cut pairs only, and is refused once another job has added to the file", (r1, r2, own, r3, r4, kept, r7, early) == (True, True, {"p"}, True, False, {"p", "a2", "b"}, False, {"p", "b"}), (r1, r2, own, r3, r4, kept, r7, early))
check("box queue: a newer state file in the tree replaces the copy; two that differ both ways stop the job", (r5, newer, r6, r8, far, r9) == (True, {"p", "a2", "b", "other box"}, False, False, 5000, False), (r5, newer, r6, r8, far, r9))
check("box queue: a hand-run anchor ladder with another time control stays", hand == [], hand)
with tempfile.TemporaryDirectory() as d:          # a hung setup.sh is killed with its children
    open(f"{d}/setup.sh", "w").write("#!/bin/sh\nsleep 300 & echo $! > kid\nwait\n"); os.chmod(f"{d}/setup.sh", 0o755)
    keep4 = box_queue.REPO, box_queue.say, box_queue.BUILD_LIMIT; box_queue.REPO, box_queue.say, box_queue.BUILD_LIMIT = d, lambda m: None, 2
    built = box_queue.build(); box_queue.REPO, box_queue.say, box_queue.BUILD_LIMIT = keep4; kid, alive = open(f"{d}/kid").read().strip(), True
    for _ in range(50):
        alive = subprocess.run(["ps", "-o", "stat=", "-p", kid], capture_output=True, text=True).stdout.strip()[:1] not in ("", "Z")
        if not alive: break
        time.sleep(0.1)
check("box queue: a hung setup.sh is stopped together with its children", built is False and not alive, (built, alive))
with tempfile.TemporaryDirectory() as d:          # the same when the runner itself is ended by a hangup during the build
    open(f"{d}/setup.sh", "w").write("#!/bin/sh\nsleep 300 & echo $! > kid.tmp; mv kid.tmp kid\nwait\n"); os.chmod(f"{d}/setup.sh", 0o755)
    p = subprocess.Popen([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import box_queue as b; b.REPO = sys.argv[2]; b.build()", clone + "/scripts", d], stdout=subprocess.DEVNULL)
    for _ in range(100):
        if os.path.exists(f"{d}/kid"): break
        time.sleep(0.1)
    kid, alive = open(f"{d}/kid").read().strip(), True; p.send_signal(signal.SIGHUP); rc = p.wait(20)
    for _ in range(50):
        alive = subprocess.run(["ps", "-o", "stat=", "-p", kid], capture_output=True, text=True).stdout.strip()[:1] not in ("", "Z")
        if not alive: break
        time.sleep(0.1)
check("box queue: a hangup of the runner during a build ends the build too", rc == 129 and not alive, (rc, alive))
# 5a3. uci_match saves the shared state file with the merge too: its old call form (no `base`, no run_id) erased a parallel run's pairs
with tempfile.TemporaryDirectory() as d:
    sp, z, a_run = f"{d}/u.json", [0] * 5, [{"run_id": "window-a", "own_penta": [0, 0, 40, 0, 0]}]
    def other_window_saves(): json.dump({"penta": [0, 0, 40, 0, 0], "next_offset": 40, "runs": a_run}, open(sp, "w"))
    match._STATE_OWN.pop(sp, None); me = [{"run_id": match.RUN_ID, "engine1": "x"}]
    match.sprt_resume_save(sp, z, 0, None, me, base=z); other_window_saves()          # the other window adds 40 pairs after this run loaded
    match.sprt_resume_save(sp, [0, 0, 7, 0, 0], 7, None, me, base=z); new_form = json.load(open(sp))
    other_window_saves(); match.sprt_resume_save(sp, [0, 0, 7, 0, 0], 7, None, [{"engine1": "x"}]); old_form = json.load(open(sp))
    usrc = open(os.path.join(clone, "uci", "uci_match.py")).read()
check("uci_match: its saves keep a parallel run's pairs and record (merge form; the old form kept 7 of 47)", new_form["penta"][2] == 47 and len(new_form["runs"]) == 2 and old_form["penta"][2] == 7
      and usrc.count("m.sprt_resume_save(") == 2 == usrc.count("base=base_penta)") and '"run_id": m.RUN_ID' in usrc, (new_form["penta"], old_form["penta"], usrc.count("base=base_penta)")))
for e0, e1 in (("4", "0"), ("4", "4")):   # the same rule in uci_match: refused before an engine starts
    r = subprocess.run([sys.executable, "-B", os.path.join(clone, "uci", "uci_match.py"), "--engine1", "no-such-engine", "--engine2", "no-such-engine", "--sprt", "--sprt-elo0", e0, "--sprt-elo1", e1], capture_output=True, text=True, timeout=60)
    check(f"uci_match: --sprt-elo0 {e0} --sprt-elo1 {e1} is refused with status 2", r.returncode == 2 and "must be below" in r.stderr, (r.returncode, r.stderr[-200:]))
# an illegal bestmove (python-chess raises on it) costs the game, not the worker and all its remaining games
sys.path.insert(0, clone + "/uci"); import uci_match, chess.engine
class _Bad:
    def play(s, *a, **k): raise chess.engine.EngineError("illegal uci: 'a1a8'")
_sd = types.SimpleNamespace(fixed=chess.engine.Limit(depth=1), base=0, inc=0); _two = lambda x: {chess.WHITE: x, chess.BLACK: x}
try: r = uci_match.play_game(_two(_Bad()), _two(_sd), _two("x"), chess.STARTING_FEN, 1, 1)
except chess.engine.EngineError as ex: r = {"result": "raised", "reason": str(ex)}
check("uci_match: an illegal bestmove ends the game as ILLEGAL_MOVE, not the worker", (r["result"], r["reason"]) == ("0-1", "ILLEGAL_MOVE"), (r["result"], r["reason"]))
# 5a4. state file: a second copy started on the range a live run has just started on is warned (the start save shows no consumed offset yet)
with tempfile.TemporaryDirectory() as d:
    sp = f"{d}/o.json"; live = {"run_id": "live", "offset": 0, "positions": 5000}
    json.dump({"penta": [0] * 5, "next_offset": 0, "runs": [live]}, open(sp, "w")); n_same = match.sprt_resume_load(sp, 0)[3]; n_next = match.sprt_resume_load(sp, 5000)[3]
    json.dump({"penta": [0] * 5, "next_offset": 0, "runs": [dict(live, positions_played=0)]}, open(sp, "w")); n_done = match.sprt_resume_load(sp, 0)[3]
check("state file: a copy on a range that a live run has just started gets the overlap warning; the next shard and a finished record do not", "OVERLAP WARNING" in n_same and "OVERLAP" not in n_next and "OVERLAP" not in n_done, (n_same[-80:], "OVERLAP" in n_next, "OVERLAP" in n_done))
# 5a5. rating ladder: the score of a match that ended with an error status is not a placement
import rating_ladder
class _FakeMatch:
    def __init__(s, rc): s.stdout, s.returncode = iter(["Openings: x\n", "Engine 1 score: 3.50/8 (43.8%) => -43.7 +/- 200.0 Elo\n"]), rc
    def wait(s): return s.returncode
real_popen, real_out, got = subprocess.Popen, sys.stdout, []
try:
    sys.stdout = types.SimpleNamespace(write=lambda t: None, flush=lambda: None)
    for rc in (1, 0):
        subprocess.Popen = lambda *a, rc=rc, **k: _FakeMatch(rc); got.append(rating_ladder.play("anchor.py", "cengine.py", 8, "1+0", 1, 1))
finally:
    subprocess.Popen, sys.stdout = real_popen, real_out
check("rating ladder: a match that ended with status 1 gives no result; status 0 gives its score", got[0] is None and got[1] and got[1]["games"] == 8, got)
# 5a6. a pinned Stockfish binary that is missing is an error, not a silent switch to another Stockfish
import stockfish_engine
_pin, stockfish_engine.SF_BINARY = stockfish_engine.SF_BINARY, "/nowhere/no-such-stockfish"
try: got = ("returned", stockfish_engine._find_sf())
except RuntimeError as ex: got = ("raised", str(ex))
finally: stockfish_engine.SF_BINARY = _pin
check("stockfish wrapper: a pinned SF_BINARY that does not exist raises", got[0] == "raised" and "no-such-stockfish" in got[1], got)
# 5a7. the Stockfish wrapper turns a UCI mate count (moves) into the project's plies-to-mate score
_sf = object.__new__(stockfish_engine.Engine); got = []
for line, wtm in (("info depth 9 score mate 5 nodes 1 pv e2e4", True), ("info depth 9 score mate -5 nodes 1 pv e2e4", True), ("info depth 9 score mate 1 nodes 1 pv e2e4", False), ("info depth 9 score cp 33 nodes 1 pv e2e4", True)):
    _sf._parse_info(line, wtm); got.append(_sf.last_score)
_M = stockfish_engine.Engine.MATE_SCORE
check("stockfish wrapper: mate 5 is 9 plies, mate -5 is 10 plies, mate 1 for Black is 1 ply, cp is unchanged", got == [_M - 9, -(_M - 10), -(_M - 1), 33], [x if abs(x) < 1000 else (x // abs(x)) * (_M - abs(x)) for x in got])
# 5a8. the SPRT budget forecast uses the run's own error rates, not the defaults
_cfg = {"elo0": 0.0, "elo1": 4.0, "model": "normalized", "alpha": 0.05, "beta": 0.05}
_b1, _b2 = match._sprt_budget_line(_cfg, 5000), match._sprt_budget_line(dict(_cfg, alpha=0.001, beta=0.001), 5000)
check("SPRT budget line: stricter --sprt-alpha and --sprt-beta give another forecast", _b1 and _b2 and _b1 != _b2, (_b1[-120:], _b2[-120:]))
# 5b. state file: a save that fails must not make the next good save drop pairs
with tempfile.TemporaryDirectory() as d:
    sp, rr, z = f"{d}/s.json", [{"run_id": match.RUN_ID}], [0] * 5
    match.sprt_resume_save(sp, z, 0, None, rr, base=z); match.sprt_resume_save(sp, [0, 0, 10, 0, 0], 10, None, rr, base=z)
    real = os.replace; os.replace = lambda *a: (_ for _ in ()).throw(OSError(28, "No space left"))
    try: match.sprt_resume_save(sp, [0, 0, 30, 0, 0], 30, None, rr, base=z)
    except OSError: pass
    os.replace = real; match.sprt_resume_save(sp, [0, 0, 31, 0, 0], 31, None, rr, base=z)
    check("state file: one failed write does not drop pairs from the next good one", json.load(open(sp))["penta"] == [0, 0, 31, 0, 0], json.load(open(sp))["penta"])
    # ... and a file that was restored to an older version during the run holds none of this run's pairs
    import shutil; base = [2, 2, 100, 2, 2]; sp = f"{d}/t.json"
    match.sprt_resume_save(sp, base, 0, None, [{"run_id": "older"}]); shutil.copy(sp, sp + ".old")
    match.sprt_resume_save(sp, base, 0, None, rr, base=base); match.sprt_resume_save(sp, [12, 12, 200, 12, 12], 200, None, rr, base=base)
    shutil.copy(sp + ".old", sp); match.sprt_resume_save(sp, [12, 12, 201, 12, 12], 201, None, rr, base=base)
    check("state file: a restored older file gets all pairs of this run again", json.load(open(sp))["penta"] == [12, 12, 201, 12, 12], json.load(open(sp))["penta"])
    # ... and a restored version that already holds an OLDER record of this run (saved at 100, now at 300, file back to 100)
    sp3 = f"{d}/s3.json"; other = [5, 5, 50, 5, 5]; json.dump({"penta": other, "next_offset": 65, "runs": [{"run_id": "other"}]}, open(sp3, "w"))
    match._STATE_OWN.pop(sp3, None); match.sprt_resume_save(sp3, [5, 5, 150, 5, 5], 165, None, rr, base=other); old_file = open(sp3).read()
    match.sprt_resume_save(sp3, [5, 5, 350, 5, 5], 365, None, rr, base=other); open(sp3, "w").write(old_file)
    match.sprt_resume_save(sp3, [5, 5, 360, 5, 5], 375, None, rr, base=other)
    check("state file: a restored version with an older record of this run loses no pairs", json.load(open(sp3))["penta"] == [5, 5, 360, 5, 5], json.load(open(sp3))["penta"])
# 6. the promote rule at the cap: speaks on a finished default screen only
def cap(llr, pairs=5000, stopped=False, tc=None, decided=None, **c):
    cfg = dict({"elo0": 0.0, "elo1": 4.0, "alpha": 0.05, "beta": 0.05, "model": "normalized"}, **c)
    r = match.cap_rule_line({"cfg": cfg, "llr": llr, "decided": decided, "tc_base": tc}, pairs, stopped)
    return r and ("EXTEND" if "EXTEND" in r else "PROMOTE" if "PROMOTE" in r else "NULL" if "NULL" in r else r)
got = [cap(1.3), cap(1.29), cap(-0.5), cap(1.5, pairs=4990), cap(1.5, tc=10), cap(2.0), cap(0.0), cap(2.2), cap(-2.2)]
check("cap rule: promote at LLR 1.30, NULL below, extend once near a bound, 10+0.1 is a screen", got == ["PROMOTE", "NULL", "NULL", "PROMOTE", "PROMOTE", "PROMOTE", "NULL", "EXTEND", "EXTEND"], got)
got = [cap(1.5, pairs=3000), cap(1.5, pairs=7000), cap(1.5, stopped=True), cap(1.5, tc=50), cap(2.95, decided="H1"), cap(1.5, elo1=5.0), cap(None), match.cap_rule_line(None, 5000), match.cap_rule_line({"cfg": {"elo0": 0.0, "elo1": 4.0, "alpha": 0.05, "beta": 0.05, "model": "normalized"}, "llr": 1.5}, 5000)]
check("cap rule: silent below or past the cap, when stopped, at 50+0.5, when decided, off the default bounds, for uci_match", got == [None] * 9, got)
# 7. end to end: White mates in one, so colour-swapped pairs must all be WL
STUB = '''import chess
class Engine:
    MATE_SCORE = 1000000; nodes_searched = 1; last_score = 0; last_depth = 1; last_pv = ""; node_limit = None
    def get_best_move(self, b, depth):
        for m in b.legal_moves:
            b.push(m); x = b.is_checkmate(); b.pop()
            if x: return m
        return next(iter(b.legal_moves))
    def get_best_move_timed(self, b, t, d=1): return self.get_best_move(b, d)
'''
with tempfile.TemporaryDirectory() as d:
    for n in ("stub_a.py", "stub_b.py"): open(f"{d}/{n}", "w").write(STUB)
    open(f"{d}/o.epd", "w").write("6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1\n7k/6pp/8/8/8/8/6PP/4R1K1 w - - 0 1\n")
    def play(prior, state):
        json.dump({"penta": prior, "next_offset": 0, "runs": []}, open(state, "w"))
        r = subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), f"{d}/stub_a.py", f"{d}/stub_b.py", "2", "0", "--fixed-depth", "1", "--workers", "1", "--fen-file", f"{d}/o.epd", "--sprt", "--sprt-min-pairs", "1", "--sprt-resume", state], capture_output=True, text=True, timeout=120, cwd=d)   # its log and PGN land in d
        return json.load(open(state)), r.stdout[-2500:] + r.stderr[-300:]
    st, tail = play([0] * 5, f"{d}/s1.json")
    check("end to end: both colour-swapped pairs are one win each", st["penta"] == [0, 0, 2, 0, 0], (st["penta"], tail))
    st, tail = play([100, 1000, 2000, 1400, 400], f"{d}/s2.json")
    check("end to end: the LLR pools the resumed pairs (H1 at once)", st["decision"] == "H1" and st["llr"] > 2.9, (st["decision"], st["llr"]))
    st, tail = play([283, 1155, 2020, 1225, 315], f"{d}/s3.json")     # 4,998 + 2 pairs, LLR about +1.6
    check("end to end: an undecided screen at 5,000 pairs prints PROMOTE", st["decision"] is None and "CAP RULE" in tail and "PROMOTE" in tail, (st["decision"], st["llr"], tail[-200:]))
    # 8. an engine that cannot load: with more jobs queued than the pipe holds the run must still exit
    open(f"{d}/dead.py", "w").write("raise RuntimeError('planted: stale .so')\n")
    open(f"{d}/big.epd", "w").write("".join(f"6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 {i}\n" for i in range(1, 3001)))
    try:
        r = subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), f"{d}/dead.py", f"{d}/stub_b.py", "3000", "0", "--fixed-depth", "1", "--workers", "2", "--fen-file", f"{d}/big.epd"], capture_output=True, text=True, timeout=90, cwd=d)
        rc, said = r.returncode, "ENGINE LOAD/RUN ERROR" in r.stdout
    except subprocess.TimeoutExpired:
        rc, said = "still running after 90 s", None
    check("engine load error with 6,000 games queued: says so and exits", said is True, (rc, said))
    check("  ... with exit status 1", rc == 1, rc)
    # the reader of stdout goes away mid-run (| head): the log still gets its summary, the state file is saved, the process ends
    import glob, signal
    os.makedirs(f"{d}/pipe")                                             # its own folder: the log of this run only
    pr = subprocess.Popen([sys.executable, "-B", "-u", os.path.join(clone, "match.py"), f"{d}/stub_a.py", f"{d}/stub_b.py", "3000", "0", "--fixed-depth", "1", "--workers", "2", "--fen-file", f"{d}/big.epd", "--sprt-resume", f"{d}/pipe.json"],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=f"{d}/pipe", start_new_session=True)
    for line in pr.stdout:
        if "/6000] " in line: break                                     # the first game line ("[   1/6000] ..."), never the banner
    pr.stdout.close()
    try:
        rc = pr.wait(timeout=60)
    except subprocess.TimeoutExpired:
        rc = "still running after 60 s"; os.killpg(pr.pid, signal.SIGKILL); pr.wait()
    logs = [open(f).read() for f in glob.glob(f"{d}/pipe/*.txt")]
    check("stdout closed mid-run: the process ends", rc == 1, rc)
    check("  ... the log file has its summary", any("BATTLE SUMMARY" in t for t in logs), len(logs))
    check("  ... and the state file holds this run's record", os.path.exists(f"{d}/pipe.json") and "positions_played" in json.load(open(f"{d}/pipe.json"))["runs"][-1], os.path.exists(f"{d}/pipe.json"))   # the periodic save writes it too: the two checks above carry the proof
    seen_fens = []                           # --seed none = the file's order (it was a new random order in every run)
    for i in (1, 2):
        os.makedirs(f"{d}/seed{i}")
        subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), f"{d}/stub_a.py", f"{d}/stub_b.py", "1", "0", "--fixed-depth", "1", "--workers", "1", "--fen-file", f"{d}/big.epd", "--seed", "none"], stdout=open(f"{d}/seed{i}/run.log", "w"), stderr=subprocess.STDOUT, text=True, timeout=60, cwd=f"{d}/seed{i}")
        seen_fens += re.findall(r'\[FEN "([^"]+)"\]', "".join(open(f).read() for f in glob.glob(f"{d}/seed{i}/*.pgn")))
    check("--seed none plays the openings in file order", len(seen_fens) == 4 and set(seen_fens) == {"6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1"}, seen_fens)
    r = subprocess.run([sys.executable, "-B", os.path.join(clone, "scripts", "pool_penta.py"), f"{d}/seed1/run.log", f"{d}/seed2/run.log"], capture_output=True, text=True, timeout=60, cwd=d)   # both runs played [0, 1): the overlap refusal shows that the span was read
    check("  ... and scripts/pool_penta.py reads the opening span of such a log", "opening ranges overlap" in r.stderr and "no opening span" not in r.stderr, r.stderr[-200:])
    r = subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), f"{d}/stub_a.py", f"{d}/stub_b.py", "1", "0", "--fixed-depth", "1", "--workers", "1", "--fen-file", f"{d}/o.epd", "--book1", f"{d}/no_such_book.bin"], capture_output=True, text=True, timeout=60, cwd=d)
    check("a --book1 file that does not exist stops the run with status 2", r.returncode == 2 and "book file not found" in r.stdout, (r.returncode, r.stdout[-200:]))
    for e0, e1 in (("4", "0"), ("4", "4")):   # swapped or equal hypotheses: an inverted verdict, or none for ever
        r = subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), f"{d}/stub_a.py", f"{d}/stub_b.py", "1", "0", "--fixed-depth", "1", "--workers", "1", "--fen-file", f"{d}/o.epd", "--sprt", "--sprt-elo0", e0, "--sprt-elo1", e1], capture_output=True, text=True, timeout=60, cwd=d)
        check(f"--sprt-elo0 {e0} --sprt-elo1 {e1} is refused with status 2", r.returncode == 2 and "must be below" in r.stdout, (r.returncode, r.stdout[-200:]))
    r = subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), f"{d}/stub_a.py", f"{d}/stub_b.py", "1", "0", "--fixed-depth", "1", "--workers", "1", "--start-pos", "maybe"], capture_output=True, text=True, timeout=60, cwd=d)
    check("--start-pos with a word that is neither True nor False is refused with status 2", r.returncode == 2 and "--start-pos takes" in r.stdout, (r.returncode, r.stdout[-200:]))
    os.makedirs(f"{d}/sp"); r = subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), f"{d}/stub_a.py", f"{d}/stub_b.py", "1", "0", "--fixed-depth", "1", "--workers", "1", "--start-pos", "True"], capture_output=True, text=True, timeout=60, cwd=f"{d}/sp")
    sps = glob.glob(f"{d}/sp/*_startpos.json"); rec = (json.load(open(sps[0]))["runs"] or [{}])[-1] if sps else {}
    check("--start-pos: the state file has its own name and the run record names the start position, not the openings file", len(sps) == 1 and rec.get("fen_file") == "standard start position", (r.returncode, os.listdir(f"{d}/sp"), rec.get("fen_file")))
    try: r = subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), f"{d}/stub_a.py", f"{d}/stub_b.py", "1", "0", "--mode", "nodes", "--workers", "1", "--fen-file", f"{d}/o.epd"], capture_output=True, text=True, timeout=120, cwd=d); got = (r.returncode, r.stdout[-200:])
    except subprocess.TimeoutExpired: got = ("timeout", "")
    check("--mode nodes without --nodes is refused with status 2", got[0] == 2 and "needs --nodes" in got[1], got)
    os.makedirs(f"{d}/fn"); r = subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), f"{d}/stub_a.py", f"{d}/stub_b.py", "1", "0", "--mode", "nodes", "--force-nodes-1", "500", "--force-nodes-2", "500", "--workers", "1", "--fen-file", f"{d}/o.epd"], capture_output=True, text=True, timeout=120, cwd=f"{d}/fn")
    check("  ... but with both --force-nodes it plays, as before (no calibration is needed)", r.returncode == 0 and "Ptnml:" in r.stdout, (r.returncode, r.stdout[-300:]))
    prog = ("import sys, os, signal, time, multiprocessing as mp\nsys.path.insert(0, sys.argv[1]); os.chdir(sys.argv[2])\nimport match\n"
            "if __name__ == '__main__':\n    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n    ep = match.EngineProcess(mp.get_context('spawn'), os.path.join(sys.argv[2], 'stub_a.py')); ep._spawn(); p = ep.proc\n"
            "    t = time.time(); ep.kill(); print('alive=%s secs=%.1f' % (p.is_alive(), time.time() - t))\n    if p.is_alive(): os.kill(p.pid, signal.SIGKILL); p.join(5)\n")
    open(f"{d}/sigterm.py", "w").write(prog); r = subprocess.run([sys.executable, "-B", f"{d}/sigterm.py", clone, d], capture_output=True, text=True, timeout=120)
    check("an engine process started while SIGTERM is ignored (the closing calibration) can still be ended by kill()", "alive=False" in r.stdout, (r.stdout[-80:], r.stderr[-200:]))
    open(f"{d}/killed.py", "w").write("import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n")
    for w in ("1", "2"):                     # the child dies before it answers "ready": end-of-file on the pipe, no message
        r = subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), f"{d}/killed.py", f"{d}/stub_b.py", "2", "0", "--fixed-depth", "1", "--workers", w, "--fen-file", f"{d}/o.epd"], capture_output=True, text=True, timeout=90, cwd=d)
        check(f"an engine process that dies while loading is named in the error ({w} workers)", "killed: process died while loading" in r.stdout + r.stderr and r.returncode == 1 and "IndexError" not in r.stdout + r.stderr, (r.returncode, (r.stdout + r.stderr)[-300:]))
    for eng, want in (("dead.py", 1), ("stub_a.py", 0)):   # --dry-run is the preflight: a load failure must show in its status
        r = subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), f"{d}/{eng}", f"{d}/stub_b.py", "1", "0", "--fixed-depth", "1", "--workers", "1", "--fen-file", f"{d}/o.epd", "--dry-run"], capture_output=True, text=True, timeout=90, cwd=d)
        check(f"--dry-run exits with status {want} when engine 1 is {eng}", r.returncode == want and ("ENGINE FAILED TO LOAD" in r.stdout) == bool(want), (r.returncode, r.stdout[-300:]))
    open(f"{d}/empty.epd", "w").write("# no position here\nnot a fen\n")
    for book in ("no_such_file.epd", "empty.epd"):   # was: a silent match from the start position, status 0
        r = subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), f"{d}/stub_a.py", f"{d}/stub_b.py", "1", "0", "--fixed-depth", "1", "--workers", "1", "--fen-file", f"{d}/{book}"], capture_output=True, text=True, timeout=60, cwd=d)
        check(f"an openings file with no usable position ({book}) stops the run with status 2", r.returncode == 2 and "no usable position" in r.stdout and "Loaded" not in r.stdout, (r.returncode, r.stdout[-300:]))
    r = subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), "--nosuchflag"], capture_output=True, text=True, timeout=60, cwd=d)
    check("an unknown option exits with status 2", r.returncode == 2 and "unknown option" in r.stdout, (r.returncode, r.stdout[-200:]))
    r = subprocess.run([sys.executable, "-B", os.path.join(clone, "match.py"), f"{d}/stub_a.py", f"{d}/stub_b.py", "1", "0", "--fixed-depth", "1", "--workers", "1", "--fen-file", f"{d}/o.epd"], capture_output=True, text=True, timeout=60, cwd=d)
    check("a finished run exits with status 0", r.returncode == 0, (r.returncode, r.stdout[-300:]))
print("== OK ==" if not bad else f"== {len(bad)} FAILED =="); sys.exit(1 if bad else 0)
