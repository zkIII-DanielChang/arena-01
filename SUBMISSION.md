# SUBMISSION — 阅读03｜文献翻译（scipdf-translate）

## 好任务：解决什么真实问题
科研文献翻译的高频失败不是"译得不通顺"，而是**译得不可信**：同一术语在标题、
摘要、正文、图注里译名不一致；长文跨页跨栏漏段、重复、错位；数字单位、公式、
文献编号被悄悄改写；否定与限定（"may overfit"译成"必然过拟合"）、因果与让步
关系丢失。这些错误肉眼难查，却直接改变科学结论。本题值得做，是因为它把
"翻译质量"从主观通顺度，拉回到**可机械核验的不变量**：术语稳、段落全、关系准、可核验。

## 好作品：方案怎么用
`scipdf-translate` 把翻译拆成"确定性脚手架 + Agent 翻译"两层：
- **确定性层**（`translate_core.py` + `scipdf_core.py` + `caseio.py`）：
  版面解析 PDF → 稳定段号切分（每段带 page+bbox 或 char_span 锚点）→
  术语抽取与锁定 → 数字/单位/引用/公式/图表号保护标记（⟨Pxxx⟩）→
  译文核验（保护标记存活、否定/限定/因果/让步守恒、数字多重集、术语一致性、段落覆盖）。
- **Agent 层**：按 `translate_plan.md` 逐段翻译，保留占位符与锁定术语，
  无法忠实翻译的段显式标 `untranslatable`，绝不静默改写。
- **入口**：`scripts/run_case.py` 读 `/input/case.json`，映射全部 `output_contract`
  字段，写 `/app/output/result.json` + `verify_report.json` + `bilingual.md`。
  未译字段诚实标 `requires_agent`；读不出标 `unreadable/not_reported`。

输入输出、调用步骤、术语表格式、段号与对齐约定、未译标注规则、限制与自查方法
见 `SKILL.md` 与 `references/method.md`；最小调用示例见 `examples/minimal.md`（标明为示例）。

关键流程：prepare（切分+术语+保护+计划）→ 锁定术语 → 逐段翻译 → verify（自检）→ 交付。
适用条件：有 PDF 或纯文本材料、需双语对照且译文须可回指原文的翻译任务。

## 好效果：有无对比，效果如何
- **本地自测**：`translate_core.py selftest` 11/11 通过（保护/掩码往返、术语抽取、
  忠实译文通过、数字篡改/让步丢失/漏译/术语变体检出）。
- **端到端实测**（合成英文论文，标明为示例）：12 段全部切分并匹配；忠实译文核验
  `summary.pass=true`（0 缺陷、术语一致 1/1、覆盖 12/12）；对同一译文人为篡改
  （95.2→96.0、删「尽管」、改占位符）后，核验准确报出
  `number_mismatch / protected_token_lost / concessive_dropped`，`pass=false`。
  这证明 Skill 提供了基础 Agent 不具备的**机械自检能力**：能定位到具体段号与缺陷类型。
- **与基础 Agent 的公平对照**：由平台在 3 个固定案例上以相同输入、术语表口径运行
  基础 Agent 与 Skill Agent 对照生成；本作品不预填、不伪造评测分数。
  正式案例得分以平台 human_review 与对照记录为准。

## 诚实与边界
- 核验为启发式词表/正则，中文单字连词（但/却）可能漏检，以 `needs_review` 提示人工复核。
- 翻译语义质量最终由 Agent 与人工把关；脚本只保证可机械核验的不变量。
- 材料缺失、扫描件无文字层、公式/表格为图片、参考文献无法解析等，均在
  `status`/`uncertainty` 中如实说明，不猜测补齐、不自建页码。

## 资源清单
- `SKILL.md`（用途/触发/输入输出/流程/异常/限制/自查）
- `scripts/translate_core.py`、`scripts/run_case.py`、`scripts/caseio.py`、`scripts/scipdf_core.py`
- `references/method.md`（方法与数据协议）
- `examples/minimal.md`（最小调用示例，标明为示例）
- 依赖：Python3 标准库 + pymupdf（PDF）+ 可选 tesseract（OCR）；无网络、无模型调用。
