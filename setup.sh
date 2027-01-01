#!/usr/bin/env bash
# ======================================================================
# Pygin one-shot setup: make sure python3, a C compiler and stockfish are
# present (install them if missing), then build the C libraries so you can
# immediately run a headless match. Safe to re-run.
#
#     ./setup.sh                     everything
#     ./setup.sh --old 57,50,45      only those Old Engine/ snapshots
#     ./setup.sh --no-old-engines    no snapshots at all
#
# There are ~58 snapshots and each builds three shared objects, which is the
# slowest part of a fresh setup. An A/B usually needs one of them, so name it.
#
# Works on macOS (Homebrew) and Linux (apt / dnf / pacman / zypper).
# ======================================================================
set -euo pipefail
cd "$(dirname "$0")"

# --no-old-engines skips step 7. There are ~58 snapshots and each builds
# three shared objects, which is the slowest part of a fresh setup and is
# only needed to play A/Bs against an older version. The live engine, the
# selftest and a match between two CURRENT engines are unaffected.
BUILD_OLD=1
OLD_ONLY=""                       # empty = every snapshot
# --pgo rebuilds csearch.so profile-guided: measured +5.81% NPS on arm64 (M2)
# and +3.9% on x86 (EPYC 7443), both against a 0.76 pp null floor. OFF by
# default because it changes the binary's md5, which is the identity two A/B
# arms are checked against -- turn it on for a release build or a machine that
# only plays, never for one arm of a comparison.
PGO=0
while [ $# -gt 0 ]; do
    case "$1" in
        --pgo) PGO=1 ;;
        --no-old-engines) BUILD_OLD=0 ;;
        --old)
            shift
            OLD_ONLY="${1:-}"
            [ -n "$OLD_ONLY" ] || {
                echo "--old wants a comma-separated list, e.g. --old 57,50,45" >&2
                exit 2; } ;;
        --old=*) OLD_ONLY="${1#--old=}" ;;
        -h|--help)
            sed -n '3,12p' "$0" | sed 's/^# \{0,1\}//'
            exit 0 ;;
        *)
            echo "unknown option: $1" >&2
            echo "usage: ./setup.sh [--no-old-engines | --old 57,50,45]" >&2
            exit 2 ;;
    esac
    shift
done

echo "== Pygin setup =="

have () { command -v "$1" >/dev/null 2>&1; }

# --- FI-15: NNUE datagen opening book --------------------------------- #
# The 2.63M-line UHO Lichess book ships COMPRESSED (GitHub rejects files
# over 100 MB; the .gz is 41 MB). gen_data.py --book samples the plain
# text by byte offset, so extract once after a fresh pull. -k keeps the
# .gz so git status stays clean.
if [ -f data/UHO_Lichess_4852_v1.epd.gz ] && [ ! -f data/UHO_Lichess_4852_v1.epd ]; then
    echo "-> extracting data/UHO_Lichess_4852_v1.epd (2.63M openings, NNUE datagen book) ..."
    gunzip -k data/UHO_Lichess_4852_v1.epd.gz
fi

# --- 0. detect OS + package manager ----------------------------------- #
OS="$(uname -s)"
PM=""            # how to install a package: "$PM <name>"
case "$OS" in
  Darwin)
    if ! have brew; then
        echo "-> Homebrew not found, installing it (non-interactive) ..."
        NONINTERACTIVE=1 /bin/bash -c \
          "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" \
          || echo "   (brew install failed -- install it from https://brew.sh and re-run)"
        # add brew to PATH for this session (Apple Silicon vs Intel prefix)
        for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
            [ -x "$b" ] && eval "$("$b" shellenv)" && break
        done
    fi
    have brew && PM="brew install" \
      || echo "!! still no brew; install python3 / a compiler / stockfish yourself." ;;
  Linux)
    if   have apt-get; then PM="sudo apt-get install -y"
    elif have dnf;     then PM="sudo dnf install -y"
    elif have pacman;  then PM="sudo pacman -S --noconfirm"
    elif have zypper;  then PM="sudo zypper install -y"
    else echo "!! No known package manager found; install deps manually if missing."; fi ;;
  MINGW*|MSYS*|CYGWIN*)
    echo "!! Native Windows shell detected. This project builds a Unix .so and is"
    echo "   meant to run under WSL (Ubuntu) or Git Bash+MSYS. Recommended: install"
    echo "   WSL ('wsl --install' in PowerShell), then run ./setup.sh inside it."
    have pacman && PM="pacman -S --noconfirm" ;;   # MSYS2, best effort
  *)
    echo "!! Unknown OS '$OS'; install python3 / a compiler / stockfish yourself." ;;
