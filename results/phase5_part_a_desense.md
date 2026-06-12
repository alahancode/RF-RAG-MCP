# Phase 5 · Part A — Desense 消歧测试

## 1. 摄取与 chunk 映射（已确认）

`desense_cases.docx` 中 DESENSE-A..E 五个案例在原文里被全局 splitter（chunk_size=1000）
合并成 3 个 chunk（A 单独、B+C+D 合并、E+F 合并），不满足"每条案例落在各自独立 chunk"的要求。

**处理方式**：未修改影响 Phase 1-4 基线的全局 splitter 配置（风险高），而是把
`desense_cases.docx` 拆分为 5 个独立的 `.docx` 文件（`desense_case_A.docx` ~
`desense_case_E.docx`，各自带修正后的 `*doc_type: troubleshooting | standard_source: 试制经验
| 适用频段: RF 单板*` 头部，使其能被现有 `RF_HEADER_PATTERN` 正确解析），分别摄取进
`telecom_rf_troubleshooting` collection。每个文件 < 1000 字符，splitter 各产出 1 个 chunk。

### DESENSE-A..E → chunk 映射

| 案例 | chunk_id | doc_type | standard_source | rf_band |
|---|---|---|---|---|
| DESENSE-A · 单体滤波器隔离度不足 | `a4b59763_0000_608dca6f` | troubleshooting | 试制经验 | RF 单板 |
| DESENSE-B · 参考时钟/晶振谐波落入 RX 带 | `95abbc70_0000_ac0ed25f` | troubleshooting | 试制经验 | RF 单板 |
| DESENSE-C · MIPI / 数字总线耦合 | `b6b6a981_0000_7512e586` | troubleshooting | 试制经验 | RF 单板 |
| DESENSE-D · LNA 自激 / 不稳定 | `9070ea47_0000_87e41e4e` | troubleshooting | 试制经验 | RF 单板 |
| DESENSE-E · 滤波器单体不良 | `96b486fa_0000_67c55f74` | troubleshooting | 试制经验 | RF 单板 |

每个案例确认为独立 chunk（1 文件 = 1 chunk，不再混入相邻案例）。

### DESENSE-F → 既有 PDF chunk 映射

`RF_Desense案例分享.pdf`（已在 `telecom_rf` collection 中，本次未重复摄取）共 9 个
chunk（`20fd24cc_0000_*` ~ `20fd24cc_0008_*`）。承载"症状 + 近场扫描定位 + 根本原因
（L2 电感）"判别信息的是其中 2 个：

| chunk_id | chunk_index | 内容摘要 |
|---|---|---|
| `20fd24cc_0000_3804fe08` | 0 | 问题描述/症状：n41 发射时 Wi-Fi 2.4G 接收灵敏度恶化 17.4 dB（desense），初步假设三类来源 |
| `20fd24cc_0001_b9d7cc30` | 1 | 近场热点扫描：PA 输出匹配网络 L2 处有强辐射热点（+18dB）；定位结论：串联电感 L2 是主要辐射源 |

其余 7 个 chunk（电感选型对比表、绕线工艺对比、匹配拓扑方案对比、设计规范建议等）**未**标为
DESENSE-F 的命中目标，仅这 2 个 chunk 视为 ground truth。

> 以上映射已在脚本运行前写入 `tests/fixtures/rf_golden_mapping.json` 的
> `_label_to_chunks.DESENSE-A` ~ `DESENSE-F`。

---

## 2. rf_golden_desense_family.json（18 条）评估结果

检索路径：HybridSearch federated（`telecom_rf` + `telecom_rf_troubleshooting`）+
Cross-Encoder rerank，fusion_top_k=10，final_top_k=5。指标：rank-1 accuracy（top-1 是否命中
expected chunk）、MRR。

### 整体

| 指标 | 数值 |
|---|---|
| rank-1 accuracy | **0.6667**（12/18） |
| MRR | **0.7639** |

### 按根因一致性（同一根因的 3 条 paraphrase 是否都命中同一案例）

| 根因 | rank-1 accuracy | 3 条是否全部命中 | 3 条 top-1 是否落在同一 chunk |
|---|---|---|---|
| DESENSE-A | 0.667（2/3） | ✗ | ✗（DS-A2 误判） |
| DESENSE-B | 0.333（1/3） | ✗ | ✗（DS-B2/B3 误判，且互不相同） |
| DESENSE-C | 1.000（3/3） | ✓ | ✓ |
| DESENSE-D | 1.000（3/3） | ✓ | ✓ |
| DESENSE-E | 1.000（3/3） | ✓ | ✓ |
| DESENSE-F | 0.000（0/3） | ✗ | ✗ |

**逐条 miss 详情（如实记录）：**

