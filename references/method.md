# 方法与数据协议（scipdf-translate）

## 1. 设计立场
翻译的"创造性"交给 LLM Agent；翻译的"可核验不变量"交给确定性脚本。
脚本不做任何模型调用、不联网，只负责：版面解析 → 段落切分 → 术语抽取 →
保护标记 → 译文核验。这样基础 Agent 与 Skill Agent 的差异可被机械度量。

## 2. 数据流
```
PDF/文本 ──scipdf_core.parse_doc──> parsed.json(blocks/sections/...)
   │
   ├─ segments_from_parsed / segments_from_text ──> segments.json
   │     每段: para_id(S%04d), block_id, kind, page, bbox | char_span,
   │           source_text, source_lang, protected[token...]
   ├─ extract_terms(全文) ──> glossary.json (term,kind,count,full_form,translation)
   └─ build_plan ──> translate_plan.md (规则5条 + 术语表 + 逐段 SOURCE/MASKED)

Agent 翻译 ──> translations.json {translations:[{para_id,translation,status,notes}]}

verify(segments, translations, glossary) ──> verify_report.json
   逐段: protected_token_lost / negation_dropped / hedge_dropped /
         causal_dropped / concessive_dropped / negation_added /
         number_mismatch / declared_untranslatable
   全篇: term_consistency, coverage, summary{ok,needs_review,missing,pass}
```

## 3. 保护标记协议
- 抽取顺序：公式（`$...$`、`\(...\)`、`\[...\]`）→ 引用（`[12]`、`(Smith et al., 2020)`）
  → 图表号（`Fig. 3`、`Table 2`、`Eq. 1`、`图 3`）→ 数字单位（`95.2 %`、`1.5 GB`、`0.001`）。
- 重叠 span 去重：先抽者优先，后抽者若与已覆盖区间相交则跳过。
- token id 按出现顺序重排为 `P001…`；`mask` 从右向左替换为 `⟨Pxxx⟩`，保证 span 不漂移。
- 核验：译文须**逐字保留**占位符 `⟨Pxxx⟩` 或原文 token（空白归一化后比较）。
  这避免把 `Fig. 3` 译成 `图 3` 时误判——Agent 应保留占位符，由还原阶段统一处理。

## 4. 术语一致性
- 候选来源：缩写定义（`convolutional neural network (CNN)`）、括号缩写、
  出现≥2次的大写短语、出现≥3次的领域 bigram（停用词过滤）。
- Agent 填 `translation` 即"锁定"。`check_term_consistency` 对每个锁定术语，
  在含该术语的段落译文中查找期望译名；缺失或出现其他术语译名记 `term_missing_or_variant`。
- 一致性指标：`terms_consistent / terms_total`。

## 5. 关系与数字守恒
- 四类关系正则（英中双语词表）统计原文/译文出现次数：
  原文有、译文无 → `*_dropped`；否定原文无、译文有 → `negation_added`。
- 数字多重集 `Counter(\d+(?:\.\d+)?)` 对比，丢失/新增 → `number_mismatch`。
- 已知局限：中文单字连词（但/却/故）未纳入词表以避免「不但」等误匹配；
  此类漏检以 `needs_review` 提示人工复核，不声称语义完备。

## 6. 锚点与诚实约定
- PDF 段落锚点：`page`（1基）+ `bbox`（PDF 坐标）+ `block_id`，可回看原文。
- 纯文本锚点：`char_span`（字符区间）+ `origin`（文件名），明确无 PDF 页码。
- 读不出 / 未报告 / 无法判断：分别标 `unreadable` / `not_reported` / `cannot_determine`；
  未译字段标 `requires_agent` 并附确切指令。绝不猜测补齐、不自建页码。

## 7. 输出契约映射（run_case.py）
按 `output_contract` 字段名关键词映射：
- `glossary/term/术语` → 术语表
- `segment/paragraph/段落/alignment/对照` → 段号+锚点清单
- `translat/译文/翻译/bilingual/双语` → 译文+核验摘要（未译则 requires_agent）
- `verif/check/核验/自检/audit` → 核验报告
- `plan/workflow/流程` → translate_plan.md
- `evidence/source/anchor/证据` → 逐段锚点
- `uncertaint/limitation/不确定` → 不确定性
- `status` → 运行状态；`summary/概览` → 计数
未匹配字段统一 `requires_agent`。无契约时提供默认结构并说明。

## 8. 复现与版本
- `SCHEMA = scipdf-translate/v1`，`TOOL_VERSION = 1.0.0`。
- 依赖：Python3 标准库 + pymupdf（PDF）+ 可选 tesseract（OCR）。
- 自测：`translate_core.py selftest`（11 断言）。
- 端到端示例：`tests/test_arena01_e2e.py`（合成论文，标明为示例）。
