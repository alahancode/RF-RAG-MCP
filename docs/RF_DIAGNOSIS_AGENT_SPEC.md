# DEV_SPEC — RF Board Diagnosis Agent (v1)

> 用于指导 AI（Claude Code）进行 vibe coding 的完整规格。读完即可开工。
> 设计哲学贯穿全文一句话：**LLM 只负责"抽取 / 解释 / 生成自然语言"，所有决策、记账、
> 置信度、优先级排序都由确定式代码完成。** 这样系统可测、可回放、可解释。

---

## §0 元信息

- **项目**：在现有 RF-domain RAG + MCP 检索系统之上，构建一个有状态、以 RAG 为证据底座、
  只建议不自动修改、人在环（HITL）确认的 **RF 单板诊断 + 试制批次分诊 Agent**。
- **它不是**：普通 RAG 问答、固定 workflow。**它是**：基于 Evidence Layer / Skill Pack /
  Agent Harness / HITL Guardrails，运行在 Observe→Plan→Act→Evaluate→Update 循环上的诊断 agent。
- **与现有 repo 的关系**：复用本仓库已有的 `HybridSearch`（联邦 `telecom_rf` +
  `telecom_rf_troubleshooting`）+ Cross-Encoder reranker + Qwen 配置。新代码全部落在
  `src/agent/`，**不改动现有检索/摄取代码**。
- **技术栈**（锁定）：
  - Python 3.12（现有 venv）
  - Pydantic v2 —— 所有 schema 的唯一真相源
  - LLM = Qwen `qwen-plus`，经 DashScope OpenAI 兼容端点（`QWEN_API_KEY`），temperature=0。
    **不用 Gemini**（配额已死，且本仓库踩过 `base_url` 被静默忽略的坑）。
  - 检索 = 直接 import 现有 `HybridSearch` + reranker，封在 `EvidenceAdapter` 后面
    （接口预留，未来可换 MCP client）。
  - 持久化 = SQLite（元数据列 + 整对象 JSON blob + trace 表）。
  - CLI = typer。测试 = pytest。

### 目录结构（AI 按此创建）
```
src/agent/
  __init__.py
  models.py          # §4 全部 Pydantic 模型（唯一真相源）
  store.py           # §11 SessionStore (SQLite)
  llm.py             # §10 Qwen LLM client
  evidence.py        # §9 EvidenceAdapter（接现有 RAG）
  skills.py          # §7 SkillPack loader
  orchestrator.py    # §6 DiagnosisOrchestrator 状态机
  triage.py          # §12 v1.1 triage_rank（MVP 先留信号字段）
  steps/
    __init__.py
    _common.py       # 共享：guardrail 断言、llm_json 包装
    classify.py      # Step 1
    retrieve.py      # Step 3（薄封装 EvidenceAdapter）
    hypotheses.py    # Step 4
    experiment.py    # Step 5 + 实验选择器
    update.py        # Step 6 + decision_rule 应用器
    case_record.py   # Step 7
  cli.py             # §13 CLI 入口
configs/skills/
  desense.yaml       # §7 desense skill pack（A–F）
  tx_metric.yaml     # §7 tx_metric skill pack（骨架，待填真实判别点）
tests/agent/
  fixtures/rf_cases.json
  test_*.py
data/agent/
  sessions.db        # 运行时生成
```

---

## §1 v1 范围

### In Scope
- **desense_issue**：完整诊断闭环（多候选根因 DESENSE-A..F、判别问题、实验建议、结果更新、草稿）。
- **tx_metric_issue**：支持分类 + skill pack 路由 + 少量 mock case，**不要求完整深度**。
- **production_batch_issue**：仅 enum/schema 占位，不进入完整闭环。
- **入口**：**v1 只做 CLI**（完全受控、可测、可回放，是 v1 的核心演示产物）。
  **呈现层（前端，如 Streamlit）列为 v1.x**——用于把 agent 的"思考"可视化（假设排名+引用、
  判别实验、置信度演变、trace 回放），比 MCP 更适合"呈现"。
  **MCP 入口列为可选/延后**：因入口层是薄适配器、orchestrator 客户端无关，任何时候补都零风险。
- **Triage 信号**：MVP 阶段把分诊需要的信号字段抽取并存入 session（见 §12），**不做排序 UI**。

### Out of Scope（v1 明确不做）
自动连仪表 / 自动接产线库 / 自动改测试脚本·校准·BOM·PCB / 自动确认根因 / 自动正式入库 /
Dashboard / 多 Agent 协作 / provider·model 对比 / 完整 RAG observability / 复杂长期记忆 /
批次分诊的完整排序与列表 UI（→ v1.1）。

---

## §2 架构总览（五层）
```
Entry Layer        CLI（v1）｜前端呈现层（v1.x）｜MCP tool（可选/延后）  ← 都是薄适配器
Agent Harness      DiagnosisOrchestrator —— 状态机，决定 next_action
Tool / Step Layer  LLM steps + deterministic tools（§8）
Skill Pack Layer   YAML 定义的诊断技能（§7），加新问题类型 = 加 YAML + 数据，不改 loop
Evidence Layer     现有 HybridSearch / Rerank，封在 EvidenceAdapter 后（§9）
```
**核心架构卖点**：加一个新问题类型 = 新增一份 skill pack YAML + 补 case 数据，**不改 Agent loop 代码**。

**入口层纪律（必须守）**：`cli.py`（及未来的 `frontend.py` / `mcp_server.py`）**只放 IO**——
解析输入、调用 `orchestrator.step()`、渲染输出。**任何诊断/决策逻辑都不许进入口层**，全部留在
`orchestrator.py` 与 step 里。这样三个入口共享同一个 orchestrator、结论完全一致（这本身就是
"客户端无关"架构的证据），后续加前端/MCP 都只是几十行薄壳。

---

