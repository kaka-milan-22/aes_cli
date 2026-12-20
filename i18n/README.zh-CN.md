# Encipherr-CLI

使用 AES-256-GCM 在本地加密和解密 UTF-8 文本与文件。CLI 命令为 `encipherr`，Python 包名为 `encipherr-cli`，仓库名为 `aes_cli`。

[English](../README.md) · [Español](README.es.md) · [Italiano](README.it.md) · [Deutsch](README.de.md) · [Français](README.fr.md)

## 安装

使用 Python 3.13.11 或更高版本和 uv。项目由 GitHub 分发。建议在确认源码版本后，从本地工作目录安装。

```bash
git clone https://github.com/kaka-milan-22/aes_cli.git
cd aes_cli
uv tool install .
encipherr --version
```

开发环境用 `uv sync --locked` 同步，在仓库内用 `uv run --locked encipherr` 调用当前版本。全局工具安装会独立解析依赖。

## 体验无回显输入

在私有 Bash 或 Zsh 终端中运行以下示例，输入一行测试文本。输入时不回显，解密后会将内容输出到终端。子 shell 退出后临时 key 随之丢弃，请勿用此示例保存真实数据。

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

### Key 管理

`genkey` 将 32 bytes 随机 key 编码为带 padding 的 URL-safe Base64 并写入 stdout。加密真实数据前，请将 key 存入可信的 secret manager，确认能取回，并与密文分开保存。丢失 key 后，CLI 无法恢复数据。

`--key-fd N` 从已打开的非 TTY file descriptor 读取至 EOF，最多 4096 bytes。可以使用 secret manager 提供的 pipe，也可以使用受保护文件。下方示例使用 FD 3，为消息保留 stdin。显式指定 FD 后，即使读取或校验失败也不会回退到环境变量。key 与消息请使用独立输入流。

省略 `--key-fd` 时仍可使用 `ENCIPHERR_KEY`，建议只为当前命令注入。CLI 无法清除父 shell 中已导出的 key、历史记录或日志。key 会去除首尾空白，随后严格检查 URL-safe Base64 和 padding。CLI 不接受密码作为 key。

## 文本模式

```bash
encipherr encrypt text --stdin --key-fd 3 -q 3< /path/to/protected-key < message.txt > message.token
encipherr decrypt text --stdin --key-fd 3 -q 3< /path/to/protected-key < message.token
```

`--prompt` 用于 TTY 单行无回显输入。`--stdin` 用于保留空格、换行的 UTF-8 文本，加密时最多 16 MiB，解密时最多读取 32 MiB 编码数据。大文件请使用 file 模式。一次只能选择一个输入来源。

旧版 positional 参数仍可用，多段参数用空格拼接。明文可能出现在进程列表、shell history 和日志中，只建议用于公开样例。以短横线开头的参数前加 `--`。

`-q` 或 `--quiet` 隐藏标题和文件状态。生成的 key 与加密 token 仍会写入 stdout，解密时按原始 UTF-8 内容输出，不追加换行。错误信息写入 stderr。妥善保护标准输出、重定向文件和 CI 日志，处理敏感数据时关闭 shell tracing。

## 文件模式

```bash
encipherr encrypt file data.bin --bind-filename --key-fd 3 3< /path/to/protected-key
encipherr decrypt file data.bin.enc --bind-filename --strict --key-fd 3 3< /path/to/protected-key
```

文件模式要求 POSIX 文件系统和可信的私有目录。加密默认追加 `.enc`。解密 `data.bin.enc` 默认输出 `data.bin`，若原文件存在则输出 `data.bin.dec`。使用 `--output PATH` 或 `-o PATH` 显式指定目标。

默认提交使用 hard link 防止覆盖，目标已存在或文件系统不支持时会失败。显式使用 `--overwrite` 才能替换已有的普通文件。输入输出必须是不同文件，不接受源文件别名、输入输出 symlink 或直接作为输出父目录的 symlink。macOS 的系统路径 `/tmp` 按 `/private/tmp` 处理。新文件权限最多为 `0600`。操作过程中请勿修改输入。

加密和解密时均可指定 `--bind-filename`，将密文 basename 绑定到 GCM AAD。绑定后解密必须使用同一选项并保留原 basename，可以移动目录。该选项无法阻止同名历史版本回放。

### 解密策略

| 选项 | 行为 |
| --- | --- |
| 默认 | 密文不超过 64 MiB 时先在内存中验证再写入，超出时走 streaming。 |
| `--inmem-max MIB` | 密文大小阈值，可设 0 至 1024 MiB。0 强制 streaming。实际内存还包括明文和其他 buffer。 |
| `--strict` | 超出阈值时拒绝解密，不创建临时明文。建议与正数阈值一起使用。 |

streaming 会在验证 GCM tag 前将数据写入私有临时文件，认证失败时不会替换目标。要求未验证明文不落盘时使用 `--strict`。两种模式都会在目标目录暂存成功输出。正常失败及已处理的中断会触发清理。SIGKILL、崩溃或断电仍可能留下临时文件。建议避开同步和自动备份目录。

## 兼容性与测试

沿用 1.x 格式（12-byte 随机 nonce、密文、16-byte GCM tag），不支持 Fernet。适用于本地、适量使用，CLI 不维护本地 nonce 状态。请通过 secret manager 管理 key 轮换。

```bash
encipherr encrypt --help
encipherr decrypt --help
uv run --locked python -m pytest -q
bash scripts/selftest.sh
```

[MIT](../LICENSE) © 2026 KAKA
