#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_case.py — execute the scipdf-translate skill on one official case.

Pipeline (deterministic parts run here; translation itself is agent work):
  1. prepare: parse material -> segments + glossary + protected tokens + plan
  2. map every output_contract field; translation fields -> requires_agent
     with the exact plan/segments to translate
  3. if translations.json already exists in work dir (agent produced it),
     run verify and attach the report + bilingual document

Usage:
  python3 scripts/run_case.py [--case /input/case.json] [--input-dir /input]
                              [--work /app/work] [--out /app/output]
                              [--target-lang zh] [--glossary PATH]
"""

import argparse
import json
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import caseio  # noqa: E402
import translate_core as tc  # noqa: E402


def bilingual_md(segments, translations):
    tr_by_id = {t.get("para_id"): t for t in translations}
    lines = ["# Bilingual alignment (source | translation)", ""]
    for s in segments:
        t = tr_by_id.get(s["para_id"], {})
        anchor = ("p.%s bbox=%s" % (s.get("page"), s.get("bbox"))) if s.get("page") \
            else ("chars %s" % s.get("char_span"))
        lines.append("## %s (%s)" % (s["para_id"], anchor))
        lines.append("**EN/source:** " + s["source_text"])
        lines.append("")
        lines.append("**译文:** " + (t.get("translation") or "(missing)"))
        if t.get("notes"):
            lines.append("> 译注: " + t["notes"])
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--target-lang", default="zh")
    ap.add_argument("--glossary", default=None)
    ap.add_argument("--ocr", default="auto")
    args = ap.parse_args()
    os.makedirs(args.work, exist_ok=True)
    os.makedirs(args.out, exist_ok=True)
    log = caseio.Logger()
    case, case_id, fields, notes = caseio.load_case(args.case, args.input_dir)
    for n in notes:
        log(n)
    result = caseio.base_result(case_id, "scipdf-translate", tc.TOOL_VERSION)

    # ---- prepare
    class A:
        pass
    pa = A()
    pa.case, pa.input_dir, pa.work = args.case, args.input_dir, args.work
    pa.target_lang, pa.glossary = args.target_lang, args.glossary
    try:
        rc = tc.cmd_prepare(pa)
    except Exception as e:
        log("prepare crashed: %s" % e)
        log(traceback.format_exc())
        result["reasons"].append("prepare exception: %s" % e)
        caseio.fill_unmapped(result, fields, {})
        caseio.write_result(args.out, result, log.lines)
        return 1
    seg_path = os.path.join(args.work, "segments.json")
    if not os.path.exists(seg_path):
        result["reasons"].append("no segments produced; material missing or unreadable")
        result["uncertainty"].append({"issue": "material_missing"})
        caseio.fill_unmapped(result, fields, {})
        caseio.write_result(args.out, result, log.lines)
        return 1
    data = caseio.read_json(seg_path)
    segs, glossary = data["segments"], data["glossary"]
    log("prepared %d segments, %d glossary terms" % (len(segs), len(glossary)))
    result["sources"] = [data["source"]] if data.get("source", {}).get("pdf") else []
    result["status"] = "partial"  # translation itself pending agent
    result["reasons"] = ["deterministic preparation complete; translation requires agent"]

    # ---- verify if agent translations already present
    tr_path = os.path.join(args.work, "translations.json")
    verify_report = None
    if os.path.exists(tr_path):
        trs = caseio.read_json(tr_path)
        if isinstance(trs, dict):
            trs = trs.get("translations", [])
        verify_report = tc.verify(segs, trs, glossary)
        verify_report["case_id"] = case_id
        with open(os.path.join(args.out, "verify_report.json"), "w", encoding="utf-8") as f:
            json.dump(verify_report, f, ensure_ascii=False, indent=1)
        with open(os.path.join(args.out, "bilingual.md"), "w", encoding="utf-8") as f:
            f.write(bilingual_md(segs, trs))
        log("verify: %s" % json.dumps(verify_report["summary"], ensure_ascii=False))
        result["status"] = "success" if verify_report["summary"]["pass"] else "partial"
        result["change_log"].append("agent translations verified")
    else:
        log("translations.json not present; translation fields marked requires_agent")

    # ---- map contract fields
    plan_md = caseio.read_text(os.path.join(args.work, "translate_plan.md"))
    mapped = {}
    for f in fields:
        n = f.lower()
        if n in ("case_id", "caseid", "id"):
            mapped[f] = case_id
        elif "glossary" in n or "term" in n or "术语" in f:
            mapped[f] = glossary
        elif "segment" in n or "paragraph" in n or "段落" in f or "alignment" in n or "对照" in f:
            mapped[f] = {"segments": [{k: s.get(k) for k in
                                       ("para_id", "page", "bbox", "char_span", "kind",
                                        "source_text", "source_lang")} for s in segs],
                         "note": "stable para ids; anchors are PDF page+bbox or char spans"}
        elif "translat" in n or "译文" in f or "翻译" in f or "bilingual" in n or "双语" in f:
            if verify_report is not None:
                trs = caseio.read_json(tr_path)
                if isinstance(trs, dict):
                    trs = trs.get("translations", [])
                mapped[f] = {"translations": trs,
                             "verify_summary": verify_report["summary"]}
            else:
                mapped[f] = {"status": "requires_agent",
                             "instruction": "Translate every segment in translate_plan.md; "
                                            "keep ⟨Pxxx⟩ placeholders and locked glossary; "
                                            "write work/translations.json then re-run run_case."}
        elif "verif" in n or "check" in n or "核验" in f or "自检" in f or "audit" in n:
            mapped[f] = verify_report or {"status": "requires_agent",
                                          "instruction": "Run verify after translating."}
        elif "plan" in n or "workflow" in n or "流程" in f:
            mapped[f] = {"format": "markdown", "text": plan_md}
        elif "evidence" in n or "source" in n or "anchor" in n or "证据" in f:
            mapped[f] = [{"para_id": s["para_id"], "page": s.get("page"),
                          "bbox": s.get("bbox"), "char_span": s.get("char_span")} for s in segs]
        elif "uncertaint" in n or "limitation" in n or "不确定" in f:
            mapped[f] = result["uncertainty"]
        elif "status" in n:
            mapped[f] = result["status"]
        elif "summary" in n or "概览" in f:
            mapped[f] = data["counts"]
    caseio.fill_unmapped(result, fields, mapped)
    if not fields:
        result["segments"] = mapped.get("segments", {"segments": segs})
        result["glossary"] = glossary
        result["note"] = "case declared no output_contract; default structure provided"
    # copy inspectable artifacts
    for name in ("segments.json", "glossary.json", "translate_plan.md", "prepare.log"):
        src = os.path.join(args.work, name)
        if os.path.exists(src):
            import shutil
            shutil.copyfile(src, os.path.join(args.out, name))
    caseio.write_result(args.out, result, log.lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