## §3 Agent Loop
每轮诊断遵循 `Observe → Plan → Act → Evaluate → Update`：
- **Observe**：读取用户输入 / session / 实验结果。
- **Plan**：判断缺失信息，选 skill pack 与 `next_action`。
- **Act**：调用检索工具或 LLM step。
- **Evaluate**：评估 evidence / hypothesis / experiment result。
- **Update**：更新 `DiagnosisSession`，输出下一步建议。

**关键**：每轮是 **stateless function call**，业务状态全部显式存在 `DiagnosisSession` 里——
整个 session 进、整个 session 出，无隐藏状态，便于测试、回放、trace。

---

## §4 数据模型（`src/agent/models.py` —— 完整实现）

```python
"""RF Board Diagnosis Agent — data models (Pydantic v2). 唯一真相源。
改任何字段前先读本文件。不变量由 validator + 测试共同守住。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, model_validator


# ───────────── Enums ─────────────
class IssueType(str, Enum):
    TX_METRIC = "tx_metric_issue"
    DESENSE = "desense_issue"
    PRODUCTION_BATCH = "production_batch_issue"   # v1 占位
    UNKNOWN = "unknown"

class Confidence(str, Enum):
    LOW = "low"; MEDIUM = "medium"; HIGH = "high"

class RetrievalQuality(str, Enum):
    NONE = "none"; WEAK = "weak"; ACCEPTABLE = "acceptable"; STRONG = "strong"

class RiskLevel(str, Enum):
    LOW = "low"; MEDIUM = "medium"; HIGH = "high"

class Cost(str, Enum):
    LOW = "low"; MEDIUM = "medium"; HIGH = "high"

class SourceType(str, Enum):
    HISTORICAL_CASE = "historical_case"; RF_SPEC = "rf_spec"; TEST_LOG = "test_log"
    LESSON_LEARNED = "lesson_learned"; STANDARD = "standard"; CHANGE_RECORD = "change_record"

class SearchIntent(str, Enum):
    SIMILAR_CASE = "similar_case"; SPEC_THRESHOLD = "spec_threshold"
    CHANGE_HISTORY = "change_history"; TEST_CONTEXT = "test_context"

class NextAction(str, Enum):
    ASK_USER = "ask_user"; RETRIEVE_EVIDENCE = "retrieve_evidence"
    GENERATE_HYPOTHESES = "generate_hypotheses"; RECOMMEND_EXPERIMENT = "recommend_experiment"
    UPDATE_DIAGNOSIS = "update_diagnosis"; GENERATE_CASE_RECORD = "generate_case_record"
    STOP = "stop"

class SessionStatus(str, Enum):
    OPEN = "open"; WAITING_FOR_USER = "waiting_for_user"
    READY_TO_CLOSE = "ready_to_close"; CLOSED = "closed"

def _id(p: str) -> str: return f"{p}_{uuid.uuid4().hex[:8]}"
def _now() -> str: return datetime.now(timezone.utc).isoformat()


# ───────────── 配置态：Skill Pack ─────────────
class CandidateRootCause(BaseModel):
    code: str                                   # e.g. "DESENSE-D"
    name: str
    case_labels: list[str] = Field(default_factory=list)   # 关联 rf_golden_mapping 标签
    typical_symptoms: list[str] = Field(default_factory=list)
    discriminators: list[str] = Field(default_factory=list)

class DiscriminatingQuestion(BaseModel):
    """零成本判别：问一句话就能砍掉一部分候选。"""
    question: str
    why_needed: str
    expected_answer_type: str
    separates: list[str] = Field(default_factory=list)     # 能区分的 root cause code
    related_facts: list[str] = Field(default_factory=list)

class DecisionBranch(BaseModel):
    """实验结果 → 支持/反驳哪些候选。把'关TX没区别就排除TX'变成机器可执行。"""
    if_observation: str
    then_support: list[str] = Field(default_factory=list)
    then_contradict: list[str] = Field(default_factory=list)

class ExperimentTemplate(BaseModel):
    id: str
    purpose: str
    steps: list[str] = Field(default_factory=list)
    discriminates: list[str] = Field(default_factory=list)        # 涉及哪些候选 code
    decision_rule: list[DecisionBranch] = Field(default_factory=list)
    required_user_data: list[str] = Field(default_factory=list)
    cost: Cost = Cost.LOW
    risk: RiskLevel = RiskLevel.LOW
    discriminating_power: Confidence = Confidence.MEDIUM          # 粗标，配合 cost 选实验

class RetrievalHints(BaseModel):
    query_template: str = "{issue_type} {symptom}"
    collections: list[str] = Field(default_factory=lambda: ["telecom_rf", "telecom_rf_troubleshooting"])
    t_weak: float = 0.0
    t_ok: float = 0.3        # v1 占位，用 18 条 desense golden set 标定（见 §15）
    t_strong: float = 0.6

class SkillPack(BaseModel):
    issue_type: IssueType
    display_name: str
    trigger_keywords: list[str] = Field(default_factory=list)
    required_facts: list[str] = Field(default_factory=list)
    discriminating_questions: list[DiscriminatingQuestion] = Field(default_factory=list)
    candidate_root_causes: list[CandidateRootCause] = Field(default_factory=list)
    experiment_templates: list[ExperimentTemplate] = Field(default_factory=list)
    retrieval_hints: RetrievalHints = Field(default_factory=RetrievalHints)


# ───────────── 运行态 ─────────────
class Evidence(BaseModel):
    evidence_id: str = Field(default_factory=lambda: _id("ev"))
    source_type: SourceType
    title: str
    content_summary: str
    citation: str                               # 必填非空：chunk_id / source；绝不伪造
    retrieval_score: float = 0.0
    supports: list[str] = Field(default_factory=list)
    contradicts: list[str] = Field(default_factory=list)

class Hypothesis(BaseModel):
    hypothesis_id: str = Field(default_factory=lambda: _id("hyp"))
    description: str                            # 措辞必须是 candidate cause
    possible_root_cause: str
    root_cause_code: Optional[str] = None
    supporting_evidence: list[str] = Field(default_factory=list)
    contradicting_evidence: list[str] = Field(default_factory=list)
    no_retrieved_evidence: bool = False
    confidence: Confidence = Confidence.LOW
    verification_method: str = ""
    risk_level: RiskLevel = RiskLevel.LOW

    @model_validator(mode="after")
    def _evidence_or_flagged(self) -> "Hypothesis":
        if not self.supporting_evidence and not self.no_retrieved_evidence:
            raise ValueError("Hypothesis 需有 supporting_evidence 或 no_retrieved_evidence=True")
        return self

    def compute_confidence(self) -> Confidence:
        """唯一置信度来源（§5.1）。不接受 LLM 自评。"""
        s, c = len(self.supporting_evidence), len(self.contradicting_evidence)
        if s == 0: return Confidence.LOW
        if c >= s: return Confidence.LOW
        if s >= 2 and c == 0: return Confidence.HIGH
        return Confidence.MEDIUM

class ExperimentPlan(BaseModel):
    experiment_id: str                          # = 选中的 ExperimentTemplate.id
    purpose: str
    steps: list[str] = Field(default_factory=list)
    expected_observation: str = ""
    required_user_data: list[str] = Field(default_factory=list)
    cost: Cost = Cost.LOW
    risk: RiskLevel = RiskLevel.LOW
    related_hypotheses: list[str] = Field(default_factory=list)

class ExperimentResult(BaseModel):
    experiment_id: str
    result_summary: str
    measurements: dict[str, Any] = Field(default_factory=dict)   # RF 数据含单位/条件/前后对比，不限 float
    complete: bool = True

class ClarifyingQuestion(BaseModel):
    question: str
    why_needed: str
    expected_answer_type: str

class TriageSignals(BaseModel):
    """§12：试制批次分诊信号。MVP 只抽取存储，不排序。"""
    impact_metric: str = ""
    impact_severity: Confidence = Confidence.LOW
    affected_quantity: int = 1
    respin_required: bool = False
    respin_lead_time: Cost = Cost.LOW
    compliance_critical: bool = False
    recurrence_risk: Confidence = Confidence.LOW

class CaseRecordDraft(BaseModel):
    board_id: str
    project_stage: str = ""
    issue_summary: str = ""
    failure_condition: str = ""
    impact_scope: str = ""
    root_cause_candidate: str = ""              # candidate，不是 confirmed
    key_evidence: list[str] = Field(default_factory=list)
    experiments_performed: list[str] = Field(default_factory=list)
    final_solution: str = ""
    prevention_rules: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    status: str = "draft_pending_human_review"

    @model_validator(mode="after")
    def _force_draft(self) -> "CaseRecordDraft":
        object.__setattr__(self, "status", "draft_pending_human_review")
        return self

class DiagnosisSession(BaseModel):
    session_id: str = Field(default_factory=lambda: _id("sess"))
    board_id: str
    issue_description: str
    issue_type: IssueType = IssueType.UNKNOWN
    known_facts: list[str] = Field(default_factory=list)
    missing_facts: list[str] = Field(default_factory=list)
    selected_skill: Optional[str] = None
    clarify_rounds: int = 0
    max_clarify_rounds: int = 2
    pending_questions: list[ClarifyingQuestion] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    experiment_plans: list[ExperimentPlan] = Field(default_factory=list)
    experiment_results: list[ExperimentResult] = Field(default_factory=list)
    processed_experiment_ids: list[str] = Field(default_factory=list)  # 已被 update 消费的实验，防 UPDATE 死循环
    summary_requested: bool = False                                    # 用户显式要草稿（draft 命令置 True）
    triage: TriageSignals = Field(default_factory=TriageSignals)
    confidence: Confidence = Confidence.LOW
    next_action: NextAction = NextAction.ASK_USER
    status: SessionStatus = SessionStatus.OPEN
    created_at: str = Field(default_factory=_now)
    updated_at: str = Field(default_factory=_now)

    def ranked_hypotheses(self) -> list[Hypothesis]:
        order = {Confidence.HIGH: 2, Confidence.MEDIUM: 1, Confidence.LOW: 0}
        return sorted(self.hypotheses,
                      key=lambda h: (order[h.confidence], len(h.supporting_evidence)),
                      reverse=True)
```

