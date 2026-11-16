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

@@@
ELAN_HOME="${ELAN_HOME:-$HOME/.elan}"
export ELAN_HOME
export PATH="$ELAN_HOME/bin:$PATH"
@@@

CI / 沙箱里同理。手动修法见 §2.4。

---

## 2. 安装：elan + Lean（幂等）

### 2.1 一键安装（推荐）

@@@bash
./scripts/install_lean.sh                 # 已安装则只验证，不联网
./scripts/install_lean.sh --verify-only   # 强制不安装，只验证
./scripts/install_lean.sh --expect-version 4.35.0   # 校验精确版本（CI 用）
@@@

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

@@@text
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
@@@

**实测退出码 0，耗时约 12s**（其中三次版本查询各 2–4s，是本脚本主要耗时）。

### 2.3 冷安装（全新机器）与手动等价命令

脚本内部执行的就是官方安装器的等价命令（首次需要网络，下载数百 MB 级工具链）：

@@@bash
# 官方安装器（-y 无交互；--default-toolchain 指定默认工具链）
curl -fsSL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -o /tmp/elan-init.sh
sh /tmp/elan-init.sh -y --default-toolchain leanprover/lean4:stable

# 之后（新终端或 source 环境脚本）
source "$HOME/.elan/env"
lean --version && lake --version && elan show
@@@

安装器可用参数（已核验官方脚本）：`-y`、`--default-toolchain <name>`、`--no-modify-path`、`-v`、`-V`、`-h`。

> **离线 / 内网**：在能联网的机器上装好并打包 `~/.elan`，或预置镜像后设置 `ELAN_INIT_URL`；之后用 `--verify-only` 验证即可。
> **注意**：首次 `lean --version` 若工具链未装齐，elan 会触发下载，可能看起来「卡住」——先看 `elan toolchain list` 与网络。

### 2.4 PATH 持久化（让新终端能直接用 lean/lake）

三种方式，任选其一：

@@@bash
# 方式 1：让本脚本幂等写入（推荐）
./scripts/install_lean.sh --update-profile

# 方式 2：手动追加到 shell 配置（zsh 交互 shell 读 ~/.zshrc；登录 shell 读 ~/.zprofile）
echo 'source "$HOME/.elan/env"' >> ~/.zprofile

# 方式 3：只对当前终端生效
source "$HOME/.elan/env"
@@@

验证：

@@@bash
command -v lean && command -v lake
lean --version
@@@

> 自定义 `ELAN_HOME` 时，`$ELAN_HOME/env` 里的路径是按安装时写的；跨用户 / 打包迁移后请重新 `source` 或写绝对路径。

### 2.5 工具链固定（CI / 复现相关）

- 当前 `leanenv/` **没有** `lean-toolchain` 文件，`lake` 会使用 elan 全局默认（本机为 stable → v4.35.0）。这在单机没问题，但 **stable 会漂移**。
- 建议在需要严格复现的环境（CI、benchmark）里显式固定：

@@@bash
# leanenv/lean-toolchain 内容（一行）
leanprover/lean4:v4.35.0
@@@

- 记录版本的命令：`lean --version`、`lean --githash`、`elan show`。评估器的证书（`reports/*/certificate.json`）已包含 Lean 版本串，换工具链后哈希会变化（§8.5）。

---

## 3. leanenv 项目结构与常用命令

### 3.1 项目结构（实测）

@@@text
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
@@@

**没有引入 Mathlib**（`lakefile.toml` 无 `require`）：构建秒级、无大下载，适合 CI 冒烟；代价是 Mathlib 相关 tactic（linarith/norm_num 等）不可用，需要时另建项目。

### 3.2 常用命令（全部实测过）

| 命令 | 作用 | 本机实测 |
| --- | --- | --- |
| `lean Foo.lean` | 编译单文件；只 import 核心库 | 可编译只依赖核心库的 Smoke.lean |
| `lake env lean Foo.lean` | 在 Lake 项目环境里编译：自动注入 `.lake/build/lib/lean` 到 `LEAN_PATH` | 项目内模块（含 `import LeanEnv.Basic`）可编译；被评估器推荐为项目内验证入口 |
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

@@@bash
cd leanenv
lake env lean LeanEnv/UsesBasic.lean    # exit 0，输出 LeanEnv.greeting : String / "hello, lean"
lean LeanEnv/UsesBasic.lean            # exit 1
@@@

裸 `lean` 的失败输出（**注意：诊断在 stdout，不在 stderr**）：

@@@text
LeanEnv/UsesBasic.lean:1:0: error: unknown module prefix 'LeanEnv'

No directory 'LeanEnv' or file 'LeanEnv.olean' in the search path entries:
/Users/<user>/.elan/toolchains/leanprover--lean4---v4.35.0/lib/lean
@@@