esac

ensure () {   # ensure <command> <package>  -> install <package> if <command> missing
    local cmd="$1" pkg="$2"
    if have "$cmd"; then echo "-> $cmd: present ($(command -v "$cmd"))"; return 0; fi
    echo "-> $cmd: missing, installing '$pkg' ..."
    # A fresh cloud image has a stale package list: the pool answers 404 for the
    # versions it names, and the install of build-essential fails (26.12.2026, two
    # new Ubuntu boxes). So refresh the list once, before the first install.
    case "$PM" in
        *apt-get*) [ -n "${APT_FRESH:-}" ] || { sudo apt-get update || true; APT_FRESH=1; } ;;
    esac
    if [ -n "$PM" ]; then $PM "$pkg" || echo "   (install of '$pkg' failed -- do it manually)"
    else echo "   (no package manager -- install '$pkg' manually)"; fi
}

# --- 1. python3 ------------------------------------------------------- #
ensure python3 python3
have python3 || { echo "ERROR: python3 still not available"; exit 1; }
echo "   $(python3 --version)"

# --- 2. C compiler (clang or gcc) ------------------------------------- #
if have clang || have cc || have gcc; then
    echo "-> C compiler: present"
else
    if [ "$OS" = "Darwin" ]; then
        echo "-> C compiler: missing, launching Xcode command-line tools installer ..."
        xcode-select --install 2>/dev/null || true
        echo "   Finish that GUI install, then re-run ./setup.sh"
        exit 1
    else
        case "$PM" in
            *apt-get*) ensure gcc build-essential ;;   # apt package is build-essential
            *)         ensure gcc gcc ;;
        esac
    fi
fi
CC="$(command -v clang || command -v cc || command -v gcc)"

# --- 3. stockfish (absolute-strength / odds testing) ------------------ #
# The VM's yardstick/adjudication Stockfish should be the CURRENT DEV build
# (latest official-stockfish master), not the old STABLE release a package
# manager ships. On Linux we compare the installed build's commit against
# master and rebuild from source only when it has actually moved on (so a
# same-day re-run of setup.sh doesn't rebuild); other OSes just ensure some
# stockfish exists (manage the dev build there via `brew install --HEAD`).

sf_installed_hash() {          # commit hash embedded in the installed SF, or ""
    have stockfish || { echo ""; return 0; }
    # id name is like "Stockfish dev-20260713-1a2b3c4d" (dev) or "... 18" (stable)
    local idn
    idn="$(printf 'uci\nquit\n' | stockfish 2>/dev/null \
           | sed -n 's/^id name //p' | head -1 || true)"
    case "$idn" in
        *dev-*) echo "${idn##*-}" ;;   # last '-' field = the short commit hash
        *)      echo "" ;;             # a stable release => "not the dev build"
    esac
}

sf_latest_master_sha() {       # full 40-char SHA of official-stockfish master, or ""
    have curl || { echo ""; return 0; }
    curl -fsSL "https://api.github.com/repos/official-stockfish/Stockfish/commits/master" \
        2>/dev/null | sed -n 's/.*"sha": *"\([0-9a-f]\{40\}\)".*/\1/p' | head -1 || true
}

