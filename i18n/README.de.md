# Encipherr-CLI

Lokale AES-256-GCM-Verschlüsselung für UTF-8-Text und Dateien.

[English README](../README.md)

## Installation

Python ab 3.13.11 und uv. Für den Dateimodus ist POSIX erforderlich. Installiere eine geprüfte Version aus dem GitHub-Repository.

```bash
git clone https://github.com/kaka-milan-22/aes_cli.git
cd aes_cli
uv tool install .
encipherr --version
```

## Privater Text

In Bash oder Zsh nur mit Testdaten ausprobieren. Der Schlüssel gilt nur für diese Subshell. Die Eingabe über `--prompt` bleibt verborgen. Beim Entschlüsseln erscheint der Klartext auf stdout.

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

`genkey` schreibt einen zufälligen Schlüssel mit 32 Bytes als URL-sicheres Base64 mit Padding auf stdout. Speichere echte Schlüssel vor der ersten Verwendung getrennt von den Daten. Verwende `--key-fd N` mit einem eigenen Datenstrom bis EOF (maximal 4096 Bytes). Bei einem Fehler gibt es keinen Rückgriff auf `ENCIPHERR_KEY`. Ohne FD ist die Umgebungsvariable weiterhin verfügbar. Übergib sie nur für einen Aufruf.

`--stdin` erhält Leerzeichen und Zeilenumbrüche. Die Grenzen sind 16 MiB für Klartext und 32 MiB für codierte Daten. `-q` entfernt Statusmeldungen, die Ausgabe bleibt erhalten. Sensible Daten gehören weder in Befehlsargumente noch in Protokolle.

```bash
encipherr encrypt text --stdin --key-fd 3 -q 3< /path/to/protected-key < message.txt > message.token
encipherr decrypt text --stdin --key-fd 3 -q 3< /path/to/protected-key < message.token
```

## Dateien

```bash
encipherr encrypt file data.bin --bind-filename --key-fd 3 3< /path/to/protected-key
encipherr decrypt file data.bin.enc --bind-filename --strict --key-fd 3 3< /path/to/protected-key
```

Standardmäßig entsteht eine `.enc`-Datei. Ist das Original noch vorhanden, erhält die entschlüsselte Datei die Endung `.dec`. Wähle mit `-o PATH` einen anderen Namen. Nutze private Verzeichnisse und reguläre Dateien ohne Symlinks. Die normale Ausgabe benötigt Hardlinks und überschreibt keine vorhandenen Dateien. `--overwrite` erlaubt das Ersetzen einer anderen regulären Datei. Bei `--bind-filename` muss der Basisname der verschlüsselten Datei gleich bleiben. Verwende die Option in beiden Richtungen.

Bis 64 MiB wird die verschlüsselte Datei vor dem Schreiben im Speicher geprüft. `--inmem-max MIB` setzt die Grenze auf 0 bis 1024 MiB. 0 erzwingt Streaming. Oberhalb der Grenze lehnt `--strict` die Entschlüsselung ab. Beim Streaming können ungeprüfte Daten in einer privaten temporären Datei liegen. SIGKILL oder ein Absturz kann Dateien hinterlassen. Vermeide synchronisierte Ordner.

```bash
encipherr encrypt --help
encipherr decrypt --help
```
