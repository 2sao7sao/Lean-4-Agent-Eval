# Lean 模型与执行入口

从仓库根目录进入 `formal`，由 elan 按 [lean-toolchain](../lean-toolchain) 选择版本。

```bash
cd formal
lake build
lake env lean --run Checks/Verdicts.lean
```

| 文件 | 能检查什么 |
| --- | --- |
| [DataContract](DataContract.lean) | 通过验收需要完整整数行且每行满足声明的加减公式。另证整列复制后合计不变的充要条件。 |
| [VerdictV2](VerdictV2.lean) | 四值聚合，合同摘要、证据等级和缺失回执。与 [Python 实现做有界对照](../../tests/test_verdict_parity.py)。 |
| [Domain/Sales](Domain/Sales.lean) | 差额守恒、零基数、零金额地区覆盖和销售状态机。 |
| [Refines](Refines.lean) | 用允许的输出集合定义规则的强弱，尚未自动比较任意同名规则的语义。 |

[严格合同](../../docs/14-data-contract.md#strict-and-probe)使用 [JSON 入口](../Checks/DataContract.lean)。模型假设输入已按键规范化。取样、字段统一、SQL、执行轨迹与幻灯片抽取仍在模型之外。

销售领域的 [proof check](../../lean_eval/fde/proof.py) 用 Lake 构建 TaskLib，在临时目录编译待审源码，再用独立的 [Audit](../Checks/Audit.lean) 进程导入实际编译结果并检查公理依赖。仅对信任的本地源码运行。模型定理的 T3 标签不提高单次 Agent 运行回执的 T2 等级。
