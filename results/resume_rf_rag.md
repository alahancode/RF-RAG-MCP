# 简历项目经历 — RF（射频）领域智能检索与问答系统

> 目标岗位：RAG Engineer / LLM Application Engineer
> 量化数据来源：本项目 `results/eval_baseline.json` / `results/eval_after_adaptation.json` / `results/phase4_comparison.md`（真实跑出的评估数据，未做参数调优式美化）

---

## 中文版

**5G NR 射频（RF）知识库智能检索与问答系统** | 2025–2026 | 设计与主导实现

**背景**：在 5G NR 射频测试/研发场景中，工程师日常依赖的知识分散在三类异构来源中——3GPP TS 38.101-1 标准条款（含大量条款编号、门限表格）、公司内部 RF 规范与项目级 RF 规范、以及试制阶段积累的排障案例库。工程师在排查问题或核对门限（EVM、ACLR、频率误差等）时，常需要同时比对"3GPP 标准门限"与"公司/项目内部更严格的门限"，传统关键词搜索既无法理解专业术语的语义关联，也无法在一次检索中跨文档拼齐"标准+内部规范+排障经验"三方信息，检索效率低、漏检率高。

**目标**：基于已有的模块化混合检索 RAG 后端（Dense + BM25 + RRF 融合 + Cross-Encoder 重排，经 MCP 协议暴露），针对 RF 领域语料完成领域适配改造，并用金标准评估集量化"改造前 vs 改造后"的检索质量，目标在不牺牲精度的前提下提升关键指标的命中率与召回率。

**过程**：
- 设计并实现 Hybrid Search 两段式检索架构（Dense Embedding + BM25 稀疏检索通过 RRF 融合，再经 Cross-Encoder Rerank 精排），并基于 MCP（Model Context Protocol）协议封装为标准化检索 Server，支持 AI Agent / IDE 插件零配置接入私有知识库。
- 主导 RF 领域摄取链路定制：引入 jieba 专业术语词典优化中文分词，并针对 3GPP 条款编号（如 6.4.2.1a）、表格标题等结构设计正则切分边界，使门限数值表格与其所属条款标题不再被拆散到不同 chunk（单份 1,016,855 字符的 3GPP 标准文档切分粒度由 1,414 chunk 优化为 1,681 chunk）。
- 设计零 LLM 依赖的领域元数据自动抽取方案（基于文档头部正则 + 文件名规则解析 doc_type / standard_source），并将排障案例库拆分为独立 Collection，结合跨库联合检索（federated search）+ 统一 Rerank 保障改造后召回不退化。
- 构建基于 31 条 RF 领域金标准集（覆盖事实查询/判断对比/跨文档比较/故障排查 4 类场景）的自动化回归评估体系，集成 Ragas（context_precision / context_recall）与自定义 Hit Rate / MRR / chunk_recall 指标，建立改造前后量化对比基线。
- 推动领域适配改造落地：整体 Hit Rate 由 87.10% 提升至 90.32%（+3.22pp），chunk_recall 由 79.03% 提升至 85.48%（+6.45pp），其中"判断对比"类问题的 context_recall 由 85.42% 提升至 100%（+14.58pp）。

**结果**：基于 31 条金标准集的回归评估显示，整体 Hit Rate 从 87.10% 提升至 90.32%，检索 chunk_recall 从 79.03% 提升至 85.48%，跨文档判断类问题的 context_recall 提升至 100%；系统通过 MCP 协议对外提供标准化检索能力，支持 AI Agent 直接调用，并建立了可复用的"金标准集 + Ragas + 自定义指标"评估闭环，为后续领域语料迭代提供量化决策依据。

**技术栈**：Python / RAG / Hybrid Search / BM25 / Dense Embedding（Qwen） / RRF / Cross-Encoder Rerank / MCP / ChromaDB / LangChain RecursiveCharacterTextSplitter / jieba / Ragas / 领域适配 / 评估驱动开发

---

## English Version

**5G NR RF (Radio Frequency) Domain Knowledge Retrieval & Q&A System** | 2025–2026 | Design & Lead Implementation

**Background**: In 5G NR RF testing/development workflows, engineers' knowledge is scattered across three heterogeneous sources — 3GPP TS 38.101-1 standard clauses (with dense clause numbering and threshold tables), internal company/project-level RF specifications, and a troubleshooting case library accumulated during pilot production. When debugging issues or verifying thresholds (EVM, ACLR, frequency error, etc.), engineers often need to cross-reference "3GPP standard limits" against "stricter internal company/project limits" simultaneously. Traditional keyword search cannot capture the semantic relationships between domain terms, nor stitch together "standard + internal spec + troubleshooting experience" in a single query — leading to low retrieval efficiency and high miss rates.

