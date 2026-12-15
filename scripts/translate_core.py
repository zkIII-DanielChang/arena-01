#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""translate_core.py — deterministic translation scaffolding with evidence.

Part of the `scipdf-translate` skill (Reading 03 / Literature Translation).
Python stdlib only (+ optional scipdf_core for PDF layout parsing).
No network, no model calls. The LLM agent does the actual translation;
this core guarantees the four challenge properties mechanically:

  术语稳  term extraction + glossary lock + post-translation consistency check
  段落全  paragraph segmentation with stable para ids, coverage accounting
  关系准  protected tokens (numbers/units/citations/equations/figure refs)
  可核验  every paragraph carries page/bbox anchor; verify reports mismatches

Subcommands:
  prepare   material -> segments.json / glossary.json / protected.json / translate_plan.md
  verify    segments + translations -> verify_report.json (facts preserved? terms consistent?)
  selftest  synthetic EN->ZH round trip assertions
"""

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict

SCHEMA = "scipdf-translate/v1"
TOOL_VERSION = "1.0.0"

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- utilities

def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def norm_ws(s):
    return re.sub(r"\s+", " ", s).strip()


def is_cjk(ch):
    return "\u4e00" <= ch <= "\u9fff"


def cjk_ratio(s):
    return sum(1 for c in s if is_cjk(c)) / len(s) if s else 0.0


# ---------------------------------------------------------------- protection

CITATION_RE = re.compile(r"\[(\d+(?:\s*[,，;–-]\s*\d+)*)\]|\((?:[A-Z][A-Za-z'’-]+(?:\s+(?:et\s+al\.?|&|and)\s+[A-Z][A-Za-z'’-]+)?,\s*(?:19|20)\d{2}[a-z]?)\)")
NUM_UNIT_RE = re.compile(
    r"(?<![\w.])(\d+(?:[.,]\d+)*(?:\s*[×xX*]\s*10\s*[\^]?\s*[-+]?\d+)?)\s*"
    r"(%|°C|°F|K|km|cm|mm|µm|μm|nm|pm|mg|kg|g|µg|μg|ng|mL|ml|L|l|mol|mM|μM|µM|nM|pM|"
    r"M|Hz|kHz|MHz|GHz|THz|eV|keV|MeV|GeV|Pa|kPa|MPa|GPa|bar|mbar|atm|Torr|"
    r"s|ms|µs|μs|ns|ps|fs|min|h|hr|hours?|days?|weeks?|months?|years?|"
    r"W|kW|MW|GW|J|kJ|MJ|cal|kcal|V|mV|kV|A|mA|µA|μA|Ω|ohm|"
    r"m|cm|inch|in|ft|dpi|ppi|px|GB|MB|KB|TB|Gbps|Mbps|rpm|fps|"
    r"ppm|ppb|wt%|vol%|at%|dB|lm|lx|cd|N|kN|Da|kDa|bp|kb|kbp|aa|残基)?",
)
EQ_INLINE_RE = re.compile(r"\$[^$]+\$|\\\([^)]*\\\)|\\\[[^\]]*\\\]")
FIGREF_RE = re.compile(r"\b(?:Fig(?:ure)?s?\.?|Table|Tab\.?|Eq(?:uation)?\.?|Scheme|Algorithm|图|表|式|公式)\s*\(?\d+[A-Za-z]?(?:\s*[,，和与and&-]\s*\(?\d+[A-Za-z]?)*\)?", re.I)
NEGATION_RE = re.compile(r"\b(not|no|never|neither|nor|without|cannot|can't|couldn't|didn't|doesn't|don't|isn't|aren't|wasn't|weren't|hasn't|haven't|failed to|absence of|lack of|unlikely|rarely|hardly|scarcely)\b|不|没有|未|无法|缺乏|并非|绝不", re.I)
HEDGE_RE = re.compile(r"\b(may|might|could|possibly|probably|likely|suggest(?:s|ed|ing)?|indicat(?:e|es|ed|ing)|appear(?:s|ed)?|seem(?:s|ed)?|estimate(?:d|s)?|approximately|about|roughly|around|up to|at least|at most|tend(?:s|ed)?|potential(?:ly)?|presumabl(?:y|e)|somewhat|relatively|partially|in some cases|under certain conditions)\b|可能|或许|大概|大约|似乎|表明|提示|显示|意味着|倾向于|潜在|部分|相对|约|左右|至少|至多|不超过", re.I)
CAUSAL_RE = re.compile(r"\b(because|since|therefore|thus|hence|consequently|as a result|due to|leads? to|lead to|led to|results? in|resulted in|caus(?:e|es|ed|ing)|attribut(?:e|es|ed) to|so that|thereby)\b|因为|由于|因此|所以|因而|故|导致|致使|从而|使得", re.I)
CONCESSIVE_RE = re.compile(r"\b(although|though|even though|however|nevertheless|nonetheless|despite|in spite of|whereas|while|yet|but|albeit)\b|虽然|尽管|然而|但是|不过|即使|即便|尽管如此", re.I)


def protect(text):
    """Return protected token list with spans; placeholders are stable ids."""
    tokens = []
    spans = []
    def add(kind, m):
        tid = "P%03d" % (len(tokens) + 1)
        tokens.append({"id": tid, "kind": kind, "text": m.group(0),
                       "start": m.start(), "end": m.end()})
        spans.append((m.start(), m.end()))
    # equations first (may contain numbers/citations inside)
    for m in EQ_INLINE_RE.finditer(text):
        add("equation", m)
    covered = lambda s, e: any(s < ce and e > cs for cs, ce in spans)
    for m in CITATION_RE.finditer(text):
        if not covered(m.start(), m.end()):
            add("citation", m)
    for m in FIGREF_RE.finditer(text):
        if not covered(m.start(), m.end()):
            add("figure_ref", m)
    for m in NUM_UNIT_RE.finditer(text):
        if not covered(m.start(), m.end()) and m.group(0).strip():
            add("number_unit", m)
    tokens.sort(key=lambda t: t["start"])
    for i, t in enumerate(tokens):
        t["id"] = "P%03d" % (i + 1)
    return tokens


def mask(text, tokens):
    """Replace protected spans with ⟨Pxxx⟩ placeholders (right-to-left)."""
    out = text
    for t in sorted(tokens, key=lambda t: -t["start"]):
        out = out[:t["start"]] + "⟨%s⟩" % t["id"] + out[t["end"]:]
    return out


def unmask(text, tokens):
    for t in tokens:
        text = text.replace("⟨%s⟩" % t["id"], t["text"])
    return text


# ---------------------------------------------------------------- terminology

STOPWORDS = set("""a an the and or but if then else when while of in on at by for with without within
from to into onto over under above below between among during before after since until unless
this that these those it its they them their we our you your i he she his her as is are was were
be been being am do does did done have has had having will would shall should can could may might
must not no nor so than too very also both each either neither all any some many much few several
such only own same other another more most less least further once here there where which who whom
whose what how why whether via per et al etc eg ie vs versus using used use uses based results result
show shows showed shown study studies paper article method methods approach approachs proposed present
proposes new novel recent recently however therefore thus hence moreover furthermore although though
""".split())

TERM_CAND_RE = re.compile(r"\b([A-Z][A-Za-z0-9]+(?:[- ][A-Za-z0-9]+){0,4})\b")
ACRONYM_RE = re.compile(r"\(([A-Z][A-Z0-9]{1,9})\)")
ACRO_DEF_RE = re.compile(r"\b([a-z][a-z0-9]+(?:[- ][a-z0-9]+){0,5})\s*\(([A-Z][A-Z0-9]{1,9})\)")


def extract_terms(text, top_k=40):
    """Deterministic term candidates: acronym definitions, capitalized phrases,
    frequent domain bigrams. Agent confirms/edits glossary before translation."""
    terms = {}
    for m in ACRO_DEF_RE.finditer(text):
        full, acro = norm_ws(m.group(1)), m.group(2)
        terms.setdefault(acro, {"term": acro, "full_form": full,
                                "count": 0, "kind": "acronym", "translation": None,
                                "first_occurrence_span": [m.start(), m.end()]})
    for m in ACRONYM_RE.finditer(text):
        a = m.group(1)
        if a in terms:
            terms[a]["count"] += 1
        elif len(a) >= 2 and a not in ("PDF", "URL", "DOI", "HTML", "XML", "JSON", "API", "CPU", "GPU"):
            terms.setdefault(a, {"term": a, "full_form": None, "count": 1,
                                 "kind": "acronym", "translation": None})
    cap_counter = Counter()
    for m in TERM_CAND_RE.finditer(text):
        phrase = norm_ws(m.group(1))
        words = phrase.split()
        if len(phrase) < 4 or all(w.lower() in STOPWORDS for w in words):
            continue
        if words[0].lower() in STOPWORDS and len(words) == 1:
            continue
        cap_counter[phrase] += 1
    for phrase, cnt in cap_counter.most_common(top_k):
        if cnt >= 2 and phrase not in terms:
            terms[phrase] = {"term": phrase, "full_form": None, "count": cnt,
                             "kind": "proper_or_domain", "translation": None}
    low = text.lower()
    bi_counter = Counter()
    words = re.findall(r"[a-z][a-z0-9-]{2,}", low)
    for a, b in zip(words, words[1:]):
        if a in STOPWORDS or b in STOPWORDS:
            continue
        bi_counter[a + " " + b] += 1
    for bi, cnt in bi_counter.most_common(top_k):
        if cnt >= 3 and bi not in terms:
            terms[bi] = {"term": bi, "full_form": None, "count": cnt,
                         "kind": "domain_bigram", "translation": None}
    out = sorted(terms.values(), key=lambda t: (-t["count"], t["term"]))[:top_k]
    return out


def check_term_consistency(segments, translations, glossary):
    """For each locked term, collect the set of target renderings used.
    A term with >1 distinct rendering across segments is flagged."""
    issues = []
    usage = defaultdict(lambda: defaultdict(list))
    locked = {g["term"]: g for g in glossary if g.get("translation")}
    for seg, tr in zip(segments, translations):
        text = tr.get("translation") or ""
        pid = seg["para_id"]
        for term, g in locked.items():
            if term.lower() in (seg.get("source_text") or "").lower():
                expected = g["translation"]
                if expected in text:
                    usage[term][expected].append(pid)
                else:
                    # find what appears instead: any other glossary translation?
                    alts = [g2["translation"] for t2, g2 in locked.items()
                            if t2 != term and g2["translation"] and g2["translation"] in text]
                    usage[term]["(missing:" + expected + ")"].append(pid)
                    issues.append({"type": "term_missing_or_variant", "term": term,
                                   "expected": expected, "para_id": pid,
                                   "possible_variants": alts})
    consistency = {}
    for term, variants in usage.items():
        consistency[term] = {"variants": {v: pids for v, pids in variants.items()},
                             "consistent": len(variants) == 1 and
                             not any(v.startswith("(missing") for v in variants)}
    return consistency, issues


# ---------------------------------------------------------------- segmentation

def segments_from_parsed(parsed):
    """Paragraph-level segments with stable ids + page/bbox anchors."""
    segs = []
    for b in parsed.get("blocks", []):
        if b["kind"] not in ("paragraph", "heading", "caption"):
            continue
        text = norm_ws(b["text"])
        if not text:
            continue
        segs.append({
            "para_id": "S%04d" % (len(segs) + 1),
            "block_id": b["id"], "kind": b["kind"],
            "page": b["page"], "bbox": b["bbox"],
            "section_id": b.get("section_id"),
            "source_text": text,
            "source_lang": "zh" if cjk_ratio(text) > 0.3 else "en",
            "protected": protect(text),
        })
    return segs


def segments_from_text(text, origin="material.txt"):
    """Blank-line paragraph split for plain-text material; anchors are
    paragraph indices + char spans (no PDF pages available — say so)."""
    segs = []
    pos = 0
    for chunk in re.split(r"\n\s*\n", text):
        start = text.find(chunk, pos)
        if start < 0:
            start = pos
        pos = start + len(chunk)
        t = norm_ws(chunk)
        if not t:
            continue
        segs.append({
            "para_id": "S%04d" % (len(segs) + 1),
            "block_id": None, "kind": "paragraph",
            "page": None, "bbox": None,
            "char_span": [start, start + len(chunk)],
            "origin": origin,
            "source_text": t,
            "source_lang": "zh" if cjk_ratio(t) > 0.3 else "en",
            "protected": protect(t),
        })
    return segs


def build_plan(segments, glossary, target_lang):
    lines = ["# Translation plan (generated by translate_core prepare)",
             "",
             "Target language: %s" % target_lang,
             "Paragraphs: %d | locked glossary entries: %d" % (
                 len(segments), sum(1 for g in glossary if g.get("translation"))),
             "",
             "Rules for the translating agent:",
             "1. Translate EVERY segment in order; keep para_id unchanged.",
             "2. Keep every ⟨Pxxx⟩ placeholder verbatim in the translation; they are",
             "   numbers/units/citations/equations/figure refs restored by verify.",
             "3. Use the locked glossary translation for each term, everywhere",
             "   (title, abstract, body, captions, conclusions).",
             "4. Preserve negation, hedging strength, causal/concessive relations.",
             "5. If a segment cannot be translated faithfully, set status=untranslatable",
             "   with a reason; never silently paraphrase or drop it.",
             "",
             "## Glossary (edit translations before translating; then lock)",
             "| term | kind | count | full_form | translation |",
             "|---|---|---|---|---|"]
    for g in glossary:
        lines.append("| %s | %s | %d | %s | %s |" % (
            g["term"], g["kind"], g["count"], g.get("full_form") or "-",
            g.get("translation") or "(agent fills)"))
    lines += ["", "## Segments", ""]
    for s in segments:
        anchor = ("page %s bbox %s" % (s["page"], s["bbox"])) if s.get("page") else \
                 ("char span %s in %s" % (s.get("char_span"), s.get("origin")))
        lines.append("### %s [%s] (%s)" % (s["para_id"], s["kind"], anchor))
        lines.append("SOURCE: " + s["source_text"])
        lines.append("MASKED: " + mask(s["source_text"], s["protected"]))
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- verification

def verify(segments, translations, glossary):
    """translations: list of {para_id, translation, status?, notes?} aligned to segments."""
    tr_by_id = {t.get("para_id"): t for t in translations}
    report = {"schema": SCHEMA, "tool_version": TOOL_VERSION,
              "paragraphs": [], "coverage": {}, "term_consistency": {},
              "issues": [], "summary": {}}
    missing, extra = [], []
    seg_ids = {s["para_id"] for s in segments}
    for t in translations:
        if t.get("para_id") not in seg_ids:
            extra.append(t.get("para_id"))
    aligned = []
    for s in segments:
        t = tr_by_id.get(s["para_id"])
        if t is None:
            missing.append(s["para_id"])
            aligned.append({"para_id": s["para_id"], "translation": "",
                            "status": "missing"})
            continue
        aligned.append(t)
        src, dst = s["source_text"], t.get("translation") or ""
        issues = []
        # protected tokens must survive verbatim (whitespace-normalized compare)
        dst_n = norm_ws(dst)
        for p in s["protected"]:
            if norm_ws(p["text"]) not in dst_n and "⟨%s⟩" % p["id"] not in dst:
                issues.append({"type": "protected_token_lost", "token_id": p["id"],
                               "kind": p["kind"], "expected": p["text"]})
        # negation / hedge / causal / concessive presence parity
        for name, rx in (("negation", NEGATION_RE), ("hedge", HEDGE_RE),
                         ("causal", CAUSAL_RE), ("concessive", CONCESSIVE_RE)):
            ns, nd = len(rx.findall(src)), len(rx.findall(dst))
            if ns > 0 and nd == 0:
                issues.append({"type": name + "_dropped",
                               "source_count": ns, "target_count": nd})
            elif ns == 0 and nd > 0 and name in ("negation",):
                issues.append({"type": name + "_added",
                               "source_count": ns, "target_count": nd})
        # digit multiset parity (ignoring protected tokens already checked)
        ds = Counter(re.findall(r"\d+(?:\.\d+)?", src))
        dd = Counter(re.findall(r"\d+(?:\.\d+)?", dst))
        if ds != dd:
            lost = ds - dd
            added = dd - ds
            if lost or added:
                issues.append({"type": "number_mismatch",
                               "lost": dict(lost), "added": dict(added)})
        if t.get("status") == "untranslatable":
            issues.append({"type": "declared_untranslatable",
                           "reason": t.get("notes") or t.get("reason")})
        report["paragraphs"].append({
            "para_id": s["para_id"], "page": s.get("page"), "bbox": s.get("bbox"),
            "char_span": s.get("char_span"),
            "status": t.get("status") or ("ok" if not issues else "needs_review"),
            "issues": issues,
            "source_sha256": sha256_text(src),
            "translation_sha256": sha256_text(dst),
        })
        report["issues"].extend(dict(i, para_id=s["para_id"]) for i in issues)
    cons, term_issues = check_term_consistency(segments, aligned, glossary)
    report["term_consistency"] = cons
    report["issues"].extend(term_issues)
    n = len(segments)
    ok = sum(1 for p in report["paragraphs"] if p["status"] == "ok")
    report["coverage"] = {"total": n, "translated": n - len(missing),
                          "missing_para_ids": missing, "extra_para_ids": extra,
                          "coverage_rate": round((n - len(missing)) / n, 4) if n else 0.0}
    report["summary"] = {"ok": ok, "needs_review": n - ok - len(missing),
                         "missing": len(missing),
                         "issue_count": len(report["issues"]),
                         "terms_consistent": sum(1 for c in cons.values() if c["consistent"]),
                         "terms_total": len(cons),
                         "pass": not missing and not report["issues"]}
    return report


# ---------------------------------------------------------------- selftest

def selftest():
    results = []
    def check(name, cond, detail=""):
        results.append({"name": name, "pass": bool(cond), "detail": detail})
    src = ("The convolutional neural network (CNN) achieves 95.2 % accuracy on ImageNet [12], "
           "as shown in Fig. 3. Although the model may overfit, it does not exceed 1.5 GB. "
           "The loss $L = -\\sum y \\log p$ decreases by 0.03 (p < 0.05).")
    toks = protect(src)
    kinds = {t["kind"] for t in toks}
    check("protect_citation", any(t["kind"] == "citation" and "[12]" in t["text"] for t in toks))
    check("protect_figref", any(t["kind"] == "figure_ref" for t in toks))
    check("protect_equation", any(t["kind"] == "equation" for t in toks))
    check("protect_numbers", any(t["kind"] == "number_unit" and "95.2" in t["text"] for t in toks))
    masked = mask(src, toks)
    check("mask_roundtrip", unmask(masked, toks) == src)
    terms = extract_terms(src + " The CNN model is trained. The CNN converges. The CNN wins.")
    check("acronym_definition", any(t["term"] == "CNN" and t.get("full_form") for t in terms))
    segs = [{"para_id": "S0001", "source_text": src, "protected": toks,
             "page": 1, "bbox": [0, 0, 1, 1]}]
    glossary = [{"term": "CNN", "translation": "卷积神经网络", "count": 3, "kind": "acronym"}]
    good = ("卷积神经网络（CNN）在 ImageNet [12] 上达到 95.2 % 的准确率，如图 3 所示。"
            "尽管该模型可能过拟合，但它不超过 1.5 GB。损失 $L = -\\sum y \\log p$ 下降 0.03（p < 0.05）。")
    # note: Fig. 3 -> 图 3 changes figure_ref text; use verbatim to test strict mode
    good_strict = good.replace("如图 3 所示", "如 Fig. 3 所示")
    rep = verify(segs, [{"para_id": "S0001", "translation": good_strict}], glossary)
    check("verify_good_pass", rep["summary"]["pass"], json.dumps(rep["issues"], ensure_ascii=False))
    bad = good_strict.replace("95.2", "96.0").replace("尽管", "").replace("可能", "必然")
    rep2 = verify(segs, [{"para_id": "S0001", "translation": bad}], glossary)
    types = {i["type"] for i in rep2["issues"]}
    check("verify_detects_number_change", "number_mismatch" in types or "protected_token_lost" in types, str(types))
    check("verify_detects_concessive_drop", "concessive_dropped" in types, str(types))
    rep3 = verify(segs, [], glossary)
    check("verify_detects_missing", rep3["coverage"]["missing_para_ids"] == ["S0001"])
    glossary2 = [{"term": "CNN", "translation": "卷积神经网络", "count": 3, "kind": "acronym"}]
    segs2 = segs + [{"para_id": "S0002", "source_text": "The CNN is fast.",
                     "protected": protect("The CNN is fast."), "page": 1, "bbox": [0, 0, 1, 1]}]
    trs2 = [{"para_id": "S0001", "translation": good_strict},
            {"para_id": "S0002", "translation": "卷积网络很快。"}]
    rep4 = verify(segs2, trs2, glossary2)
    check("term_variant_flagged", any(i["type"] == "term_missing_or_variant" for i in rep4["issues"]))
    n_pass = sum(1 for r in results if r["pass"])
    print(json.dumps({"selftest": "%d/%d PASS" % (n_pass, len(results)),
                      "results": results}, ensure_ascii=False, indent=1))
    return 0 if n_pass == len(results) else 1


# ---------------------------------------------------------------- CLI

def cmd_prepare(args):
    sys.path.insert(0, HERE)
    import caseio
    case, case_id, fields, notes = caseio.load_case(args.case, args.input_dir)
    os.makedirs(args.work, exist_ok=True)
    log = caseio.Logger()
    for n in notes:
        log(n)
    pdfs = caseio.find_pdfs(case, args.input_dir)
    parsed, md = None, None
    if pdfs:
        summary, parsed, md, pdir = caseio.parse_pdf(pdfs[0], args.work, render_pages=0)
        log("PDF parsed: %s status=%s" % (pdfs[0], summary.get("status")))
        segs = segments_from_parsed(parsed)
    else:
        txts = caseio.find_files(case, args.input_dir, (".md", ".txt", ".tex"))
        if txts:
            text = caseio.read_text(txts[0])
            segs = segments_from_text(text, os.path.basename(txts[0]))
            log("text material: %s (%d chars)" % (txts[0], len(text)))
        else:
            log("no material found")
            segs = []
    full = " ".join(s["source_text"] for s in segs)
    glossary = extract_terms(full)
    if args.glossary and os.path.exists(args.glossary):
        provided = caseio.read_json(args.glossary)
        if isinstance(provided, dict):
            provided = provided.get("terms", [])
        by_term = {g["term"]: g for g in provided}
        for g in glossary:
            if g["term"] in by_term:
                g.update({k: v for k, v in by_term[g["term"]].items() if v is not None})
        for t, g in by_term.items():
            if t not in {x["term"] for x in glossary}:
                glossary.append(g)
        log("glossary merged from %s" % args.glossary)
    out = {"schema": SCHEMA, "tool_version": TOOL_VERSION, "case_id": case_id,
           "target_lang": args.target_lang,
           "source": {"pdf": pdfs[0] if pdfs else None,
                      "sha256": parsed["source"]["sha256"] if parsed else None},
           "segments": segs, "glossary": glossary,
           "counts": {"segments": len(segs), "terms": len(glossary),
                      "protected_tokens": sum(len(s["protected"]) for s in segs)}}
    with open(os.path.join(args.work, "segments.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    with open(os.path.join(args.work, "glossary.json"), "w", encoding="utf-8") as f:
        json.dump(glossary, f, ensure_ascii=False, indent=1)
    with open(os.path.join(args.work, "translate_plan.md"), "w", encoding="utf-8") as f:
        f.write(build_plan(segs, glossary, args.target_lang))
    log("prepare done: %d segments, %d terms" % (len(segs), len(glossary)))
    with open(os.path.join(args.work, "prepare.log"), "w", encoding="utf-8") as f:
        f.write("\n".join(log.lines) + "\n")
    print(json.dumps({"status": "ok" if segs else "failed",
                      "segments": len(segs), "terms": len(glossary),
                      "work": args.work}, ensure_ascii=False))
    return 0 if segs else 1


def cmd_verify(args):
    with open(args.segments, "r", encoding="utf-8") as f:
        data = json.load(f)
    with open(args.translations, "r", encoding="utf-8") as f:
        trs = json.load(f)
    if isinstance(trs, dict):
        trs = trs.get("translations", [])
    glossary = data.get("glossary", [])
    if args.glossary and os.path.exists(args.glossary):
        with open(args.glossary, "r", encoding="utf-8") as f:
            glossary = json.load(f)
        if isinstance(glossary, dict):
            glossary = glossary.get("terms", [])
    rep = verify(data["segments"], trs, glossary)
    rep["case_id"] = data.get("case_id")
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print(json.dumps(rep["summary"], ensure_ascii=False))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--input-dir", default="/input")
    p.add_argument("--work", default="/app/work")
    p.add_argument("--target-lang", default="zh")
    p.add_argument("--glossary", default=None)
    p.set_defaults(fn=cmd_prepare)
    v = sub.add_parser("verify")
    v.add_argument("--segments", required=True)
    v.add_argument("--translations", required=True)
    v.add_argument("--glossary", default=None)
    v.add_argument("--out", required=True)
    v.set_defaults(fn=cmd_verify)
    s = sub.add_parser("selftest")
    s.set_defaults(fn=lambda a: selftest())
    args = ap.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