- **DS-A2**（"整批模组打开发射就掉灵敏度...加滤波灵敏度回来不少"）：rank-1 命中
  `caa08e2a_0001_26f11e43`（既有 troubleshooting TS-0003/0004/0005 案例库 chunk，因含
  "灵敏度""匹配网络""电感"等高频词），DESENSE-A 正确 chunk 排第 4。dense-only 本条本身能
  rank-1 命中（说明语义上是对的），但 hybrid 融合+rerank 后被通用案例库 chunk 反超。
- **DS-B2**（"某信道灵敏度差...频谱细线杂散"）：rank-1 命中 DESENSE-D
  (`9070ea47_0000_87e41e4e`，LNA 自激)，正确的 DESENSE-B 未进入 top5 的 dense 候选（dense
  rank1=0），说明该措辞与 D 案例描述（"自带杂散"）语义距离更近，是真实的语义混淆，不是
  排序层小问题。
- **DS-B3**（"接收只在某固定频率上恶化...单频尖刺"）：dense-only 能 rank-1 命中
  DESENSE-B，但 hybrid+rerank 后 DESENSE-A 与 D 反超到前两位，正确答案掉到第 3。
- **DS-F1/F2/F3**：均未在 top-1 命中 PDF 的 2 个目标 chunk 之一；MRR 分别为
  0.500/0.333/0.333，即正确 chunk 出现在 rank2~3。
  - 反超 DESENSE-F 的主要是新摄取的 DESENSE-A（`a4b59763_..608dca6f`）和 DESENSE-C
    （`b6b6a981_..7512e586`）chunk——这两个新 chunk 内容简短（约 350~400 字符）、单一主题
    密度高，向量相似度普遍偏高，容易在语义上"压过"内容更长、信息更分散的 PDF 案例 chunk。
  - 这是一个**新增的、未预期到的负面交互**：本次新摄取的 5 个短小单主题 chunk
    在与已有长文档 chunk 竞争时具有"不公平"的相似度优势，导致 DESENSE-F（唯一命中目标
    在长文档里的根因）的 rank-1 全部失守。

### Ablation（BM25-only / Dense-only / Hybrid+rerank）

| 模式 | rank-1 accuracy | MRR |
|---|---|---|
| BM25-only | **0.1111**（2/18） | 0.2407 |
| Dense-only | **0.4444**（8/18） | 0.5944 |
| Hybrid + rerank（生产路径） | **0.6667**（12/18） | 0.7639 |

> 18 条查询按设计"全部只描述现象、不含根因术语"（meta.purpose），因此 BM25 关键词匹配
> 几乎失效（0.11）；Dense 语义检索显著更好（0.44）；Hybrid+rerank 在两者基础上进一步提升到
> 0.67，证明混合检索+重排对"现象描述→根因案例"这种语义消歧任务确实有效，但仍有约 1/3
> 的查询（尤其 DESENSE-B、DESENSE-F）未能 rank-1 命中。

---

## 3. 结论（如实记录，未调参）

1. **DESENSE-C/D/E 三个根因对 3 种措辞都 100% 鲁棒**——这三类案例的现象描述
   （"宽带底噪+数字相关"、"自带杂散+电压敏感"、"单板坏+换件恢复"）在语义上彼此区分度高，
   且与库中其他内容重叠少，hybrid+rerank 稳定命中。
2. **DESENSE-A/B 在 1/3 的措辞下被库内其他 troubleshooting/desense chunk 抢占 rank-1**，
   显示当措辞更贴近"通用现象描述"（如"灵敏度变差""单频杂散"）而缺少强区分性短语
   （"全批一致 + 加滤波有效"）时，系统容易与相邻根因（A↔其他、B↔D）混淆。
3. **DESENSE-F（0/3）是本次最明显的负结果**：根因判别信息分布在一篇较长 PDF 报告的 2 个
   chunk 中，而本次新摄取的 5 个短小单案例 chunk 在向量空间中相似度普遍更高，系统性地把
   DESENSE-F 挤出 rank-1（但仍排进 rank2~3，MRR>0）。这与 Phase 4 报告中 F01/F08 的"正确
   chunk 存在但被挤出 top-N"问题同源——**短而集中的 chunk 与长而综合的 chunk 在同一向量空间
   竞争时存在系统性的相似度不平衡**，本次未做任何参数调整或 chunk 改写来"修正"这一现象，
   如实记录为待解决问题。
4. **BM25 在"只描述现象、不含术语"的查询下基本失效（0.11）**，印证了 hybrid 架构中 dense
   检索承担了消歧的主要职责，BM25 更适合术语/编号精确匹配场景（如 3GPP 条款号）。
5. **范围说明**：本评估未涉及 Ragas 生成类指标（faithfulness/answer_correctness），仅做
   检索层 rank-1/MRR；按约定作为加分项延后。