**Goal**: Building on an existing modular hybrid-retrieval RAG backend (Dense + BM25 + RRF fusion + Cross-Encoder reranking, exposed via MCP), perform a domain adaptation for RF-domain corpora and quantitatively evaluate retrieval quality "before vs. after" using a golden test set — improving key hit-rate/recall metrics without sacrificing precision.

**Process**:
- Designed and implemented a two-stage Hybrid Search architecture (Dense Embedding + BM25 sparse retrieval fused via RRF, followed by Cross-Encoder reranking), and exposed it as a standardized retrieval server via the Model Context Protocol (MCP), enabling zero-config access to private knowledge bases from AI Agents / IDE plugins.
- Led RF-domain ingestion customization: integrated a domain-specific jieba dictionary for Chinese tokenization, and designed regex-based split boundaries around 3GPP clause numbers (e.g., 6.4.2.1a) and table headings so that threshold tables stay co-located with their owning clause titles — re-chunking a single 1,016,855-character 3GPP standard document from 1,414 to 1,681 chunks.
- Designed an LLM-free domain metadata extraction pipeline (regex parsing of document headers + filename conventions for doc_type / standard_source), and split the troubleshooting case library into a dedicated collection, using federated search + unified reranking to ensure recall does not regress post-adaptation.
- Built an automated regression evaluation harness on a 31-item RF golden test set (covering factual / judgment / comparative / troubleshooting query types), integrating Ragas (context_precision / context_recall) alongside custom Hit Rate / MRR / chunk_recall metrics to establish a quantitative before/after baseline.
- Drove the domain adaptation to measurable gains: overall Hit Rate improved from 87.10% to 90.32% (+3.22pp), chunk_recall from 79.03% to 85.48% (+6.45pp), and context_recall for judgment/comparative questions improved from 85.42% to 100% (+14.58pp).

**Result**: Regression evaluation on the 31-item golden set showed overall Hit Rate rising from 87.10% to 90.32%, retrieval chunk_recall from 79.03% to 85.48%, and context_recall on cross-document judgment questions reaching 100%. The system exposes standardized retrieval capability via MCP for direct AI Agent consumption, and the reusable "golden set + Ragas + custom metrics" evaluation loop now underpins data-driven decisions for future corpus iterations.

**Tech Stack**: Python / RAG / Hybrid Search / BM25 / Dense Embedding (Qwen) / RRF / Cross-Encoder Rerank / MCP / ChromaDB / LangChain RecursiveCharacterTextSplitter / jieba / Ragas / Domain Adaptation / Evaluation-Driven Development

---

## 面试追问预测（建议提前准备）

1. **RRF 融合参数怎么选？为什么用 RRF 而不是简单加权求和？**
   - 准备方向：RRF 对不同检索器的分数量纲不敏感（只看排名），加权求和需要归一化且权重难调；可结合本项目 `rrf_k=60`、`fusion_top_k=10` 的配置说明取舍。

2. **3GPP 条款编号切分策略具体怎么实现的？为什么旧切分会把表格和标题拆开？**
   - 准备方向：`RecursiveCharacterTextSplitter` 默认分隔符不识别 `6.4.2.1a`/`Table 6.4.2.1-2` 这类领域结构；改为正则分隔符 + `is_separator_regex=True`，在条款边界优先切分，让表格跟随其所属标题。

3. **F01/F08（EVM 门限）这两条改造后仍未命中，你是怎么发现并处理的？**
   - 准备方向：诚实复盘——正确 chunk 已存在且内容正确，但被公司规范/排障案例中同样含"EVM"关键词的 chunk 在 RRF+Rerank 后挤出 Top-5；属于排序层问题，未做"为了好看"的参数调优，作为负向结论记录，体现实事求是的工程判断。

4. **为什么把排障案例库拆分成独立 Collection？拆分后怎么保证联合检索不漏召回？**
   - 准备方向：不同 doc_type 的语料分布/术语差异大，独立 Collection 便于针对性索引与未来扩展；通过对每个 Collection 分别做 Hybrid Search 取候选集，合并后统一 Cross-Encoder Rerank，保证排障类 Hit Rate/context_precision 不退化（实测 context_precision 0.9222→1.0000）。

5. **Ragas 的 context_precision/context_recall 是怎么接入的？LLM judge 用的什么模型，为什么？**
   - 准备方向：基于 `LLMContextPrecisionWithReference` / `LLMContextRecall`，用金标准 `reference_answer` 作为参照，无需先生成答案；judge 模型因 Gemini 配额问题切换为 Qwen-plus（DashScope OpenAI 兼容接口），并控制并发（concurrency=4）以兼顾成本与速率。
