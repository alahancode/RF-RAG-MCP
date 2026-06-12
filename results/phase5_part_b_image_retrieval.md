# Phase 5 · Part B — 图片检索测试（"搜文字出图"）

## 0. Step 0：图片抽取 + caption 前置检查（已解决两个阻塞项）

摄取 `RF_Desense案例分享.pdf`（= DESENSE-F，`telecom_rf` collection）时，图片抽取和
caption 生成最初都未生效，定位到两个独立问题，均已修复：

1. **PyMuPDF 未安装**：`src/libs/loader/pdf_loader.py` 的图片抽取依赖 `fitz`
   （PyMuPDF），未安装时静默跳过（仅打印 warning）。已执行
   `.venv/bin/pip install pymupdf`（v1.27.2.3）。
2. **Vision LLM 配置仍指向 Gemini（配额已耗尽）**：`config/settings.yaml` 的
   `vision_llm` 段此前是 `provider: gemini` / `GEMINI_API_KEY`（与 Phase 3/4 中
   文本 LLM 同样的配额问题）。改为通过 DashScope 的 OpenAI 兼容端点调用
   `qwen-vl-plus`（复用 `QWEN_API_KEY`）：
   ```yaml
   vision_llm:
     provider: "openai"
     model: "qwen-vl-plus"
     api_key: "${QWEN_API_KEY}"
     base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1"
     max_image_size: 2048
   ```
   但仅改配置仍报 401（"Incorrect API key"）——排查发现
   `src/libs/llm/openai_vision_llm.py` 的 `OpenAIVisionLLM.__init__` 从未读取
   `vision_settings.base_url`，base_url 解析链只认构造函数参数 / Azure 推导 URL /
   硬编码默认值 `https://api.openai.com/v1`，导致配置里的 DashScope `base_url`
   被静默忽略。**代码修复**：在 base_url 解析链中插入
   `elif vision_base_url:`（来自 `vision_settings.base_url`）分支。修复后直接
   验证 `chat_with_image()` 可正常返回中文 caption。

`--force` 重新摄取 `RF_Desense案例分享.pdf` 后：
- 共抽取 **13 张图片**（`f7ed4661_2_1` ~ `f7ed4661_9_1`），全部生成了非空、具体的中文
  caption（不是"一张彩色图"这类泛化描述）。
- 顺带处理：因 chunk 内容变化（图片占位符/caption 写入），承载图片的 chunk（原 idx8）
  两次产生新 chunk_id，旧 chunk_id 均手动从 ChromaDB 删除（`telecom_rf` collection
  count 恢复为 2562），并重建了 `telecom_rf` 的 BM25 索引
  （`scripts/repair_bm25.py --collection telecom_rf`）。idx0/idx1（DESENSE-F 在
  Part A 中映射的两个 chunk）chunk_id 未变，Part A 结果不受影响。

## 1. 13 张图片的实际 caption（原样打印，供确认）

| image_id | caption 摘要（完整版见 `results/eval_image_retrieval.json` 提取脚本 / 原始 chunk 元数据） | 备注 |
|---|---|---|
| `f7ed4661_2_1` | 接收器灵敏度测试设置流程图（Signal Gen → Directional Coupler → Variable Attenuator → DUT，VSA/Power Meter） | 与 5 个逻辑标记均不对应 |
| `f7ed4661_3_1` | 电路图 + 彩色热成像背景（25.1°C–33.0°C 温度刻度），标注元件 JP1.2/JP1.3/FB1.1/C1.3/IC1.1/TP1.3/TP1.4/Q1.2/K1.2/JP1.5；caption 推测"该电路可能是控制电路…温度热图表示电路工作时的热量分布" | **IMG-NEARFIELD-HEATMAP 候选，但 caption 泛化**（见下文 §3） |
| `f7ed4661_3_2` | 射频电路简化示意图：PA → π匹配网络（虚线框，标注 C1-L2-C3，"Tuning In Progress"）→ ANT | → **IMG-SCHEMATIC** |
| `f7ed4661_4_1` | PCB 顶层布局图"Top Layer - Copper (v2.1) - Mainboard v2.1 (RF Area 3)"，标注 C1/L2/RF PA_OUT/GND Via Clustering/RF CPWG Trace Width Control/High-Density RF Tuning Area/RF ANT_IN/U4 | → **IMG-PCB-LAYOUT** |
| `f7ed4661_5_1` | 红色"X"图标（通用，无具体内容） | 无对应逻辑标记 |
| `f7ed4661_5_2` | 绿色方块+白色对勾图标（通用） | 无对应逻辑标记 |
| `f7ed4661_6_1` | 五种品牌电感 X-ray 内部结构对比图（Murata LQP03TN3N3B02 垂直绕线、TDK MLG0603P3N3BT 垂直绕线、Samsung CL05NP3N3BBNC 水平绕线、Coilcraft 0201HP-3N3XJLU 水平绕线、Murata LQG15HN3N3S02 水平绕线） | → **IMG-INDUCTOR-CT** |
| `f7ed4661_7_1` | 绿色方块+白色对勾图标（通用） | 无对应逻辑标记 |
| `f7ed4661_8_1` | 绿色背景+白色对勾图标（通用） | 无对应逻辑标记 |
| `f7ed4661_8_2` | 红色"X"图标（通用） | 无对应逻辑标记 |
| `f7ed4661_8_3` | 黄色三角警告标志+黑色感叹号（通用） | 无对应逻辑标记 |
| `f7ed4661_8_4` | 垂直绕线 vs 水平绕线磁场分布对比图：(A) 垂直绕线 — L2(Sub-6G匹配)、μ_vertical方向、B_from L2发散磁场、B_from eddy currents强耦合磁场平行；(B) 水平绕线 — μ_horizontal方向、B_from L2弱磁场、B_from eddy currents弱耦合磁场垂直；标注"水平间距:3.2mm"，标题"磁场方向示意图 (Magnetic Field Direction Overview)" | → **IMG-FIELD-DIAGRAM** |
| `f7ed4661_9_1` | 绿色方块+白色对勾图标（通用） | 无对应逻辑标记 |