sf_pick_arch() {               # best Stockfish ARCH for THIS x86 CPU (avoid SIGILL)
    local f=/proc/cpuinfo
    if   grep -qm1 'avx512'  "$f" 2>/dev/null; then echo x86-64-avx512
    elif grep -qm1 'bmi2'    "$f" 2>/dev/null && grep -qm1 'avx2' "$f" 2>/dev/null; then echo x86-64-bmi2
    elif grep -qm1 'avx2'    "$f" 2>/dev/null; then echo x86-64-avx2
    elif grep -qm1 'sse4_1'  "$f" 2>/dev/null && grep -qm1 'popcnt' "$f" 2>/dev/null; then echo x86-64-sse41-popcnt
    else echo x86-64
    fi
}

build_stockfish_dev() {        # clone master, PGO-build (net embedded), install on PATH
    have git || ensure git git
    have git || { echo "   (git missing -- cannot build dev stockfish)"; return 1; }
    local tmp arch jobs
    tmp="$(mktemp -d)" || return 1
    echo "   cloning official-stockfish master ..."
    if ! git clone --depth 1 "https://github.com/official-stockfish/Stockfish" \
            "$tmp/SF" >/dev/null 2>&1; then
        echo "   (clone failed)"; rm -rf "$tmp"; return 1
    fi
    arch="$(sf_pick_arch)"
    jobs="$(nproc 2>/dev/null || echo 4)"
    echo "   building (ARCH=$arch, -j$jobs, profile-build; downloads+embeds the NNUE net) ..."
    if ! ( cd "$tmp/SF/src" && make -j"$jobs" profile-build ARCH="$arch" >/dev/null 2>&1 ); then
        echo "   (build failed for ARCH=$arch)"; rm -rf "$tmp"; return 1
    fi
    if cp "$tmp/SF/src/stockfish" /usr/local/bin/stockfish 2>/dev/null \
       || sudo cp "$tmp/SF/src/stockfish" /usr/local/bin/stockfish; then
        rm -rf "$tmp"; hash -r 2>/dev/null || true; return 0
    fi
    echo "   (install to /usr/local/bin failed)"; rm -rf "$tmp"; return 1
}

if [ "$OS" = "Linux" ]; then
    echo "-> Stockfish: ensuring the current dev (master) build ..."
    _sf_have="$(sf_installed_hash)"
    _sf_master="$(sf_latest_master_sha)"
    _sf_current="no"
    if [ -n "$_sf_have" ] && [ -n "$_sf_master" ]; then
        case "$_sf_master" in "$_sf_have"*) _sf_current="yes" ;; esac
    fi
    if [ "$_sf_current" = "yes" ]; then
        echo "   up to date (dev build $_sf_have matches master)"
    elif [ -z "$_sf_master" ]; then
        echo "   (could not reach GitHub to check master -- leaving stockfish as-is)"
        have stockfish || ensure stockfish stockfish || true
    else
        echo "   installed=${_sf_have:-none/stable}, master=$(printf '%.8s' "$_sf_master") -> building dev ..."
        if build_stockfish_dev; then
            echo "   now: $(printf 'uci\nquit\n' | stockfish 2>/dev/null | sed -n 's/^id name //p' | head -1)"
        else
            echo "   dev build failed -- falling back to the package stockfish"
            have stockfish || ensure stockfish stockfish || true
        fi
    fi
else
    # macOS/other: keep whatever's here; the dev build is a Homebrew concern
    #   brew uninstall stockfish; brew install --HEAD stockfish
    if [ -z "$(sf_installed_hash)" ]; then
        ensure stockfish stockfish || true
        echo "   (for the DEV build on macOS: brew uninstall stockfish; brew install --HEAD stockfish)"
    else
        echo "-> Stockfish: dev build present ($(sf_installed_hash))"
    fi
fi

