# Windows 兼容性检查结果

## 2. child_process 调用检查

## 3. 平台守卫检查

## 4. 路径和文件系统检查

## 5. Shell 脚本检查

### .sh 文件

- `./bin/lint.sh` — shebang: `#!/usr/bin/env bash` — PS1: ✗, CMD: ✗
- `./bin/setup.sh` — shebang: `#!/usr/bin/env bash` — PS1: ✗, CMD: ✗
- `./bin/test.sh` — shebang: `#!/usr/bin/env bash` — PS1: ✗, CMD: ✗

### .ps1 / .cmd 文件

未发现 .ps1 或 .cmd 文件。

## 6. 信号处理检查

## 7. 符号链接检查

## 8. CI/CD 配置检查

### GitHub Actions

| 工作流 | Runner | 排除 Windows? |
|--------|--------|--------------|
| `claude.yml` |     runs-on: ubuntu-latest | — 仅 Linux/macOS |
| `docker.yml` |     runs-on: ${{ matrix.runner }},    runs-on: ubuntu-latest | — 仅 Linux/macOS |
| `install-script.yml` |     runs-on: ubuntu-latest,        os: [ubuntu-latest, macos-latest, windows-latest],    runs-on: ${{ matrix.os }},    runs-on: ubuntu-latest,    runs-on: ubuntu-latest | ✓ 包含 Windows |
| `lint.yml` |     runs-on: ubuntu-latest,    runs-on: ubuntu-latest,    runs-on: ubuntu-latest | — 仅 Linux/macOS |
| `publish.yml` |     runs-on: ubuntu-latest,    runs-on: ubuntu-latest | — 仅 Linux/macOS |
| `stale-bot.yml` |     runs-on: ubuntu-latest | — 仅 Linux/macOS |
| `package.yaml` |     runs-on: ubuntu-latest,    runs-on: ${{ matrix.os }},        os: [ubuntu-latest, macos-latest, windows-latest] | ✓ 包含 Windows |
| `test.yaml` |     runs-on: ${{ matrix.os }},        os: [ubuntu-latest, macos-latest, windows-latest],          - os: ubuntu-latest,          - os: ubuntu-latest,          - os: ubuntu-latest | ✓ 包含 Windows |

## 9. Docker / 容器检查

- `./Dockerfile`
  基础镜像: FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

> 注意: Dockerfile 假定 Linux 容器环境，不会在 Windows 原生运行。

## 检查总结

以上为自动化扫描结果。AI 应结合脚本输出和源代码分析，生成完整的 Windows 兼容性报告。