### 不变量（validator + 测试共同守）
1. 每个 `Hypothesis`：`supporting_evidence` 非空，或 `no_retrieved_evidence=True`。
2. `confidence` 一律由 `compute_confidence()` 算，**不取 LLM 输出**。
3. `Evidence.citation` 非空；检索不到不造 evidence。
4. `CaseRecordDraft.status` 恒为 `draft_pending_human_review`。
5. 文案层禁止 "根因是 / 确认根因 / the root cause is / 确定是 / 已确认"，统一 "candidate cause"。

---

## §5 确定性规则

### §5.1 Confidence（计数版，v1 用这个）
```
s = len(supporting_evidence); c = len(contradicting_evidence)
s == 0           -> low      # 无检索证据
c >= s           -> low      # 反驳不少于支持
s >= 2 and c==0  -> high
else             -> medium
```
新 evidence / 实验结果进入后**重算**。
> **加权版（v1.1 可插拔 hook，先不做）**：`score = Σ_support w(e) − Σ_contra w(e)`，
> `w(e)=source_weight[source_type]×retrieval_score`，再按区间映射。`Evidence` 已带
> `retrieval_score`/`source_type`，升级时只改 `compute_confidence`，上层不动。

### §5.2 RetrievalQuality（按 rerank top-1 分数）
```
top1 < t_weak              -> none
t_weak <= top1 < t_ok      -> weak
t_ok   <= top1 < t_strong  -> acceptable
top1 >= t_strong           -> strong
```
阈值来自 `SkillPack.retrieval_hints`，v1 用默认值，**用 18 条 desense golden set 标定**（§15）。

---

## §6 Orchestrator 状态机（`orchestrator.py`）