# --- 4. python deps --------------------------------------------------- #
have pip3 || ensure pip3 python3-pip
export PIP_BREAK_SYSTEM_PACKAGES=1   # Debian/Ubuntu PEP 668 guard -- this box is dedicated to the engine
# apt fallback: some provider mirrors serve a stale index whose python3-pip pulls a
# python3.x-dev version their pool 404s on, so the apt install above fails. Bootstrap
# pip straight from upstream instead -- the engine's .so files load via ctypes, so the
# -dev headers apt was chasing are not needed at all.
python3 -m pip --version >/dev/null 2>&1 || {
    echo "-> pip still missing after apt, bootstrapping from bootstrap.pypa.io ..."
    curl -sS https://bootstrap.pypa.io/get-pip.py | python3 - --break-system-packages \
      || echo "   (bootstrap failed -- install pip manually)"
}
echo "-> installing Python dependencies (python-chess, numpy, scipy) ..."
python3 -m pip install --upgrade pip >/dev/null 2>&1 || true
python3 -m pip install -r requirements.txt

# --- 5. compiler target flags ----------------------------------------- #
ARCH="$(uname -m)"
case "$ARCH" in
    x86_64|amd64)  TUNE="-march=native" ;;   # Intel/AMD
    arm64|aarch64) TUNE="-mcpu=native"  ;;    # Apple Silicon / ARM
    *)             TUNE=""              ;;    # unknown: portable, no tuning
esac
# -w: the big generated tables in Constants.c trip thousands of harmless
# constant-conversion warnings that spam the terminal; real errors still print.
CFLAGS="-O3 $TUNE -shared -fPIC -I. -w"
echo "-> compiler: $CC   arch: $ARCH   flags: $CFLAGS"

up_to_date () {   # up_to_date <so> <src>  ->  0 if <so> is newer than src,
                  # Constants.c AND Constants.h (a header edit must rebuild too)
    [ "$1" -nt "$2" ] && [ "$1" -nt Constants.c ] && [ "$1" -nt Constants.h ]
}

loads () {        # loads <so>  ->  0 if this machine can load it. One copied
                  # from another machine is newer than its source, but useless.
    python3 -c 'import ctypes, sys; ctypes.CDLL(sys.argv[1])' "./$1" 2>/dev/null
}

build_so () {   # build_so <srcdir> <name>  ->  <srcdir>/<name>.so from <name>.c
    local dir="$1" name="$2"
    if [ -f "$dir/$name.c" ]; then
        # incremental: skip when the .so already exists and is newer than
        # its .c source and Constants.c (a fresh clone / new snapshot builds,
        # everything else is silently left alone).
        up_to_date "$dir/$name.so" "$dir/$name.c" && return
        # snapshots include Constants.h via -I. (main dir); their .c + the
        # main Constants.c compile into the snapshot's own .so.
        "$CC" $CFLAGS -o "$dir/$name.so" "$dir/$name.c" Constants.c \
            2>/dev/null && echo "   built $dir/$name.so" \
            || echo "   (skip $dir/$name.c -- did not compile against current Constants.c)"
    fi
}

# --- 6. current engine (required) ------------------------------------- #
echo "-> building the current engine's C libraries ..."
for _name in eval_c movegen; do
    if up_to_date "$_name.so" "$_name.c" && loads "$_name.so"; then
        echo "   $_name.so up to date"
    else
        "$CC" $CFLAGS -o "$_name.so" "$_name.c" Constants.c
        echo "   built $_name.so"
    fi
done

