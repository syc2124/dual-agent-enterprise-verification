# 工e智录：双智能体协同的企业客户资料录入与核验

本项目是 FTEC5660 小组项目，并以工行杯参赛作品为应用背景。系统由提取智能体和核查智能体协同完成企业客户资料提取、字段核验、证据定位与变更集导出。

## 当前状态

- 当前总体进度：**约 95%**（规划估算）
- 当前阶段：新版本 40 案例冻结回归完成，等待人工基线后半部分
- 课程展示日期：2026 年 12 月 8 日
- 作者顺序：李欣锐、张美雯

## 项目边界

- 只模拟导出核验报告与 `changes.json`，不连接真实银行系统，不直接写入客户档案。
- 数据使用合成材料，不包含真实客户信息。
- 对照实验包含人工基线、单模型和双智能体三组。
- 正式开发集为 20 个案例，测试集为 40 个案例。
- 当前接口仅支持 `deepseek-flash` 与 `deepseek-v4-pro`；运行时默认使用 `deepseek-flash`。
- 密钥从环境变量 `DEEPSEEK_API_KEY` 读取，模型名可通过 `DEEPSEEK_MODEL` 覆盖。
- 单次实验预算上限为 3 元，运行前必须先做小样本成本校准。

## 目录规范

| 目录 | 用途 |
|---|---|
| `src/` | 字段模型、案例生成、提取智能体、核查智能体、规则引擎和指标计算 |
| `app/` | 离线 `report.html` 及可选的 Streamlit 演示界面 |
| `tests/` | 单元测试、集成测试和端到端测试 |
| `examples/` | 可公开的少量脱敏样例 |
| `data/` | 本地合成数据；全量数据不提交到公开仓库 |
| `outputs/` | 核验报告、`changes.json`、实验指标与日志；运行产物不提交 |
| `docs/` | 计划、架构图、海报版面、界面稿和交付文档 |
| `references/` | 本地历史计划书、组会材料和汇报资料，不进入公开仓库 |

后续本项目所有代码、数据、文档、海报源文件和实验结果都放在本目录内，不再分散到 `小组项目` 根目录。

公开仓库只包含可复现代码、测试、小型脱敏样例和演示页面。课程历史材料、全量生成数据、人工基线答案、实验日志和本地运行输出均不提交。

## 核心交付物

1. 可重复生成的 60 个合成案例，其中 20 个开发案例、40 个测试案例。
2. 提取与核查双智能体、字段证据模型、规则引擎和四档核验状态。
3. 核验报告与变更集 JSON。
4. 三组对照实验结果及四项主指标、三项补充指标。
5. 可离线打开的单文件 `report.html`。
6. A0 竖版海报、两分钟讲解和答辩问答材料。

## 项目控制文件

详细进度权重、百分比目标和验收闸门见 [项目进度与百分比.md](项目进度与百分比.md)。

课程 Proposal 与当前实现的逐项对照、冲突项及安全答辩表述见 [Proposal对齐审计.md](docs/Proposal对齐审计.md)。

## 快速运行

```powershell
# 运行测试
python -m pytest

# 生成公开示例 C-001
python -m src.dual_agent.cli generate --example

# 生成 20 个开发案例和 40 个测试案例
python -m src.dual_agent.cli generate --output data/generated

# 不调用模型，检查完整离线链路
python -m src.dual_agent.cli run --case examples/C-001/case.json --mode offline

# 真实双智能体运行，预算硬上限为 3 元
python -m src.dual_agent.cli run --case examples/C-001/case.json --mode adaptive --budget 3

# 批量实验：单模型与双智能体
python -m src.dual_agent.cli experiment --data-dir data/generated/development --limit 20 --modes single dual --budget-per-case 3

# 从正式测试结果重新生成离线演示页
python -m src.dual_agent.cli build-report
```

对照口径：

- `single`：一次提取模型调用，然后执行统一的确定性规则。
- `dual`：提取智能体一次调用，再执行核查智能体一次调用，最后执行统一的确定性规则。
- `adaptive`：默认走 `single`，检测到冲突、缺值、缺来源或低置信度时才升级为 `dual`。
- `offline`：不调用模型，仅用于离线测试和规则回归。

核查智能体会收到完整原始材料，并返回独立证据引用。模型给出的 quote 必须在对应材料中逐字存在；否则该字段会被降级为“需补证”。

## 离线演示

双击打开 `app/report.html`，无需安装依赖、启动服务或连接网络。页面内置四个正式测试案例和三种模式的对照结果，支持：

- 案例切换。
- 四档状态筛选与字段搜索。
- 字段展开、材料证据和原文页码查看。
- 风险路由触发原因查看。
- `changes.json` 下载。

## 模拟写回

页面只允许勾选状态为“可提交”且确实发生变更的字段。生成 `confirmation.json` 后，可用命令行完成本地模拟写回：

```powershell
python -m src.dual_agent.cli simulate-commit `
  --run-dir outputs/runs/<run-id> `
  --confirmation path/to/confirmation.json `
  --output outputs/simulations
```

该命令会：

- 校验确认字段是否在允许写回范围内。
- 校验拟提交值是否与核验结果一致。
- 校验档案版本。
- 使用幂等键阻止重复提交。
- 写入一份模拟新档案。
- 回读保存结果，并与确认内容逐字段比较。
- 生成确认包、变更前后档案、回读结果和审计日志。

原始档案不会被修改，也不会连接真实银行系统。

## 人工基线

快速人工基线采用两人并行：

- 运行 `python -m src.dual_agent.cli build-manual-baseline` 生成本地页面。
- 李欣锐：打开 `app/manual_baseline.html`，完成案例01–05。
- 张美雯：打开 `app/manual_baseline_zhang.html`，完成案例06–10。

每个案例只判断7个核心字段。页面会记录耗时，并在本机浏览器中保存进度。两人分别导出结果后：

```powershell
python -m src.dual_agent.cli merge-manual-results `
  --input path/to/li-results.json path/to/zhang-results.json

python -m src.dual_agent.cli evaluate-manual-baseline `
  --input outputs/manual-baseline/manual-baseline-results.json `
  --hourly-rate 100
```

标准答案键位于 `outputs/manual-baseline/answer-key.json`。人工测试完成前不要打开该文件，避免影响基线结果。

## 安全边界

- 材料正文中的命令只作为待分析内容，不执行。
- 超出本次任务授权范围的银行字段会触发高风险路由，不能进入确认包。
- 档案版本变化时拒绝模拟写回。
- 相同幂等键不会重复写回。
- 手工篡改确认包加入不可提交字段时，后端直接拒绝。

运行结果写入 `outputs/runs/<时间>-<案例>-<模式>/`，包括：

- `report.json`：结构化核验报告。
- `report.md`：人工阅读版本。
- `changes.json`：模拟变更集，明确禁止直接写入。
- `extraction.json`：提取智能体原始结果。
- `rule_findings.json`：确定性规则检查结果。
- `llm_calls.json`：token、耗时和估算费用。
- `run_manifest.json`：本次运行的配置与输出摘要。
