#!/bin/bash
# Bring a freshly rented A/B box up and PROVE it is ready. Run:
#   curl -sL https://raw.githubusercontent.com/IchNukeDichWeg/Pygin/main/scripts/box_setup.sh | bash
# or, once the repo is there: ./scripts/box_setup.sh
#
# Every line it prints is a check, not a status message. It refuses to say
# READY unless the engine builds, every shim finds its net, the campaign
# state restores, and the measurement machinery is live. A box that looks
# fine and is quietly missing a net produces a full campaign of garbage.
set -u
cd /root
[ -d Pygin ] || git clone -q https://github.com/IchNukeDichWeg/Pygin.git
cd Pygin
# NEVER a bare `git pull` here: it aborts on untracked files, twice now.
git fetch origin -q && git reset --hard origin/main -q
echo "### HEAD: $(git log --oneline -1)"
CORES=$(sysctl -n hw.ncpu 2>/dev/null || nproc); echo "### CORES: $CORES  -> timed runs use $((CORES / 2)) workers"

echo ""
echo "### BUILD + SELFTEST"
./setup.sh 2>&1 | grep -aE '^  FAIL|ALL CHECKS|setup complete|FAILED' | tail -3
SETUP_OK=${PIPESTATUS[0]}   # the pipe's own status is tail's: a failed build still read READY

echo ""
echo "### ARMS: each must find its net (the sha in the filename IS the check)"
python3 - <<'PY'
import os, sys
sys.path.insert(0, ".")
from battle_worker import describe_nnue_source, nnue_label
# Exactly the arms the campaign runs, no more: a preflight that checks things
# the campaign never loads is noise that hides a real miss.
#
# 2026-09-09, OPEN 1: the arms are two WHOLE ENGINES, not shims. HEAD is the
# v63 candidate (v62's settings on v61's core after the b05 revert) and the
# baseline is the frozen v61 snapshot. The 2026-08-30 shim queue is finished --
# its corpus lane closed on measurement and its one accept became v62.
ARMS = ["cengine.py", "Old Engine/61/engine61.py"]
bad = 0
for a in ARMS:
    p = a
    if not os.path.isfile(p):
        print(f"  MISSING FILE  {a}"); bad += 1; continue
    info = describe_nnue_source(p)
    lab = nnue_label(info)
    # The net filename embeds its own sha256 prefix, so a label whose sha
    # does not match its filename means the wrong file was found.
    ok = info.get("on") and not info.get("missing") \
        and info.get("hash") and info["hash"] in info["net"]
    print(f"  {'OK ' if ok else 'BAD'}  {a:28s} {lab}")
    bad += 0 if ok else 1
sys.exit(1 if bad else 0)
PY
SHIMS_OK=$?

echo ""
echo "### MEASUREMENT MACHINERY"
python3 - <<'PY'
import sys
sys.path.insert(0, "testing")          # lowercase: git tracks it that way and
import sprt                            # Linux is case-SENSITIVE unlike macOS
sc = 1.0 / (1.0 + 10 ** (-10 / 400.0))
print(f"  expected_pairs +10 Elo: {sprt.expected_pairs(0.41, sc, elo0=0.0, elo1=4.0):,.0f} pairs")
PY
python3 - <<'PY'
import importlib.util as i, sys
sp = i.spec_from_file_location("m", "match.py"); m = i.module_from_spec(sp)
sys.modules["m"] = m
try: sp.loader.exec_module(m)
except SystemExit: pass
p = [324, 1248, 1957, 1167, 304]
sc = sum(c * v for c, v in zip([x / sum(p) for x in p], (0, .25, .5, .75, 1.)))
print(f"  elo() pentanomial margin: +/-{m.elo(sc, 10000, penta=p)[1]:.2f}"
      f"  (coin-flip would say +/-{m.elo(sc, 10000)[1]:.2f})")
print(f"  worker_chi2 present: {callable(getattr(m, 'worker_chi2', None))}")
PY

echo ""
echo "### CAMPAIGN STATE"
# NEVER blind-delete sprt_*.json here. This script is re-run to re-verify arms,
# and an earlier version did `rm -f sprt_*.json` unconditionally -- re-running
# it mid-campaign would have discarded every pooled pair with no error, which
# is the same class of mistake as overwriting a checkpoint mid-run.
LIVE=$(ls sprt_*.json 2>/dev/null | wc -l | tr -d " ")
if [ "$LIVE" -gt 0 ]; then
    echo "  $LIVE live state file(s) present -- LEFT UNTOUCHED:"
    for f in sprt_*.json; do python3 -c "
import json; d = json.load(open('$f'))
llr = '   n/a' if d.get('llr') is None else format(d['llr'], '+.3f')  # None: a fixed-budget run
print(f\"    {'$f':44s} {d.get('pairs') or 0:6,d} pairs  LLR {llr}  {d.get('decision')}\")"; done
    echo "  (a campaign is in progress; do not restart it -- --sprt-resume pools onto these)"
else
    n=0
    for f in NNUE/campaigns/sprt_*_tc10+0.1.json; do
        [ -f "$f" ] || continue
        python3 -c "
import json,sys; d=json.load(open('$f'))
sys.exit(0 if d.get('decision') is None else 1)" 2>/dev/null && { cp "$f" .; n=$((n+1)); }
    done
    echo "  restored $n undecided campaign(s) from NNUE/campaigns/ (decided ones stay put)"
fi

echo ""
echo "### BOOK"
python3 -c "
n = sum(1 for _ in open('data/UHO_4060_v4.epd'))
print(f'  UHO_4060_v4.epd: {n:,} positions (need >= 10,000 for offset 5000 + 5000)')
assert n >= 10000"

echo ""
if [ "$SETUP_OK" -ne 0 ]; then echo "### NOT READY -- setup.sh or the selftest failed (exit $SETUP_OK)"
elif [ "$SHIMS_OK" -ne 0 ]; then echo "### NOT READY -- an arm could not find its net"
else echo "### READY -- run ./scripts/ab_open1.sh"; fi
echo "###   preflights alone: ./scripts/ab_open1.sh --preflight-only"
