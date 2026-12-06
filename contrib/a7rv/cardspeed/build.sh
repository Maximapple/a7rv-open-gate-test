#!/bin/bash
set -e
H="$(cd "$(dirname "$0")" && pwd)"
OUT="$H/../../../windows/tools/camera_tests/CT6_memory_read_check/helper_a7r5"
PY="${PYTHON:-python3}"
export LC_ALL=C SOURCE_DATE_EPOCH=0
CC=("$PY" -m ziglang cc -target aarch64-linux-gnu -std=gnu11 -O1 -Wall -Wextra -Werror -fPIC -shared -nostdlib -ffreestanding -fno-stack-protector -fno-builtin -fno-asynchronous-unwind-tables -Wl,-soname,libJit.so -Wl,--no-undefined -Wl,-z,now -g0 -s -Wl,-z,max-page-size=4096)
cd "$H"
for PAIR in 36:K36 37:K37 38:K38; do
  L="${PAIR%%:*}"; S="${PAIR##*:}"
  "${CC[@]}" -DLEVEL="$L" "a7r5cardspeed.c" -o "$OUT/libJit_a7r5_${S}.so"
  cp "$OUT/libJit_a7r5_${S}.so" "$H/libJit_a7r5_${S}.so"
  shasum -a 256 "$OUT/libJit_a7r5_${S}.so"
done
