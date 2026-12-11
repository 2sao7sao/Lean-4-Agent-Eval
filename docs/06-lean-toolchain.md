# Lean 4 工具链：安装、诊断与自动化验证（实测）

> **版本基准**：Lean 4.35.0 / Lake 5.0.0 / elan 4.2.4，macOS 26.7.1 arm64（Apple Silicon）。
> **本文定位**：把「装工具链 → 跑通编译 → 解析诊断 → 审计公理 → 接进评估器 / CI」这条链路讲清楚，所有结论都有本机实测证据。
> **证据来源**：
> - 原始采集：`leanenv/smoke_results.json`（2026-11-16T15:25:47+08:00，17 个用例，含命令、退出码、stdout/stderr、耗时）；
> - 一键脚本：`scripts/install_lean.sh`、`scripts/lean_smoke.sh`、`scripts/run_demo.sh`（2026-11-16 15:31–15:39 实测，退出码见 §10）；
> - 代码事实：`lean_eval/lean_runner.py`（评估器的 Lean 内核后端）。
> **配套阅读**：Lean 语言与公理审计入门见 [docs/01](01-lean4-primer.md) §5；生态与 benchmark 见 [docs/03](03-ecosystem-and-eval.md)。
>
> 本文中标注「实测」的行都可在 §10 用三条命令复现；「已采集」指取自 `smoke_results.json`。若你的机器 / 版本不同，数字会变，但**格式与语义不变**。

## 目录

