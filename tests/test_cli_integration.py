"""Exercise the checked-out CLI with synthetic data in isolated processes."""

import base64
import os
from pathlib import Path
import signal
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, str(ROOT / "encipherr.py")]
KEY = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
ENV = {"ENCIPHERR_KEY": KEY, "PYTHONUTF8": "1"}
pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX fds and signals")


def cli(*args, env=ENV, data=b"", pass_fds=(), ok=True):
    result = subprocess.run(
        [*CLI, *args], input=data, capture_output=True, timeout=15,
        env=env, pass_fds=pass_fds, start_new_session=True,
    )
    assert (result.returncode == 0) == ok, result.stderr
    assert b"Traceback" not in result.stderr
    assert KEY.encode() not in result.stderr
    if not ok:
        assert result.stderr and not result.stdout
    return result


def test_private_text_with_separate_fd():
    private = "  第一行\r\n  --second line\n\n".encode()
    read_fd, write_fd = os.pipe()
    with os.fdopen(read_fd, "rb"):
        with os.fdopen(write_fd, "wb") as writer:
            writer.write(KEY.encode() + b"\n")
        result = cli(
            "encrypt", "text", "--stdin", "-q", "--key-fd", str(read_fd),
            data=private, pass_fds=(read_fd,), env={**ENV, "ENCIPHERR_KEY": "invalid"},
        )
    assert not result.stderr
    assert KEY.encode() not in result.stdout and private not in result.stdout
    assert private.decode() not in result.args
    assert len(result.stdout.splitlines()) == 1
    decoded = cli("decrypt", "text", "-q", "--stdin", data=result.stdout)
    assert decoded.stdout == private and not decoded.stderr


def test_private_input_fails_closed():
    private = b"private test data"
    for flags in [
        ["--stdin", "--key-fd", "0"],
        ["--prompt"],
        ["--stdin", "--prompt"],
        ["--stdin", "extra"],
    ]:
        result = cli("encrypt", "text", *flags, data=private, ok=False)
        assert private not in result.stderr
    # A bad explicit descriptor must never fall back to the valid environment key.
    cli("encrypt", "text", "sample", "--key-fd", "0", data=b"bad\n", ok=False)


@pytest.mark.parametrize("mode", [("--strict",), ("--inmem-max", "0")])
def test_failed_auth_preserves_existing_file(tmp_path, mode):
    src = tmp_path / "data"
    src.write_bytes(os.urandom(64 * 1024))
    cipher = tmp_path / "data.enc"
    target = tmp_path / "result"
    target.write_bytes(b"original")
    assert not cli("encrypt", "file", src, "--bind-filename", "-q").stdout
    assert cipher.stat().st_mode & 0o777 == 0o600
    args = ("decrypt", "file", cipher, *mode, "-o", target, "--overwrite", "-q")
    cli(*args, ok=False)  # missing filename binding
    assert target.read_bytes() == b"original"
    wrong_key = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    cli(*args, "--bind-filename", env={**ENV, "ENCIPHERR_KEY": wrong_key}, ok=False)
    assert target.read_bytes() == b"original"
    cli(*args, "--bind-filename")
    assert src.read_bytes() == target.read_bytes()
    assert target.stat().st_mode & 0o777 == 0o600
    cipher.write_bytes(cipher.read_bytes()[:-1])
    cli(*args, "--bind-filename", ok=False)
    assert src.read_bytes() == target.read_bytes()
    assert set(tmp_path.iterdir()) == {src, cipher, target}


# Synchronize at the first fsync of the staged output, before publication.
# A real signal here is deterministic even on fast machines and tiny inputs.
INTERRUPT = """
import encipherr, os, signal, sys
def interrupt(fd):
    os.write(2, b"staged\\n")
    os.kill(os.getpid(), getattr(signal, sys.argv[1]))
os.fsync = interrupt
raise SystemExit(encipherr.main(sys.argv[2:]))
"""


@pytest.mark.parametrize("sig", ["SIGINT", "SIGTERM"])
@pytest.mark.parametrize("maximum", ["0", "1"])
def test_cancelled_decryption_cleans_up(tmp_path, sig, maximum):
    source = tmp_path / "file"
    source.write_bytes(b"payload")
    cli("encrypt", "file", source)
    cipher = tmp_path / "file.enc"
    target = tmp_path / "output"
    target.write_bytes(b"keep")
    result = subprocess.run(
        [sys.executable, "-c", INTERRUPT, sig, "decrypt", "file", cipher,
         "--inmem-max", maximum, "-o", target, "--overwrite", "-q"],
        cwd=ROOT, env=ENV, capture_output=True, timeout=15,
    )
    assert b"staged" in result.stderr
    assert result.returncode == 128 + getattr(signal, sig)
    assert b"Traceback" not in result.stderr and not result.stdout
    assert target.read_bytes() == b"keep"
    assert set(tmp_path.iterdir()) == {source, cipher, target}


# Have both processes finish staging before either can commit, so an early
# exists() check on its own cannot make this test pass.
RACE = """
import encipherr, os, sys, time
from pathlib import Path
real = os.fsync
def rendezvous(fd):
    real(fd)
    os.fsync = real
    Path(sys.argv[1]).touch()
    deadline = time.monotonic() + 5
    while not Path(sys.argv[2]).exists():
        if time.monotonic() > deadline:
            raise RuntimeError("other writer did not reach fsync")
        time.sleep(0.01)
os.fsync = rendezvous
raise SystemExit(encipherr.main(sys.argv[3:]))
"""


def test_no_overwrite_two_writers(tmp_path):
    sources = [tmp_path / name for name in ("left", "right")]
    target = tmp_path / "shared.enc"
    markers = [tmp_path / name for name in ("ready1", "ready2")]
    writers = []
    try:
        for i, source in enumerate(sources):
            source.write_bytes(source.name.encode())
            writers.append(subprocess.Popen(
                [sys.executable, "-c", RACE, markers[i], markers[1-i], "encrypt",
                 "file", source, "-o", target, "-q"],
                cwd=ROOT, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            ))
        for writer in writers:
            out, err = writer.communicate(timeout=15)
            assert not out and b"Traceback" not in err
        assert all(marker.exists() for marker in markers)
        assert sorted(p.returncode for p in writers) == [0, 1]
        assert set(tmp_path.iterdir()) == {*sources, *markers, target}
        cli("decrypt", "file", target, "-q")
        winner = next(i for i, p in enumerate(writers) if p.returncode == 0)
        assert (tmp_path / "shared").read_bytes() == sources[winner].read_bytes()
    finally:
        for writer in writers:
            if writer.poll() is None:
                writer.kill()
                writer.wait()