**整体观察**：13 张图中 7 张（`5_1/5_2/7_1/8_1/8_2/8_3/9_1`）是通用红叉/绿勾/黄色警告
UI 图标——推测来自 PDF 中某个"是否满足指标"结果表格的状态标记，与本测试的 5 个领域
逻辑标记均无关。`2_1`（灵敏度测试流程图）也不对应任何逻辑标记。其余 5 张
（`3_1/3_2/4_1/6_1/8_4`）caption 均具体、含领域术语和元件标注，**不是"一张彩色图"
这种失败模式**——image_captioning 改造对这 5 张是有效的。

## 2. Phase 5f：5 个逻辑标记 → 实际图片映射（已用于 5g 评估）

| 逻辑标记 | 映射到的 image_id | 置信度 |
|---|---|---|
| IMG-NEARFIELD-HEATMAP（近场扫描热力图） | `f7ed4661_3_1` | **低 / 存疑**（见 §3） |
| IMG-INDUCTOR-CT（五款电感 X-ray 对比） | `f7ed4661_6_1` | 高，caption 与 reference 高度一致 |
| IMG-FIELD-DIAGRAM（磁场方向示意图） | `f7ed4661_8_4` | 高，caption 标题就是"磁场方向示意图" |
| IMG-PCB-LAYOUT（PCB 布局截图） | `f7ed4661_4_1` | 高，caption 明确"PCB...Top Layer...RF Area" |
| IMG-SCHEMATIC（Pi 型匹配原理图） | `f7ed4661_3_2` | 高，caption 明确"π匹配网络...C1-L2-C3" |

**§3 IMG-NEARFIELD-HEATMAP 的"caption 过于泛化"问题（如实标注，按约定不阻塞，继续往下跑）**：

13 张图中没有一张 caption 明确写出"近场探头扫描"或"辐射热点集中在匹配电感 L2"。
最接近的候选是 `f7ed4661_3_1`——它确实是一张"电路图 + 彩色热力背景（25.1–33.0℃温度
刻度）"的图，形式上符合"近场扫描热力图"，但 Qwen-VL 给出的 caption 把它解读成了
"控制电路 + 温度分布图"，列举的元件（FB1.1/IC1.1/Q1.2/K1.2 等继电器/晶体管类元件）
明显不是 DESENSE-F 案例中讨论的 PA 输出匹配网络元件（C1/L2/C3），也完全没有提到
"匹配电感""热点""近场探头"等关键术语。这正是任务预先设想的"caption 过于泛化/
跑偏"的情况——**caption 在视觉形式上抓住了"热力图"这个表象，但语义上没有抓住
"近场扫描定位匹配电感热点"这个 RF 故障排查领域的核心含义**。

## 3. Phase 5g：rf_golden_image_retrieval.json（5 条）评估结果

评估分两阶段（当前架构没有独立的图片向量索引，"搜文字出图"需经过 chunk 检索 +
chunk 内 caption 相似度排序两步）：

- **Stage 1（chunk 检索）**：联邦 HybridSearch（`telecom_rf` +
  `telecom_rf_troubleshooting`）+ Cross-Encoder rerank，检查唯一携带图片的 chunk
  `20fd24cc_0008_f87a11b4` 是否进入 top-5。
- **Stage 2（chunk 内图片排序）**：用与正文相同的 Qwen 向量模型
  （`text-embedding-v4`）分别 embed 5 个查询和 13 个 caption，按 cosine
  相似度排序，取 top-1 caption 对应的图片。

**指标：image rank-1**（stage2 top-1 图片是否为 5f 映射的正确图片）。

