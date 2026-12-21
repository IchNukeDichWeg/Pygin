#!/bin/sh
# Build a self-contained single-file UCI executable of the C-core engine:
#     ./scripts/build_exe.sh          ->  dist/pygin
#
# From v58 the NNUE net is bundled too, at the NNUE/nets/ path cengine
# resolves against its own directory (_MEIPASS in a onefile build). It is
# NOT optional: USE_NNUE has no silent HCE fallback, so a binary built
# without it fails to construct the engine at all. Bump the filename here
# whenever the shipped net changes.
#
# Bundles cuci.py + cengine/engine + csearch.so/eval_c.so/movegen.so +
# Perfect2023.bin. The result runs on machines WITHOUT Python or the repo
# (same OS/arch as the build machine only -- PyInstaller does not
# cross-compile; build on macOS for macOS, on Linux for Linux).
#
# Requires: pip3 install pyinstaller ; clang and llvm-profdata ; the .so files
# built (./setup.sh). The tree's csearch.so is only the node-count reference:
# the bundled one is a PGO build made below.
# Note: --onefile extracts to a temp dir per launch (~3-6s cold start,
# GUIs launch the engine once so this is invisible in play). For instant
# startup at the cost of a folder instead of a file, swap in --onedir.
set -e
# moved to scripts/ on 2026-07-24: run from the repo ROOT, where cuci.py
# and the .so files live.
cd "$(dirname "$0")/.."
for f in csearch.so eval_c.so movegen.so; do
    [ -f "$f" ] || { echo "missing $f -- run ./setup.sh first"; exit 1; }
done
D="$(pwd)"
# The bundled csearch.so is built HERE, never taken from the tree: v67-v70
# shipped a plain core because a later ./setup.sh had replaced the --pgo one.
# TARGET is explicit so the binary runs on every CPU of its OS/arch: -mcpu=native
# follows the build Mac, and newer clangs map it to a CPU with instructions
# (CSSC) that M1-M4 do not have. Same target for eval_c.so and movegen.so.
case "$(uname -s)-$(uname -m)" in
    Darwin-arm64) TARGET="-mcpu=apple-m1" ;;
    *-x86_64)     TARGET="-march=x86-64-v3" ;;      # AVX2, the net's kernel
    *)            TARGET="" ;;
esac
CC="${CC:-cc}"
"$CC" --version 2>&1 | grep -qi clang || { echo "!! the release build needs clang (PGO recipe below)"; exit 1; }
PROFDATA="$(command -v llvm-profdata || echo "xcrun llvm-profdata")"
REL="$D/build/release_so"; mkdir -p "$REL"; rm -f "$REL"/*.profraw "$REL"/pygin.profdata
FL="-O3 $TARGET -shared -fPIC -I. -w"; SRC="csearch.c eval_c.c Constants.c -lm -lpthread"
echo "-> release csearch.so: instrument, bench d13, rebuild ($TARGET) ..."
"$CC" $FL -fprofile-instr-generate -o "$REL/gen.so" $SRC
LLVM_PROFILE_FILE="$REL/p-%p.profraw" python3 -c "
import cengine, cuci
class E(cengine.Engine): CSEARCH_SO = 'build/release_so/gen.so'
cuci.run_bench(E(), 13)"
$PROFDATA merge -output="$REL/pygin.profdata" "$REL"/p-*.profraw
for n in eval_c movegen; do "$CC" $FL -o "$REL/$n.so" $n.c Constants.c; done
"$CC" $FL -fprofile-instr-use="$REL/pygin.profdata" -o "$REL/csearch.so" $SRC
# PROOF it is still the same engine: node counts must match the tree's own build,
# or nothing is bundled. (That it is optimised follows from the profile above: a
# failed bench or merge ends the script.)
python3 - <<'PY'
import subprocess, sys
def nodes(so):                       # one build per process, always
    r = subprocess.run([sys.executable, "-c", f"""
import cengine, cuci
class E(cengine.Engine): CSEARCH_SO = {so!r}
cuci.run_bench(E(), 11)"""], capture_output=True, text=True, check=True)
    return next(l.split()[0] for l in reversed(r.stdout.splitlines()) if " nodes " in l)
a, b = nodes("csearch.so"), nodes("build/release_so/csearch.so")
print(f"   bench: tree {a}, release PGO build {b}")
sys.exit(a != b)
PY
# --paths lib/: the 2026-07-24 reshuffle moved the shared support modules
# into lib/ and cuci.py reaches them with a RUNTIME sys.path insert, which
# PyInstaller's static analysis cannot follow. Without this the binary builds
# clean and dies on the first line ("No module named 'time_manager'") -- which
# is exactly how the v55 release shipped broken.
# The bundled net is READ FROM cengine.py, never hardcoded here. It used to
# be a literal filename, which silently went stale the moment cengine armed a
# different net: v60's first build bundled v4's net, and the binary died on
# startup with nnue_load(...) failed -- USE_NNUE has no HCE fallback. Deriving
# it means the bundle cannot disagree with the engine it ships.
NET="$(cd "$D" && python3 -c 'import cengine; print(cengine.Engine.NNUE_FILE)')"
[ -f "$D/$NET" ] || { echo "!! cengine.py arms $NET but that file does not exist"; exit 1; }
echo "-> bundling the armed net: $NET"

python3 -m PyInstaller --onefile --name pygin cuci.py \
    --paths "$D/lib" \
    --hidden-import time_manager \
    --add-binary "$REL/csearch.so:." \
    --add-binary "$REL/eval_c.so:." \
    --add-binary "$REL/movegen.so:." \
    --add-data   "$D/data/Perfect2023.bin:." \
    --add-data   "$D/$NET:NNUE/nets" \
    --hidden-import engine --hidden-import chess.polyglot \
    --exclude-module pygame --exclude-module tkinter --exclude-module numpy \
    --exclude-module PySide6 --exclude-module matplotlib --exclude-module flask \
    --distpath dist --workpath build --specpath build --log-level WARN
echo
echo "built: $D/dist/pygin  ($(du -h dist/pygin | cut -f1))"

# RUN the smoke test, do not merely print it. The old script echoed this
# command as a suggestion and returned 0, so a binary that cannot start still
# looked like a successful build -- and got published.
echo "-> smoke-testing the binary ..."
SMOKE="$(printf 'uci\nisready\nposition startpos\ngo movetime 500\nquit\n' | ./dist/pygin 2>&1)"
for want in uciok readyok bestmove; do
    case "$SMOKE" in
        *"$want"*) ;;
        *) echo "!! SMOKE FAILED: no '$want' in the binary's output:"
           echo "$SMOKE" | head -20
           exit 1 ;;
    esac
done
echo "   smoke OK (uciok + readyok + bestmove)"
