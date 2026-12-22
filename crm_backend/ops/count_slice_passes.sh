#!/bin/bash
# Count the tests a gate run actually passed, slice by slice.
#
# The gate used to report `grep -oE '[0-9]+ passed' "$LOG" | tail -1`: the last
# "N passed" line in the whole log, which is the last slice's count. A run of
# 2,400 tests printed "3 passed" and called itself green, and every green
# verdict this gate has produced carried that number.
#
# Summing the whole log is not the fix either: a slice that runs no tests prints
# "no tests ran", a slice that only builds the frontend prints nothing, and a
# sum that treats those as zero silently drops them. So each slice is counted on
# its own, a slice with no count is named rather than dropped, and the caller
# gets the total plus what it could not count.
#
#   ops/count_slice_passes.sh <log>
#   -> "TOTAL=<n> COUNTED=<n> SLICES=<n> UNCOUNTED=<i,i,...>"
#
#   ops/count_slice_passes.sh --self-test
set -u -o pipefail

count_slices() {
  local log=$1
  awk '
    function flush() {
      if (slice == "") return
      slices++
      if (match(last, /[0-9]+ passed/)) {
        split(substr(last, RSTART, RLENGTH), parts, " ")
        total += parts[1]
        counted++
      } else {
        uncounted = uncounted (uncounted == "" ? "" : ",") slice
      }
    }
    /^--- slice [0-9]+:/ { flush(); slice = $3; sub(":", "", slice); last = ""; next }
    /^--- slice / { next }
    { if ($0 ~ /^[0-9]+ passed/ || $0 ~ /passed/) last = $0 }
    END { flush(); printf "TOTAL=%d COUNTED=%d SLICES=%d UNCOUNTED=%s\n", total, counted, slices, (uncounted == "" ? "-" : uncounted) }
  ' "$log"
}

self_test() {
  local failures=0
  check() {
    local name=$1 expected=$2 got=$3
    if [ "$expected" != "$got" ]; then
      echo "FAIL $name: expected '$expected', got '$got'"
      failures=$((failures + 1))
    else
      echo "ok $name"
    fi
  }

  # Two slices, the second with more tests: the old code reported the second.
  log=$(mktemp)
  cat > "$log" <<'EOF'
--- slice 0: 7 files ---
86 passed in 8.36s
--- slice 1: 7 files ---
247 passed in 30.10s
EOF
  check "sums both slices" "TOTAL=333 COUNTED=2 SLICES=2 UNCOUNTED=-" "$(count_slices "$log")"

  # A slice that ran no tests prints "no tests ran" and must be named, not
  # counted as zero and forgotten.
  cat > "$log" <<'EOF'
--- slice 0: 7 files ---
12 passed in 1.00s
--- slice 1: 1 files ---
no tests ran in 0.01s
EOF
  check "names a slice with no count" "TOTAL=12 COUNTED=1 SLICES=2 UNCOUNTED=1" "$(count_slices "$log")"

  # A failed slice still reports what passed, and the total includes it.
  cat > "$log" <<'EOF'
--- slice 0: 7 files ---
3 failed, 9 passed in 2.00s
--- slice 1: 7 files ---
5 passed in 1.00s
EOF
  check "counts a failed slice's passes" "TOTAL=14 COUNTED=2 SLICES=2 UNCOUNTED=-" "$(count_slices "$log")"

  # A log with no slice markers at all (an older gate, or a broken run) reports
  # nothing rather than a number from somewhere in the middle.
  printf '86 passed in 8.36s\n' > "$log"
  check "no markers, no total" "TOTAL=0 COUNTED=0 SLICES=0 UNCOUNTED=-" "$(count_slices "$log")"

  rm -f "$log"
  [ "$failures" -eq 0 ] || { echo "$failures self-test(s) failed"; return 1; }
  echo "self-test passed"
}

case "${1:-}" in
  --self-test) self_test ;;
  "") echo "usage: $0 <log> | --self-test" >&2; exit 2 ;;
  *) count_slices "$1" ;;
esac
