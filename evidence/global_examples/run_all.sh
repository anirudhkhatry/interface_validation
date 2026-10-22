#!/usr/bin/env bash
# Re-runs every example: Rust tests (rustc --test) and CBMC checks on the real C.
#   ./run_all.sh          Rust tests + CBMC
#   ./run_all.sh rust     Rust tests only (seconds)
# Expected outcome of every run is listed in each project's README ("Results").
set -u
cd "$(dirname "$0")"

rust() {
  for f in */rust_interface/good_interfaces/*.rs */rust_interface/bad_interfaces/*/*.rs; do
    out=$(mktemp)
    if ! rustc --edition 2021 --test -A dead_code -A unused "$f" -o "$out" 2>/dev/null; then echo "COMPILE ERROR  $f"; continue; fi
    res=$(RUST_BACKTRACE=0 "$out" 2>&1 | grep -E '^test .* \.\.\. ' | sed -E 's/^test tests::([a-z0-9_]+) \.\.\. (ok|FAILED)/\1=\2/' | tr '\n' ' ')
    printf '%-62s %s\n' "$f" "$res"; rm -f "$out"
  done
}

cbmc_run() {  # name, dir, args...
  local name=$1 dir=$2; shift 2
  local v; v=$(cd "$dir" && timeout 900 cbmc "$@" --no-malloc-may-fail 2>&1 | grep -E '^VERIFICATION' || echo TIMEOUT)
  printf '%-58s %s\n' "$name" "$v"
}

cbmc_all() {
  cbmc_run "bigint  A5 from_str->add, identity"          bigint/checks bigint_edge.c --unwind 5 --unwinding-assertions
  cbmc_run "bigint  A5 from_str->add, adapter reverse"   bigint/checks bigint_edge.c --unwind 5 --unwinding-assertions -DADAPTER_REVERSE
  cbmc_run "bigint  C  from_str->is_64_bit, strip zeros" bigint/checks bigint_leading_zeros.c --unwind 12 --refine -DDIGMAX="'1'"
  cbmc_run "bigint  C  from_str->is_64_bit, keep zeros"  bigint/checks bigint_leading_zeros.c --unwind 12 --refine -DKEEP_ZEROS
  cbmc_run "bigint  fan-in, from_int LSB"                bigint/checks bigint_fanin.c --unwind 101 --object-bits 12
  cbmc_run "bigint  fan-in, from_int MSB"                bigint/checks bigint_fanin.c --unwind 101 --object-bits 12 -DFROM_INT_MSB
  for a in 0 1 2; do
    cbmc_run "CircularBuffer protocol, ADAPTER=$a"       CircularBuffer/checks circular_buffer_empty.c --unwind 8 -DADAPTER=$a
  done
  for p in 0 1 2 3; do
    cbmc_run "impcheck A5 clause_init->consumers, PLAN=$p" impcheck/checks impcheck_terminator.c --unwind 6 --unwinding-assertions -DPLAN=$p
  done
  cbmc_run "impcheck A5, PLAN=3 with zero literals"      impcheck/checks impcheck_terminator.c --unwind 6 --unwinding-assertions -DPLAN=3 -DALLOW_ZERO_LITS
}

echo "== Rust tests (FAILED = the bad interface/adapter shows its bug; see the file header)"; rust
[ "${1:-all}" = rust ] && exit 0
echo; echo "== CBMC on the real C (FAILED = counterexample found)"; cbmc_all
