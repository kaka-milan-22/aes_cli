# Encipherr-CLI

Chiffrement local AES-256-GCM pour le texte UTF-8 et les fichiers.

[English README](../README.md)

## Installation

Utilisez Python 3.13.11 ou ultérieur et uv. Le mode fichier nécessite POSIX. Installez une révision vérifiée du dépôt GitHub.

```bash
git clone https://github.com/kaka-milan-22/aes_cli.git
cd aes_cli
uv tool install .
encipherr --version
```

## Texte confidentiel

Faites cet essai dans Bash ou Zsh avec des données fictives. La clé disparaît à la fin du sous-shell. `--prompt` masque la saisie. Le déchiffrement envoie le texte en clair sur stdout.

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

`genkey` écrit sur stdout une clé aléatoire de 32 octets en Base64 URL-safe avec padding. Conservez les vraies clés en lieu sûr, séparément des données, avant le premier chiffrement. `--key-fd N` lit un flux distinct jusqu’à EOF (4096 octets maximum). En cas d’échec, la commande s’arrête sans utiliser `ENCIPHERR_KEY`. Sans FD, cette variable reste disponible pour une invocation ponctuelle.

`--stdin` préserve les espaces et les sauts de ligne. Limites de 16 MiB de texte clair et de 32 MiB de données encodées. `-q` supprime les messages d’état et conserve les données en sortie. Évitez les données sensibles dans les arguments, l’historique et les journaux.

```bash
encipherr encrypt text --stdin --key-fd 3 -q 3< /path/to/protected-key < message.txt > message.token
encipherr decrypt text --stdin --key-fd 3 -q 3< /path/to/protected-key < message.token
```

## Fichiers

```bash
encipherr encrypt file data.bin --bind-filename --key-fd 3 3< /path/to/protected-key
encipherr decrypt file data.bin.enc --bind-filename --strict --key-fd 3 3< /path/to/protected-key
```

Le chiffrement ajoute `.enc`. Si l’original existe, le déchiffrement ajoute `.dec`. Utilisez `-o PATH` pour choisir la destination. Choisissez un répertoire privé et des fichiers ordinaires sans liens symboliques. Le mode par défaut nécessite les liens physiques et empêche l’écrasement. `--overwrite` autorise le remplacement d’un autre fichier ordinaire. Avec `--bind-filename`, gardez le nom de base du fichier chiffré et utilisez l’option dans les deux commandes.

Jusqu’à 64 MiB, le fichier chiffré est vérifié en mémoire avant écriture. `--inmem-max MIB` fixe le seuil de 0 à 1024 MiB. La valeur 0 impose le traitement en flux. `--strict` refuse les fichiers dépassant le seuil. En flux, un fichier temporaire privé peut contenir des données non vérifiées. SIGKILL ou un arrêt brutal peuvent laisser des fichiers temporaires. Évitez les dossiers synchronisés.

```bash
encipherr encrypt --help
encipherr decrypt --help
```