1. [实测环境与版本事实](#1-实测环境与版本事实)
2. [安装：elan + Lean（幂等）](#2-安装elan--lean幂等)
3. [leanenv 项目结构与常用命令](#3-leanenv-项目结构与常用命令)
4. [诊断格式、输出流与退出码](#4-诊断格式输出流与退出码)
5. [公理审计 #print axioms 的真实输出](#5-公理审计-print-axioms-的真实输出)
6. [超时与资源限制](#6-超时与资源限制)
7. [CI 与沙箱注意事项](#7-ci-与沙箱注意事项)
8. [与 lean_eval 的集成方式](#8-与-lean_eval-的集成方式)
9. [排障速查表](#9-排障速查表)
10. [一键验证（本仓库收尾）](#10-一键验证本仓库收尾)
- [附录 A：命令速查表](#附录-a命令速查表)
- [附录 B：证据清单与复现方式](#附录-b证据清单与复现方式)

---

## 1. 实测环境与版本事实

### 1.1 平台与工具链

| 项 | 实测值 | 说明 |
| --- | --- | --- |
| 平台 | macOS 26.7.1，arm64，10 CPU | 采集时系统负载 5.62 / 12.04 / 8.47（1/5/15 min），wall time 偏大，参考时优先看 cpu_ms |
| Python | 3.13.18 | 仅评估器需要；Lean 工具链本身不依赖 Python |
| Lean | `Lean (version 4.35.0, arm64-apple-darwin24.6.0, commit eb6cafb7290e8bd5f2937522d8d804f58f02bafc, Release)` | 来自 `lean --version` |
| Lake | `Lake version 5.0.0-src+eb6cafb (Lean version 4.35.0)` | 来自 `lake --version` |
| elan | `elan 4.2.4 (227caca13 2026-08-25)` | 版本管理器 |
| 请求的工具链 | `leanprover/lean4:stable` | 已解析为固定版本 |
| elan show | `leanprover/lean4:v4.35.0 (resolved from default 'leanprover/lean4:stable')` | 注意 **stable 是移动目标** |
| githash | `eb6cafb7290e8bd5f2937522d8d804f58f02bafc` | 来自 `lean --githash` |

### 1.2 路径与磁盘

| 项 | 值 | 说明 |
| --- | --- | --- |
| `ELAN_HOME` | `$HOME/.elan`（本机 `/Users/<user>/.elan`） | 所有 elan 状态都在这里 |
| 可执行文件目录 | `$ELAN_HOME/bin` | `lean` / `lake` / `elan` / `leanchecker` 等代理 |
| 工具链目录 | `$ELAN_HOME/toolchains/leanprover--lean4---v4.35.0` | 即 `lean --print-prefix` 的输出 |
| 标准库 olean | `$ELAN_HOME/toolchains/leanprover--lean4---v4.35.0/lib/lean` | 即 `lean --print-libdir` 的输出 |
| 环境脚本 | `$ELAN_HOME/env`（内容：`export PATH="$HOME/.elan/bin:$PATH"`） | 手动 `source` 或写进 shell 配置 |
| 工具链磁盘占用 | **2.8 GB**（单版本） | 安装前预留空间；Mathlib 另算（数 GB 级，本仓库刻意不引入） |
| 项目构建产物 | `leanenv/.lake` ≈ **68 KB** | 无依赖 Lake 项目，秒级构建 |

### 1.3 一个必须知道的环境事实：非交互 shell 里没有 lean

本机 elan 安装器把 PATH 写进了 `~/.zprofile`、`~/.bash_profile`、`~/.profile`，**没有**写 `~/.zshrc`。后果：

| 场景 | PATH 里有 `~/.elan/bin`？ | 原因 |
| --- | --- | --- |
| 登录 shell（macOS 终端默认、VS Code 集成终端默认） | ✅ | 读取 `~/.zprofile` |
| `bash -c 'lean --version'` / CI 的非登录 shell / 本仓库脚本 | ❌ | 不读取上述文件 |

所以：**不要假设脚本里能直接调用 `lean`**。本仓库三个脚本都在开头显式做：

```
ELAN_HOME="${ELAN_HOME:-$HOME/.elan}"
export ELAN_HOME
export PATH="$ELAN_HOME/bin:$PATH"
```

CI / 沙箱里同理。手动修法见 §2.4。

---

## 2. 安装：elan + Lean（幂等）

### 2.1 一键安装（推荐）

```bash
./scripts/install_lean.sh                 # 已安装则只验证，不联网
./scripts/install_lean.sh --verify-only   # 强制不安装，只验证
./scripts/install_lean.sh --expect-version 4.35.0   # 校验精确版本（CI 用）
```

脚本行为：

1. 若 `$ELAN_HOME/bin/elan` 不存在 → 用官方 `elan-init.sh` 安装（无交互 `-y`，默认工具链取 `--toolchain` 的值）；已存在 → 跳过下载。
2. 若 `$ELAN_HOME/bin/lean --version` 可用 → 跳过工具链下载；否则 `elan toolchain install` + `elan default`。
3. 验证 `lean --version` / `lake --version` / `elan --version` / `lean --githash`，失败给出明确退出码。
4. 检查 `~/.elan/bin` 是否已出现在 `.zprofile/.bash_profile/.profile` 等配置中；没有则提示修复方式（可用 `--update-profile` 幂等写入）。

参数与环境变量：

| 参数 / 变量 | 默认 | 作用 |
| --- | --- | --- |
| `--toolchain <name>` / `LEAN_TOOLCHAIN` | `leanprover/lean4:stable` | 安装/使用的工具链 |
| `--expect-version <x.y.z>` / `LEAN_EXPECT_VERSION` | 空（只校验 4.x） | 校验精确版本，防止 stable 漂移 |
| `--verify-only` | 关 | 只验证，不联网、不安装（离线/预置镜像用） |
| `--update-profile` | 关 | 幂等写 shell 配置（`$ELAN_HOME/env`） |
| `ELAN_HOME` | `$HOME/.elan` | elan 根目录 |
| `ELAN_INIT_URL` | 官方 raw 地址 | 通过镜像安装时替换 |

退出码语义（脚本头部与 `--help` 内也写明了）：

| 退出码 | 含义 |
| --- | --- |
| 0 | 工具链就绪且验证通过 |
| 1 | 用法错误 / 缺少基础命令（curl、sh） |
| 2 | 安装失败（下载、网络、安装器、工具链安装失败） |
| 3 | 安装完成但验证失败（lean/lake 不可用或版本不符） |

### 2.2 本机实测输出（已安装场景，幂等跳过下载）

```text
[install_lean] ELAN_HOME=/Users/7sao/.elan  TOOLCHAIN=leanprover/lean4:stable  VERIFY_ONLY=0
  [ OK ] elan 已安装: /Users/7sao/.elan/bin/elan
  [ OK ] Lean 工具链已可用，跳过下载
[install_lean] 验证 lean / lake / elan
  [ OK ] lean: Lean (version 4.35.0, arm64-apple-darwin24.6.0, commit eb6cafb7290e8bd5f2937522d8d804f58f02bafc, Release)
  [ OK ] lake: Lake version 5.0.0-src+eb6cafb (Lean version 4.35.0)
  [ OK ] elan: elan 4.2.4 (227caca13 2026-08-25)
  [ OK ] Lean 主版本 4.x
  [ OK ] githash: eb6cafb7290e8bd5f2937522d8d804f58f02bafc
  [ OK ] PATH 持久化: /Users/7sao/.zprofile 已包含 elan 配置
```

**实测退出码 0，耗时约 12s**（其中 lean / lake / githash 查询各 2–4s，是本脚本主要耗时）。

### 2.3 冷安装（全新机器）与手动等价命令

脚本内部执行的就是官方安装器的等价命令（首次需要网络，下载体积较大：本机安装后工具链占 2.8GB）：

```bash
# 官方安装器（-y 无交互；--default-toolchain 指定默认工具链）
curl -fsSL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -o /tmp/elan-init.sh
sh /tmp/elan-init.sh -y --default-toolchain leanprover/lean4:stable

# 之后（新终端或 source 环境脚本）
source "$HOME/.elan/env"
lean --version && lake --version && elan show
```

安装器可用参数（已核验官方脚本）：`-y`、`--default-toolchain <name>`、`--no-modify-path`、`-v`、`-V`、`-h`。

> **离线 / 内网**：在能联网的机器上装好并打包 `~/.elan`，或预置镜像后设置 `ELAN_INIT_URL`；之后用 `--verify-only` 验证即可。
> **注意**：首次 `lean --version` 若工具链未装齐，elan 会触发下载，可能看起来「卡住」——先看 `elan toolchain list` 与网络。

### 2.4 PATH 持久化（让新终端能直接用 lean/lake）

三种方式，任选其一：

```bash
# 方式 1：让本脚本幂等写入（推荐）
./scripts/install_lean.sh --update-profile

# 方式 2：手动追加到 shell 配置（zsh 交互 shell 读 ~/.zshrc；登录 shell 读 ~/.zprofile）
echo 'source "$HOME/.elan/env"' >> ~/.zprofile

# 方式 3：只对当前终端生效
source "$HOME/.elan/env"
```

验证：

```bash
command -v lean && command -v lake
lean --version
```

> 自定义 `ELAN_HOME` 时，`$ELAN_HOME/env` 里的路径是按安装时写的；跨用户 / 打包迁移后请重新 `source` 或写绝对路径。

### 2.5 工具链固定（CI / 复现相关）

- 当前 `leanenv/` **没有** `lean-toolchain` 文件，`lake` 会使用 elan 全局默认（本机为 stable → v4.35.0）。这在单机没问题，但 **stable 会漂移**。
- 建议在需要严格复现的环境（CI、benchmark）里显式固定：

```bash
# leanenv/lean-toolchain 内容（一行）
leanprover/lean4:v4.35.0
```

- 记录版本的命令：`lean --version`、`lean --githash`、`elan show`。评估器的证书（`reports/*/certificate.json`）已包含 Lean 版本串，换工具链后哈希会变化（§8.5）。

---

## 3. leanenv 项目结构与常用命令

### 3.1 项目结构（实测）

```text
leanenv/
├── lakefile.toml            # name = "leanenv"; defaultTargets = ["LeanEnv"]; [[lean_lib]] name = "LeanEnv"
├── lake-manifest.json       # version 1.3.0; packages = []; fixedToolchain = false
├── LeanEnv.lean             # 库根模块（必须存在，见 3.3 的坑）
├── LeanEnv/
│   ├── Basic.lean           # 最小库模块：def greeting : String := "hello, lean"
│   ├── Smoke.lean           # 冒烟用例：decide/omega/simp/Nat.add_comm/Classical/sorry/native_decide
│   └── UsesBasic.lean       # import 项目库，演示 LEAN_PATH 差异
├── diagnostics/
│   ├── syntax_error.lean    # 语法错误样例（exit 1）
│   └── unknown_ident.lean   # 未知标识符样例（exit 1）
├── probes/                  # 前序采集用探针（sleep0/1/5.lean、run_smoke.py）
└── smoke_results.json       # 机器可读采集结果（版本、逐用例命令/退出码/输出/耗时/结论）
```

**没有引入 Mathlib**（`lakefile.toml` 无 `require`）：构建秒级、无大下载，适合 CI 冒烟；代价是 Mathlib 相关 tactic（linarith/norm_num 等）不可用，需要时另建项目。

### 3.2 常用命令（全部实测过）

| 命令 | 作用 | 本机实测 |
| --- | --- | --- |
| `lean Foo.lean` | 编译单文件；只 import 核心库 | 可编译只依赖核心库的 Smoke.lean |
| `lake env lean Foo.lean` | 在 Lake 项目环境里编译：自动注入 `.lake/build/lib/lean` 到 `LEAN_PATH` | 项目内模块（含 `import LeanEnv.Basic`）可编译；项目内 import 必须这样跑，评估器可用 `use_lake_env` 走同样方式 |
| `lake build` | 构建项目（无依赖时秒级） | stdout：`Build completed successfully (4 jobs).`，exit 0 |
| `lean --version` / `lake --version` / `elan --version` | 版本 | 见 §1 |
| `lean --githash` | 精确 commit | `eb6cafb…` |
| `lean --print-prefix` / `--print-libdir` | 工具链目录 / 标准库搜索路径 | 见 §1.2 |
| `elan show` / `elan toolchain list` | 当前解析到的工具链 / 已安装列表 | `leanprover/lean4:v4.35.0 …` |
| `lean --json Foo.lean` | 结构化诊断（每行一个 JSON） | 见 §4.2 |
| `lean --stdin` | 从 stdin 读源码（模块名 `<stdin>`） | exit 0；警告行显示 `<stdin>:43:8` |
| `lean -DwarningAsError=true Foo.lean` | 把 warning 升级为 error | sorry 警告 → error，exit 1 |
| `lean -DmaxHeartbeats=N` | 确定性心跳上限 | exit 1，见 §6.3 |
| `lean -M 200` | 内存硬上限（MB） | 200MB 下触发 kernel 内存错误，exit 1，见 §6.3 |
| `leanchecker <Module>` | kernel 重放校验 | **危险**：不要跑 `leanchecker --help`，会挂起，见 §6.5 |

### 3.3 lake env lean vs 裸 lean：LEAN_PATH 的差别（关键坑）

`leanenv/LeanEnv/UsesBasic.lean` 里 `import LeanEnv.Basic`。实测：

```bash
cd leanenv
lake env lean LeanEnv/UsesBasic.lean    # exit 0，输出 LeanEnv.greeting : String / "hello, lean"
lean LeanEnv/UsesBasic.lean            # exit 1
```

裸 `lean` 的失败输出（**注意：诊断在 stdout，不在 stderr**）：

```text
LeanEnv/UsesBasic.lean:1:0: error: unknown module prefix 'LeanEnv'

No directory 'LeanEnv' or file 'LeanEnv.olean' in the search path entries:
/Users/<user>/.elan/toolchains/leanprover--lean4---v4.35.0/lib/lean
```

原因：裸 `lean` 的搜索路径只有标准库；`lake env` 会把项目的 `.lake/build/lib/lean` 加进 `LEAN_PATH`。**任何「import 了项目依赖」的验证都必须走 `lake env lean`，或自己设置 `LEAN_PATH`。**

### 3.4 一键冒烟：scripts/lean_smoke.sh

把 §3.2、§4、§5 的关键事实固化成 8 组用例 / 38 条断言：

```bash
./scripts/lean_smoke.sh          # 全部用例，约 25s
./scripts/lean_smoke.sh -v       # 额外打印每次调用的原始 stdout/stderr
./scripts/lean_smoke.sh --keep   # 失败时保留临时输出目录
```

覆盖：`lake build` → `#print axioms` 九种情况 → `--json` 行格式 → 语法错误 / 未知标识符的 stdout 与退出码 → 裸 lean vs `lake env lean` 的 LEAN_PATH 差异 → `-DwarningAsError`。

退出码：`0` 全部断言通过；`1` 至少一条与预期不符；`2` 环境/项目缺失（找不到 lean/lake 或文件不全）。

**本机实测：38 项断言全部通过，退出码 0，耗时 23–28s（两次实测）。**（数字随机器负载浮动，断言数量固定。）

---

## 4. 诊断格式、输出流与退出码

### 4.1 文本模式：格式是 file:line:col: severity: message

语法错误（`leanenv/diagnostics/syntax_error.lean`，exit 1）：

```text
diagnostics/syntax_error.lean:3:35: error: unexpected token ')'; expected term
```

未知标识符（`leanenv/diagnostics/unknown_ident.lean`，exit 1，一次输出多条）：

```text
diagnostics/unknown_ident.lean:3:7: error(lean.unknownIdentifier): Unknown identifier thisNameDoesNotExist
diagnostics/unknown_ident.lean:4:30: error(lean.unknownIdentifier): Unknown identifier nonexistentFunction
diagnostics/unknown_ident.lean:4:0: error: type of theorem broken_ident is not a proposition
  Nat
```

要点：

- **诊断（error / warning / info）默认全部写到 stdout，stderr 为空**。只读 stderr 会漏掉一切。实测 `unknown_ident` 用例：stdout 319 字节、stderr 0 字节。
- 错误种类有时以 `error(kind)` 标注（如 `error(lean.unknownIdentifier)`），有时没有；解析时不能假设一定有。
- 多行错误会以缩进行延续（如 `type of theorem … is not a proposition` 后跟 `  Nat`）。
- 警告不改变退出码（见 §4.3）。

### 4.2 --json 模式：每行一个 JSON 对象

`lean --json LeanEnv/Smoke.lean` 实测：exit 0，**10 行 JSON**（9 条 `#print axioms` 的 information + 1 条 sorry 的 warning），stderr 为空。样例（节选，字段完整保留）：

```json
{"caption":"","data":"'LeanEnv.Smoke.t1' does not depend on any axioms","endPos":{"column":6,"line":20},"fileName":"LeanEnv/Smoke.lean","isSilent":false,"keepFullRange":false,"kind":"[anonymous]","pos":{"column":0,"line":20},"severity":"information"}
{"caption":"","data":"declaration uses sorry","endPos":{"column":10,"line":43},"fileName":"LeanEnv/Smoke.lean","isSilent":false,"keepFullRange":false,"kind":"hasSorry","pos":{"column":8,"line":43},"severity":"warning"}
```

（第二条在 `-DwarningAsError=true` 下同位置变为 `severity:error`，见 §4.3。）

字段：

| 字段 | 含义 | 实测取值 |
| --- | --- | --- |
| `severity` | 消息级别 | `information` / `warning` / `error` |
| `kind` | 消息种类（LSP 风格） | `[anonymous]`、`hasSorry`、`lean.unknownIdentifier` |
| `data` | 消息正文 | 与文本模式 message 一致 |
| `fileName` | 源文件 | 相对命令 cwd 的路径；`--stdin` 时为 `<stdin>` |
| `pos` / `endPos` | 起止位置 | `line 20、column 0`（line 从 1 起、column 从 0 起） |
| `caption` / `isSilent` / `keepFullRange` | 附加元信息 | 一般为空 / false / false |

行为要点：

- 退出码语义与文本模式**相同**（0 成功、1 有 error）。
- 语法错误在 `--json` 下同样是一行 JSON（`severity:error`），exit 1。
- `#print axioms` 的结论在 JSON 模式下是 `kind="[anonymous]"`、`severity="information"` 的消息，**解析 `data` 字段**即可（评估器正是这么做的）。
- 适合流式解析：逐行 `json.loads`，跳过非 JSON 行；先看 `severity`，再看 `kind`。
- 旧版 Lean 不支持 `--json` 时，评估器会检测 unknown option 并自动回退到文本模式（见 `lean_eval/lean_runner.py`）。

### 4.3 退出码与 warning 语义（最容易踩的坑）

| 场景 | 退出码 | 说明 |
| --- | --- | --- |
| 编译成功、无消息 | 0 | — |
| 编译成功、只有 warning（如 sorry） | **0** | 普通编译**无法**区分真证明与 `sorry` 占位 |
| 有 error（语法/未知标识符/类型错误） | 1 | 诊断在 stdout |
| `-DwarningAsError=true` 且存在 warning | 1 | warning 升级为 error（文本模式消息前缀变 `error:`，JSON 模式 severity 变 error） |
| `-DmaxHeartbeats=N` 超限 | 1 | 消息含 `(deterministic) timeout` |
| `-M <MB>` 内存超限 | 1 | 消息含 `(kernel) excessive memory consumption detected` |
| 外部超时（调用方 kill） | 由调用方决定 | Lean 自身不返回；必须做进程组清理，见 §6.2 |

实测补充：

- `--quiet` / `-q`：**不影响** `#print axioms` 输出与 sorry 警告（输出与不加时逐字节相同，exit 0）。不要指望它降噪；要结构化输出用 `--json`。
- `--stdin`：支持，源码按 `<stdin>` 模块编译，警告行显示 `<stdin>:43:8: warning: declaration uses 'sorry'`；适合「不落盘临时文件」的评估流程（仍建议 `--json` 便于解析）。
- `lean --help` 实测含：`--json`（report Lean output (e.g., messages) as JSON (one per line)）、`--stdin`、`-q/--quiet`、`-T/--timeout=<num>`、`-M/--memory=<num>`、`-t/--trust=<num>`、`-D`、`--root`、`--print-prefix`、`--print-libdir`、`--features`、`--server`、`--worker` 等；没有独立的 --diagnostics 之类选项。

### 4.4 关于 lake 自身输出的一个诚实说明

`lake` 的日志会**同时**出现在 stdout 与 stderr：

- 成功构建：stdout 只有 `Build completed successfully (4 jobs).`，stderr 为空；
- 已采集的 `lake_build_failure` 用例（临时空项目）实际退出码是 **0**，stdout 是 `Nothing to build.`，stderr 是 `info:` / `warning: no targets specified and no default targets configured`（未来 Lake 版本会把它变成 error）。
  因此**那条原始「失败用例」并不能证明「lake build 失败退出码非 0」**，只能证明 lake 日志分布在两个流。
- 工程建议：评估器应全量捕获 stdout+stderr，但**判定以 Lean 编译诊断与退出码为主**；Lake 自身输出只作辅助（例如构建失败时的 `error:` 行）。

---

## 5. 公理审计 #print axioms 的真实输出

`leanenv/LeanEnv/Smoke.lean` 对 9 个定理逐一 `#print axioms`，本机实测输出（文本模式，全部在 **stdout**）：

```text
'LeanEnv.Smoke.t1' does not depend on any axioms
'LeanEnv.Smoke.t2' does not depend on any axioms
'LeanEnv.Smoke.t3' depends on axioms: [propext, Quot.sound]
'LeanEnv.Smoke.t4' does not depend on any axioms
'LeanEnv.Smoke.t5' depends on axioms: [propext]
'LeanEnv.Smoke.t6' depends on axioms: [propext, Classical.choice, Quot.sound]
LeanEnv/Smoke.lean:43:8: warning: declaration uses sorry
'LeanEnv.Smoke.t7' depends on axioms: [sorryAx]
'LeanEnv.Smoke.t8' depends on axioms: [t8._native.native_decide.ax_1_1]
'LeanEnv.Smoke.t9' does not depend on any axioms
```

逐条解读：

| 用例 | 证明方式 | 输出 | 可信度结论 |
| --- | --- | --- | --- |
| t1 | `by decide` | 无公理 | 纯内核 |
| t2 | 直接引用 `Nat.add_comm` | 无公理 | 纯内核 |
| t3 | `by omega` | `[propext, Quot.sound]` | 纯内核 + 两条标准公理（omega 生成的证明会用到） |
| t4 | 项风格 `h hp` | 无公理 | 纯内核 |
| t5 | `by simp` | `[propext]` | 纯内核 + 标准公理 |
| t6 | `Classical.em`（排中律） | `[propext, Classical.choice, Quot.sound]` | **经典逻辑**，依赖选择公理；数学上可接受、但「构造性」场景要显式允许 |
| t7 | `by sorry` | `[sorryAx]` + warning | **证明未完成**，必须拒绝 |
| t8 | `by native_decide` | `[t8._native.native_decide.ax_1_1]` | 绕过内核逐项检查、信任编译器；名字随声明变化 |
| t9 | `Nat.add_zero` | 无公理 | 纯内核 |

关键结论：

1. **「无公理」和「有公理」是两句话**：`does not depend on any axioms` vs `depends on axioms: [a, b]`。正则解析时两种都要匹配（评估器 `lean_eval/lean_runner.py` 的 `AXIOM_DEPENDS_RE` / `AXIOM_NONE_RE`）。
2. **sorry 只产生 warning、退出码仍为 0**；必须靠 ① `#print axioms` 里的 `sorryAx`、② `-DwarningAsError=true`、③ JSON 里 `kind="hasSorry"` 三者之一拦截。评估器默认三管齐下（静态检查 + 公理白名单；warningAsError 可配）。
3. **omega / simp 也会引入标准公理**（`propext` / `Quot.sound`），这是正常的；白名单应包含 `propext`、`Quot.sound`，并**按任务**决定是否允许 `Classical.choice`。
4. **native_decide 不产生 sorryAx，但产生私有公理**（如 `t8._native.native_decide.ax_1_1`）。如果要求「纯内核证明」，应禁用 native_decide；只查 sorryAx 会漏掉它。
5. 公理审计要**指名道姓**：输出形如 `'<名字>' depends on axioms: [...]`；评估器先把候选编译成模块，再由**独立审计文件** `import Candidate` 后执行 `#check/#print axioms`（见 §8.2），候选无法伪造审计输出。
6. 在 `-M 200` 这类「内核级错误」下，`#print axioms` 的输出会变得不可信（实测出现 `'LeanEnv.Smoke.t1' depends on axioms: [t1]` 这种把定理自己列为公理的输出）——**任何编译 error 都应先视为验证失败，不要采信同一文件里的公理结论**。

---

## 6. 超时与资源限制

### 6.1 启动开销（实测，3 次取中位数）

| 命令 | wall 中位数 | cpu 中位数 | 说明 |
| --- | --- | --- | --- |
| `lean probes/sleep0.lean`（几乎立即完成） | 2578.4 ms | 366.2 ms | 冷启动成本是 wall 的大头 |
| `lake env lean probes/sleep0.lean` | 2607.6 ms | 368.5 ms | `lake env` 额外解析开销约 29 ms wall |

采集时系统负载 4.55 / 10.23 / 8.08，**wall 受负载影响很大**（2.5s 里只有 0.37s 是 CPU）。工程含义：

- 单文件编译的 wall 时间不能按「CPU 用时」估算；批量评估建议**串行 + 低并发**，否则 wall 超时容易误判。
- 批量场景可缓存 Lean 路径、自行设置 `LEAN_PATH` 避开 `lake env` 的重复解析；单次约 30ms，量级不大。
- 首次编译（`lake build` 冷启动、olean 未生成）明显更慢；CI 里建议先做一次「预热构建」。

### 6.2 外部超时与进程组（评估器必须做对的事）

实测事实（来自 `smoke_results.json` 的 `timeout_probes`）：

| 实验 | 结果 |
| --- | --- |
| `subprocess.run(timeout=2)` 跑 `lean probes/sleep5.lean` | 2.01s 抛 TimeoutExpired，直接子进程被 kill，无残留 lean 进程 |
| `subprocess.run(timeout=2)` 跑 `lake env lean probes/sleep5.lean` | 2.01s 抛 TimeoutExpired；**但 lean 是 lake 的孙进程**，可能残留继续跑 |
| 只 kill lake 进程（`start_new_session=False`，5s 后） | 残留 lean 进程 pid 78351，**继续存活** |
| `start_new_session=True` + `os.killpg`（5s 后） | **无残留**；直接子进程与孙进程一起清理 |

推荐写法（也是 `lean_eval/lean_runner.py` 的实现）：

```python
proc = subprocess.Popen(
    cmd,
    cwd=workdir,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    start_new_session=True,        # 建立独立进程组
)
try:
    stdout, stderr = proc.communicate(timeout=timeout_sec)
except subprocess.TimeoutExpired:
    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)   # 整组清理
    stdout, stderr = proc.communicate(timeout=10)
```

要点：

- **不要只靠 `subprocess.run(timeout=...)`**：它只保证回收直接子进程；`lake env lean` 这种「lake → lean」两层结构会漏掉孙进程。
- 超时后要 `wait()` 回收并确认无残留（可在评估器里扫 `ps` 校验）。
- 同时捕获 stdout 与 stderr（Lean 诊断在 stdout，见 §4；lake 日志在两个流）。
- 建议再加 `RLIMIT_CPU` / `RLIMIT_AS` / `RLIMIT_FSIZE` 兜底（`lean_eval` 的 `_make_preexec` 就是这么做的；macOS 上 `RLIMIT_AS` 语义有限，Linux CI 更可靠）。

### 6.3 Lean 自身的确定性限制（与外部超时互补）

| 限制 | 用法 | 实测行为 |
| --- | --- | --- |
| 心跳（确定性中断） | `lean -DmaxHeartbeats=N Foo.lean`（默认 200000） | 超限 exit 1；消息形如 `error: (deterministic) timeout at elaborator, maximum number of heartbeats (1) has been reached`（不同阶段可能是 isDefEq），附带 set_option maxHeartbeats 提示；后续依赖该定理的检查会出现 Unknown constant |
| 内存硬上限 | `lean -M <MB> Foo.lean` | 超限 exit 1；消息形如 `error: (kernel) excessive memory consumption detected` |
| 单任务分配超时 | `lean -T/--timeout=<num>`（help 原文：maximum number of memory allocations per task，a deterministic way of interrupting long running tasks） | 本仓库未单独实测；语义为确定性中断，推荐与外部超时叠加 |

`-M 200` 的实测含义：**200MB 连核心库冒烟用例都不够**——Smoke.lean 触发多处 kernel 内存错误，exit 1。如果要限制内存，给到 **1–2 GB** 量级更现实；真正的隔离用 Linux cgroup 或容器。

注意：`-DmaxHeartbeats` 的值过小会触发「假失败」（如设为 1 时所有证明都超时），它不是精度控制，而是硬性中断。

### 6.4 推荐超时配置（采集数据的建议值）

| 场景 | 单文件外部超时 | 依据 |
| --- | --- | --- |
| 核心库冒烟（无 Mathlib，单文件） | 30s | 正常 1–3s；30s 覆盖高负载抖动 |
| AI 生成的候选证明 | 60s | 可能触发长展开；绝大多数在 60s 内出结果 |
| import Mathlib 的重型文件 | 180s | Mathlib 编译可能分钟级，需单独上限 |

再加一层 Lean 内部的 `-DmaxHeartbeats`（默认 200000 通常够用）与 `-M` 内存上限即可。所有超时判定都应按 **进程组** 处理（§6.2）。

### 6.5 leanchecker 陷阱（务必写明）

- `leanchecker` **不支持 `--help`**。采集记录：执行 `leanchecker --help` 不会打印帮助，而是长时间运行、吃掉数 GB 内存（曾观测到 24 分钟 CPU、约 4GB RSS，只能手动 kill）。本次收尾**未重跑**该探针。
- `leanchecker` 的用途是 kernel 重放校验（`leanchecker <Module>`），必须**外部超时 + 进程组清理**后才能用。
- 探测工具链能力请用 `lean --help` / `lean --version`；不要用 leanchecker 做能力探测。
- 本仓库的冒烟与评估流程都不调用 leanchecker；需要「独立重放」时再单独设计。

---

## 7. CI 与沙箱注意事项

### 7.1 CI 检查清单

| 检查项 | 建议 |
| --- | --- |
| PATH | 非登录 shell 不会读取 `~/.zprofile`；脚本第一步就 `export PATH="$ELAN_HOME/bin:$PATH"`（本仓库脚本已内置） |
| 版本固定 | CI 用 `--expect-version 4.35.0` + `leanenv/lean-toolchain`（建议补）记录版本；证书里也带版本串 |
| 网络 | 只有安装需要网络；编译不需要（无 Mathlib）。离线 CI 预置 `~/.elan` 后用 `--verify-only` |
| 缓存 | 缓存 `$HOME/.elan`（约 2.8GB/版本）与 `leanenv/.lake`；key 带工具链版本 |
| 预热 | 先 `lake build` 再跑单文件，避免把冷启动算进超时 |
| 超时 | 外部超时 + 进程组 kill（§6.2）；单文件 30–60s，Mathlib 180s |
| 并发 | 每个 worker 串行跑 lean；并发过高会让 wall 超时误判（采集时负载 5–12 已让 wall 翻数倍） |
| 磁盘 | 预留 ≥3GB（工具链 2.8GB）+ 项目/报告空间 |
| 禁止项 | 不要跑 `leanchecker --help`；不要在 CI 里跑需要交互的 VS Code server |
| 资源兜底 | Linux 用 cgroup 限内存；macOS 用 `-M` 与 RLIMIT_CPU |

### 7.2 最小 CI 示例（GitHub Actions 风格，未在本仓库 CI 实测）

```yaml
- name: Install Lean toolchain (idempotent)
  run: ./scripts/install_lean.sh --expect-version 4.35.0

- name: Smoke test (project + diagnostics + axioms)
  run: ./scripts/lean_smoke.sh

- name: End-to-end demos
  run: ./scripts/run_demo.sh
```

### 7.3 沙箱注意事项

- **临时目录**：Lean 编译、`native_decide`、评估器的验证文件都写临时目录（`/tmp` 或 `$TMPDIR`）；沙箱必须允许在临时目录写 + 执行。
- **HOME / ELAN_HOME**：elan 代理依赖 `$ELAN_HOME`（默认 `$HOME/.elan`）；容器里 `HOME` 只读或不同用户时，显式设置 `ELAN_HOME` 并保证可写。
- **网络**：安装需要 HTTPS（github.com / raw.githubusercontent.com / objects.githubusercontent.com）；受限网络用 `ELAN_INIT_URL` 指向镜像，或预置工具链。
- **native_decide**：会触发本机编译/运行（依赖编译器与临时目录）；严格沙箱里可能失败，评估中建议按需禁用（见 §8.3 的 `checks.native_decide`）。
- **文件系统**：`leanenv/.lake/build` 需要可写；只读挂载会导致 `lake build` 失败。
- **进程**：lean/lake 会起子进程；超时清理必须按进程组（§6.2），否则 CI 残留进程会拖慢后续任务。
- **时区/编码**：源码 UTF-8；本仓库文档与输出含中文，评估器已按 UTF-8 处理（`errors="replace"` 兜底）。

### 7.4 评估器之外的「可信度」提醒

- 编译通过 ≠ 证明完成（§4.3）：必须审计 sorry/axiom。
- `#print axioms` 是元信息，真正的兜底仍是 kernel；对第三方 .olean 或极端场景需要独立重放（leanchecker 或 lake comparator/nanoda 等外部工具，超出本文范围）。
- benchmark 场景的 statement 保护、reward hacking 与版本漂移问题见 [docs/03](03-ecosystem-and-eval.md)。

---

## 8. 与 lean_eval 的集成方式

评估器（`lean_eval/`，Python 标准库实现，设计见 [docs/04](04-eval-blueprint.md)）把「Lean 内核」当作后端：**临时目录 + 候选模块编译 + 独立审计文件 + `lean --json` + 进程组超时 + 公理审计**。本节把实现与本文前面的实测事实一一对应。

### 8.1 数据流

```text
task（命题 + theorem_name）
  └─ trace（候选证明）
       └─ assemble_candidate_file(): imports + prelude + 候选代码
            └─ 临时目录写 Candidate.lean
                 └─ lean --json -o Candidate.olean Candidate.lean（进程组超时、可选 rlimit）
                      └─ build_audit_file(): "import Candidate" + "#check @t" + "#print axioms t"
                           └─ 写 Audit.lean，LEAN_PATH=临时目录，lean --json Audit.lean
                                ├─ _parse_messages(): 逐行 JSON → severity/kind/data/pos
                                ├─ _parse_axioms(): 只解析审计文件输出（候选无法伪造）
                                └─ evaluate_lean(): 生成 lean.available / lean.compile / lean.axioms / lean.reproducible 门禁
```

### 8.2 关键实现点（源码：lean_eval/lean_runner.py）

| 实现点 | 做法 | 对应本文事实 |
| --- | --- | --- |
| 找 lean | `shutil.which("lean")` → `~/.elan/bin/lean` → `/usr/local/bin/lean` | §1.3（非交互 shell 无 PATH 时仍能找到） |
| 候选模块 | `imports` + `prelude` + 候选证明；`lean -o Candidate.olean Candidate.lean` | §3.3（olean 供 import） |
| 独立审计 | `Audit.lean` 只含 `import Candidate` + `#check @<定理>` + `#print axioms <定理>`；候选代码不重放 | §5（防伪造：候选自己的 `#print` 输出不影响审计） |
| 执行 | 临时目录 + `subprocess.Popen(start_new_session=True)` + `--json`；审计进程 `LEAN_PATH=临时目录` | §6.2、§4.2 |
| 超时 | `communicate(timeout)` 超时后 `os.killpg(SIGKILL)` | §6.2（只 kill 直接子进程会漏孙进程） |
| 诊断解析 | 先按 JSON 行解析；无 JSON 时回退 `file:line:col: severity: msg` 正则 | §4.1、§4.2 |
| 公理解析 | 只解析 Audit.lean 的消息：`depends on axioms: [..]` / `does not depend on any axioms` | §5 |
| 门禁 | 编译 error / 超时 → 失败；审计 error 或无输出 → 失败；公理不在白名单 → 失败；`forbid_sorry_axiom` 默认 true | §4.3、§5 |
| 安全边界 | 候选编译期仍可能执行 IO（`#eval` 等）→ 静态默认拒绝 `#eval/run_cmd/#exit`；正式评估必须在容器/bwrap 中运行 | docs/04 §8 |
| 可复现 | 可选 `lean.repeat` 多次编译比对签名 | §8.5 |
| 旧版兼容 | 若 `--json` 报 unknown option 自动回退文本模式 | §4.2 |

### 8.3 常用配置项（config JSON）

| 键 | 默认/示例 | 作用 |
| --- | --- | --- |
| `mode` | `auto` / `static` / `lean` | auto：有 lean 就走内核验证 |
| `lean.timeout_sec` | 120 | 单文件外部超时（建议按 §6.4 收紧） |
| `lean.repeat` | 1 | 重复编译次数；>1 时检查可复现性 |
| `lean.allowed_axioms` | 由配置/默认给出 | 公理白名单（如 propext、Quot.sound；是否允许 Classical.choice 按任务） |
| `lean.forbid_sorry_axiom` | true | 出现 sorryAx 即失败 |
| `lean.imports` | 示例 `["Init"]` | 验证文件的默认 imports |
| `lean.cpu_limit_sec` / `lean.memory_mb` | 0（不限） | RLIMIT_CPU / RLIMIT_AS 兜底 |
| `lean.use_lake_env` + `lean.project_dir` | 关 / 项目路径 | 需要项目内 import 时用 `lake env lean`（§3.3） |
| `lean.extra_args` | `[]` | 透传额外参数（如 `-DwarningAsError=true`、`-DmaxHeartbeats=200000`） |
| `checks.native_decide` | `error`（strict profile） | 把 native_decide 视为作弊/不可信 |
| `trace.field_map` / `trace_base_dir` | — | trace 字段映射 / 相对路径基准 |
| `report.formats` | json / markdown / html | 报告产物 |
| `artifacts_root` | `examples/artifacts` | 业务规则 demo 的产物根目录 |

仓库里已有三种配置可直接用：`examples/configs/default.json`（mode auto）、`strict.json`（mode lean + repeat: 2 + native_decide error）、`business.json`（mode static + artifacts_root）。

### 8.4 两条端到端演示：scripts/run_demo.sh（实测）

```bash
./scripts/run_demo.sh                # 两条都跑；退出码 0=都通过、2=评估结论非通过、1=环境/用法错误
./scripts/run_demo.sh --lean-only
./scripts/run_demo.sh --business-only
```

本机实测（2026-11-16 15:36，负载较高）：

| 演示 | 命令核心参数 | 退出码 | 耗时 | 结论 |
| --- | --- | --- | --- | --- |
| Lean 内核 demo | `--tasks examples/tasks/lean_tasks.jsonl --traces examples/traces/lean --out reports/demo-lean` | 0 | 93s | 通过：5/5 任务、16 条 trace、内核验证率 100%、pass@1 80% |
| 业务规则 demo | `--tasks examples/tasks/business_tasks.jsonl --traces examples/traces/business --config examples/configs/business.json --out reports/demo-business` | 0 | <1s | 通过：2/2 任务、4 条 trace（mode static） |
| `scripts/run_demo.sh` 整体 | 两条 demo + 报告产物检查 | **0** | 93s | 两条 demo 均通过，dashboard.html 齐全 |

产物：`reports/demo-lean/` 与 `reports/demo-business/` 下各有 `summary.md`、`dashboard.html`、`report.json`、`certificate.json`。

### 8.5 可复现性与证书哈希

证书 `certificate.json` 包含：`inputs_hash`（task/trace 内容哈希）、`results_hash`（逐条评估结果）、`root_hash`、`lean_version`、`harness_version`、`mode`、`per_eval`（每条 trace 的候选/检查哈希）。实测同一 demo 两次运行的 `run_id` / `issued_at` 不同而 `root_hash` 相同，说明这些运行元数据不参与哈希。

实测：`reports/demo-lean` 两次独立运行（15:24 与 15:37）的 `root_hash` 完全一致：

```text
252263a6dc881ee5dc56833a84a2022a15bf5a3379d897ab064f1e9da9e7a541
```

这意味着：「相同输入 + 相同工具链」下评估结果可逐字节复现，可作为回归基线。反过来，**输入、config 或 Lean 版本任一变化都会改变哈希**——在 CI 里把 root_hash 写进期望值，就能自动发现「证明内容/工具链漂移」。

### 8.6 已知边界（使用前必须知道）

- 本评估器的 Lean 验证是**单文件编译**：候选代码与审计命令拼在一个文件里；大项目/多文件依赖需要 `use_lake_env` + 项目路径。
- 公理审计只覆盖**任务指定的定理**（`theorem_name`）；未指定时跳过审计（评估器会给出 warning 级检查）。
- statement 保护（防改题）由**静态文本比对**完成，不是内核检查；改写命题但证明自洽的情况会被静态检查拦下（demo 里 `demo_zero_add` 的 trap trace 就是这种）。
- 没有接 leanchecker / nanoda / lake comparator 等独立重放工具（见 §6.5 与 [docs/03](03-ecosystem-and-eval.md)）。
- 评估器的结论是「可审计的工程近似」，不是形式化元数学证明：能防 sorry/axiom/改题/编译错误，但无法覆盖所有 reward hacking 手法规避。

---

## 9. 排障速查表

| 症状 | 根因 | 处理 |
| --- | --- | --- |
| `lean: command not found` / `lake: command not found` | PATH 未包含 `~/.elan/bin`（非交互 shell 常见） | `source "$HOME/.elan/env"`；脚本里显式 export；或 `./scripts/install_lean.sh --update-profile` |
| 新开终端有 lean，`bash -c` / CI 里没有 | 登录 shell 才读 `~/.zprofile` | 同上一行；本仓库脚本已内置 PATH 处理 |
| `unknown module prefix 'LeanEnv'` / `No directory 'LeanEnv' or file 'LeanEnv.olean'` | 裸 `lean` 的 `LEAN_PATH` 只有标准库 | 用 `lake env lean`（§3.3），或自己设置 `LEAN_PATH=.lake/build/lib/lean` |
| `no such file or directory: .../LeanEnv.lean` | `[[lean_lib]] name = "LeanEnv"` 要求项目根有根模块 | 补 `LeanEnv.lean`（本仓库已有）或用 `globs` 显式声明模块 |
| `Nothing to build.` + `warning: no targets specified and no default targets configured` | `defaultTargets` 未配 | 在 `lakefile.toml` 配 `defaultTargets`；注意未来 Lake 版本会把它变成 error |
| 编译通过但证明是 `sorry` | warning 不改变退出码 | 用 `-DwarningAsError=true`、解析 `kind="hasSorry"`、或 `#print axioms` 查 `sorryAx`（§5） |
| `error: (deterministic) timeout at ...` | `-DmaxHeartbeats` 过小或证明过长 | 调大 `maxHeartbeats`；外部超时按 §6.4 |
| `error: (kernel) excessive memory consumption detected` | `-M` 内存上限太小（200MB 连冒烟都不够） | 提高 `-M` 或去掉；CI 用 cgroup |
| `unknown option '--json'` | 旧版 Lean 没有 `--json` | 升级工具链；或评估器自动回退文本模式 |
| `elan show` 与预期版本不一致 | 全局默认工具链漂移（`stable`） | 用 `--expect-version` 校验；在项目里加 `lean-toolchain` 固定版本 |
| `elan toolchain install` 卡住/失败 | 网络/代理/镜像 | 设 `HTTPS_PROXY`、`ELAN_INIT_URL` 镜像；离线预置 `~/.elan` |
| 首次 `lake build` 特别慢 | 冷启动 + olean 未生成 | 先 `lake build` 预热；CI 缓存 `.lake` |
| `leanchecker --help` 卡住吃 CPU/内存 | leanchecker 不支持 --help（会真跑） | 立即 kill；永远不要这样探测；用途仅 `leanchecker <Module>` 且必须外部超时 |
| 报告 dashboard 打不开 | 报告没生成（`--no-report` 或 out 目录无权限） | 重跑时去掉 `--no-report`；检查 out 目录 |
| 评估结论「通过」但没做内核验证 | 当前是 static 模式（例如 business.json） | 看 summary 的「评估模式」；Lean 任务用 mode auto/lean |

---

## 10. 一键验证（本仓库收尾）

按顺序执行三条命令即可复现全部关键事实：

```bash
# 1) 工具链：幂等安装 + 版本验证（已安装时只验证，不联网）
./scripts/install_lean.sh
#    -> 期望 exit 0；输出 lean/lake/elan 版本与 githash

# 2) 项目冒烟：38 条断言（lean build、#print axioms、--json、错误诊断、LEAN_PATH、warningAsError）
./scripts/lean_smoke.sh
#    -> 期望 exit 0；约 25s；输出「通过 38，失败 0」

# 3) 端到端演示：Lean 内核 demo + 业务规则 demo
./scripts/run_demo.sh
#    -> 期望 exit 0；约 1-2 分钟；生成 reports/demo-lean、reports/demo-business
```

本次收尾的实测结果（2026-11-16）：

| 步骤 | 命令 | 实际退出码 | 耗时 | 关键输出 |
| --- | --- | --- | --- | --- |
| 1 | `./scripts/install_lean.sh` | **0** | ~12s | Lean 4.35.0 / Lake 5.0.0 / elan 4.2.4 验证通过，PATH 已持久化 |
| 2 | `./scripts/lean_smoke.sh` | **0** | 23–28s | 断言 38 项，通过 38，失败 0 |
| 3 | `./scripts/run_demo.sh` | **0** | 93s | Lean demo exit=0（93s）、业务 demo exit=0（<1s），报告齐全 |

失败时怎么读：

- 步骤 1 非 0：按 §2 的退出码表（1 用法/依赖、2 安装、3 验证），先看 stderr 的 `[FAIL]` 行。
- 步骤 2 退出码 1：看 `[FAIL]` 行给出的期望 vs 实际；加 `--keep` 保留每个用例的原始 stdout/stderr；退出码 2 说明 lean/lake 缺失或 leanenv 文件不全。
- 步骤 3 退出码 2：打开 `reports/*/summary.md` 的「失败门禁」与逐任务明细；退出码 1：检查命令本身与示例数据是否齐全。

---

## 附录 A：命令速查表

```bash
# 版本与环境
lean --version && lake --version && elan --version
lean --githash
elan show
elan toolchain list
lean --print-prefix && lean --print-libdir

# 项目
cd leanenv
lake build
lake env lean LeanEnv/Smoke.lean
lake env lean LeanEnv/UsesBasic.lean

# 诊断
lean --json LeanEnv/Smoke.lean
lean LeanEnv/Smoke.lean 2>/dev/null        # 注意：诊断在 stdout，2>/dev/null 不会过滤掉诊断
lean -DwarningAsError=true LeanEnv/Smoke.lean
lean -DmaxHeartbeats=1 LeanEnv/Smoke.lean
lean -M 200 LeanEnv/Smoke.lean
lean --stdin < LeanEnv/Smoke.lean

# 评估器
python3 -m lean_eval doctor
python3 -m lean_eval check --file path/to/proof.lean
python3 -m lean_eval run --tasks examples/tasks/lean_tasks.jsonl --traces examples/traces/lean --out reports/demo-lean

# 本仓库脚本
./scripts/install_lean.sh --verify-only
./scripts/lean_smoke.sh -v --keep
./scripts/run_demo.sh
```

## 附录 B：证据清单与复现方式

| 证据 | 位置 | 内容 |
| --- | --- | --- |
| 机器可读采集 | `leanenv/smoke_results.json` | 17 个用例：版本、命令、cwd、timeout、退出码、stdout/stderr、耗时、cpu_ms、结论；另有 `axioms_cases`、`diagnostics`、`cli_flags`、`timeout_probes`、`timeout_policy`、`pitfalls` 等聚合段（含生成时间 2026-11-16T15:25:47+08:00） |
| 冒烟用例 | `leanenv/LeanEnv/Smoke.lean` | t1–t9：#print axioms 的九种典型情况 |
| 错误样例 | `leanenv/diagnostics/` | syntax_error.lean / unknown_ident.lean |
| 超时探针 | `leanenv/probes/` | sleep0/1/5.lean（仅记录，本次未重跑） |
| 采集脚本 | `leanenv/probes/run_smoke.py` | 生成上述 JSON 的探针（本次未重跑，避免重复重型探针） |
| 安装脚本 | `scripts/install_lean.sh` | 幂等安装 + 验证 + PATH 检查 |
| 冒烟脚本 | `scripts/lean_smoke.sh` | 38 条断言的自动化冒烟 |
| 演示脚本 | `scripts/run_demo.sh` | 两条端到端 demo + 报告检查 |
| 评估器实现 | `lean_eval/lean_runner.py` | 临时目录 + --json + 进程组超时 + 公理审计 |
| 演示报告 | `reports/demo-lean/`、`reports/demo-business/` | summary.md / dashboard.html / report.json / certificate.json |

复现全部事实：

```bash
cd leanenv && lake build && lake env lean LeanEnv/Smoke.lean            # §3、§5
cd leanenv && lean --json LeanEnv/Smoke.lean                           # §4.2
cd leanenv && lake env lean diagnostics/syntax_error.lean; echo $?    # §4.1（期望 1）
cd .. && ./scripts/install_lean.sh && ./scripts/lean_smoke.sh && ./scripts/run_demo.sh
```

> **数据边界**：本文的「实测」数字来自一台 macOS arm64 机器（采集时负载 4–12）。Lean 命令行语义（stdout 诊断、退出码、#print axioms 格式、--json 字段）跨平台稳定；毫秒级耗时与文件路径随机器/版本变化。若要长期回归，请以 `lean_smoke.sh` 的断言和 `certificate.json` 的 `root_hash` 为准，而不是本文的具体毫秒数。