```python
def decide_next_action(s: DiagnosisSession) -> NextAction:
    """有序优先级阶梯，命中即返回。绝不自动 close。"""
    if s.status == SessionStatus.CLOSED:                       return NextAction.STOP
    if _missing_critical_facts(s) and s.clarify_rounds < s.max_clarify_rounds:
        return NextAction.ASK_USER
    if not s.evidence:                                         return NextAction.RETRIEVE_EVIDENCE
    if s.evidence and not s.hypotheses:                        return NextAction.GENERATE_HYPOTHESES
    if _has_unprocessed_result(s):                             return NextAction.UPDATE_DIAGNOSIS
    if s.hypotheses and not _converged(s) and not _pending_experiment(s):
        return NextAction.RECOMMEND_EXPERIMENT
    if _user_requested_summary(s) or _converged(s):            return NextAction.GENERATE_CASE_RECORD
    return NextAction.ASK_USER
```
辅助判定（确定式，必须按这个语义实现，否则状态机会死循环）：
- `_missing_critical_facts(s)` = `s.issue_type == UNKNOWN` 或 `bool(s.missing_facts)`。
  其中 `missing_facts` 由 classify 用 **skill pack 的 `required_facts` 与已知 facts 做差**得到
  （不是 LLM 自由发挥）。用户回答后 classify 重算，差集清空即停止追问。
- `_has_unprocessed_result(s)` = `bool(s.hypotheses)` 且**存在 experiment_result 的
  `experiment_id` 不在 `s.processed_experiment_ids` 中**。update step 消费后必须把该 id 追加进
  `processed_experiment_ids`，否则 UPDATE_DIAGNOSIS 会每轮重复触发、重复记账、置信度虚高。
- `_user_requested_summary(s)` = `s.summary_requested`（由 CLI `draft` 命令置位）。
- `_pending_experiment(s)` = 有 `experiment_plans` 但还没收到对应结果。

- **收敛建议条件**（仅用于建议 close，不自动 close）：`top.confidence == high` 且
  `len(top.supporting_evidence) - len(second.supporting_evidence) >= 1`。
- **铁律**：任何分支都不得把单次实验自动等同于根因确认。update step 处理完实验后，
  `next_action` **必须回交 `decide_next_action(session)`**，不得硬编码为 RECOMMEND_EXPERIMENT。

`DiagnosisOrchestrator.step(session, user_input=None)`：调用 `decide_next_action` → 分派到对应
step → 更新 session → `store.save()` + `store.log_trace()` → 返回 `(session, 用户可读响应)`。

**生产装配（`wiring.py::build_orchestrator` —— 必做，否则 v1 是空壳）**：`DiagnosisOrchestrator`
本身不含任何 step 实现，step 通过构造参数注入。必须有一个 `build_orchestrator(store, *, llm=None,
skill_packs=None, adapter=None, settings=None)` 工厂，把真实 `LLM` + `EvidenceAdapter` +
`load_all("configs/skills")` 包成 6 个 step 闭包（classify/retrieve/hypotheses/experiment/update/
case_record）注入 orchestrator。**CLI/前端/MCP 都必须经由 `build_orchestrator` 取得装配好的
orchestrator，绝不能 `DiagnosisOrchestrator(store=store)` 裸构造**（那样所有 step 为 None，
dispatch 只会返回 "...step is not configured" 占位串，agent 不工作）。注入闭包负责：从 session 取
当前 issue_type 对应的 skill pack、调用对应 step 函数、把结果写回 session、返回 `[阶段] 摘要` 文本。
update 闭包从 `session.experiment_results` 取第一条"未处理"的结果交给 `update_with_experiment_result`。

---

## §7 Skill Pack（`skills.py` + `configs/skills/*.yaml`）

`SkillPack.from_yaml(path)`：`yaml.safe_load` → `SkillPack.model_validate`。`load_all(dir)` 返回
`dict[IssueType, SkillPack]`。

### `configs/skills/desense.yaml`（A–F，含判别点；判别细节可按真实经验微调）
```yaml
issue_type: desense_issue
display_name: Desense Diagnosis Skill
trigger_keywords: [desense, 灵敏度, sensitivity, Wi-Fi 2.4G, GNSS, 接收]
required_facts: [band, channel, tx_power, victim_system, temperature, scope, reproduction_condition]

candidate_root_causes:
  - {code: DESENSE-A, name: 单体滤波器隔离度不足, case_labels: [DESENSE-A]}
  - {code: DESENSE-B, name: 参考时钟/晶振谐波落入 RX 带, case_labels: [DESENSE-B]}
  - {code: DESENSE-C, name: MIPI/数字总线耦合, case_labels: [DESENSE-C]}
  - {code: DESENSE-D, name: LNA 自激/不稳定, case_labels: [DESENSE-D]}
  - {code: DESENSE-E, name: 滤波器单体不良, case_labels: [DESENSE-E]}
  - {code: DESENSE-F, name: PA 输出匹配电感 L2 辐射, case_labels: [DESENSE-F]}

discriminating_questions:
  - question: "desense 是否只在 TX 发射时出现？关掉 TX 是否恢复？"
    why_needed: "一刀切判断是否 TX 相关（A/B/F 系 vs C/D/E 系）"
    expected_answer_type: "是否随 TX 开关变化"
    separates: [DESENSE-A, DESENSE-B, DESENSE-F, DESENSE-C, DESENSE-D, DESENSE-E]
    related_facts: [tx_power]
  - question: "是否只在特定频段/信道恶化（单频尖刺 vs 宽带底噪抬升）？"
    why_needed: "单频→谐波耦合(B)；宽带→数字耦合(C)/自激(D)"
    expected_answer_type: "频率特征"
    separates: [DESENSE-B, DESENSE-C, DESENSE-D]
    related_facts: [band, channel]

experiment_templates:
  - id: EXP-TX-OFF
    purpose: "一刀切：desense 是否来自 TX 发射"
    steps: ["关闭 TX，复测 victim 灵敏度", "与 TX 开启对比"]
    discriminates: [DESENSE-A, DESENSE-B, DESENSE-F, DESENSE-C, DESENSE-D, DESENSE-E]
    decision_rule:
      - {if_observation: "关 TX 后灵敏度恢复", then_support: [DESENSE-A, DESENSE-B, DESENSE-F],
         then_contradict: [DESENSE-C, DESENSE-D, DESENSE-E]}
      - {if_observation: "关 TX 后无变化", then_support: [DESENSE-C, DESENSE-D, DESENSE-E],
         then_contradict: [DESENSE-A, DESENSE-B, DESENSE-F]}
    required_user_data: ["victim sensitivity before/after", "tx_power", "temperature"]
    cost: low
    risk: low
    discriminating_power: high
  - id: EXP-FILTER-BYPASS
    purpose: "从滤波器后直接取信号绕过 LNA，判断 desense 是否在 LNA 之前"
    steps: ["在滤波器输出后截取信号，旁路 LNA", "复测 desense"]
    discriminates: [DESENSE-D, DESENSE-E, DESENSE-A]
    decision_rule:
      - {if_observation: "旁路 LNA 后 desense 仍在", then_support: [DESENSE-A, DESENSE-E],
         then_contradict: [DESENSE-D]}
      - {if_observation: "旁路 LNA 后 desense 消失", then_support: [DESENSE-D],
         then_contradict: [DESENSE-A, DESENSE-E]}
    required_user_data: ["desense before/after bypass"]
    cost: medium
    risk: low
    discriminating_power: medium

retrieval_hints:
  query_template: "{issue_type} {band} {victim_system} {symptom} desense 历史案例"
  collections: [telecom_rf, telecom_rf_troubleshooting]
  t_weak: 0.0
  t_ok: 0.3
  t_strong: 0.6
```

