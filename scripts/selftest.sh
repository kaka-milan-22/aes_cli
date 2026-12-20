#!/usr/bin/env bash
# Smoke-test the checked-out CLI, never an unrelated encipherr on PATH.
set +x
set -euo pipefail
umask 077
unset ENCIPHERR_KEY
cd "$(dirname "${BASH_SOURCE[0]}")/.."
command -v uv >/dev/null || { echo "uv is required" >&2; exit 1; }
workdir="$(mktemp -d "${TMPDIR:-/tmp}/encipherr-selftest.XXXXXXXX")"
trap 'rm -rf -- "$workdir"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

run_cli() { uv run --locked python -m encipherr "$@"; }
run_with_key() { run_cli "$@" --key-fd 3 3<<<"$test_key"; }
fail() { echo "Self-test failed: $*" >&2; exit 1; }
expect_failure() {
  if "$@" >"$workdir/out" 2>"$workdir/error"; then
    fail "expected failure in $1 $2"
  fi
  [[ -s "$workdir/error" ]] || fail "missing error on stderr"
  if grep -q 'Traceback' "$workdir/error"; then fail "unexpected traceback"; fi
}

echo "[1/5] Current CLI and private text input"
version="$(run_cli --version)"
[[ "$version" != *'DEBUG BUILD ACTIVE'* ]] || fail "debug output"
test_key="$(run_cli genkey -q)"
[[ -n "$test_key" ]] || fail "empty test key"
printf '  selftest_text\nsecond line\n' >"$workdir/source"
run_with_key encrypt text --stdin -q <"$workdir/source" >"$workdir/token"
run_with_key decrypt text --stdin -q <"$workdir/token" >"$workdir/restored"
cmp "$workdir/source" "$workdir/restored"
expect_failure run_with_key decrypt text QUJD
expect_failure run_with_key encrypt text sample --bind-filename

echo "[2/5] Default paths and strict decryption"
source_file="$workdir/input file"
printf 'selftest_file_content' >"$source_file"
run_with_key encrypt file "$source_file" -q
run_with_key decrypt file "$source_file.enc" --strict -q
cmp "$source_file" "$source_file.dec"
expect_failure run_with_key encrypt file "$source_file" "$workdir/source"
grep -qi 'exactly one' "$workdir/error" || fail "unexpected path error"

echo "[3/5] Output conflicts and explicit overwrite"
cipher="$workdir/custom.enc"
run_with_key encrypt file "$source_file" -o "$cipher" -q
expect_failure run_with_key encrypt file "$source_file" -o "$cipher"
run_with_key encrypt file "$source_file" -o "$cipher" --overwrite -q
run_with_key decrypt file "$cipher" -o "$workdir/custom.dec" --inmem-max 0 -q
cmp "$source_file" "$workdir/custom.dec"

echo "[4/5] Filename binding"
run_with_key encrypt file "$source_file" -o "$cipher" --overwrite --bind-filename -q
run_with_key decrypt file "$cipher" -o "$workdir/bound" --bind-filename -q
cmp "$source_file" "$workdir/bound"
mv "$cipher" "$workdir/renamed.enc"
expect_failure run_with_key decrypt file "$workdir/renamed.enc" --bind-filename -o "$workdir/rejected"
expect_failure run_with_key decrypt file "$workdir/renamed.enc" -o "$workdir/rejected"
[[ ! -e "$workdir/rejected" ]] || fail "published unauthenticated data"

echo "[5/5] Legacy wire format"
# Public regression vector only. Key = 32 zero bytes, nonce = 12 bytes of 0x01.
test_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
uv run --locked python -c 'import base64, sys
sys.stdout.buffer.write(base64.b64decode("AQEBAQEBAQEBAQEBEC6gAwrhHY8Qm5DjyFtRH9kGmDR9GrV769vYwQBPVSV/gtC3Iw=="))' >"$workdir/vector.enc"
run_with_key decrypt file "$workdir/vector.enc" -q
printf 'encipherr-test-vector' | cmp - "$workdir/vector"
echo "Self-test passed ($version)."
