"""python3 testing/check_odds.py <repo> -- odds.py's process handling with stub engines:
every run below must end by itself. No real engine, no search."""
import os, signal, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
clone = os.path.abspath(sys.argv[1])
STUB = '''
import os, time
class Engine:
    MATE_SCORE = 1000000; MATE_THRESHOLD = 999000
    nodes_searched = 1; last_score = 0; last_depth = 1; last_pv = ""
    def get_best_move(self, b, d): return self.get_best_move_timed(b, 0)
    def get_best_move_timed(self, b, t, md=0):
        time.sleep(PAUSE); return next(iter(b.legal_moves))
'''
def run(name, engines, args, sigint_at=None, limit=60):
    """(exit status or None when it had to be killed, output) of one odds.py run in its own folder"""
    with tempfile.TemporaryDirectory() as d:
        for n, src in engines.items(): open(f"{d}/{n}", "w").write(src)
        log = open(f"{d}/out.txt", "w+")
        p = subprocess.Popen([sys.executable, "-B", "-u", os.path.join(clone, "odds.py"), "--odds-given-by", "none", "--tc-seconds", "60", "--tc-inc", "1", *args],   # a case may override the defaults
                             stdout=log, stderr=subprocess.STDOUT, cwd=d, start_new_session=True)
        def text(): log.flush(); return open(f"{d}/out.txt", errors="replace").read()
        end = time.time() + limit
        if sigint_at:                         # state, not time: wait until the run printed this
            while sigint_at not in text() and p.poll() is None and time.time() < end: time.sleep(0.1)
            p.send_signal(signal.SIGINT)
        try: rc = p.wait(max(1, end - time.time()))
        except subprocess.TimeoutExpired: rc = None; os.killpg(p.pid, signal.SIGKILL); p.wait()
        return name, rc, text()
two = lambda a, b, w, n: ["--engine1", a, "--engine2", b, "--workers", str(w), "--num-games", str(n)]
slow, fast = "PAUSE = 0.2" + STUB, "PAUSE = 0.0" + STUB
DEAD = "raise RuntimeError('planted: stale .so')"
KILLED = "PAUSE = 0.05" + STUB + """
_go = Engine.get_best_move_timed
def die(self, b, t, md=0):
    if b.ply() > 6 and not os.path.exists("died.flag"):
        open("died.flag", "w").close(); os.kill(os.getpid(), 9)
    return _go(self, b, t, md)
Engine.get_best_move_timed = die
"""
NEWGAME = fast + """
    def new_game(self):
        self.n = getattr(self, "n", 0) + 1
        if self.n > 1: raise RuntimeError("planted: new_game")
"""
CASES = [
    (("a missing engine file exits 2", {}, two("no_such_engine.py", "stockfish_engine.py", 1, 1)), lambda rc, o: rc == 2 and "engine file not found" in o),
    (("a mistyped odds square exits 2", {"f.py": fast}, two("f.py", "f.py", 1, 1) + ["--odds-given-by", "engine_1", "--odds-squares", "d1,h9"]), lambda rc, o: rc == 2 and "names no piece of the giver" in o),
    (("an odds square with no piece of the giver exits 2", {"f.py": fast}, two("f.py", "f.py", 1, 1) + ["--odds-given-by", "engine_2", "--odds-squares", "e4"]), lambda rc, o: rc == 2 and "names no piece of the giver" in o),
    (("two Pygin builds in one process are refused, status 2", {}, two(f"{clone}/cengine.py", f"{clone}/NNUE/shims/engine_ttcutbonus.py", 1, 1)), lambda rc, o: rc == 2 and "both engines are Pygin builds" in o),
    (("an engine that cannot load, 2 workers: exits 1", {"d.py": DEAD, "f.py": fast}, two("d.py", "f.py", 2, 4)), lambda rc, o: rc == 1 and "a worker process died" in o and "planted" in o),
    (("a worker killed in mid-game: summary, exits 1", {"k.py": KILLED}, two("k.py", "k.py", 2, 6)), lambda rc, o: rc == 1 and "a worker process died" in o and "SUMMARY" in o),
    (("Ctrl-C with 1 worker ends the run, status 130", {"s.py": slow}, two("s.py", "s.py", 1, 50), "Loading engines"), lambda rc, o: rc == 130 and "SUMMARY" in o),
    (("Ctrl-C with 1 worker after the first game: the same", {"s.py": slow}, two("s.py", "s.py", 1, 50), "[   1/50]"), lambda rc, o: rc == 130 and "SUMMARY" in o),
    (("Ctrl-C with 2 workers after the first game: the same", {"s.py": slow}, two("s.py", "s.py", 2, 50), "/50]"), lambda rc, o: rc == 130 and "SUMMARY" in o),
    (("Ctrl-C with 2 workers ends the run, status 130", {"s.py": slow}, two("s.py", "s.py", 2, 50), "Spawning"), lambda rc, o: rc == 130 and "SUMMARY" in o),
    (("an engine that raises between two games: summary of the games so far, exits 1", {"n.py": NEWGAME}, two("n.py", "n.py", 1, 6)), lambda rc, o: rc == 1 and "planted" in o and "SUMMARY" in o and "Games scored: 1 " in o),
    (("a finished run exits 0", {"f.py": fast}, two("f.py", "f.py", 2, 2)), lambda rc, o: rc == 0 and "Games scored: 2 " in o),
]
bad = 0
with ThreadPoolExecutor(5) as ex:
    for (name, rc, o), ok in ex.map(lambda c: (run(*c[0]), c[1]), CASES):
        good = ok(rc, o); bad += not good
        print(("PASS  " if good else "FAIL  ") + name + ("" if good else f"  (status {rc}; {o[-400:]!r})"), flush=True)
print("== OK ==" if not bad else f"== {bad} FAILED =="); sys.exit(1 if bad else 0)
