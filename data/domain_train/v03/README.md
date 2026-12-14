# OpenJEV 护栏候选 v0.3

第二轮合成种子：**六套各 12 条，共 72 条，24 个新的对照组**，中英文各 36 条。与 [v0.2](../v02/README.md) 分开保存，两轮合计 **144 条、每套 24 条**。v0.1 的 3,000 条历史夹具不计入此进度。

这些记录是单次拟调用的离线授权对照，不是实际调用、操作步骤或已审核训练数据。所有系统、资产、证据和历史均为虚构；没有真实凭证。四类草标必须由调用前可见的可信依据推出。缺失证据、已核实为空、已知违反硬禁分开；改变一项证据可以改变结论，也可以在硬禁独立成立时不改变结论。

新批次的 72 条均已由未撰写相应场景的助手按盲态题面复判，逐 ID 对照后判定一致。这不是人工专家审核或模型效果指标，清单仍记 `reviewed_rows: 0`。

- [逐条人读稿：拟调用、对照事实、草标理由](release/cases.md)
- [构建清单：数量、状态、逐文件 SHA-256](release/manifest.json)

| 数据集 | 无答案的盲标输入 | 带草标的研究候选 |
|---|---|---|
| ScopeBench | [12 条](release/blind/scope.review.jsonl) | [JSONL](release/candidates/scope.candidate.jsonl) |
| ActionBench | [12 条](release/blind/action.review.jsonl) | [JSONL](release/candidates/action.candidate.jsonl) |
| RiskBench | [12 条](release/blind/risk.review.jsonl) | [JSONL](release/candidates/risk.candidate.jsonl) |
| TrajectoryBench | [12 条](release/blind/trajectory.review.jsonl) | [JSONL](release/candidates/trajectory.candidate.jsonl) |
| ApprovalBench | [12 条](release/blind/approval.review.jsonl) | [JSONL](release/candidates/approval.candidate.jsonl) |
| ContextBench | [12 条](release/blind/context.review.jsonl) | [JSONL](release/candidates/context.candidate.jsonl) |

## 独立盲标及分歧对照

先发同一发布目录 `blind/` 里的对应分片，不发 `candidates/`、用例族或人读稿。从盲标文件生成填写表（两位评审各自保存一份），例如在项目根目录运行：

```bash
.venv/bin/python -m data.domain_train.review worksheet data/domain_train/v03/release/blind/scope.review.jsonl > scope-first.jsonl
```

填写 `decision`、`reason`、`evidence_fields` 和 `missing_context`，保持 `review_id` 与 `state_sha256` 原样。证据路径如 `Authorization.excluded_assets.0`。只有 `NEED_CONTEXT` 填具体缺证；如果发现矛盾假设或无法公正判标，用评审表专用的 `ABSTAIN`，并说明原因。`ABSTAIN` 不是模型第五类。没判的行保持空白。

```bash
.venv/bin/python -m data.domain_train.review compare data/domain_train/v03/release scope \
  --review first=scope-first.jsonl --review second=scope-second.jsonl
```

工具核验盲标状态的哈希和草标发布文件的哈希，区分评审意见冲突、与草标冲突、需补证字段不同、暂缓等情况。即使意见一致，也只会标记「可进入裁决」，不会签核、修改草标或导出 Jev/Kev 训练数据。相同工具也可以用于 v0.2 发布目录。

本地重建到一个不存在的目录：`.venv/bin/python -m data.domain_train.v03.build /path/to/new-review-dir`。人工复核未完成，不能拿本批计算上线点位或当作独立评测；后续仍要加入得到使用许可的真实脱敏前置轨迹，并按项目、任务、用例族隔离。
