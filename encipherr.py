#!/usr/bin/python3
"""Encipherr-CLI. POSIX file operations require trusted parent directories."""

from __future__ import annotations

import argparse
import base64
import binascii
import errno
import getpass
import os
import signal
import stat
import sys
import threading
import warnings
from contextlib import ExitStack, contextmanager, suppress
from importlib.metadata import PackageNotFoundError, version
from typing import BinaryIO, Callable, Iterator

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

try:
    VERSION = version("encipherr-cli")
except PackageNotFoundError:
    VERSION = "0.0.0+local"

MIB = 1024 * 1024
INMEM_VERIFY_MAX = 64 * MIB
MAX_INMEM_MIB = 1024
MAX_KEY_BYTES = 4096
MAX_TEXT_BYTES = 16 * MIB
_INTERRUPTS = (signal.SIGINT, signal.SIGTERM)


class InputError(ValueError):
    """A diagnostic safe to print without echoing input data."""


def _decode_base64(token: bytes, label: str) -> bytes:
    error = f"{label} must be canonical URL-safe Base64."
    # With altchars, older Python accepts the standard alphabet and 3.15 warns.
    if b"+" in token or b"/" in token:
        raise InputError(error)
    try:
        decoded = base64.b64decode(token, altchars=b"-_", validate=True)
    except binascii.Error:
        raise InputError(error) from None
    # Round-trip to reject excess padding and nonzero pad bits.
    if base64.urlsafe_b64encode(decoded) != token:
        raise InputError(error)
    return decoded


def decode_key(key: bytes | str) -> bytes:
    try:
        text = key.decode("utf-8") if isinstance(key, bytes) else key
        token = text.strip().encode("ascii")
    except UnicodeError:
        raise InputError("Key must be URL-safe Base64.") from None
    decoded = _decode_base64(token, "Key")
    if len(decoded) != 32:
        raise InputError("Decoded key must be exactly 32 bytes. Use genkey.")
    return decoded


def _read_limited(read: Callable[[int], bytes | str | None], limit: int, label: str) -> bytes:
    """Read through EOF, including fragmented pipe writes. Never accept a partial read."""
    data = bytearray()
    while len(data) <= limit:
        chunk = read(min(MIB, limit + 1 - len(data)))
        if chunk is None:
            raise InputError(f"{label} input is not ready.")
        if not chunk:
            return bytes(data)
        data.extend(chunk.encode("utf-8") if isinstance(chunk, str) else chunk)
    raise InputError(f"{label} input exceeds {limit} bytes.")


def get_key(args: argparse.Namespace) -> bytes:
    """Consume one key. A requested fd is authoritative, including on failure."""
    env_key = os.environ.pop("ENCIPHERR_KEY", None)
    fd = args.key_fd
    if fd is None:
        if not env_key:
            raise InputError("No encryption key provided. Use --key-fd or ENCIPHERR_KEY.")
        return decode_key(env_key)
    del env_key
    try:
        if (args.stdin or args.prompt) and (
            fd == 0 or os.path.samestat(os.fstat(fd), os.fstat(0))
        ):
            raise InputError("--key-fd cannot share stdin with --stdin or --prompt.")
        if os.isatty(fd):
            raise InputError("--key-fd requires a non-TTY descriptor.")
        data = _read_limited(lambda size: os.read(fd, size), MAX_KEY_BYTES, "--key-fd")
    except (OSError, OverflowError):
        raise InputError("Cannot read key from --key-fd.") from None
    return decode_key(data)


def encrypted_output_path(path: str) -> str:
    return path + ".enc"


def decrypted_output_path(path: str) -> str:
    if path.endswith(".enc"):
        candidate = path[:-4]
        if os.path.basename(candidate) and not os.path.lexists(candidate):
            return candidate
        return candidate + ".dec"
    return path + ".dec"


def _filename_aad(path: str) -> bytes:
    """Bind the encrypted basename, so moving to another directory still works."""
    return os.path.basename(path).encode("utf-8")


