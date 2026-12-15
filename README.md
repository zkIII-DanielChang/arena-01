# scipdf-translate — 文献翻译 Skill（术语锁定 · 分段对照 · 译文核验）

把一篇真实科研文献翻译成**可核验的双语对照结果**：确定性脚本负责切分、抽术语、
保护标记（数字/单位/引用/公式/图表号）与译后核验，LLM Agent 负责翻译本身，
共同保证 **术语稳、段落全、关系准、可核验**。

Agentic Science Playground 题目「阅读03｜文献翻译」（product-arena-01-5a9928c1）参赛作品。

## 仓库内容

| 文件 | 说明 |
|---|---|
| `SKILL.md` | Skill 本体：触发条件、调用流程、输入输出契约、异常处理 |
| `scripts/translate_core.py` | 确定性核心：`prepare` / `verify` / `selftest` |
| `scripts/run_case.py` | 案例入口：装载材料 → 映射 output_contract → 写 result.json |
| `scripts/caseio.py` | 九题共用案例 I/O 底座 |
| `scripts/scipdf_core.py` | PDF 版面解析核心（可选依赖 pymupdf） |
| `references/method.md` | 方法说明、设计立场与自查清单 |
| `examples/minimal.md` | 最小调用示例（示意输出，已标明为示例） |
| `SUBMISSION.md` | 提交说明与文件清单 |

## 快速开始

```bash
python scripts/translate_core.py selftest   # 11 项合成断言自检
```

完整调用步骤（prepare → Agent 翻译 → verify → result.json）见 `SKILL.md`。

## 依赖

Python 3.10+ 标准库即可运行纯文本材料；PDF 材料解析另需 `pymupdf`
（OCR 可选 Tesseract）。无网络调用、无模型调用、无预制答案。
