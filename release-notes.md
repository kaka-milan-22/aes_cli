# Release Notes

## v1.4.0 — safer file and text handling

Use `encrypt text --prompt` for private interactive input or `--stdin` for pipes.
Read a key from a separate descriptor with `--key-fd N`. Use `decrypt file --strict`
to require authentication before writing any plaintext. Existing 1.x ciphertexts
keep their original format.

File operations require POSIX and reject symlinks and input aliases. The default
no-overwrite path requires hard links. Review [file handling](README.md#files)
and [compatibility changes](CHANGELOG.md) before upgrading automation.

## v1.0.0 first stable version
- A lot of bugs have been fixed
- Optimizing and improving code readability.
- Simple usage;big change in the way encipherr-cli is operated and well documented in help section.

## v0.1.0-alpha
- First alpha release of encipherr-cli.
