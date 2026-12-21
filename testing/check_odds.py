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
        p = subprocess.Popen([sys.executable, "-B", "-u", os.path.join(clone, "odds.py"), *args, "--odds-given-by", "none", "--tc-seconds", "60", "--tc-inc", "1"],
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
CASES = [
    (("Ctrl-C with 1 worker ends the run, status 130", {"s.py": slow}, two("s.py", "s.py", 1, 50), "Loading engines"), lambda rc, o: rc == 130 and "SUMMARY" in o),
    (("Ctrl-C with 1 worker after the first game: the same", {"s.py": slow}, two("s.py", "s.py", 1, 50), "[   1/50]"), lambda rc, o: rc == 130 and "SUMMARY" in o),
    (("Ctrl-C with 2 workers after the first game: the same", {"s.py": slow}, two("s.py", "s.py", 2, 50), "/50]"), lambda rc, o: rc == 130 and "SUMMARY" in o),
    (("Ctrl-C with 2 workers ends the run, status 130", {"s.py": slow}, two("s.py", "s.py", 2, 50), "Spawning"), lambda rc, o: rc == 130 and "SUMMARY" in o),
    (("a finished run exits 0", {"f.py": fast}, two("f.py", "f.py", 2, 2)), lambda rc, o: rc == 0 and "Games scored: 2 " in o),
]
bad = 0
with ThreadPoolExecutor(3) as ex:
    for (name, rc, o), ok in ex.map(lambda c: (run(*c[0]), c[1]), CASES):
        good = ok(rc, o); bad += not good
        print(("PASS  " if good else "FAIL  ") + name + ("" if good else f"  (status {rc}; {o[-400:]!r})"), flush=True)
print("== OK ==" if not bad else f"== {bad} FAILED =="); sys.exit(1 if bad else 0)
