# Encipherr-CLI

Local AES-256-GCM encryption for UTF-8 text and files. The CLI is `encipherr`, the package is `encipherr-cli`, and the repository is `aes_cli`.

[中文](i18n/README.zh-CN.md) · [Español](i18n/README.es.md) · [Italiano](i18n/README.it.md) · [Deutsch](i18n/README.de.md) · [Français](i18n/README.fr.md)

## Install

Use Python 3.13.11 or newer and uv. Install from a reviewed checkout.
The project is distributed through GitHub.

```bash
git clone https://github.com/kaka-milan-22/aes_cli.git
cd aes_cli
uv tool install .
encipherr --version
```

For a reproducible development environment use `uv sync --locked` and run
`uv run --locked encipherr` from the checkout. A global tool installation
resolves dependencies independently of the project's lockfile.

## Try a private text round trip

Use Bash or Zsh in a private terminal. This example uses a temporary key,
reads one line without echo, then prints the original text. Use sample data.
The key is discarded when the subshell exits.

```bash
(
  set +x
  set -e
  demo_key="$(encipherr genkey -q)"
  token="$(encipherr encrypt text --prompt --key-fd 3 -q 3<<<"$demo_key")"
  printf '%s\n' "$token" | encipherr decrypt text --stdin --key-fd 3 -q 3<<<"$demo_key"
  printf '\n'
)
```

For real data, store the generated key securely and verify that you can
retrieve it **before** encrypting. A lost key cannot be recovered by this CLI.

### Key sources

`genkey` writes a fresh random 32-byte key encoded with padded URL-safe Base64
to stdout. Direct it into a trusted secret store. Keep keys separate from
ciphertext and disable tracing and log collection for sensitive commands.

Use `--key-fd N` to read a key to EOF from an open non-TTY descriptor
(4096 bytes maximum). A key source
can be a pipe from a secret manager or a protected file. Descriptor 3 in the
examples below leaves stdin available for the message. An explicitly
selected descriptor takes precedence over `ENCIPHERR_KEY`. If reading or
validating it fails, the command fails. Avoid sharing the input stream
between key and message.

With no `--key-fd`, the CLI still supports `ENCIPHERR_KEY`. Inject it for
one invocation. Clearing it in the CLI cannot clear a parent shell's
environment or any history and logs. Surrounding key whitespace is trimmed.
Use the original padded URL-safe encoding. No password derivation is performed.

### Text input and output

```bash
encipherr encrypt text --stdin --key-fd 3 -q 3< /path/to/protected-key < message.txt > message.token
encipherr decrypt text --stdin --key-fd 3 -q 3< /path/to/protected-key < message.token
```

Use `--prompt` for a single hidden line on a TTY. Use `--stdin` for UTF-8
input with significant whitespace or multiple lines. Stdin accepts up to 16 MiB
of plaintext or 32 MiB of encoded ciphertext. For larger inputs use file mode.
Select one input source.
Legacy positional text arguments are joined with spaces and can appear in
process listings, shell history and logs. Reserve them for public samples.
Use `--` before positional input starting with a dash.

`-q` / `--quiet` suppresses banners and file status messages. The generated
key or encrypted token still goes to stdout. Quiet text decryption writes the
original UTF-8 bytes without adding a newline. Errors go to stderr. Protect
stdout and any files created by shell redirection.

## Files

```bash
encipherr encrypt file data.bin --bind-filename --key-fd 3 3< /path/to/protected-key
encipherr decrypt file data.bin.enc --bind-filename --strict --key-fd 3 3< /path/to/protected-key
```

By default encryption appends `.enc`. Decrypting `data.bin.enc` prefers
`data.bin` and falls back to `data.bin.dec` when the original exists.
Use `--output PATH` or `-o PATH` for an explicit destination. The default
commit fails if that destination already exists, including a concurrent
writer's output. `--overwrite` permits replacing an existing regular output.
File mode requires POSIX. Use distinct regular files and trusted local
directories. The input, output and immediate output directory must not be
symlinks. On macOS, the system path `/tmp` is handled as `/private/tmp`.
Aliases of the source are rejected. Staged output is private
(at most 0600). Choose a filesystem that supports
hard links for the default no-overwrite commit.

`--bind-filename` binds the encrypted file's basename as GCM AAD. Use it on
both commands. Moving to another directory is fine. Renaming the ciphertext
will cause verification to fail. Binding does not prevent replay of an older
file with the same name.

### Decryption policy

| Options | Behavior |
| --- | --- |
| Default | Authenticate ciphertexts up to 64 MiB in memory before writing plaintext. Stream larger files. |
| `--inmem-max MIB` | Set the ciphertext size threshold from 0 to 1024 MiB. Zero forces streaming. Budget extra RAM for plaintext and buffers. |
| `--strict` | Refuse a ciphertext above the threshold before staging plaintext. Combine with a positive memory limit. |

Streaming writes unverified plaintext to a private temporary file before
the final tag check. Authentication failure leaves the destination intact.
Use `--strict` when unauthenticated plaintext must stay off disk. Both modes
stage successful output in the destination directory. Normal failures and
handled interrupts clean up temporary files. A crash, power loss or SIGKILL
can leave temporary files behind. Use a private directory outside sync and
backup locations. Do not change inputs while an operation is running.

## Compatibility and tests

The 1.x wire format is unchanged (12-byte random nonce, ciphertext, 16-byte
GCM tag). Fernet data is unsupported. Use keys for moderate local workloads
and rotate them with your secret manager. This CLI keeps no nonce state.

```bash
encipherr encrypt --help
encipherr decrypt --help
uv run --locked python -m pytest -q
bash scripts/selftest.sh
```

[MIT](LICENSE) © 2026 KAKA
