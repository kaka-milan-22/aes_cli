# Encipherr-CLI

Cifrado local AES-256-GCM para texto UTF-8 y archivos.

[English README](../README.md)

## Instalación

Se requiere Python 3.13.11 o posterior y uv. El modo de archivos requiere POSIX. Instala una revisión verificada del repositorio de GitHub.

```bash
git clone https://github.com/kaka-milan-22/aes_cli.git
cd aes_cli
uv tool install .
encipherr --version
```

## Texto privado

Prueba en Bash o Zsh con datos de ejemplo. La clave solo dura mientras se ejecuta el subshell. `--prompt` oculta lo que escribes. El descifrado envía el texto a stdout.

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

`genkey` escribe en stdout una clave aleatoria de 32 bytes en Base64 URL-safe con padding. Antes de cifrar datos reales, guarda la clave por separado en un lugar seguro. Con `--key-fd N` se lee un flujo independiente hasta EOF (máximo 4096 bytes). Si falla, no se usa `ENCIPHERR_KEY`. Sin FD puedes seguir pasando esa variable solo para una invocación.

`--stdin` conserva espacios y saltos de línea. Admite hasta 16 MiB de texto o 32 MiB de datos codificados. `-q` oculta los mensajes de estado y conserva la salida de datos. Evita exponer información privada en argumentos, historial o registros.

```bash
encipherr encrypt text --stdin --key-fd 3 -q 3< /path/to/protected-key < message.txt > message.token
encipherr decrypt text --stdin --key-fd 3 -q 3< /path/to/protected-key < message.token
```

## Archivos

```bash
encipherr encrypt file data.bin --bind-filename --key-fd 3 3< /path/to/protected-key
encipherr decrypt file data.bin.enc --bind-filename --strict --key-fd 3 3< /path/to/protected-key
```

El cifrado añade `.enc`. Si el original existe, el descifrado añade `.dec`. Usa `-o PATH` para elegir el destino. Utiliza directorios privados y archivos regulares sin enlaces simbólicos. El modo predeterminado requiere enlaces duros y evita sobrescrituras. `--overwrite` permite reemplazar otro archivo regular. Con `--bind-filename` mantén el nombre base del archivo cifrado y usa la opción en ambos comandos.

Hasta 64 MiB se verifica el archivo cifrado en memoria antes de escribir. `--inmem-max MIB` ajusta el límite de 0 a 1024 MiB. El valor 0 fuerza el procesamiento en flujo. `--strict` rechaza los archivos que superan el límite. En flujo puede haber datos sin verificar en un archivo temporal privado. SIGKILL o un fallo abrupto pueden dejar archivos temporales. Evita directorios sincronizados.

```bash
encipherr encrypt --help
encipherr decrypt --help
```
