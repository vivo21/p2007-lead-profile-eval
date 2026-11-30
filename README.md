# S5-EVAL-011 — biz_ai.lead_profile

## 交付内容

- `suite.yaml`：40条样例的评测定义、输出字段、分布和评分口径。文件采用 JSON 语法（JSON 是 YAML 1.2 的子集），因此可由标准库读取。
- `cases.jsonl`：40条虚构线索与逐字段标准答案。
- `industry_dict.json`、`needs_enum.json`：12类行业和7项需求枚举。
- `needs_enum.md`：七项需求的标注口径。
- `generate_cases.py`：确定性数据生成器。
- `eval_cli.py`：本地 `eval-lint`、`eval-pii-scan` 与 `eval-run` 命令实现。
- `bin/`：Windows 命令包装器。
- `tests/`：分布、字段约束、矛盾标注、PII 规则和 echo mock 的自动检查。
- `reports/`：运行时生成的 lint、PII 和 echo smoke 报告。
- `reports/distribution.md`、`reports/distribution.json`：可重复生成的来源类型、行业、需求和矛盾字段分布表；行业表带合计行（12 个编码 39 条 + null 1 条 = 40，与样例数一致）。
- `manifest.json`：打包前逐文件 SHA-256 与字节数清单。

仓库为 public：本单材料全部是虚构内容，不含真实企业信息、真实联系方式或个人隐私；任务【交付方式】写的是「GitHub 仓库或 PR 链接（私有仓库请邀请审核）」，公开仓库同样在允许范围内。

所有公司、人物、金额和事件均为合成内容；资料中没有客户真实名称或真实联络信息。任务提供的可选外部公司数据服务不需要用于本套件，也未被调用。

融资阶段枚举采用任务原文字面值：`未融资`、`种子`、`天使`、`A 轮`、`B 轮及以后`；材料中出现的“种子轮 / 天使轮 / A轮 / B轮及以后”分别归一到对应枚举值。

`needs` 与 `missing_info` 按元素集合累计 TP/FP/FN，因此能反映部分匹配；其余标量字段按每条样例整体精确匹配。`echo-mock` 的完美分数仅验证评分链路。

## 运行

要求 Python 3.11 或更新版本；实现只使用 Python 标准库。

`suite.yaml` 的文件名是任务交付物清单指定的，但内容是 JSON 语法，`eval_cli.load_suite` 用 `json.loads` 读取，
全程不 import `yaml`。因此运行本套件**不需要 PyYAML 或任何第三方包**，可离线运行：

```powershell
python -S -I .\eval_cli.py lint .\suite.yaml .\cases.jsonl
```

`-S` 关闭 site-packages、`-I` 隔离环境；上面这条命令在该模式下通过，即证明零第三方依赖。
`tests/test_evalkit.py::test_only_standard_library_imports` 会用 AST 扫描全部 `.py` 文件，
断言除本仓库自身模块外只 import 标准库，把这条约束变成可执行的回归检查。

PowerShell：

```powershell
$env:PYTHON = "python"
python .\generate_cases.py
python .\eval_cli.py lint .\suite.yaml .\cases.jsonl --report .\reports\lint.json
python .\eval_cli.py pii-scan .\cases.jsonl --report .\reports\pii-scan.json
python .\eval_cli.py distribution .\suite.yaml .\cases.jsonl --report-dir .\reports
python .\eval_cli.py run .\suite.yaml .\cases.jsonl --adapter echo-mock --report-dir .\reports
python -m unittest discover -s .\tests -v
```

也可使用命令包装器（lint 与 PII 扫描默认读取包内样例）：

```powershell
python .\bin\eval-lint.py
python .\bin\eval-pii-scan.py
python .\bin\eval-run.py --adapter echo-mock --report-dir .\reports
```

`echo-mock` 将每条样例的 `expected_output` 回传给评测器，只验证数据读取、字段评分与报告生成链路；它不是被测模型的能力结果。报告会显式标注 `smoke_only: true` 和 `runtime_verified: false`。

## 验收对应

1. `eval_cli.py lint` 断言总数40以及官网表单12、业务对话16、名片加备注6、矛盾材料6，并校验字段枚举和原文预算。
2. `eval_cli.py pii-scan` 检查邮箱、电话号码以及公司名称的虚构标记。
3. 六条矛盾材料各自有指出冲突的 `expected_points`，争议字段为 null；`tests/test_evalkit.py` 会逐条核验。
4. `eval_cli.py run --adapter echo-mock` 输出字段级 precision、recall、F1 的 JSON 和 Markdown 报告。
