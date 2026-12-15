---
name: scipdf-translate
description: >-
  Evidence-anchored literature translation skill. Parses a scientific PDF (or
  plain text) into stable paragraph segments, extracts and locks a domain
  glossary, protects numbers/units/citations/equations/figure refs with
  placeholders, and mechanically verifies the agent's translation for term
  consistency, paragraph coverage, and preservation of negation/hedging/
  causal/concessive relations and numeric facts. Use when translating a
  research paper (or a defined passage range) into another language and the
  result must stay verifiable against the source: bilingual paragraph
  alignment, locked terminology, and a per-paragraph audit report.
---

# scipdf-translate — 文献翻译（术语锁定 · 分段对照 · 译文核验）

把一篇真实科研文献翻译成**可核验的双语对照结果**，而不是只给大意或改写。
确定性脚本负责"切分、抽术语、保护标记、核验"，LLM Agent 负责"翻译"本身；
两者分工保证题目要求的四个性质：**术语稳、段落全、关系准、可核验**。

## 何时触发
- 需要把论文（全文或明确段落区间）译成目标语言，且译文要能指回原文。
- 需要全篇统一术语译名、保留数字/单位/公式/引用编号、保留否定与限定强度。
- 需要逐段双语对照、漏译/重复/错位检测、译文质量自检清单。

## 输入
- `/input/case.json`：含 `case_id`、任务说明、`output_contract` 字段、材料引用。
- `/input/` 下的实际材料：PDF（优先，带版面解析）或 `.md/.txt/.tex` 纯文本。
- 可选 `--glossary`：用户提供的术语表（JSON，`term`→`translation`），合并并锁定。
- 可选 `--target-lang`：目标语言，默认 `zh`。

## 输出（写入 `/app/output/`）
- `result.json`：含全部 `output_contract` 字段 + `case_id` + 诚实 `status` /
  `sources` / `uncertainty` / `change_log`。翻译字段在未译时标 `requires_agent`。
- `segments.json` / `glossary.json` / `translate_plan.md`：可复核的中间产物。
- `verify_report.json`：逐段核验报告（保护标记存活、否定/限定/因果/让步守恒、
  数字多重集、术语一致性、段落覆盖率）。
- `bilingual.md`：段落级双语对照（每段带 page+bbox 或 char_span 锚点）。

## 调用流程（Agent 按此执行）
1. **准备**：`python3 scripts/run_case.py --case /input/case.json --input-dir /input
   --work /app/work --out /app/output --target-lang zh`
   生成 `segments.json`（稳定段号 S0001…，每段带锚点与保护标记）、`glossary.json`
   （候选术语）、`translate_plan.md`（翻译规则 + 术语表 + 逐段原文/掩码）。
   此时翻译字段标 `requires_agent`，`status=partial`。
2. **锁定术语**：Agent 审阅 `glossary.json`，为每个术语填写目标语言译名并写回
   （或用 `--glossary` 传入）。术语一经锁定，全篇（标题/摘要/正文/图注/结论）统一。
3. **逐段翻译**：Agent 按 `translate_plan.md` 翻译**每一段**，保持 `para_id` 不变；
   **逐字保留所有 ⟨Pxxx⟩ 占位符**（数字/单位/引用/公式/图表号，由核验还原）；
   保留否定、限定强度、因果与让步关系。无法忠实翻译的段标
   `status=untranslatable` 并写原因，绝不静默改写或丢弃。
   译文写入 `/app/work/translations.json`：`{"translations":[{"para_id","translation","status","notes"}]}`。
4. **核验**：再次运行 `run_case.py`（检测到 translations.json 即自动核验），或
   `python3 scripts/translate_core.py verify --segments /app/work/segments.json
   --translations /app/work/translations.json --out /app/output/verify_report.json`。
   报告 `summary.pass` 为真表示无缺陷；否则按 `issues` 逐段修订后重译重核。
5. **交付**：`result.json` 汇总双语对照、术语表、核验报告、证据锚点与不确定性。

## 关键方法
- **保护标记**：`protect()` 按 公式→引用→图表号→数字单位 顺序抽取不重叠 token，
  `mask()` 用 ⟨Pxxx⟩ 占位，`unmask()` 还原。译文必须逐字保留占位符或原文 token。
- **术语锁定与回扫**：`extract_terms()` 抽缩写定义/大写短语/高频领域 bigram；
  `check_term_consistency()` 对每个锁定术语统计全篇实际译名，出现变体或缺失即报
  `term_missing_or_variant`。
- **关系守恒**：否定/缓和/因果/让步四类正则对比原文与译文出现次数，原文有而译文无
  即报 `*_dropped`；否定凭空增加报 `negation_added`。
- **数字多重集**：对比原文与译文数字集合，丢失/新增即报 `number_mismatch`。
- **段落覆盖**：稳定段号一一对应，漏译/多余段号分别列入 `coverage`。

## 异常与诚实处理
- 无材料 / 解析失败：`status=failed` 或 `partial`，`uncertainty` 记 `material_missing`。
- 扫描件无文字层：`scipdf_core` 走 OCR（`--ocr auto`）；仍读不出标 `unreadable`。
- 纯文本材料无 PDF 页码：锚点用 `char_span`+`origin`，并明确说明无页码，不自建页码。
- 未译字段：标 `requires_agent` 并给出确切指令，不猜测补齐。
- 公式/表格为图片、参考文献无法解析：在 `uncertainty` 中逐项说明，不伪造。

## 依赖与限制
- Python 3 标准库；PDF 解析需 `pymupdf`（可选 `tesseract` OCR）。无网络、无模型调用。
- 核验为**启发式词表/正则**：中文单字连词（如「但」「却」）可能漏检，属已知局限，
  报告以 `needs_review` 提示人工确认，不声称语义级完备。
- 翻译质量最终由 Agent 与人工把关；脚本只保证可机械核验的不变量。

## 自查
`python3 scripts/translate_core.py selftest`（11 项断言，含保护/掩码往返、术语抽取、
忠实译文通过、数字篡改/让步丢失/漏译/术语变体检出）。