原因：裸 `lean` 的搜索路径只有标准库；`lake env` 会把项目的 `.lake/build/lib/lean` 加进 `LEAN_PATH`。**任何「import 了项目依赖」的验证都必须走 `lake env lean`，或自己设置 `LEAN_PATH`。**

### 3.4 一键冒烟：scripts/lean_smoke.sh

把 §3.2、§4、§5 的关键事实固化成 8 组用例 / 38 条断言：

@@@bash
./scripts/lean_smoke.sh          # 全部用例，约 23s
./scripts/lean_smoke.sh -v       # 额外打印每次调用的原始 stdout/stderr
./scripts/lean_smoke.sh --keep   # 失败时保留临时输出目录
@@@

覆盖：`lake build` → `#print axioms` 九种情况 → `--json` 行格式 → 语法错误 / 未知标识符的 stdout 与退出码 → 裸 lean vs `lake env lean` 的 LEAN_PATH 差异 → `-DwarningAsError`。

退出码：`0` 全部断言通过；`1` 至少一条与预期不符；`2` 环境/项目缺失（找不到 lean/lake 或文件不全）。

**本机实测：38 项断言全部通过，退出码 0，耗时 23s。**（数字随机器负载浮动，断言数量固定。）

---

## 4. 诊断格式、输出流与退出码

### 4.1 文本模式：格式是 file:line:col: severity: message

语法错误（`leanenv/diagnostics/syntax_error.lean`，exit 1）：

@@@text
diagnostics/syntax_error.lean:3:35: error: unexpected token ')'; expected term
@@@

未知标识符（`leanenv/diagnostics/unknown_ident.lean`，exit 1，一次输出多条）：

@@@text
diagnostics/unknown_ident.lean:3:7: error(lean.unknownIdentifier): Unknown identifier thisNameDoesNotExist
diagnostics/unknown_ident.lean:4:30: error(lean.unknownIdentifier): Unknown identifier nonexistentFunction
diagnostics/unknown_ident.lean:4:0: error: type of theorem broken_ident is not a proposition
  Nat
@@@

要点：

- **诊断（error / warning / info）默认全部写到 stdout，stderr 为空**。只读 stderr 会漏掉一切。实测 `unknown_ident` 用例：stdout 319 字节、stderr 0 字节。
- 错误种类有时以 `error(kind)` 标注（如 `error(lean.unknownIdentifier)`），有时没有；解析时不能假设一定有。
- 多行错误会以缩进行延续（如 `type of theorem … is not a proposition` 后跟 `  Nat`）。
- 警告不改变退出码（见 §4.3）。

### 4.2 --json 模式：每行一个 JSON 对象

`lean --json LeanEnv/Smoke.lean` 实测：exit 0，**10 行 JSON**（9 条 `#print axioms` 的 information + 1 条 sorry 的 warning），stderr 为空。样例（节选，字段完整保留）：

@@@json
{"caption":"","data":"'LeanEnv.Smoke.t1' does not depend on any axioms","endPos":{"column":6,"line":20},"fileName":"LeanEnv/Smoke.lean","isSilent":false,"keepFullRange":false,"kind":"[anonymous]","pos":{"column":0,"line":20},"severity":"information"}
{"caption":"","data":"declaration uses sorry","endPos":{"column":10,"line":43},"fileName":"LeanEnv/Smoke.lean","isSilent":false,"keepFullRange":false,"kind":"hasSorry","pos":{"column":8,"line":43},"severity":"warning"}
@@@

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
| 编译成功、只有 warning（如 sorry） | **0** | 普通编译**无法**区分真证明与 `sorry@@ 占位 |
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

@@@text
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
@@@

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
5. 公理审计要**指名道姓**：输出形如 `'<名字>' depends on axioms: [...]`；评估器在验证文件末尾追加 `#check @<theorem>` 与 `#print axioms <theorem>` 再编译（见 §8.2）。
6. 在 `-M 200` 这类「内核级错误」下，`#print axioms` 的输出会变得不可信（实测出现 `'LeanEnv.Smoke.t1' depends on axioms: [t1]` 这种把定理自己列为公理的输出）——**任何编译 error 都应先视为验证失败，不要采信同一文件里的公理结论**。

---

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

@@@python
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
@@@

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

- `leanchecker` **不支持 `--help`**。实测执行 `leanchecker --help` 不会打印帮助，而是长时间运行、吃掉数 GB 内存（曾观测到 24 分钟 CPU、约 4GB RSS，只能手动 kill）。
- `leanchecker` 的用途是 kernel 重放校验（`leanchecker <Module>`），必须**外部超时 + 进程组清理**后才能用。
- 探测工具链能力请用 `lean --help` / `lean --version`；不要用 leanchecker 做能力探测。
- 本仓库的冒烟与评估流程都不调用 leanchecker；需要「独立重放」时再单独设计。

---

<!-- PART5 -->