# csearch.so (C search core, phase 3 -- cengine.py's engine): multi-source
# build (links eval_c.c) with -lm, so it gets its own rule here.
if [ -f csearch.c ]; then
    # FI-15: csearch.c single-TU-includes NNUE/nnue.c -- it is a real
    # dependency of the staleness check (missing file = always rebuild).
    # A --pgo build leaves .pgo/built: it is newer than every source, so
    # without the stamp a later plain run called it "up to date" and kept the
    # PGO core forever (one A/B arm +5.81% NPS while the snapshots are plain).
    if [ csearch.so -nt csearch.c ] && [ csearch.so -nt eval_c.c ] \
        && [ csearch.so -nt Constants.c ] && [ csearch.so -nt Constants.h ] \
        && [ -f NNUE/nnue.c ] && [ csearch.so -nt NNUE/nnue.c ] \
        && { [ "$PGO" -eq 1 ] || [ ! -f .pgo/built ]; } \
        && loads csearch.so; then
        echo "   csearch.so up to date"
    else
        "$CC" $CFLAGS -o csearch.so csearch.c eval_c.c Constants.c -lm -lpthread
        if [ -f .pgo/built ] && [ "$PGO" -eq 0 ]; then
            rm -f .pgo/built
            echo "   built csearch.so (plain, replacing the PGO build; --pgo keeps PGO)"
        else
            echo "   built csearch.so"
        fi
    fi
fi

