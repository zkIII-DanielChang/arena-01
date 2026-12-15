# 最小调用示例（示例，非正式案例结果）

> 本示例使用一篇**合成英文短论文**演示完整接口与流程，示意输出均标明为示例，
> 不冒充组织方固定案例的真实结果。

## 输入
`input/case.json`：
```json
{
  "case_id": "synthetic-arena01-demo",
  "task": "Translate the paper to Chinese with bilingual alignment.",
  "materials": ["synthetic_paper.pdf"],
  "output_contract": {"fields": ["bilingual_translation", "glossary",
                                  "verify_report", "segments", "evidence"]}
}
```
`input/synthetic_paper.pdf`：含标题、摘要、引言、方法、结果、结论、图注，
正文带数字（95.2 %、1.5 GB、0.001、64、50、0.03、10000）、引用（[12]、
(Smith et al., 2020)）、公式（$L = -\sum y \log p$）、图表号（Fig. 3）、
否定/限定/因果/让步关系。

## 调用
```bash
# 1) 准备：切分 + 抽术语 + 保护标记 + 翻译计划
python3 scripts/run_case.py --case input/case.json --input-dir input \
        --work work --out output --target-lang zh

# 2) Agent 审阅 work/glossary.json 锁定术语译名；按 work/translate_plan.md
#    逐段翻译，保留 ⟨Pxxx⟩ 占位符，写 work/translations.json：
#    {"translations":[{"para_id":"S0003","translation":"...","status":"ok"}]}

# 3) 核验（run_case 检测到 translations.json 自动核验）
python3 scripts/run_case.py --case input/case.json --input-dir input \
        --work work --out output --target-lang zh --glossary work/glossary.json
```

## 示意输出（示例）
准备阶段 stdout：
```json
{"status": "ok", "segments": 12, "terms": 1, "work": "work"}
```
忠实译文核验 `output/verify_report.json` 的 `summary`（示例）：
```json
{"ok": 12, "needs_review": 0, "missing": 0, "issue_count": 0,
 "terms_consistent": 1, "terms_total": 1, "pass": true}
```
`output/bilingual.md` 片段（示例）：
```
## S0003 (p.1 bbox=[50, 96, 545, 141])
**EN/source:** We propose a lightweight convolutional neural network (CNN) ...
**译文:** 我们提出一种用于图像分类的轻量级卷积神经网络（CNN）……
```

## 缺陷检出演示（示例）
把某段译文 `95.2`→`96.0`、删去「尽管」、改占位符后重核，`issues` 类型（示例）：
```
number_mismatch, protected_token_lost, concessive_dropped
summary.pass = false
```
说明核验能机械捕获数字篡改、保护标记丢失、让步关系丢失。

## 一键复现
```bash
python3 tests/test_arena01_e2e.py   # 生成合成PDF→准备→忠实译文→核验→篡改→再核验
python3 scripts/translate_core.py selftest   # 11 项断言
```
