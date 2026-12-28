#!/usr/bin/env python3
"""test_wdl_nnue_model.py -- the --nnue flag and the per-family consumer.

test_wdl_family.py pins the FIT side: which logs land in which corpus. This
pins the two halves that make the second model actually mean something.

  1. `fit_wdl_model.py --nnue` selects the nnue corpus and the
     wdl_model_nnue.json filename, and conflicts loudly with an explicit
     --eval-family hce rather than silently picking one.
  2. match.py chooses the threshold PER SIDE from each engine's eval family,
     so an NNUE-vs-HCE match stops judging one arm on the other's cp scale.
  3. With no wdl_model_nnue.json present, the nnue family falls back to the
     hce model -- byte-identical to what the code did before per-family
     models existed. A tree without the new model must behave exactly as it
     always has; that is what makes this change safe to land unscreened.

    python3 testing/test_wdl_nnue_model.py
"""
import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

fails = []


def check(label, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail
                                                      else ""))
    if not ok:
        fails.append(label)


# --- 1. the flag -------------------------------------------------------------
FIT = os.path.join(REPO, "tuning", "fit_wdl_model.py")


def fit_help(*args):
    p = subprocess.run([sys.executable, FIT, *args], cwd=REPO,
                       capture_output=True, text=True, timeout=120)
    return p.returncode, (p.stdout or "") + (p.stderr or "")

rc, out = fit_help("--help")
check("--nnue is advertised in --help", rc == 0 and "--nnue" in out)

# --extract-only with a corpus that cannot exist keeps this fast: we only need
# the banner line that says which family and filename were selected.
rc, out = fit_help("--nnue", "--fit-only", "--data-file",
                   os.path.join(tempfile.gettempdir(), "no_such_wdl.csv"))
check("--nnue selects the nnue corpus", "eval family 'nnue'" in out,
      "banner names the family")

rc, out = fit_help("--nnue", "--eval-family", "hce")
check("--nnue vs --eval-family hce is refused, not guessed",
      rc != 0 and "conflicts" in out)

# --- 2 + 3. the consumer -----------------------------------------------------
import match                                                     # noqa: E402


class _Eng:
    def __init__(self, path):
        self.path = path


# _eval_family SCANS THE SOURCE at this path, so it must be a real file --
# a missing one raises, falls back to "hce", and the check fails for a reason
# that has nothing to do with the contract. The shims moved to NNUE/shims/ on
# 2026-08-23; keeping a bare basename here made this test path-fragile.
check("NNUE arm detected as the nnue family",
      match._eval_family(_Eng(os.path.join("NNUE", "shims",
                                           "engine_nnue_lazy.py"))) == "nnue")
check("snapshot arm detected as the hce family",
      match._eval_family(_Eng(os.path.join("Old Engine", "55",
                                           "engine55.py"))) == "hce")

# A toggle shim only subclasses cengine.Engine: it plays with the root net.
_shim = os.path.join("NNUE", "shims", "engine_ttcutbonus.py")
_root = match.describe_nnue_source("cengine.py")
check("toggle shim is judged like cengine.py, and its net is named",
      match._eval_family(_Eng(_shim)) == match._eval_family(_Eng("cengine.py"))
      and match.describe_nnue_source(_shim) == _root and _root["net"],
      str(match.describe_nnue_source(_shim)))
_e = _Eng("reported.py")
_e.nnue = {"on": True, "net": "x", "hash": "y", "missing": False}
check("what the engine process reported wins over the scan",
      match._eval_family(_e) == "nnue")

# Fallback: identical thresholds while no nnue model exists.
if os.path.exists(os.path.join(REPO, "data", "wdl_model_nnue.json")):
    print("  SKIP  fallback check -- data/wdl_model_nnue.json exists")
else:
    match._WDL_THR.clear()
    hce = match._wdl_win_threshold(12, "hce")
    nnue = match._wdl_win_threshold(12, "nnue")
    check("no nnue model -> nnue falls back to the hce model",
          hce is not None and hce == nnue, f"both {hce:.1f} cp")

# And when one DOES exist, it is the file that gets used. Redirect _data_path
# rather than writing into data/: a test that drops a plausible-looking model
# into the runtime's search path can be read as real by the next run.
tmp = tempfile.mkdtemp()
real = json.load(open(os.path.join(REPO, "data", "wdl_model.json")))
# Shift only the CONSTANT term: `a` is a cubic in x = phase/phase_max, so
# bumping all four coefficients moves the threshold by 500*(x^3+x^2+x+1),
# not by 500. Getting this wrong once is what proves the test reads the
# model rather than a number someone expected.
shifted = dict(real, **{"as": real["as"][:3] + [real["as"][3] + 500]})
with open(os.path.join(tmp, "wdl_model_nnue.json"), "w") as fh:
    json.dump(shifted, fh)
with open(os.path.join(tmp, "wdl_model.json"), "w") as fh:
    json.dump(real, fh)

_orig = match._data_path
match._data_path = lambda n: os.path.join(tmp, n)
match._WDL_THR.clear()
_pn, match.ADJ_WIN_P_NNUE = match.ADJ_WIN_P_NNUE, match.ADJ_WIN_P
try:                                    # one limit for both: only the shift shows
    hce = match._wdl_win_threshold(12, "hce")
    nnue = match._wdl_win_threshold(12, "nnue")
    check("nnue model present -> it is the one loaded", nnue != hce,
          f"hce {hce:.1f} vs nnue {nnue:.1f} cp")
    check("the shift lands where the model put it",
          abs((nnue - hce) - 500) < 1e-6)
    match.ADJ_WIN_P_NNUE = _pn
    match._WDL_THR.clear()
    check("the net's model is read at ADJ_WIN_P_NNUE, a stricter limit",
          _pn > match.ADJ_WIN_P
          and match._wdl_win_threshold(12, "nnue") > nnue)
finally:
    match.ADJ_WIN_P_NNUE = _pn
    match._data_path = _orig
    match._WDL_THR.clear()

if fails:
    print(f"\nFAILED: {', '.join(fails)}")
    sys.exit(1)
print("\ntest_wdl_nnue_model OK")