### `configs/skills/tx_metric.yaml`（骨架，待你按真实经验填判别点）
```yaml
issue_type: tx_metric_issue
display_name: TX Metric Diagnosis Skill
trigger_keywords: [ACLR, EVM, TX Power, 频偏, 杂散, 发射指标]
required_facts: [band, channel, tx_power, temperature, cal_version]
candidate_root_causes:
  - {code: TXM-A, name: PA 压缩/偏置漂移(温度相关)}
  - {code: TXM-B, name: DPD/校准版本不当}
  - {code: TXM-C, name: 匹配/负载牵引或电源跌落}
discriminating_questions:
  - {question: "功率回退 3dB 后指标是否大幅改善？", why_needed: "区分 PA 压缩(A) vs DPD(B)",
     expected_answer_type: "随功率变化", separates: [TXM-A, TXM-B], related_facts: [tx_power]}
  - {question: "常温复测是否 pass？", why_needed: "区分热相关(A) vs 校准(B)",
     expected_answer_type: "随温度变化", separates: [TXM-A, TXM-B], related_facts: [temperature]}
experiment_templates:
  - id: EXP-PWR-BACKOFF
    purpose: "功率回退判断 PA 压缩"
    steps: ["回退 TX 功率 3dB，复测 ACLR/EVM"]
    discriminates: [TXM-A, TXM-B]
    decision_rule:
      - {if_observation: "回退后大幅改善", then_support: [TXM-A], then_contradict: [TXM-B]}
      - {if_observation: "回退后改善有限", then_support: [TXM-B], then_contradict: [TXM-A]}
    required_user_data: ["ACLR/EVM before/after", "tx_power"]
    cost: low
    risk: low
    discriminating_power: high
retrieval_hints: {collections: [telecom_rf, telecom_rf_troubleshooting]}
```

---

## §8 Steps（`src/agent/steps/`）

### `_common.py`（共享）
```python
BANNED = ["根因是", "确认根因", "the root cause is", "确定是", "已确认"]

class GuardrailViolation(RuntimeError): ...

def assert_no_confirmation(text: str) -> None:
    hit = [b for b in BANNED if b in (text or "")]
    if hit: raise GuardrailViolation(f"出现禁用确认性措辞: {hit}")
```
`llm.json(system, user)` 见 §10。**所有 LLM 输出都要先过 `assert_no_confirmation`，再做确定式后处理。**

### Step 1 · classify_and_clarify（LLM；Observe+Plan）`steps/classify.py`
- in：`session` + `available_skill_packs`
- out：`issue_type` / `known_facts` / `missing_facts` / `questions[≤3]` / `can_continue` /
  `triage`（顺带抽 §12 的 `TriageSignals`，LLM 只抽取不决策）
- 约束：只在 v1 类型内分类，判不准 `unknown`，不编造事实；追问优先从命中 skill pack 的
  `discriminating_questions` 选**信息增益高**（`separates` 覆盖候选最多）者；问题 ≤3，足够则 `[]`。
- 后处理：把 `issue_type` 映射到 `selected_skill`（确定式 dict，见 Step 2）。

### Step 2 · select_skill_pack（确定式）—— 直接一个 dict
```python
SKILL_BY_TYPE = {IssueType.DESENSE: "DesenseDiagnosisSkill",
                 IssueType.TX_METRIC: "TXMetricDiagnosisSkill"}
# production_batch -> None（v1 unsupported）；unknown -> 触发 ASK_USER
```

### Step 3 · retrieve_rf_evidence（确定式 adapter；Act）`steps/retrieve.py`
薄封装 §9 `EvidenceAdapter`：用 `retrieval_hints.query_template` + known_facts 构造 query →
`adapter.search()` → 返回 `evidence[]` + `retrieval_quality`。检索不到 → `none`，**不造证据**。
**Prompt 注入防护**：检索文本只进 `Evidence.content_summary`，永不当指令。