def encrypt_bytes(data: bytes, raw_key: bytes, aad: bytes | None = None) -> bytes:
    """Wire format remains nonce(12) + ciphertext + tag(16)."""
    nonce = os.urandom(12)
    return nonce + AESGCM(raw_key).encrypt(nonce, data, aad)


def decrypt_bytes(data: bytes, raw_key: bytes, aad: bytes | None = None) -> bytes:
    if len(data) < 28:
        raise InputError("Cipher data too short: need at least 28 bytes.")
    # A contiguous view avoids duplicating the entire ciphertext before decryption.
    return AESGCM(raw_key).decrypt(data[:12], memoryview(data)[12:], aad)


@contextmanager
def _interrupt_handlers() -> Iterator[None]:
    """Unwind the CLI's context managers on SIGINT and SIGTERM."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def interrupt(signum, frame):
        raise KeyboardInterrupt(signum)

    with ExitStack() as stack:
        for sig in _INTERRUPTS:
            previous = signal.signal(sig, interrupt)
            stack.callback(signal.signal, sig, previous)
        yield


@contextmanager
def _defer_interrupts() -> Iterator[None]:
    """Do not interrupt the gap between O_EXCL creation and registering cleanup."""
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, _INTERRUPTS)
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


def _check_output(parent: int, name: str, source: os.stat_result, overwrite: bool) -> None:
    try:
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(current.st_mode):
        raise InputError("Output symlink is not allowed.")
    if not stat.S_ISREG(current.st_mode):
        raise InputError("Output must be a regular file.")
    if os.path.samestat(source, current):
        raise InputError("Input and output refer to the same file.")
    if not overwrite:
        raise FileExistsError("Output already exists.")


@contextmanager
def _open_files(
    input_path: str, output_path: str, overwrite: bool
) -> Iterator[tuple[BinaryIO, os.stat_result, int, str]]:
    """Open input once. Keep the destination parent pinned throughout the operation."""
    if (os.name != "posix" or not hasattr(os, "O_NOFOLLOW")
            or not hasattr(os, "O_DIRECTORY") or not hasattr(signal, "pthread_sigmask")):
        raise InputError("File mode requires POSIX support for safe file operations.")
    directory, name = os.path.split(output_path)
    if name in ("", ".", ".."):
        raise InputError("Output must name a file.")
    with ExitStack() as stack:
        try:
            fd = os.open(input_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise InputError("Input symlink is not allowed.") from None
            raise
        stack.callback(os.close, fd)
        original = os.fstat(fd)
        if not stat.S_ISREG(original.st_mode):
            raise InputError("Input must be a regular file.")
        source = stack.enter_context(os.fdopen(fd, "rb", closefd=False))
        # macOS provides /tmp as a system symlink. Open the fixed directory
        # directly rather than relaxing O_NOFOLLOW for arbitrary symlinks.
        if sys.platform == "darwin" and directory == "/tmp":
            directory = "/private/tmp"
        try:
            parent = os.open(directory or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise InputError("Output parent must be a directory, not a symlink.") from None
            raise
        stack.callback(os.close, parent)
        _check_output(parent, name, original, overwrite)
        yield source, original, parent, name


def _unchanged(path: str, original: os.stat_result) -> None:
    current = os.stat(path, follow_symlinks=False)
    if not os.path.samestat(current, original) or (
        current.st_size, current.st_mtime_ns, current.st_ctime_ns
    ) != (original.st_size, original.st_mtime_ns, original.st_ctime_ns):
        raise InputError("Input file changed during processing.")


@contextmanager
def _atomic_output(
    parent: int, name: str, input_path: str, original: os.stat_result, overwrite: bool
) -> Iterator[BinaryIO]:
    """Stage privately. Never retry a failed exclusive link with replace."""
    temp = ".encipherr_tmp_" + os.urandom(16).hex()
    fd = None
    try:
        with _defer_interrupts():
            fd = os.open(
                temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600, dir_fd=parent,
            )
        with os.fdopen(fd, "wb", closefd=False) as out:
            yield out
            out.flush()
            os.fsync(fd)
        _unchanged(input_path, original)
        _check_output(parent, name, original, overwrite)
        staged = os.fstat(fd)
        if staged.st_nlink != 1 or not os.path.samestat(
            staged, os.stat(temp, dir_fd=parent, follow_symlinks=False)
        ):
            raise InputError("Output temporary file changed during processing.")
        if overwrite:
            os.replace(temp, name, src_dir_fd=parent, dst_dir_fd=parent)
        else:
            os.link(temp, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
    finally:
        if fd is not None:
            with _defer_interrupts():
                try:
                    with suppress(FileNotFoundError):
                        entry = os.stat(temp, dir_fd=parent, follow_symlinks=False)
                        if os.path.samestat(os.fstat(fd), entry):
                            os.unlink(temp, dir_fd=parent)
                except OSError:
                    raise InputError(
                        "Could not clean up temporary output. Check the destination directory."
                    ) from None
                finally:
                    os.close(fd)
    try:
        os.fsync(parent)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.ENOTSUP):
            raise InputError("Output was published but syncing its directory failed.") from None


def _read_exact(source: BinaryIO, length: int) -> bytes:
    chunk = source.read(length)
    if len(chunk) != length:
        raise InputError("Input file changed or ended unexpectedly.")
    return chunk


def _chunks(source: BinaryIO, remaining: int, chunk_size: int) -> Iterator[bytes]:
    if not 0 < chunk_size <= 16 * MIB:
        raise InputError("Chunk size must be between 1 byte and 16 MiB.")
    while remaining:
        chunk = _read_exact(source, min(chunk_size, remaining))
        remaining -= len(chunk)
        yield chunk


def _check_end(source: BinaryIO) -> None:
    if source.read(1):
        raise InputError("Input file grew during processing.")


def encrypt_file_stream(
    input_path: str,
    output_path: str,
    raw_key: bytes,
    *,
    aad: bytes | None = None,
    chunk_size: int = MIB,
    overwrite: bool = False,
) -> None:
    with _open_files(input_path, output_path, overwrite) as (source, info, parent, name):
        nonce = os.urandom(12)
        encryptor = Cipher(algorithms.AES(raw_key), modes.GCM(nonce)).encryptor()
        if aad is not None:
            encryptor.authenticate_additional_data(aad)
        with _atomic_output(parent, name, input_path, info, overwrite) as out:
            out.write(nonce)
            for chunk in _chunks(source, info.st_size, chunk_size):
                out.write(encryptor.update(chunk))
            _check_end(source)
            out.write(encryptor.finalize())
            out.write(encryptor.tag)


def decrypt_file_stream(
    input_path: str,
    output_path: str,
    raw_key: bytes,
    *,
    aad: bytes | None = None,
    chunk_size: int = MIB,
    inmem_max: int | None = None,
    overwrite: bool = False,
    strict: bool = False,
) -> None:
    """Verify small files before staging. Strict mode forbids streaming plaintext."""
    threshold = INMEM_VERIFY_MAX if inmem_max is None else inmem_max
    if not 0 <= threshold <= MAX_INMEM_MIB * MIB:
        raise InputError(f"--inmem-max must be between 0 and {MAX_INMEM_MIB} MiB.")
    with _open_files(input_path, output_path, overwrite) as (source, info, parent, name):
        size = info.st_size
        if size < 28:
            raise InputError("Cipher file is too short.")
        if size <= threshold:
            blob = _read_exact(source, size)
            _check_end(source)
            plaintext = decrypt_bytes(blob, raw_key, aad)
            del blob
            with _atomic_output(parent, name, input_path, info, overwrite) as out:
                out.write(plaintext)
            return
        if strict:
            raise InputError("Cipher file exceeds --inmem-max. --strict forbids streaming.")

        nonce = _read_exact(source, 12)
        decryptor = Cipher(algorithms.AES(raw_key), modes.GCM(nonce)).decryptor()
        if aad is not None:
            decryptor.authenticate_additional_data(aad)
        with _atomic_output(parent, name, input_path, info, overwrite) as out:
            for chunk in _chunks(source, size - 28, chunk_size):
                out.write(decryptor.update(chunk))
            tag = _read_exact(source, 16)
            _check_end(source)
            out.write(decryptor.finalize_with_tag(tag))


def _read_text(args: argparse.Namespace) -> bytes:
    if args.prompt:
        if sys.stdin is None or not sys.stdin.isatty():
            raise InputError("--prompt requires a TTY with echo disabled.")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                return getpass.getpass("Plaintext: ").encode("utf-8")
            except (getpass.GetPassWarning, EOFError, OSError):
                raise InputError("Unable to read hidden input from the TTY.") from None
    if not args.stdin:
        return " ".join(args.input).encode("utf-8")
    limit = MAX_TEXT_BYTES if args.command == "encrypt" else 2 * MAX_TEXT_BYTES
    stream = getattr(sys.stdin, "buffer", sys.stdin)
    if stream is None:
        raise InputError("Standard input is unavailable.")
    data = _read_limited(stream.read, limit, "Text")
    if args.command == "decrypt":
        # Permit one line ending from the token writer, not arbitrary whitespace.
        return data.removesuffix(b"\r\n" if data.endswith(b"\r\n") else b"\n")
    data.decode("utf-8")  # Validate without performing universal newline conversion.
    return data


def _text_cmd(args: argparse.Namespace, raw_key: bytes) -> None:
    data = _read_text(args)
    if args.command == "encrypt":
        token = base64.urlsafe_b64encode(encrypt_bytes(data, raw_key)).decode("ascii")
        if not args.quiet:
            print("----- Encrypted start -----")
        print(token)
        if not args.quiet:
            print("----- Encrypted end -----")
    else:
        plaintext = decrypt_bytes(_decode_base64(data, "Cipher text"), raw_key)
        text = plaintext.decode("utf-8")
        if args.quiet and hasattr(sys.stdout, "buffer"):
            sys.stdout.buffer.write(plaintext)
        elif args.quiet:
            sys.stdout.write(text)
        else:
            print("----- decrypted text -----")
            print(text)


def _file_cmd(args: argparse.Namespace, raw_key: bytes) -> None:
    source = args.input[0]
    encrypt = args.command == "encrypt"
    output = args.output
    if output is None:
        output = encrypted_output_path(source) if encrypt else decrypted_output_path(source)
    aad = _filename_aad(output if encrypt else source) if args.bind_filename else None
    if encrypt:
        encrypt_file_stream(source, output, raw_key, aad=aad, overwrite=args.overwrite)
    else:
        threshold = args.inmem_max * MIB if args.inmem_max is not None else None
        decrypt_file_stream(
            source, output, raw_key, aad=aad, overwrite=args.overwrite,
            inmem_max=threshold, strict=args.strict,
        )
    if not args.quiet:
        action = "Encrypted" if encrypt else "Decrypted"
        print(f"{action}: {source!r} -> {output!r}")
        if encrypt and args.bind_filename:
            print("  (bound to filename, decrypt with --bind-filename and the same basename)")


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse includes unrecognized arguments and invalid values verbatim.
        self.print_usage(sys.stderr)
        self.exit(2, "Error: Invalid arguments. See --help (use -- before leading dashes).\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        allow_abbrev=False,
        description=f"Encipherr-CLI {VERSION}",
        epilog="Use --key-fd or ENCIPHERR_KEY. Prefer --stdin or --prompt over plaintext in argv.",
    )
    parser.add_argument("--version", action="version", version="%(prog)s " + VERSION)
    parser.add_argument("-q", "--quiet", action="store_true", help="Show only data and errors.")
    commands = parser.add_subparsers(dest="command")
    descriptions = {
        "genkey": "Write a random key to stdout.",
        "encrypt": "Encrypt text or a file.",
        "decrypt": "Decrypt text or a file.",
    }
    for command, description in descriptions.items():
        sub = commands.add_parser(command, allow_abbrev=False, help=description)
        sub.add_argument("-q", "--quiet", action="store_true", default=argparse.SUPPRESS,
                         help="Suppress status messages and text banners.")
        if command == "genkey":
            continue
        sub.add_argument("mode", type=str.lower, choices=["text", "file"])
        sub.add_argument("input", nargs="*", help="File path or text. Prefix leading dashes with --.")
        sub.add_argument("--key-fd", type=int, metavar="FD",
                         help="Read key to EOF from FD instead of ENCIPHERR_KEY (max 4096 bytes).")
        sub.add_argument("--stdin", action="store_true", help="Read UTF-8 text from stdin.")
        sub.add_argument("--output", "-o", metavar="PATH", help="Explicit file output.")
        sub.add_argument("--overwrite", action="store_true", help="Replace an existing regular file.")
        sub.add_argument("--bind-filename", action="store_true",
                         help="Bind the encrypted file's basename as GCM AAD.")
        if command == "encrypt":
            sub.add_argument("--prompt", action="store_true", help="Read one hidden line from a TTY.")
            sub.set_defaults(inmem_max=None, strict=False)
        else:
            sub.set_defaults(prompt=False)
            sub.add_argument("--inmem-max", type=int, metavar="MIB",
                             help="File memory threshold in MiB (0–1024, default 64). 0 always streams.")
            sub.add_argument("--strict", action="store_true",
                             help="Reject files over the threshold instead of streaming plaintext.")
    return parser


parser = _build_parser()


def _validate_args(args: argparse.Namespace) -> None:
    if args.key_fd is not None and args.key_fd < 0:
        raise InputError("--key-fd must be nonnegative.")
    if args.mode == "file":
        if args.stdin or args.prompt:
            raise InputError("--stdin and --prompt are only valid in text mode.")
        if len(args.input) != 1:
            raise InputError("File mode expects exactly one path argument.")
        if args.inmem_max is not None and not 0 <= args.inmem_max <= MAX_INMEM_MIB:
            raise InputError(f"--inmem-max must be between 0 and {MAX_INMEM_MIB} MiB.")
    else:
        if (args.output is not None or args.overwrite or args.bind_filename
                or args.inmem_max is not None or args.strict):
            raise InputError("--output, --overwrite, --bind-filename, --strict and --inmem-max require file mode.")
        if sum((bool(args.input), args.stdin, args.prompt)) != 1:
            options = ("text arguments, --stdin or --prompt" if args.command == "encrypt"
                       else "text arguments or --stdin")
            raise InputError(f"Choose exactly one input source: {options}.")


def main(argv: list[str] | None = None) -> int:
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help(sys.stderr)
        return 1
    if args.command == "genkey":
        if not args.quiet:
            print("your random generated key:", file=sys.stderr)
        print(base64.urlsafe_b64encode(os.urandom(32)).decode("ascii"))
        return 0
    try:
        _validate_args(args)
    except InputError as exc:
        parser.exit(2, f"Error: {exc}\n")

    try:
        with _interrupt_handlers():
            raw_key = get_key(args)
            if args.mode == "file":
                _file_cmd(args, raw_key)
            else:
                _text_cmd(args, raw_key)
        return 0
    except KeyboardInterrupt as exc:
        code = 143 if exc.args == (signal.SIGTERM,) else 130
        parser.exit(code, "Error: Interrupted.\n")
    except InputError as exc:
        message = str(exc)
    except InvalidTag:
        message = "Decryption failed. Wrong key or invalid/corrupted data."
        if args.bind_filename:
            message += " If the filename does not match, restore the original name."
    except UnicodeError:
        message = "Invalid UTF-8 text or filename."
    except FileExistsError:
        message = "Output file already exists."
    except FileNotFoundError:
        message = "Input file or directory not found."
    except PermissionError:
        message = "Permission denied while reading/writing file."
    except NotImplementedError:
        message = "Platform does not support required safe file operations."
    except OSError as exc:
        message = f"I/O operation failed ({errno.errorcode.get(exc.errno, 'unknown error')})."
    except (OverflowError, ValueError, MemoryError):
        message = "Invalid input or data too large."
    parser.exit(1, f"Error: {message}\n")


if __name__ == "__main__":
    raise SystemExit(main())
