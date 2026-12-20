# Encipherr-CLI

Cifratura locale AES-256-GCM per testo UTF-8 e file.

[English README](../README.md)

## Installazione

Usa Python 3.13.11 o successivo e uv. La modalità file richiede POSIX. Installa una revisione verificata del repository GitHub.

```bash
git clone https://github.com/kaka-milan-22/aes_cli.git
cd aes_cli
uv tool install .
encipherr --version
```

## Testo privato

Prova in Bash o Zsh con dati di esempio. La chiave viene scartata all’uscita dalla subshell. `--prompt` nasconde il testo digitato. La decifratura scrive il testo in chiaro su stdout.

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

`genkey` scrive su stdout una chiave casuale di 32 byte in Base64 URL-safe con padding. Prima di cifrare dati reali, conserva la chiave in un luogo sicuro separato dai dati. `--key-fd N` legge da un flusso indipendente fino a EOF (massimo 4096 byte). In caso di errore non utilizza `ENCIPHERR_KEY`. Senza FD puoi ancora passare questa variabile per una sola invocazione.

`--stdin` conserva spazi e interruzioni di riga. Accetta fino a 16 MiB di testo in chiaro o 32 MiB di dati codificati. `-q` nasconde i messaggi di stato e mantiene i dati in uscita. Evita i dati sensibili negli argomenti, nella cronologia e nei log.

```bash
encipherr encrypt text --stdin --key-fd 3 -q 3< /path/to/protected-key < message.txt > message.token
encipherr decrypt text --stdin --key-fd 3 -q 3< /path/to/protected-key < message.token
```

## File

```bash
encipherr encrypt file data.bin --bind-filename --key-fd 3 3< /path/to/protected-key
encipherr decrypt file data.bin.enc --bind-filename --strict --key-fd 3 3< /path/to/protected-key
```

La cifratura aggiunge `.enc`. Se l’originale esiste, la decifratura aggiunge `.dec`. Usa `-o PATH` per scegliere la destinazione. Usa cartelle private e file regolari senza link simbolici. La modalità predefinita richiede hard link e impedisce la sovrascrittura. `--overwrite` permette di sostituire un altro file regolare. Con `--bind-filename`, mantieni il nome base del file cifrato e usa l’opzione in entrambi i comandi.

Fino a 64 MiB il file cifrato viene verificato in memoria prima della scrittura. `--inmem-max MIB` imposta la soglia tra 0 e 1024 MiB. Il valore 0 forza lo streaming. `--strict` rifiuta i file che superano la soglia. In streaming, dati non verificati possono essere scritti in un file temporaneo privato. SIGKILL o un arresto improvviso possono lasciare file temporanei. Evita cartelle sincronizzate.

```bash
encipherr encrypt --help
encipherr decrypt --help
```