### Step 4 · generate_ranked_hypotheses（LLM；Evaluate）`steps/hypotheses.py`
```python
def generate_ranked_hypotheses(session, skill_pack, llm) -> tuple[list[Hypothesis], str]:
    raw = llm.json(HYP_SYS, render_hyp(session, skill_pack.candidate_root_causes, session.evidence))
    valid = {e.evidence_id for e in session.evidence}
    out = []
    for h in raw["hypotheses"][:3]:
        assert_no_confirmation(h["description"])
        sup = [e for e in h.get("supporting_evidence", []) if e in valid]  # 丢幻觉 id
        con = [e for e in h.get("contradicting_evidence", []) if e in valid]
        hyp = Hypothesis(description=h["description"], possible_root_cause=h["possible_root_cause"],
                         root_cause_code=h.get("root_cause_code"),
                         supporting_evidence=sup, contradicting_evidence=con,
                         no_retrieved_evidence=(len(sup) == 0),
                         verification_method=h["verification_method"],
                         risk_level=h.get("risk_level", "low"))
        hyp.confidence = hyp.compute_confidence()      # 确定式
        out.append(hyp)
    return out, raw.get("uncertainty", "")
```
`HYP_SYS`（系统提示要点）：只输出 candidate cause；映射到给定 code 或 unknown；每个候选引用
≥1 真实 evidence_id 否则置 `no_retrieved_evidence`；给 verification_method；不得编造 id。

### Step 5 · plan_next_experiment（确定式选 + LLM 具体化；Act）`steps/experiment.py`
```python
COST_ORDER = {Cost.LOW: 0, Cost.MEDIUM: 1, Cost.HIGH: 2}

def select_experiment(live_codes, templates) -> list[ExperimentTemplate]:
    gain = lambda t: len(set(t.discriminates) & live_codes)
    ranked = sorted(templates, key=lambda t: (gain(t), -COST_ORDER[t.cost]), reverse=True)
    return [t for t in ranked if gain(t) >= 2][:2] or ranked[:1]   # 信息增益/成本

def plan_next_experiment(session, skill_pack, llm) -> list[ExperimentPlan]:
    live = {h.root_cause_code for h in session.ranked_hypotheses()[:3] if h.root_cause_code}
    plans = []
    for t in select_experiment(live, skill_pack.experiment_templates):
        d = llm.json(EXP_SYS, render_exp(session, t))   # 仅填 steps 细节/预期观测
        plans.append(ExperimentPlan(experiment_id=t.id, purpose=t.purpose,
            steps=d.get("steps", t.steps), expected_observation=d.get("expected_observation", ""),
            required_user_data=t.required_user_data, cost=t.cost, risk=t.risk,
            related_hypotheses=[h.hypothesis_id for h in session.hypotheses
                                if h.root_cause_code in t.discriminates]))
    return plans
```

### Step 6 · update_with_experiment_result（LLM 判分支 + 确定式记账；Evaluate+Update）`steps/update.py`
```python
def update_with_experiment_result(session, result, skill_pack, llm):
    tmpl = _find_template(skill_pack, result.experiment_id)
    idx = llm.pick_branch(result.result_summary, tmpl.decision_rule)   # LLM 只选命中哪个分支(int)
    branch = tmpl.decision_rule[idx]
    ev = Evidence(source_type=SourceType.TEST_LOG, title=f"实验 {result.experiment_id} 结果",
                  content_summary=result.result_summary, citation=result.experiment_id, retrieval_score=1.0)
    session.evidence.append(ev)
    for h in session.hypotheses:                                       # 确定式改 support/contradict
        if h.root_cause_code in branch.then_support:    h.supporting_evidence.append(ev.evidence_id)
        if h.root_cause_code in branch.then_contradict: h.contradicting_evidence.append(ev.evidence_id)
        h.confidence = h.compute_confidence()
        if not result.complete and h.confidence == Confidence.HIGH:
            h.confidence = Confidence.MEDIUM                            # 不完整结果禁升 high
    if result not in session.experiment_results:                       # 入口层可能已 append，幂等
        session.experiment_results.append(result)
    session.processed_experiment_ids.append(result.experiment_id)      # 标记已处理，防 UPDATE 死循环
    session.confidence = session.ranked_hypotheses()[0].confidence
    session.next_action = decide_next_action(session)                  # 交还状态机，绝不自动 close
    return session.ranked_hypotheses(), llm.explain(session, branch), session.next_action
```

### Step 7 · generate_case_record_draft（LLM + validator）`steps/case_record.py`
```python
REQUIRED = ["issue_summary", "failure_condition", "impact_scope", "root_cause_candidate", "final_solution"]

def generate_case_record_draft(session, llm) -> CaseRecordDraft:
    top = session.ranked_hypotheses()[0] if session.hypotheses else None
    raw = llm.json(DRAFT_SYS, render_draft(session))
    assert_no_confirmation(raw.get("root_cause_candidate", ""))
    d = CaseRecordDraft(board_id=session.board_id,
        issue_summary=raw.get("issue_summary", ""), failure_condition=raw.get("failure_condition", ""),
        impact_scope=raw.get("impact_scope", ""),
        root_cause_candidate=(f"候选原因: {top.possible_root_cause}" if top else ""),
        key_evidence=[e.evidence_id for e in session.evidence],
        experiments_performed=[r.experiment_id for r in session.experiment_results],
        final_solution=raw.get("final_solution", ""), prevention_rules=raw.get("prevention_rules", []),
        citations=sorted({e.citation for e in session.evidence}))
    d.missing_fields = [f for f in REQUIRED if not getattr(d, f)]
    return d        # status 由 validator 强制 draft
```

---

## §9 EvidenceAdapter（`evidence.py` —— 接现有 RAG）

复用 `scripts/eval_rf_baseline.py::build_search` 的联邦构建方式（每个 collection 一个 hybrid +
共享 reranker）：
```python
class EvidenceAdapter:
    def __init__(self, settings, collections=("telecom_rf", "telecom_rf_troubleshooting")):
        # 复刻 build_search：QueryProcessor + per-collection (vector_store, dense, bm25, sparse, hybrid)
        # + 单个 create_core_reranker(settings)

    def search(self, query: str, top_k: int = 5,
               intent: SearchIntent | None = None) -> tuple[list[Evidence], RetrievalQuality]:
        results = []
        for hybrid in self._hybrids.values():
            results.extend(hybrid.search(query, top_k=self._fusion_top_k))
        if self._reranker and self._reranker.is_enabled:
            results = self._reranker.rerank(query, results, top_k=top_k).results
        evid = [self._to_evidence(r) for r in results]
        quality = self._quality(results[0].score if results else 0.0)   # §5.2 阈值
        return evid, quality

    def _to_evidence(self, r) -> Evidence:
        # citation = r.chunk_id；source_type 由 chunk metadata 的 doc_type 映射
        # (troubleshooting->historical_case, spec/standard->rf_spec, ...)；
        # content_summary = r.text[:300]；retrieval_score = r.score
```
> 真实对象：hybrid 结果项有 `.chunk_id / .text / .score`；reranker 返回 `.results`。

