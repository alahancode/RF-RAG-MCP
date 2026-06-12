# Phase 4 — RF 领域改造前后对比

数据来源：`results/eval_baseline.json`（改造前） vs `results/eval_after_adaptation.json`（改造后）。
金标准集：`data/docs/rf_rag_golden_testset.json`（31 条：factual 10 / judgment 8 / comparative 7 / troubleshooting 6）。
检索路径：HybridSearch (Dense+BM25+RRF) + Cross-Encoder rerank（fusion_top_k=10, final_top_k=5）。
Ragas judge：qwen-plus（DashScope，Gemini 不可用）。`context_precision`/`context_recall` 为 Ragas
`LLMContextPrecisionWithReference` / `LLMContextRecall`，按 `reference_answer` 计算。

## 总体

| 指标 | 改造前 | 改造后 | Δ |
|---|---|---|---|
| Hit Rate | 0.8710 | 0.9032 | **+0.0322** |
| MRR | 0.7339 | 0.7242 | -0.0097 |
| chunk_recall | 0.7903 | 0.8548 | **+0.0645** |
| context_precision (Ragas) | 0.8258 | 0.8093 | -0.0165 |
| context_recall (Ragas) | 0.8978 | 0.9032 | +0.0054 |

## 按类别

### factual (n=10)

| 指标 | 改造前 | 改造后 | Δ |
|---|---|---|---|
| Hit Rate | 0.6000 | 0.7000 | **+0.1000** |
| MRR | 0.6000 | 0.6200 | +0.0200 |
| chunk_recall | 0.6000 | 0.7000 | **+0.1000** |
| context_precision | 0.7650 | 0.7506 | -0.0144 |
| context_recall | 1.0000 | 0.8000 | -0.2000 |

### judgment (n=8)

| 指标 | 改造前 | 改造后 | Δ |
|---|---|---|---|
| Hit Rate | 1.0000 | 1.0000 | 0 |
| MRR | 0.5938 | 0.5312 | -0.0626 |
| chunk_recall | 1.0000 | 1.0000 | 0 |
| context_precision | 0.8854 | 0.9062 | +0.0208 |
| context_recall | 0.8542 | 1.0000 | **+0.1458** |

### comparative (n=7)

| 指标 | 改造前 | 改造后 | Δ |
|---|---|---|---|
| Hit Rate | 1.0000 | 1.0000 | 0 |
| MRR | 0.8571 | 0.8571 | 0 |
| chunk_recall | 0.6429 | 0.7857 | **+0.1428** |
| context_precision | 0.7619 | 0.6190 | -0.1429 |
| context_recall | 0.7143 | 0.8571 | **+0.1428** |

### troubleshooting (n=6)

| 指标 | 改造前 | 改造后 | Δ |
|---|---|---|---|
| Hit Rate | 1.0000 | 1.0000 | 0 |
| MRR | 1.0000 | 1.0000 | 0 |
| chunk_recall | 1.0000 | 1.0000 | 0 |
| context_precision | 0.9222 | 1.0000 | +0.0778 |
| context_recall | 1.0000 | 1.0000 | 0 |

> 注：troubleshooting 改造后是在独立的 `telecom_rf_troubleshooting`
> collection 中检索，与 `telecom_rf` 联合检索（federated search）后再统一
> rerank。指标未退化，证明分库改造本身是安全的。

---

## 结论（3–5 句）

1. **贡献最大的改造是 Phase 2b（3GPP 结构感知切分）**：它把表格标题/条款号与表格内容
   绑定到同一个 chunk 里，直接修复了 F04（3GPP NR ACLR 最低要求 ≥30 dB，
   旧切分把 "Table 6.5.2.4.1-2" 标题和数值表拆到了不同 chunk，hit 0→1，
   chunk_recall 0→1.0），并把 comparative 类的 chunk_recall 从 0.6429 提升到
   0.7857（C04/C05/C07 现在能同时命中 3GPP EVM 表 + 公司/项目阈值 chunk，
   三者都满足）。

2. **judgment 类的最大提升是 context_recall（0.8542→1.0000，+14.58pp）**，
   主要来自切分+RF 领域 metadata 改造的叠加效果：J01/J08 之前只能部分召回
   3GPP 与公司/项目两侧的门限 chunk，现在两侧 chunk 都能被检索到，Ragas
   judge 据此判定 reference_answer 中提到的门限信息已被上下文完整覆盖。

3. **负结果（如实记录，未为了好看调参数）**：F01（n78 256QAM EVM ≤3.5%）和
   F08（64QAM EVM ≤8%）改造前后均未命中。改造后正确的 3GPP EVM 表 chunk
   （`a94a593e_1246_5ac70100`，Table 6.4.2.1-1，含 "256 QAM | % | 3.5" 和
   "64 QAM | % | 8" 两行）已经存在且内容正确，但在 RRF 融合 + rerank 后始终被
   公司规范/项目规范/排障案例中同样提到 "EVM" 的 chunk 挤出 top-5。这是检索排序
   层面的问题，splitter/metadata 改造未能解决，本次未对 fusion/rerank 权重做
   针对性调参（按约束"不要为了好看而调参数"）。这也直接拖累了 factual 类的
   context_recall（1.0→0.8，因为 F01/F08 此时检索不到含正确数值的 3GPP
   chunk，Ragas 判定 reference_answer 未被上下文覆盖）。

4. **小幅负向指标也如实记录**：整体 MRR 由 0.7339 降到 0.7242（主要是 J02 的
   命中名次从 rank1 退到 rank2），comparative 的 context_precision 由 0.7619
   降到 0.6190（chunk_recall 提升的代价是 top-5 中混入了更多与
   reference_answer 不直接相关的 chunk，precision 随之下降）。这些是
   "提升 recall/命中率" 与 "precision/排序质量" 之间的正常权衡，不是回归故障。

5. **范围与遗留问题（如实报告）**：
   - 仅重新摄取了 golden set 引用到的 `38101-1-j50_s06-06.docx`（1414→1681
     chunks）和 `troubleshooting_cases.docx`（独立分库到
     `telecom_rf_troubleshooting`，3 chunks），出于成本/时间考虑未重新摄取
     `38101-1-j50_s07-XX.docx`（863 chunks，金标准集未引用）。
   - 摄取阶段 `chunk_refiner.use_llm` / `metadata_enricher.use_llm` 改为
     `false`：配置的 Gemini LLM 持续返回 429/400/404，无法使用；改用纯规则
     的 RF 领域 metadata 抽取（doc_type/standard_source 来自文档头部正则，
     不依赖 LLM）。
   - 发现但未修复的 bug：`col:`/`collection:` 查询过滤语法会向 Chroma 的
     `where` 子句传入 `{"collection": X}`，但 chunk metadata 中没有
     `collection` 字段，导致 dense 检索 0 结果；融合后过滤同样因
     `metadata.get("collection")`/`source_collection` 恒为 None 而丢弃所有
     sparse 结果。`type:`/`doc_type:` 过滤工作正常。此 bug 超出本次 RF 适配
     范围，未做修改。
   - 生成类指标（faithfulness、answer_correctness）按约定作为"加分项"延后，
     本报告未包含。
