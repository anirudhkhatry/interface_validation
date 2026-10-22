#!/bin/sh
# Differential tests: C libogg framing.c vs SACTOR idiomatic Rust (GPT-5, GPT-4o)
set -e; cd "$(dirname "$0")"
gcc -O0 -w -I cinc -I /tmp/sactor-datasets/ogg/ogg/include c_driver.c /tmp/sactor-datasets/ogg/ogg/src/framing.c -o c_driver
./c_driver > c_out.txt
(cd rs_gpt-5 && cargo run --offline -q 2>/dev/null) > rs_gpt-5_out.txt
(cd rs_gpt-4o && cargo run --offline -q 2>/dev/null) > rs_gpt-4o_out.txt
for f in c_out.txt rs_gpt-5_out.txt rs_gpt-4o_out.txt; do echo "--- $f"; cat $f; done
