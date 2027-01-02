#!/usr/bin/env python3
"""scripts/box_queue.py -- keep a rented A/B box busy until a deadline.

    python3 scripts/box_queue.py --until "2026-12-11 14:00"

The deadline is Europe/Zurich wall time. Run it inside tmux, from the repo
root, on a box that already passed ./setup.sh. Python 3.9+ (zoneinfo).

What it does, in a loop:
  1. git fetch origin + git reset --hard origin/main (never a bare pull: it
     aborts on untracked files). New jobs pushed to main while the box runs
     are picked up before the next job.
  2. Rebuilds with ./setup.sh --no-old-engines when a commit since the last
     build touched anything but campaign files, docs and shims, then checks
     the bench signature against the `bench:` line of the queue file. A
     failed build or a wrong bench runs nothing (a wrong build makes every
     game garbage) and retries every 10 min, so a fixing push recovers it.
  3. Starts the first job in NNUE/campaigns/box_queue.txt that is not yet
     finished (OK or FAILED in <results>/done.txt) and fits the time left.
     `name@9h: args` declares a job that needs 9 h; it waits (not consumed)
     while less than 9 h 15 min is left, and a shorter job behind it runs.
  4. At the deadline it sends match.py SIGTERM (match.py writes its summary,
     as on Ctrl-C) and, 5 min later, SIGKILL to the job's process group.
  5. When the job ends, records the outcome in done.txt, then moves the
     sprt_*.json files, game log and PGN it wrote into <results>/<job>/ (its
     console log is <results>/<job>.log). Statuses:
       OK           finished (full count or an SPRT bound)       consumed
       FAILED(...)  non-zero exit, or an ERROR line at startup   consumed
                    (a shim fixed later needs a NEW name to run again)
       KILLED(...)  killed by an outside signal (OOM, kill)      rerun later
                    (the third kill of the same job counts as FAILED)
       DEADLINE     cut at the deadline                          rerun later
       INTERRUPTED  Ctrl-C                                       rerun later
     A rerun starts from zero: the partial state file was moved out, and a
     file named by --sprt-resume is put back as it was at the first start.
  6. --sprt-resume FILE works on a copy, <results>/state/FILE, which every
     later job with the same FILE goes on with. Commit that copy at the end.
It stops when the deadline is less than --min-start away, when a job is cut
by the deadline, or on Ctrl-C (which reaches match.py once, through the
inner terminal; match.py writes its summary and the queue stops).

Any unexpected error in the loop is printed and retried after 2 min; only
Ctrl-C ends the runner early. An idle box costs money.

The match runs under `script` so it keeps a TTY (match.py's ETA bar needs
one; `tee` kills it) and the log still gets every line.

A rented box cannot push: copy <results> back and commit the state files
locally the turn a run ends.
"""

import argparse
import datetime
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import traceback
import zlib
from zoneinfo import ZoneInfo

ZURICH = ZoneInfo("Europe/Zurich")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUEUE = os.path.join(REPO, "NNUE", "campaigns", "box_queue.txt")
BUILD_LIMIT = 3600                   # seconds for setup.sh, then it is killed
FINISHED = ("OK", "FAILED")          # done.txt statuses that consume a job
# a commit touching only these never needs a rebuild
NO_BUILD = (r"^NNUE/campaigns/", r"^NNUE/shims/", r"^docs/", r"\.md$",
            r"^scripts/box_queue\.py$")


def now():
    return datetime.datetime.now(ZURICH)


def secs_until(deadline):
    # timestamps, not aware-datetime subtraction: two datetimes sharing one
    # ZoneInfo subtract as wall clock and lose an hour across a DST change
    return deadline.timestamp() - time.time()


def say(msg):
    print(f"### [{now():%d.%m %H:%M:%S %Z}] {msg}", flush=True)


def run(cmd, **kw):
    return subprocess.run(cmd, cwd=REPO, text=True, **kw)


def head():
    return run(["git", "rev-parse", "HEAD"], capture_output=True,
               check=True).stdout.strip()


