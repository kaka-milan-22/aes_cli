"""Validation, diagnostics and key handling using synthetic data."""

import base64
import getpass
import io
import os
import sys
import warnings

import pytest

import encipherr as cli

KEY = os.urandom(32)
TOKEN = base64.urlsafe_b64encode(KEY)


def test_canonical_key_with_surrounding_whitespace():
    assert cli.decode_key("\u00a0 " + TOKEN.decode() + "\r\n") == KEY
    assert cli.decode_key(TOKEN + b"\n") == KEY
    for bad in (TOKEN + b"=", TOKEN[:-1], TOKEN[:2] + b"!" + TOKEN[2:],
                base64.b64encode(bytes([255]) * 32), b"\xff", b"AAAA"):
        with pytest.raises(cli.InputError):
            cli.decode_key(bad)


@pytest.mark.parametrize("bad", [b"AB==", b"+g==", b"/g==", b"AA===", b"AA==\n", b"A A=="])
def test_noncanonical_base64_is_rejected(bad):
    with pytest.raises(cli.InputError, match="Base64"):
        cli._decode_base64(bad, "Cipher text")


def test_key_fd_fragmentation_limit_and_removal(monkeypatch):
    args = cli.parser.parse_args(["encrypt", "text", "x", "--key-fd", "42"])
    monkeypatch.setattr(os, "isatty", lambda fd: False)
    monkeypatch.setenv("ENCIPHERR_KEY", "invalid")
    chunks = iter([TOKEN[:13], TOKEN[13:], b"\r\n", b""])
    monkeypatch.setattr(os, "read", lambda fd, size: next(chunks))
    assert cli.get_key(args) == KEY
    assert "ENCIPHERR_KEY" not in os.environ

    monkeypatch.setenv("ENCIPHERR_KEY", TOKEN.decode())
    monkeypatch.setattr(os, "read", lambda fd, size: b"x" * size)
    with pytest.raises(cli.InputError, match="exceeds"):
        cli.get_key(args)
    assert "ENCIPHERR_KEY" not in os.environ
    monkeypatch.setattr(os, "isatty", lambda fd: True)
    with pytest.raises(cli.InputError, match="TTY"):
        cli.get_key(args)


def test_prompt_fails_before_echo_fallback(monkeypatch, capsys):
    def fallback(prompt):
        warnings.warn("no echo control", getpass.GetPassWarning)
        pytest.fail("echo fallback was not stopped")

    monkeypatch.setenv("ENCIPHERR_KEY", TOKEN.decode())
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(getpass, "getpass", fallback)
    with pytest.raises(SystemExit) as error:
        cli.main(["encrypt", "text", "--prompt"])
    assert error.value.code == 1
    captured = capsys.readouterr()
    assert "TTY" in captured.err and not captured.out


def test_bounded_input_requires_eof():
    assert cli._read_limited(io.BytesIO(b"abc").read, 3, "Text") == b"abc"
    with pytest.raises(cli.InputError, match="exceeds"):
        cli._read_limited(io.BytesIO(b"abcd").read, 3, "Text")
    fragments = iter([b"a", None])
    with pytest.raises(cli.InputError, match="not ready"):
        cli._read_limited(lambda n: next(fragments), 3, "Text")


@pytest.mark.parametrize("options", [
    ["encrypt", "text", "--std", "PRIVATE"],
    ["encrypt", "text", "--prompt", "PRIVATE"],
    ["decrypt", "text", "--strict", "PRIVATE"],
    ["encrypt", "file", "--over", "PRIVATE"],
    ["decrypt", "file", "PRIVATE", "--inmem-max", "-1"],
    ["decrypt", "file", "PRIVATE", "--inmem-max", "1025"],
    ["decrypt", "file", "PRIVATE", "--key-fd", "PRIVATE"],
])
def test_invalid_cli_never_reprints_values(options, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(options)
    assert exc.value.code == 2
    result = capsys.readouterr()
    assert result.err and "PRIVATE" not in result.err and not result.out


@pytest.mark.parametrize("command", ["encrypt", "decrypt"])
def test_missing_text_shows_only_supported_inputs(command, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main([command, "text"])
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "--stdin" in error
    assert ("--prompt" in error) == (command == "encrypt")


def test_invalid_stdin_is_not_printed(monkeypatch, capsys):
    monkeypatch.setenv("ENCIPHERR_KEY", TOKEN.decode())
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"PRIVATE\xff")))
    with pytest.raises(SystemExit):
        cli.main(["encrypt", "text", "--stdin"])
    result = capsys.readouterr()
    assert not result.out and "UTF-8" in result.err and "PRIVATE" not in result.err


def test_quiet_key_and_legacy_text(monkeypatch, capsys):
    cli.main(["-q", "genkey"])
    captured = capsys.readouterr()
    assert not captured.err and len(cli.decode_key(captured.out)) == 32
    monkeypatch.setenv("ENCIPHERR_KEY", TOKEN.decode())
    cli.main(["encrypt", "TEXT", "--", "-old", "syntax"])
    assert "ENCIPHERR_KEY" not in os.environ
    header, token, footer = capsys.readouterr().out.splitlines()
    assert "Encrypted start" in header and "Encrypted end" in footer
    assert cli.decrypt_bytes(base64.urlsafe_b64decode(token), KEY) == b"-old syntax"


def test_control_characters_in_paths_are_escaped(tmp_path, monkeypatch, capsys):
    path = tmp_path / "data\n\x1b[31m"
    path.write_bytes(b"content")
    monkeypatch.setenv("ENCIPHERR_KEY", TOKEN.decode())
    cli.main(["encrypt", "file", str(path)])
    output = capsys.readouterr().out
    assert len(output.splitlines()) == 1
    assert "\x1b" not in output and repr(str(path)) in output