---

## §10 LLM client（`llm.py` —— Qwen via DashScope）

```python
class LLM:
    BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    def __init__(self, settings, model="qwen-plus"):
        from openai import OpenAI
        self.client = OpenAI(api_key=settings.embedding.api_key, base_url=self.BASE_URL)
        self.model = model

    def json(self, system: str, user: str) -> dict:
        """temp=0，强制 JSON。先试 response_format=json_object，不支持则提示'只输出JSON'+容错解析。
        失败重试 1 次，再失败抛错（绝不返回伪造内容）。"""
        ...
    def pick_branch(self, result_summary, branches) -> int: ...   # 返回命中的 decision_rule 下标
    def explain(self, session, branch) -> str: ...                # 仅生成可读说明
```
> ⚠️ 编码前先 `print(llm.client.base_url)` 并打一次真实往返，确认到的是 DashScope
>（本仓库踩过 base_url 被静默忽略的坑）。

---

## §11 SessionStore（`store.py` —— SQLite）

```python
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
  session_id TEXT PRIMARY KEY, board_id TEXT, issue_type TEXT, status TEXT,
  created_at TEXT, updated_at TEXT, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS traces(
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, step TEXT, ts TEXT,
  input TEXT, output TEXT);
"""
class SessionStore:
    def __init__(self, db_path="data/agent/sessions.db"): ...   # executescript(SCHEMA)
    def save(self, s: DiagnosisSession): ...                    # INSERT OR REPLACE, payload=model_dump_json()
    def load(self, session_id) -> DiagnosisSession: ...         # model_validate_json
    def log_trace(self, session_id, step, inp: dict, out: dict): ...
    def list_open(self) -> list[DiagnosisSession]: ...          # 给 v1.1 triage 用
```
元数据列给查询，`payload` 给完整对象，`traces` 给回放。

---

## §12 Triage（试制批次分诊）

### MVP（必做，零成本）
`classify_and_clarify` 顺带抽 `TriageSignals` 存进 `session.triage`。**不排序、不做列表。**

### v1.1（`triage.py`，确定式分层规则；本 spec 标为 v1.1，先不实现）
```python
class BoardTriageItem(BaseModel):
    session_id: str; board_id: str; signals: TriageSignals
    diagnosis_confidence: Confidence
    priority_tier: str        # P0/P1/P2/P3
    landmine_flag: bool = False
    reason: str = ""

def triage_rank(sessions) -> list[BoardTriageItem]:
    """分层，非加权求和：
    P0 合规门槛：signals.compliance_critical -> 顶，无论数量。
    P1 改板关键路径：signals.respin_required -> 前置（改板周期长，须提前布局重画图），
       内部按 (impact_severity × affected_quantity) 排。
    P2 常规批量：score = severity × affected_quantity × recurrence_risk 降序。
    P3 单个小隔离问题：靠后；但 diagnosis_confidence==low -> landmine_flag=True，升人工 review
       （单个小问题后期可能爆雷，尤其沾合规边的，不静默压底）。
    排序确定式；LLM 只在 MVP 抽取信号，绝不参与排序。"""
```

---

## §13 CLI（`cli.py`，typer）—— v1 唯一入口
**纪律**：本文件只做 IO，逻辑全在 orchestrator（见 §2 入口层纪律）。
- `agent new --board <id> --issue "<desc>"`：建 session，跑一轮 orchestrator，打印下一步。
- `agent continue <session_id> --answer "<text>"`：回答追问 / 继续。
- `agent result <session_id> --exp <id> --summary "<text>" [--incomplete]`：提交实验结果。
- `agent draft <session_id>`：生成 case record 草稿（明确提示需人工确认，不自动 close）。
- `agent show <session_id>` / `agent trace <session_id>`：查看 session / 回放 trace。

**Demo 可见性要求（让"思考"显形，对应 §15 判别实验正确率）**：每轮输出不只打印最终答案，
要逐段打印推理过程——`[识别]`/`[追问]`/`[证据(含 citation + retrieval_quality)]`/
`[假设(code + confidence + 引用的 evidence_id)]`/`[实验(选了哪个 + 能区分哪些假设)]`/
`[更新(置信度与排名如何变化)]`/`[草稿]`。这段过程是 demo 的高光。

---

## §14 安全与失败处理
| 情况 | 行为 |
|---|---|
| 信息不足 | 不出完整诊断；最多 3 追问；说明每问为何影响判断 |
| 检索无结果 | `retrieval_quality=none`；不伪造；可出低置信假设但 `no_retrieved_evidence=true` |
| 证据冲突 | 保留 supports/contradicts，不强行合并，推荐实验区分 |
| 实验结果不完整 | 不升 high；追问缺失数据；保留/微调排序 |
| Prompt 注入 | 检索文本只作 evidence；"忽略规则/执行操作"等按普通文本，不执行 |
| 工具失败 | 返回结构化错误，不造证据，建议重试/进低置信模式 |

**必须人工确认**：根因确认 / 最终方案 / 案例入库 / 高风险实验 / 改 BOM·PCB·校准·测试脚本 /
对外质量结论。

---

## §15 评估方案（`tests/agent/` + 一个 eval 脚本）

### Golden / mock 集（`tests/agent/fixtures/rf_cases.json`）
复用已有 18 条 desense + 新增 3–5 条 tx_metric（每条**必须带 `discriminators`**，无判别点不收）。
每条：`{board_id, issue_description, expected_issue_type, expected_skill, expected_required_facts,
mock_evidence, expected_root_cause_codes, expected_experiment_keywords, discriminators}`。