| ID | 查询 | expected | stage1 命中(rank) | stage2 top-1 (label, sim) | image rank-1 |
|---|---|---|---|---|---|
| IMG01 | 显示辐射热点集中在匹配电感位置的近场扫描热力图 | IMG-NEARFIELD-HEATMAP | ✗（未进 top5） | `f7ed4661_6_1` (IMG-INDUCTOR-CT, 0.5631) | **0** |
| IMG02 | 五款不同绕线工艺电感的 X-ray 内部结构对比图 | IMG-INDUCTOR-CT | ✓ (rank 5) | `f7ed4661_6_1` (IMG-INDUCTOR-CT, 0.7919) | 1 |
| IMG03 | 对比垂直绕线与水平绕线电感磁场方向的示意图 | IMG-FIELD-DIAGRAM | ✓ (rank 2) | `f7ed4661_8_4` (IMG-FIELD-DIAGRAM, 0.7466) | 1 |
| IMG04 | RF 匹配区域在 PCB 顶层的布局位置图 | IMG-PCB-LAYOUT | ✓ (rank 2) | `f7ed4661_4_1` (IMG-PCB-LAYOUT, 0.7029) | 1 |
| IMG05 | PA 输出 Pi 型匹配网络（C-L-C）的电路原理图 | IMG-SCHEMATIC | ✓ (rank 3) | `f7ed4661_3_2` (IMG-SCHEMATIC, 0.6763) | 1 |

### 整体

| 指标 | 数值 |
|---|---|
| image rank-1 accuracy | **0.8000**（4/5） |
| stage1 chunk hit rate（@top5） | **0.8000**（4/5） |

## 4. 结论（如实记录，未调参）

1. **4/5（IMG02–IMG05）整条链路打通且正确**：图片被成功抽取、Qwen-VL 生成的
   caption 含具体领域术语（电感型号、PCB 区域标注、π匹配元件标号、磁场方向标题等），
   chunk 检索能在 top-5 内找到承载图片的 chunk，caption 向量相似度排序也能把正确
   图片排到第一。这 4 条的 stage2 相似度（0.68–0.79）明显高于 IMG01（0.55 区间），
   说明"caption 质量好 → 检索准"这条链路本身是有效的。
2. **IMG01（IMG-NEARFIELD-HEATMAP）是本次最明显的负结果**：
   - Stage 1 失败——chunk `20fd24cc_0008_f87a11b4` 未进入该查询的 top-5（即生产
     检索路径根本不会把携带图片的 chunk 召回给这条查询）。
   - Stage 2 即便假设 chunk 已召回，5 候选图片的相似度全部偏低且彼此接近
     （0.5155–0.5631），正确候选 `f7ed4661_3_1` 仅排第 3（0.5489），被
     `f7ed4661_6_1`（电感 X-ray，0.5631）和 `f7ed4661_3_2`（π匹配原理图，0.5533）反超。
   - 根因如 §3 所述：`f7ed4661_3_1` 的 caption 把图片描述成"控制电路+温度分布"，
     未命中"近场扫描""匹配电感""热点"等查询关键词/语义，导致与查询的向量相似度
     系统性偏低。这不是检索算法的问题，而是 **caption 语义与查询语义的领域对齐
     问题**——image_captioning 的 prompt 若不引导模型识别"这是一张近场探头扫描
     图，请描述测量场景、扫描对象和热点位置"，Qwen-VL 默认会按"看到了什么元件
     和颜色"的通用图像描述模式作答，丢失 RF 故障定位场景下最关键的语义信息。
3. **架构层面的诚实补充**：当前系统没有独立的图片/caption 向量索引——"搜文字出图"
   实际上依赖（a）chunk 级检索先找到含图片的 chunk，（b）chunk 内 13 张图片的
   caption 共享同一个 chunk，需要额外一步"chunk 内按 caption 相似度排序"才能
   定位到具体图片。本评估用了一个评估脚本临时实现的两阶段近似（详见
   `scripts/eval_image_retrieval.py`），而不是生产路径已有的能力——如果要把
   "搜文字出图"做成产品功能，需要为每张图片的 caption 建立独立的可检索单元
   （例如把每个 `[IMAGE: id]\n(Description: ...)` 段落切成独立 chunk 并打上
   `image_id` 元数据），这是一个待办的架构改进点，本次未实现、未在指标中"美化"。
4. **未调参**：fusion_top_k=10、final_top_k=5、embedding 模型均沿用 Phase 1-4
   既有配置，5f 的标记映射是基于 caption 内容的客观对应关系确定的，未根据 5g
   的跑分结果回头调整映射或参数。

## 5. 产出文件

- `results/eval_image_retrieval.json` —— 5 条详细结果（含 stage1/stage2 排名、
  相似度分数、label 映射）。
- `results/phase5_part_b_image_retrieval.md` —— 本报告。