def sync():
    """fetch + hard reset; returns the new HEAD sha."""
    # a time limit: a connection that stalls without closing kept the runner
    # here for good, past the deadline, with the box idle
    try:
        r = run(["git", "fetch", "-q", "origin"], capture_output=True,
                timeout=300, stdin=subprocess.DEVNULL,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except subprocess.TimeoutExpired:
        say("git fetch hung for 5 min, staying on the current checkout")
        return head()
    if r.returncode != 0:
        say(f"git fetch failed, staying on the current checkout: {r.stderr.strip()}")
    else:
        run(["git", "reset", "-q", "--hard", "origin/main"], check=True)
    return head()


def needs_build(old, new):
    if old is None:
        return True
    r = run(["git", "diff", "--name-only", old, new], capture_output=True)
    if r.returncode != 0:
        return True
    files = [f for f in r.stdout.split() if f]
    return any(not any(re.search(p, f) for p in NO_BUILD) for f in files)


def read_queue(path):
    """-> (expected bench or None, [(name, min_hours, args)]). A line that
    does not parse is reported and skipped; it must not block the queue."""
    bench, jobs = None, []
    with open(path) as f:
        for n, raw in enumerate(f, 1):
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            try:
                name, _, rest = line.partition(":")
                name, rest = name.strip(), rest.strip()
                if name == "bench":
                    bench = int(rest.replace(",", ""))
                elif name and rest:
                    need = 0.0
                    if "@" in name:
                        name, _, h = name.partition("@")
                        need = float(h.lower().rstrip("h"))
                    if name.split() != [name]:
                        # done.txt is split on spaces: such a job never
                        # counted as done and ran again until the deadline
                        raise ValueError("a job name must be one word")
                    shlex.split(rest)            # unbalanced quotes raise here
                    jobs.append((name, need, rest))
                else:
                    raise ValueError("expected `name: args`")
            except ValueError as ex:
                say(f"queue line {n} skipped ({ex}): {line}")
                if name == "bench":
                    bench = -1     # matches no build: a mistyped bench line
                                   # must not turn the check off
    return bench, jobs


def bench_nodes():
    r = run([sys.executable, "cuci.py"], input="bench\nquit\n",
            capture_output=True, timeout=600)
    m = re.search(r"^(\d+) nodes", r.stdout, re.M)
    return int(m.group(1)) if m else None


def build():
    say("rebuilding (./setup.sh --no-old-engines)")
    # its own process group: a kill of the shell alone leaves its children (a
    # compiler, the selftest) running beside the next timed match. In its own
    # group it no longer gets the hangup of a closed terminal, so the signals
    # that end the runner go through the same cleanup.
    old = {}
    for s in (signal.SIGHUP, signal.SIGTERM):
        if signal.getsignal(s) != signal.SIG_IGN:       # nohup stays nohup
            old[s] = signal.signal(s, lambda n, _: sys.exit(128 + n))
    try:
        return _build()
    finally:
        for s, h in old.items():
            signal.signal(s, h)


def _build():
    p = subprocess.Popen(["./setup.sh", "--no-old-engines"], cwd=REPO,
                         text=True, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         start_new_session=True)
    try:
        text = p.communicate(timeout=BUILD_LIMIT)[0]   # it downloads
    except BaseException as ex:             # Ctrl-C does not reach the group
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.wait()
        if not isinstance(ex, subprocess.TimeoutExpired):
            raise
        say(f"setup.sh hung for {BUILD_LIMIT / 60:.0f} min")
        return False
    if p.returncode != 0:
        tail = "\n".join(text.strip().splitlines()[-15:])
        say(f"setup.sh exited {p.returncode}; last lines:\n{tail}")
        return False
    return True


def cores():
    """CPUs this box really gives us: a container's cgroup quota can be far
    below os.cpu_count()."""
    n = os.cpu_count() or 2
    try:
        q, p = open("/sys/fs/cgroup/cpu.max").read().split()[:2]
        if q != "max":
            n = min(n, max(1, int(int(q) / int(p))))
    except (OSError, ValueError):
        pass
    return n


def expand(args):
    return re.sub(r"\bHALF\b", str(max(1, cores() // 2)), args)


def load_done(results):
    """names whose job FINISHED (OK or FAILED). DEADLINE / INTERRUPTED /
    TERMINATED are partial runs and stay in the queue."""
    p = os.path.join(results, "done.txt")
    out = set()
    if os.path.isfile(p):
        with open(p) as f:
            for ln in f:
                parts = ln.split()
                if len(parts) >= 2 and parts[1].startswith(FINISHED):
                    out.add(parts[0])
    return out


def mark_done(results, name, status):
    with open(os.path.join(results, "done.txt"), "a") as f:
        f.write(f"{name} {status} {now():%d.%m.%Y %H:%M %Z}\n")


def resume_files(args):
    """The --sprt-resume paths named in a list of job argument strings."""
    return {os.path.normpath(x[x.index("--sprt-resume") + 1])
            for x in map(shlex.split, args) if "--sprt-resume" in x[:-1]}


def collect(results, name, t_start, args="", keep=()):
    """Move the state files this job wrote out of the tree (a later job with
    the same arms must start fresh, and reset --hard must not see them).
    `args`: the match arguments the files can come from. A game against an
    anchor that they do not name is somebody else's, and stays. So does a
    file in `keep`, which a later job resumes.
    Never raises: a finished job must still be recorded."""
    anchors = set(re.findall(r"(anchor_\w+)\.py", args))
    dest = os.path.join(results, name)
    moved = []
    try:
        os.makedirs(dest, exist_ok=True)
        names = os.listdir(REPO)
    except OSError as ex:
        say(f"collect: cannot list or create dirs: {ex}")
        return moved
    for fn in names:
        try:
            if "_vs_anchor_" in fn and not any(f"_vs_{x}_" in fn
                                               for x in anchors):
                continue                    # a ladder run by hand, not ours
            state = fn.startswith("sprt_") and fn.endswith(".json")
            # match.py's game log and PGN: <arm1>_vs_<arm2>_<date>_<time>_<pid>
            games = re.search(r"_vs_.+_\d{4}-\d\d-\d\d_[\d-]+_\d+\.(txt|pgn)$",
                              fn) is not None
            if not (state or games) or fn in keep:
                continue
            if os.path.getmtime(os.path.join(REPO, fn)) < t_start - 5:
                continue
            shutil.move(os.path.join(REPO, fn), os.path.join(dest, fn))
            moved.append(fn)
        except OSError as ex:
            say(f"collect: skipped {fn}: {ex}")
    return moved


def log_says(log):
    """(interrupted, error) from the job's console log. match.py prints its
    interrupt banner even when a second ^C turns its exit code into 1.
    Versions before 21.12.2026 exit 0 after an engine load/run error."""
    try:
        text = open(log, errors="replace").read()
    except OSError:
        return False, False
    interrupted = "[interrupted -- writing summary" in text
    # match.py's `ERROR:` exits all happen at startup, before any game; a
    # later line with that word must not fail a finished 10k run
    head_ = "\n".join(text.splitlines()[:150])
    error = ("ENGINE LOAD/RUN ERROR" in text
             or re.search(r"^\s*ERROR:", head_, re.M) is not None)
    return interrupted, error


def _runs(path):
    """{run id: (its pairs in this state file, its process id)}; {} for a file
    that is missing or empty. A damaged one raises ValueError."""
    if not os.path.isfile(path) or not os.path.getsize(path):
        return {}
    with open(path, encoding="utf-8") as f:
        st = json.load(f)
    if not isinstance(st, dict):
        raise ValueError(f"{path} is not a state file")
    return {r.get("run_id") or json.dumps(r, sort_keys=True):
            (sum(r.get("own_penta") or [0]), r.get("pid"))
            for r in st.get("runs", [])}


def _ahead(a, b):
    """does `a` hold pairs that `b` does not?"""
    return any(n > b.get(k, (-1,))[0] for k, (n, _) in a.items())


def own_resume(results, argv):
    """Point --sprt-resume at a copy in <results>/state/. In the tree the file
    does not live: sync() resets a tracked one to what origin has, and
    collect() moves one in the repo root, so the next tranche started without
    the pairs of this one. With --push-state origin gets the new file, so the
    tree is right. A file in the tree that holds all runs of the copy and more
    replaces it. False = each has runs that the other lacks: do not run."""
    if "--sprt-resume" not in argv[:-1] or "--push-state" in argv:
        return True
    i = argv.index("--sprt-resume") + 1
    src = os.path.normpath(os.path.join(REPO, argv[i]))
    if not src.startswith(REPO + os.sep):
        return True                         # outside the tree nothing moves it
    dst = os.path.join(results, "state",
                       os.path.relpath(src, REPO).replace(os.sep, "__"))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    argv[i] = dst
    if os.path.isfile(src):
        try:
            tree, copy = _runs(src), _runs(dst)
        except ValueError as ex:
            say(f"damaged state file, {src} or {dst}: {ex}")
            return False
        if _ahead(tree, copy) and _ahead(copy, tree):
            say(f"{src} and its copy {dst} each have pairs that the other "
                "lacks: merge them by hand and queue the job under a new name")
            return False
        if not os.path.isfile(dst) or _ahead(tree, copy):
            shutil.copy2(src, dst + ".tmp")
            os.replace(dst + ".tmp", dst)
    return True


def restore_resume(results, name, argv):
    """Give every start of a job the same --sprt-resume file. match.py saves
    prior + partial pairs into that file, and collect() only moves files in
    the repo root, so a rerun (after KILLED, DEADLINE or Ctrl-C) played the
    same openings on top of its own partial pairs. The file of the first
    start is kept in <results>; a rerun moves what the cut run left to
    <file>.partial<ns> and puts the first one back. Not when another job has
    added its pairs since: they would go too. False = do not run."""
    if "--sprt-resume" not in argv[:-1]:
        return True
    st = os.path.join(REPO, argv[argv.index("--sprt-resume") + 1])
    orig = os.path.join(results,
                        f".{name}.{zlib.crc32(st.encode()):08x}.state0")
    try:
        if os.path.isfile(orig):            # a rerun
            # the cut run is the new record with the process id that run_job
            # left in the pid file; any other new one is another job's
            try:
                mine = open(os.path.join(results, f".{name}.pid")).read()
            except OSError:
                mine = ""
            first = _runs(orig)
            if any(str(pid) != mine.strip() for k, (_, pid) in _runs(st).items()
                   if k not in first):
                say(f"{name}: another job added pairs to {st} after this one "
                    "was cut. The file keeps both; queue the rest under a new "
                    "name with its own openings")
                return False
            if os.path.isfile(st):
                shutil.move(st, f"{st}.partial{time.time_ns()}")
            if os.path.getsize(orig):       # empty: there was no file then
                shutil.copy2(orig, st + ".tmp")
                os.replace(st + ".tmp", st)
            return True
        if _starts(results, name):
            say(f"{name} was started before with no copy of its "
                "--sprt-resume file (older runner, or the path changed): "
                "put the original file back and queue it under a new name")
            return False
        if os.path.isfile(st):
            shutil.copy2(st, orig + ".tmp")
        else:
            open(orig + ".tmp", "w").close()
        os.replace(orig + ".tmp", orig)
        return True
    except (OSError, ValueError) as ex:
        say(f"restore_resume: {ex}")
        return False


def run_job(a, name, args, sha, deadline, n_left):
    """Run one job; returns True if the queue must stop."""
    budget = secs_until(deadline) - 120
    argv = ["python3", "match.py"] + shlex.split(expand(args))
    if not (own_resume(a.results, argv)
            and restore_resume(a.results, name, argv)):
        # a rerun on top of its own partial pairs counts openings twice
        mark_done(a.results, name, "FAILED(resume-file)")
        say(f"SKIP {name}: its --sprt-resume file could not be prepared")
        return False
    # The deadline is enforced HERE, not with match.py --total-time (that
    # lifts the game count and would turn a fixed-budget 10k confirm into an
    # open-ended run) and not with coreutils `timeout` (it forwards SIGINT,
    # so one Ctrl-C reached match.py twice and could crash its summary).
    # The shell writes its pid and execs match.py, so the pid file names
    # match.py itself, which leads its own process group (script's child is
    # a session leader). At the deadline: SIGTERM to match.py (it writes its
    # summary, as on Ctrl-C), then after 5 min SIGKILL to the whole group so
    # no worker or engine outlives the job.
    pidf = os.path.join(a.results, f".{name}.pid")
    try:
        os.remove(pidf)
    except OSError:
        pass
    cmd = (f"echo $$ > {shlex.quote(pidf)}; exec "
           + " ".join(shlex.quote(x) for x in argv))
    log = os.path.join(a.results, f"{name}.log")
    say(f"START {name} ({n_left} more queued, budget {budget / 3600:.1f} h, "
        f"HEAD {sha[:7]})\n    {' '.join(shlex.quote(x) for x in argv)}")
    t0 = time.time()
    if sys.platform.startswith("linux") and shutil.which("script"):
        # util-linux: -q quiet, -e child exit code, -f flush per write.
        # script keeps a TTY (the ETA bar needs one) and puts the outer
        # terminal in raw mode, so Ctrl-C reaches match.py once, through the
        # inner terminal, and never this runner.
        p = subprocess.Popen(["script", "-qefc", cmd, log], cwd=REPO)
    else:
        lf = open(log, "w")
        p = subprocess.Popen(["sh", "-c", cmd], cwd=REPO, stdout=lf,
                             stderr=subprocess.STDOUT)
    termed_at = None
    while True:
        try:
            rc = p.wait(timeout=15)
            break
        except subprocess.TimeoutExpired:
            pass
        except KeyboardInterrupt:           # only without `script`
            continue                        # match.py got it too; keep waiting
        if termed_at is None and secs_until(deadline) < 120:
            termed_at = time.time()
            say(f"deadline: SIGTERM to {name}")
            _signal_job(pidf, signal.SIGTERM, group=False)
        elif termed_at is not None and time.time() - termed_at > 300:
            say(f"{name} ignored SIGTERM for 5 min: SIGKILL to its group")
            _signal_job(pidf, signal.SIGKILL, group=True)
            termed_at = float("inf")        # once
    mins = (time.time() - t0) / 60
    interrupted, error = log_says(log)
    if termed_at is not None:
        status = "DEADLINE"
    elif rc == 130 or (interrupted and rc != 0):
        status = "INTERRUPTED"
    elif (rc < 0 or rc >= 128) and not error \
            and _kills(a.results, name) < 2:
        # killed by a signal from outside (the OOM killer, a stray kill):
        # not consumed, rerun later -- but a job killed three times is
        # FAILED, or it would loop forever
        status = f"KILLED(rc={rc})"
    elif rc != 0 or error:
        status = f"FAILED(rc={rc}{',log-error' if error else ''})"
    else:
        status = "OK"
    try:
        mark_done(a.results, name, status)
    except OSError as ex:
        say(f"could not write done.txt: {ex}")
    moved = collect(a.results, name, t0, args)
    say(f"END {name}: {status} after {mins:.0f} min; files {moved}")
    if status in ("DEADLINE", "INTERRUPTED"):
        say("queue stops")
        return True
    return False


def _signal_job(pidf, sig, group):
    try:
        pid = int(open(pidf).read().strip())
        if group:
            os.killpg(pid, sig)
        else:
            os.kill(pid, sig)
    except (OSError, ValueError) as ex:
        say(f"signal {sig} failed: {ex}")


def _starts(results, name):
    """how many earlier starts of this job done.txt records"""
    try:
        with open(os.path.join(results, "done.txt")) as f:
            return sum(1 for ln in f if ln.split()[:1] == [name])
    except OSError:
        return 0


def _kills(results, name):
    try:
        with open(os.path.join(results, "done.txt")) as f:
            return sum(1 for ln in f
                       if ln.split()[:1] == [name] and " KILLED(" in ln)
    except OSError:
        return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--until", required=True,
                    help='deadline, Europe/Zurich, "YYYY-MM-DD HH:MM"')
    ap.add_argument("--results", default=os.path.expanduser("~/box_results"))
    ap.add_argument("--min-start", type=float, default=30,
                    help="minutes: do not start a job with less time left")
    ap.add_argument("--dry-run", action="store_true",
                    help="parse the queue and print the plan, run nothing")
    ap.add_argument("--queue", default=QUEUE,
                    help="queue file (default NNUE/campaigns/box_queue.txt)")
    ap.add_argument("--no-sync", action="store_true",
                    help="test only: skip git fetch/reset (keeps local edits)")
    a = ap.parse_args()

    deadline = datetime.datetime.strptime(a.until, "%Y-%m-%d %H:%M") \
        .replace(tzinfo=ZURICH)
    a.results = os.path.abspath(a.results)
    a.queue = os.path.abspath(a.queue)
    os.makedirs(a.results, exist_ok=True)
    say(f"deadline {deadline:%d.%m.%Y %H:%M %Z}, results in {a.results}, "
        f"{cores()} usable CPUs (HALF = {max(1, cores() // 2)})")
    if a.dry_run:
        bench, jobs = read_queue(a.queue)
        done = load_done(a.results)
        say(f"bench must be {bench}")
        for name, need, args in jobs:
            flag = "done" if name in done else "todo"
            needs = f" (needs {need:g} h)" if need else ""
            print(f"  [{flag}] {name}{needs}: python3 match.py {expand(args)}")
        return 0

    # A state file left in the tree by an earlier killed run would be pooled
    # silently by the first job on the same arms (match.py resumes it).
    a.min_start = max(a.min_start, 5.0)
    try:
        queued = [j[2] for j in read_queue(a.queue)[1]]
    except OSError as ex:                   # it can come with the first sync
        say(f"no queue file yet: {ex}")
        queued = []
    stale = collect(a.results, f"_stale_{now():%Y%m%d_%H%M%S}", 0,
                    " ".join(queued), resume_files(queued))
    if stale:
        say(f"moved stale files out of the tree: {stale}")

    built_sha = None
    while True:
        try:
            left = secs_until(deadline)
            if left < a.min_start * 60:
                say(f"{left / 60:.0f} min to the deadline, below --min-start: "
                    "queue ends")
                return 0
            sha = head() if a.no_sync else sync()
            if needs_build(built_sha, sha):
                if not build():
                    say("BUILD FAILED: nothing runs on a broken build; "
                        "retrying in 10 min (push a fix)")
                    built_sha = None        # half-built: rebuild next time
                    time.sleep(600)
                    continue
            built_sha = sha
            bench, jobs = read_queue(a.queue)
            got = bench_nodes()
            if bench is not None and got != bench:
                say(f"BENCH MISMATCH: got {got if got is not None else 'no bench line'}"
                    f", queue file wants {bench}; nothing runs, retrying in 10 min")
                built_sha = None            # force a rebuild next time
                time.sleep(600)
                continue
            done = load_done(a.results)
            left_h = secs_until(deadline) / 3600
            todo = [(n, need, x) for n, need, x in jobs if n not in done]
            # 15 min margin: sync, build and bench come out of the budget
            fits = [(n, need, x) for n, need, x in todo
                    if not need or need + 0.25 <= left_h]
            if not fits:
                say(("QUEUE EMPTY" if not todo else
                     f"no queued job fits the {left_h:.1f} h left")
                    + ": push a line to NNUE/campaigns/box_queue.txt; "
                    "checking again in 10 min")
                time.sleep(600)
                continue
            name, need, args = fits[0]
            arms = [x for x in shlex.split(expand(args))[:2] if x.endswith(".py")]
            missing = [x for x in arms if not os.path.isfile(os.path.join(REPO, x))]
            if missing:
                mark_done(a.results, name,
                          "FAILED(missing:" + ",".join(missing) + ")")
                say(f"SKIP {name}: engine file(s) not found: {missing}")
                continue
            if run_job(a, name, args, sha, deadline, len(fits) - 1):
                return 0
        except KeyboardInterrupt:
            say("Ctrl-C: runner stops")
            return 130
        except Exception:
            say("UNEXPECTED ERROR, retrying in 2 min:\n" + traceback.format_exc())
            try:
                time.sleep(120)
            except KeyboardInterrupt:
                return 130


if __name__ == "__main__":
    sys.exit(main())