# --- 6a. optional PGO rebuild of csearch.so (--pgo) -------------------- #
# Two extra compiles around one real search: instrument, play the bench, then
# rebuild using what that run measured about the branches. Only csearch.so is
# worth it -- it is the entire per-node search loop, and eval_c.c is linked
# into it. The training workload is `bench` on purpose: it is the same mixed
# position set the NPS instrument uses, so the profile matches how the engine
# is actually exercised rather than one opening.
if [ "$PGO" -eq 1 ] && [ -f csearch.c ]; then
    PROF_DIR="$(pwd)/.pgo"
    rm -rf "$PROF_DIR"; mkdir -p "$PROF_DIR"
    # The stamp comes first: a run cut between here and the end leaves the slow
    # instrumented csearch.so, and only the stamp makes the next plain run
    # replace it (same nodes, so bench does not show it).
    touch "$PROF_DIR/built"
    if "$CC" --version 2>&1 | grep -qi clang; then
        GEN="-fprofile-instr-generate"; USE_FLAG="-fprofile-instr-use=$PROF_DIR/pygin.profdata"
    else
        GEN="-fprofile-generate=$PROF_DIR"; USE_FLAG="-fprofile-use=$PROF_DIR -fprofile-correction"
    fi
    echo "-> PGO pass 1/2: instrumented build ..."
    "$CC" $CFLAGS $GEN -o csearch.so csearch.c eval_c.c Constants.c -lm -lpthread
    echo "-> PGO training run (bench) ..."
    # LLVM_PROFILE_FILE must be EXPORTED: `VAR=x printf ... | python3` sets it
    # for printf, not for the process that loads the instrumented library, and
    # the merge then finds nothing (caught by running it, 2026-09-12).
    ( export LLVM_PROFILE_FILE="$PROF_DIR/pygin-%p.profraw"
      printf 'bench\nquit\n' | python3 cuci.py >/dev/null 2>&1 ) || true
    if "$CC" --version 2>&1 | grep -qi clang; then
        # macOS ships llvm-profdata behind xcrun; a bare one may not be on PATH.
        PROFDATA="$(command -v llvm-profdata || true)"
        [ -n "$PROFDATA" ] || PROFDATA="xcrun llvm-profdata"
        $PROFDATA merge -output="$PROF_DIR/pygin.profdata" "$PROF_DIR"/*.profraw 2>/dev/null \
            || { echo "   !! no profile data -- restoring the plain build"; PGO=0; }
    fi
    # gcc takes a missing profile without a word (-w), so look for it here.
    if [ "$PGO" -eq 1 ] && ! "$CC" --version 2>&1 | grep -qi clang \
        && [ -z "$(find "$PROF_DIR" -name '*.gcda')" ]; then
        echo "   !! no profile data -- restoring the plain build"; PGO=0
    fi
    # An instrumented csearch.so is ~2.4x SLOWER than the plain one, so a
    # failed profile must never be left on disk: rebuild plain before exiting.
    if [ "$PGO" -eq 0 ]; then
        "$CC" $CFLAGS -o csearch.so csearch.c eval_c.c Constants.c -lm -lpthread
        rm -f "$PROF_DIR/built"
        echo "   rebuilt csearch.so (plain)"
    fi
    if [ "$PGO" -eq 1 ]; then
        echo "-> PGO pass 2/2: rebuilding with the profile ..."
        "$CC" $CFLAGS $USE_FLAG -o csearch.so csearch.c eval_c.c Constants.c -lm -lpthread \
            && echo "   built csearch.so (PGO)" \
            || { echo "   !! PGO rebuild failed -- restoring the plain build";
                 "$CC" $CFLAGS -o csearch.so csearch.c eval_c.c Constants.c -lm -lpthread;
                 rm -f "$PROF_DIR/built"; }
    fi
fi

# --- 6b. commit-msg hook ---------------------------------------------- #
# core.hooksPath is LOCAL config, not something a clone carries, so it has to
# be re-pointed on every fresh clone or the format silently stops being
# enforced. The hook exists because the message format drifted twice despite
# being written down.
if [ -d .githooks ]; then
    git config core.hooksPath .githooks 2>/dev/null && \
        echo "-> commit-msg hook installed (core.hooksPath=.githooks)"
fi

# --- 7. Old Engine snapshots (best effort, for A/B matches) ----------- #
if [ -d "Old Engine" ] && [ "$BUILD_OLD" -eq 0 ]; then
    echo "-> SKIPPING Old Engine snapshot libraries (--no-old-engines)."
    echo "   An A/B against a snapshot will fail to load until you re-run"
    echo "   ./setup.sh without the flag."
elif [ -d "Old Engine" ]; then
    if [ -n "$OLD_ONLY" ]; then
        echo "-> building Old Engine snapshots $OLD_ONLY only (--old) ..."
        # A named snapshot that does not exist is almost always a typo, and a
        # silent no-op there means the A/B fails hours later at engine load.
        for want in ${OLD_ONLY//,/ }; do
            [ -d "Old Engine/$want" ] || echo "   !! no such snapshot: Old Engine/$want"
        done
    else
        echo "-> building Old Engine snapshot libraries (for A/B; best effort) ..."
    fi
    for d in "Old Engine"/*/; do
        d="${d%/}"
        if [ -n "$OLD_ONLY" ] \
            && ! printf '%s' ",$OLD_ONLY," | grep -q ",$(basename "$d"),"; then
            continue
        fi
        build_so "$d" eval_c
        build_so "$d" movegen
        # C-era snapshots (31+): csearch.so links the SNAPSHOT's eval_c.c
        # (multi-source + -lm -lpthread, so it can't reuse build_so).
        # Snapshots 51+ single-TU-include the LIVE NNUE/nnue.c (-I.), so it
        # is a dependency too: without it an nnue.c edit left every existing
        # box running stale snapshot code while a fresh clone rebuilt.
        if [ -f "$d/csearch.c" ]; then
            if [ "$d/csearch.so" -nt "$d/csearch.c" ] \
                && [ "$d/csearch.so" -nt "$d/eval_c.c" ] \
                && [ "$d/csearch.so" -nt Constants.c ] \
                && [ "$d/csearch.so" -nt Constants.h ] \
                && { [ ! -f NNUE/nnue.c ] || [ "$d/csearch.so" -nt NNUE/nnue.c ]; }; then
                :
            else
                "$CC" $CFLAGS -o "$d/csearch.so" "$d/csearch.c" "$d/eval_c.c" \
                    Constants.c -lm -lpthread 2>/dev/null \
                    && echo "   built $d/csearch.so" \
                    || echo "   (skip $d/csearch.c -- did not compile against current Constants.c)"
            fi
        fi
    done
fi

# --- 8. full health check (selftest.py, also runnable standalone) ------ #
echo "-> running selftest ..."
if ! python3 selftest.py; then
    echo ""
    echo "== setup finished but the selftest FAILED -- see the FAIL lines above =="
    exit 1
fi

echo ""
echo "== setup complete =="
echo "Run a headless engine-vs-engine match (uses the bundled fen.txt book):"
echo "    python3 match.py --workers 0"