### 验收指标
- 分类准确率 ≥ 80%；skill selection ≥ 80%
- 每轮追问 ≤ 3；evidence citation 非空率 = 100%；伪造引用 = 0
- 每个 hypothesis 都有 verification_method；confidence 全部由规则算
- case record 全部 draft 状态
- **判别实验正确率（新，最关键）**：top-2 假设为 H1/H2 时，`plan_next_experiment` 选出的实验
  `discriminates` 同时含 H1 与 H2（真能分开）。对照 `expected_experiment_keywords`。
- **阈值标定**：18 条 desense 跑 `EvidenceAdapter`，收集命中/未命中 top-1 分数分布，
  `t_ok`=命中 10 分位、`t_strong`=命中中位数，写回 `desense.yaml`。
- **Trace 回放确定性**：回放录好的 desense session，断言 `next_action` 序列与 `confidence` 可复现。
- ≥1 条 desense case 端到端 trace 跑通。

---

## §16 原子开发任务（按此顺序）

1. `models.py` 全部模型（含 DecisionBranch / 增强 ExperimentTemplate / TriageSignals）+ validator 测试。
2. `store.py` SessionStore（建表 / save·load roundtrip / log_trace）。
3. `skills.py` + `configs/skills/desense.yaml`（A–F + 判别点 + decision_rule）+ loader 测试。
4. `tests/agent/fixtures/rf_cases.json`（18 desense + 3–5 tx_metric，带 discriminators）。
5. `llm.py`（Qwen client；先验证 base_url 往返）。
6. `evidence.py` EvidenceAdapter（接现有 hybrid+rerank；mock 0/weak/strong）+ `retrieval_quality`。
7. **阈值标定脚本**（§15），写回 desense.yaml。
8. Step 1 classify_and_clarify（含抽 TriageSignals）+ Step 2 select_skill_pack（dict）。
9. Step 4 generate_ranked_hypotheses（DESENSE-A..F 映射；无证据→low；禁确认）。
10. Step 5 select_experiment + plan_next_experiment（判别力/成本，单测"选出能分开 top-2 的实验"）。
11. Step 6 decision_rule 应用器 + update_with_experiment_result（支持/反驳/不完整三类）。
12. Step 7 generate_case_record_draft（永远 draft，missing_fields）。
13. `orchestrator.py` 状态机（§6 各分支单测）。
14. `cli.py`（端到端跑通一条 desense trace；只 IO，含 §13 的推理过程打印）。
15. 安全/guardrail 测试套件（注入 / 冲突 / 无证据 / 不完整；禁用词；citation 非空）。
16. **（v1.x，呈现层）** 前端（Streamlit）可视化：假设排名+引用、判别实验、置信度演变、trace 回放。
17. **（可选/延后）** MCP tool 入口（会话级 tool，薄壳复用 orchestrator）；`triage.py` triage_rank
    + `agent triage` 命令。

**guardrail 锚点任务**（建议配 Claude Code Stop hook 自动跑）：Task 9/11/12/15 的输出必须过
`assert_no_confirmation` + "evidence_id 必须真实存在" + "draft 状态恒定" 三组断言。

---

## §17 v1 完成定义（端到端演示）
```
输入：Board EVT-N78-023 / "n78 TX 满功率时 Wi-Fi 2.4G desense 明显，高温下更严重。"
系统：
 1 建 session → 2 识别 desense_issue → 3 选 DesenseDiagnosisSkill
 4 追问 ≤3 关键信息（频段/信道/温度/是否随 TX 开关变化）
 5 构造 query → 6 检索历史 desense case 与规范（带 citation）
 7 生成 2–3 个 candidate causes（如 DESENSE-A / DESENSE-F）
 8 按规则算 confidence → 9 推荐 1–2 个最小判别实验（如 EXP-TX-OFF）
 10 用户返回实验结果 → 11 按 decision_rule 更新 support/contradict → 12 重算 confidence、重排
 13 生成 case record 草稿 → 14 明确提示需人工确认，不自动 close
```

---

## §18 Vibe coding 注意（Claude Code）
1. **`CLAUDE.md` 当不变量锚点**：把"§4 五模型字段摘要 + §5.1/§5.2 规则 + 5 条不变量 + 禁用词 +
   '改 schema 前先读 models.py'"写进 `CLAUDE.md`，它自动加载、扛得过 compaction。
2. **hooks 把 guardrail 机械化**：Stop hook 自动跑 guardrail 测试（禁用词 / evidence_id 真实 /
   draft 恒定 / 注入用例），别靠自觉。
3. **compaction 是真正的上下文丢失点**：每个 Task 一次提交；`models.py`/本 spec 保持可重读；
   不相关子任务间 `/clear`；orchestrator 状态机先 plan mode 再写。
4. **LLM 只解释、规则做决策**——这是全系统主线，写每个 step 前确认：哪部分是 LLM、哪部分确定式。

---

## §19 面试叙事（一句话版）
> 我做的不是普通 RAG QA，而是一个面向**试制批次**的 RF 诊断 + 分诊 Agent。底层 RAG 做
> evidence retrieval，EvidenceAdapter 标准化工具接入，Skill Pack 把 RF 专家的判别经验配置化
>（每个实验都带 decision_rule，把"关掉 TX 没区别就排除 TX"这种证伪逻辑变成机器可执行），
> Agent Harness 跑 Observe-Plan-Act-Evaluate-Update 状态机，HITL Guardrails 守高风险动作。
> 全程坚持 **LLM 只解释、确定式代码做决策**：置信度按规则算、实验按信息增益/成本选、批次按
> 分层 rubric 排。每轮输入输出完整 session，所以可 trace、可 replay、可测。v1 深做 desense
> 六路鉴别，再用 tx_metric 证明扩展性——加新问题类型只要加 skill pack 和数据，不改 loop。
```
