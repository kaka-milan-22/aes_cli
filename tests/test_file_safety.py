"""In-process file safety checks. Only use disposable, synthetic inputs."""

import io
import os
import signal
import stat

import pytest

import encipherr as cli

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX file safety")
KEY = os.urandom(32)


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "source"
    path.write_bytes(b"small test payload")
    return path


@pytest.mark.parametrize("alias", ["self", "hardlink", "symlink", "dangling", "fifo"])
def test_unsafe_target_is_never_overwritten(tmp_path, source, alias):
    target = tmp_path / "target"
    if alias == "self":
        target = source
    elif alias == "hardlink":
        target.hardlink_to(source)
    elif alias == "fifo":
        os.mkfifo(target)
    else:
        target.symlink_to(source if alias == "symlink" else tmp_path / "missing")
    before = target.lstat()
    with pytest.raises(cli.InputError):
        cli.encrypt_file_stream(source, target, KEY, overwrite=True)
    assert os.path.samestat(before, target.lstat())
    assert source.read_bytes() == b"small test payload"
    assert not list(tmp_path.glob(".encipherr_tmp_*"))


def test_nonregular_input_and_symlink_output_parent(tmp_path, source):
    link = tmp_path / "link"
    link.symlink_to(source)
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    for path in (link, fifo, tmp_path):
        with pytest.raises(cli.InputError):
            cli.encrypt_file_stream(path, tmp_path / "out", KEY)
    directory_link = tmp_path / "via-link"
    directory_link.symlink_to(tmp_path)
    with pytest.raises(cli.InputError):
        cli.encrypt_file_stream(source, directory_link / "out", KEY)
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("fault", [OSError, KeyboardInterrupt])
def test_cleanup_on_staging_failure(tmp_path, source, monkeypatch, fault):
    target = tmp_path / "out"
    target.write_bytes(b"keep")

    def fail(fd):
        assert stat.S_IMODE(os.fstat(fd).st_mode) == 0o600
        raise fault()

    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(fault):
        cli.encrypt_file_stream(source, target, KEY, overwrite=True)
    assert target.read_bytes() == b"keep"
    assert set(tmp_path.iterdir()) == {target, source}


def test_no_fallback_when_hard_links_are_unavailable(tmp_path, source, monkeypatch):
    target = tmp_path / "out"

    def unsupported(*args, **kwargs):
        raise OSError("no hard links")

    monkeypatch.setattr(os, "link", unsupported)
    with pytest.raises(OSError):
        cli.encrypt_file_stream(source, target, KEY)
    assert set(tmp_path.iterdir()) == {source}


def test_cleanup_failure_is_reported(tmp_path, source, monkeypatch):
    def denied(*args, **kwargs):
        raise PermissionError()

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", denied)
        patch.setattr(os, "unlink", denied)
        with pytest.raises(cli.InputError, match="clean up temporary output"):
            cli.encrypt_file_stream(source, tmp_path / "target", KEY)
    assert not (tmp_path / "target").exists()
    residue, = tmp_path.glob(".encipherr_tmp_*")
    residue.unlink()


def test_changed_input_cannot_publish(tmp_path, source, monkeypatch):
    replacement = tmp_path / "other"
    replacement.write_bytes(source.read_bytes())
    monkeypatch.setattr(os, "fsync", lambda fd: replacement.replace(source))
    with pytest.raises(cli.InputError, match="changed"):
        cli.encrypt_file_stream(source, tmp_path / "target", KEY)
    assert set(tmp_path.iterdir()) == {source}


def test_displaced_temporary_file_cannot_be_published_or_deleted(tmp_path, source, monkeypatch):
    def change_entry(fd):
        temp, = tmp_path.glob(".encipherr_tmp_*")
        temp.unlink()
        temp.write_bytes(b"unrelated")

    monkeypatch.setattr(os, "fsync", change_entry)
    target = tmp_path / "out"
    with pytest.raises(cli.InputError, match="temporary file changed"):
        cli.encrypt_file_stream(source, target, KEY)
    assert not target.exists()
    other, = tmp_path.glob(".encipherr_tmp_*")
    assert other.read_bytes() == b"unrelated"


def test_publish_and_cleanup_use_original_directory_fd(tmp_path, source, monkeypatch):
    parent = tmp_path / "parent"
    parent.mkdir()
    moved = tmp_path / "moved"
    sync = os.fsync

    def move_parent(fd):
        sync(fd)
        if stat.S_ISREG(os.fstat(fd).st_mode):
            parent.rename(moved)
            parent.mkdir()

    monkeypatch.setattr(os, "fsync", move_parent)
    cli.encrypt_file_stream(source, parent / "target", KEY)
    assert not list(parent.iterdir())
    assert list(moved.iterdir()) == [moved / "target"]
    assert cli.decrypt_bytes((moved / "target").read_bytes(), KEY) == source.read_bytes()


def test_strict_boundary(tmp_path, source, monkeypatch):
    blob = cli.encrypt_bytes(source.read_bytes(), KEY)
    source.write_bytes(blob)
    target = tmp_path / "target"
    cli.decrypt_file_stream(source, target, KEY, strict=True, inmem_max=len(blob))
    assert target.read_bytes() == b"small test payload"

    def reject_staging(*args, **kwargs):
        pytest.fail("strict must reject before staging")

    monkeypatch.setattr(cli, "_atomic_output", reject_staging)
    for threshold in (len(blob) - 1, 0, -1, (cli.MAX_INMEM_MIB + 1) * cli.MIB):
        with pytest.raises(cli.InputError):
            cli.decrypt_file_stream(source, target, KEY, overwrite=True,
                                    inmem_max=threshold, strict=True)
    assert target.read_bytes() == b"small test payload"


@pytest.mark.parametrize("size", [0, 1, 17, 513])
def test_streaming_and_memory_interoperate(tmp_path, size):
    data = os.urandom(size)
    source = tmp_path / "source"
    source.write_bytes(data)
    cipher = tmp_path / "cipher"
    aad = b"test file"
    cli.encrypt_file_stream(source, cipher, KEY, aad=aad, chunk_size=7)
    assert cli.decrypt_bytes(cipher.read_bytes(), KEY, aad) == data
    cipher.write_bytes(cli.encrypt_bytes(data, KEY, aad))
    target = tmp_path / "target"
    cli.decrypt_file_stream(cipher, target, KEY, aad=aad, chunk_size=5, inmem_max=0)
    assert target.read_bytes() == data


def test_reads_reject_early_eof_growth_and_invalid_chunk_sizes():
    with pytest.raises(cli.InputError, match="ended"):
        list(cli._chunks(io.BytesIO(b"abc"), 4, 2))
    with pytest.raises(cli.InputError, match="grew"):
        cli._check_end(io.BytesIO(b"x"))
    for size in (0, -1, 17 * cli.MIB):
        with pytest.raises(cli.InputError, match="Chunk"):
            list(cli._chunks(io.BytesIO(b"x"), 1, size))


def test_signal_handlers_restored_after_exception():
    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    with pytest.raises(KeyboardInterrupt):
        with cli._interrupt_handlers():
            raise KeyboardInterrupt()
    assert all(signal.getsignal(sig) == handler for sig, handler in handlers.items())
