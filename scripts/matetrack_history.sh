#!/bin/bash
# Mate-finding across releases: run matetrack on every C-era snapshot and
# write ONE clean TSV, so mating efficiency can be tracked version by version.
#
#   ./scripts/matetrack_history.sh                       # every snapshot, mates2000
#   ./scripts/matetrack_history.sh --versions "55 57 60" # a subset
#   ./scripts/matetrack_history.sh --epd matetrack.epd --time 500
#
# C-ERA ONLY (v31+): earlier snapshots predate the C search core, so cuci.py
# has no csearch.so to drive. Any version ABOVE the newest snapshot is the live
# tree, driven by cuci.py itself.
#
# Each version runs in its OWN process (uci/cuci_old.py): the snapshots carry
# their own .so files and the loader hands back whichever image it saw first,
# so two versions in one process would silently run the same code.
#
# NOT an Elo instrument. Mate-suite score has been positive on changes that
# measured negative -- it is a CORRECTNESS signal. A reproducible decline
# deserves weight; a single good number does not.
set -u
cd "$(dirname "$0")/.."
REPO="$(pwd)"
MT="${MT:-$REPO/../matetrack}"
PY="$MT/.venv/bin/python"
EPD="mates2000.epd"; TIME_S=0.2; CONC=6      # seconds per position (matecheck --time)
# EVERY version. Three front ends, picked per release below:
#   v1-v30   uci/uci_legacy.py  -- pre-C, no protocol of their own
#   v31-v59  uci/cuci_old.py    -- C era, modern cuci.py + compatibility layer
#   no snapshot yet  cuci.py    -- the live tree (the version being built)
# New releases need no change here: anything above the newest snapshot falls
# through to the live engine, and a new snapshot is picked up by the glob.
#
# CAVEAT worth carrying into any conclusion: only v56-v60 have a RECORDED
# bench signature to check against (all four match exactly). v31-v55 supply
# 17-74 defaulted attributes each (uci/cuci_old.py <N> --audit lists them) and
# v1-v30 run through a synthesised protocol, so those rows are indicative
# rather than proof the snapshot behaves as it shipped.
VERSIONS="$(ls "Old Engine" | grep -E '^[0-9]+(\.[0-9]+)?$' | sort -n | awk '$1 >= 31')"   # default: C era; pass --versions "$(seq 1 60)" for everything
SYZYGY="$REPO/syzygy"
while [ $# -gt 0 ]; do
  case "$1" in
    --epd) EPD="$2"; shift 2 ;;
    --time) TIME_S="$2"; shift 2 ;;
    --concurrency) CONC="$2"; shift 2 ;;
    --versions) VERSIONS="$2"; shift 2 ;;
    --no-syzygy) SYZYGY=""; shift ;;
    *) echo "unknown arg: $1"; exit 1 ;;
  esac
done
[ -x "$PY" ] || { echo "no matetrack venv at $PY -- python3 -m venv .venv && .venv/bin/pip install tqdm chess"; exit 1; }
[ -f "$MT/$EPD" ] || { echo "no $EPD in $MT"; exit 1; }

OUT="$REPO/matetrack_history_$(date +%Y%m%d_%H%M%S).tsv"
printf 'version\ttotal\tfound\tbest\tfound_pct\tbest_pct\tepd\ttime_s\tconcurrency\n' > "$OUT"
N=$(echo "$VERSIONS" | wc -w | tr -d ' '); i=0; t0=$(date +%s)
echo "matetrack across $N versions -- $EPD @ ${TIME_S}s, concurrency $CONC"
echo "output: $OUT"
echo ""
for v in $VERSIONS; do
  i=$((i+1))
  # a tiny exec wrapper per version: matecheck's --engine wants a program
  W="$(mktemp -t pygin-v$v)"
  if [ -f "Old Engine/$v/csearch.so" ]; then
      printf '#!/bin/sh\nexec python3 %s/uci/cuci_old.py %s "$@"\n' "$REPO" "$v" > "$W"
  elif [ ! -d "Old Engine/$v" ]; then
      # above the newest snapshot: the live tree is that version. This used to
      # be hardcoded to v60, so once v61..v64 were frozen the v60 row silently
      # ran the LIVE engine and reported it as v60 -- 43.00/37.30 where the
      # real v60 reads 40.45/35.75, i.e. v64's number under a v60 label.
      printf '#!/bin/sh\nexec python3 %s/cuci.py "$@"\n' "$REPO" > "$W"
  else
      # pre-C era (v1-v30): the pure-Python wrapper. The old fallback sent
      # these to the LIVE cuci.py, which would have silently measured v60
      # under a v12 label -- the exact mislabel a history file must never
      # contain. ~100-200x slower than the C era, and their Bad-PV column
      # is meaningless (they expose no PV); found/best remain real.
      printf '#!/bin/sh\nexec python3 %s/uci/uci_old.py %s "$@"\n' "$REPO" "$v" > "$W"
  fi
  chmod +x "$W"
  res=$(cd "$MT" && "$PY" matecheck.py --engine "$W" --epdFile "$EPD" \
        --time "$TIME_S" --concurrency "$CONC" \
        ${SYZYGY:+--syzygyPath "$SYZYGY"} 2>/dev/null)
  tot=$(echo "$res" | grep -oE 'Total FENs: *[0-9]+' | grep -oE '[0-9]+$')
  fnd=$(echo "$res" | grep -oE 'Found mates: *[0-9]+' | grep -oE '[0-9]+$')
  bst=$(echo "$res" | grep -oE 'Best mates: *[0-9]+' | grep -oE '[0-9]+$')
  rm -f "$W"
  if [ -n "${tot:-}" ] && [ "$tot" -gt 0 ]; then
      fp=$(awk -v a="$fnd" -v b="$tot" 'BEGIN{printf "%.2f", 100*a/b}')
      bp=$(awk -v a="$bst" -v b="$tot" 'BEGIN{printf "%.2f", 100*a/b}')
      printf 'v%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
        "$v" "$tot" "$fnd" "$bst" "$fp" "$bp" "$EPD" "$TIME_S" "$CONC" >> "$OUT"
  else
      printf 'v%s\tFAILED\t\t\t\t\t%s\t%s\t%s\n' "$v" "$EPD" "$TIME_S" "$CONC" >> "$OUT"
      fp="--"; bp="--"; fnd="FAILED"; bst=""
  fi
  el=$(( $(date +%s) - t0 )); eta=$(( el * (N - i) / i ))
  printf '  [%2d/%2d] v%-3s found %-6s best %-6s  (%s%% / %s%%)  elapsed %dm%02ds  ETA %dm%02ds\n' \
    "$i" "$N" "$v" "$fnd" "$bst" "$fp" "$bp" $((el/60)) $((el%60)) $((eta/60)) $((eta%60))
done
echo ""
echo "done -> $OUT"
