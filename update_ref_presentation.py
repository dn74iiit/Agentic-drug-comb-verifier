#!/usr/bin/env python3
"""
Updates `Group12_Final_Project_PresentationX.pptx` in-place cleanly, preserving 100%
of its exact slide layout, colors, vector graphics, rounded cards, pill badges, and
typography while updating all quantitative results, charts, claims, and team logs to our
latest verified Option A run (Tier 1 n=59 incl. 9 failed AD RCTs + Tier 2 n=86 + Blind PubMed RAG).

Outputs:
  - Group12_Final_Project_Presentation_Updated.pptx
  - Group12_Final_Project_Presentation_Updated.pdf
"""

from __future__ import annotations

import copy
import shutil
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from pptx import Presentation
from pptx.dml.color import RGBColor


ROOT_DIR = Path(__file__).resolve().parent
REF_PPTX = ROOT_DIR / "Group12_Final_Project_PresentationX.pptx"
OUT_PPTX = ROOT_DIR / "Group12_Final_Project_Presentation_Updated.pptx"
OUT_PDF = ROOT_DIR / "Group12_Final_Project_Presentation_Updated.pdf"
SCRATCH = ROOT_DIR / "pipeline_cache" / "_slide_charts"


def set_para_text_keep_style(p, new_text: str) -> None:
    """Replace paragraph text while preserving the first run's styling cleanly."""
    if not p.runs:
        r = p.add_run()
        r.text = new_text
        return
    p.runs[0].text = new_text
    for extra in p.runs[1:]:
        extra.text = ""


def set_shape_text(sh, new_text: str) -> None:
    """Update multi-line text inside a text frame preserving paragraph/run styling."""
    tf = sh.text_frame
    lines = new_text.split("\n")
    existing = tf.paragraphs
    template_pPr = copy.deepcopy(existing[-1]._p.pPr) if existing else None
    template_rPr = copy.deepcopy(existing[-1].runs[0]._r.rPr) if (existing and existing[-1].runs) else None

    for i, line in enumerate(lines):
        if i < len(existing):
            set_para_text_keep_style(existing[i], line)
        else:
            p = tf.add_paragraph()
            if template_pPr is not None:
                for old in list(p._p):
                    if old.tag.endswith("pPr"):
                        p._p.remove(old)
                p._p.insert(0, copy.deepcopy(template_pPr))
            r = p.add_run()
            r.text = line
            if template_rPr is not None:
                for old in list(r._r):
                    if old.tag.endswith("rPr"):
                        r._r.remove(old)
                r._r.insert(0, copy.deepcopy(template_rPr))

    # Clear leftover excess paragraphs if fewer lines than before
    if len(existing) > len(lines):
        for p_extra in existing[len(lines):]:
            set_para_text_keep_style(p_extra, "")


def set_split_heading_body(sh, items: list[tuple[str, str]]) -> None:
    """For shapes where each paragraph has bold heading + normal body separated cleanly."""
    tf = sh.text_frame
    # Ensure exact paragraph count matches items
    while len(tf.paragraphs) > len(items):
        p_el = tf.paragraphs[-1]._p
        p_el.getparent().remove(p_el)

    tmpl_p = tf.paragraphs[0]
    for i, (head, body) in enumerate(items):
        if i < len(tf.paragraphs):
            p = tf.paragraphs[i]
        else:
            p = tf.add_paragraph()
            if tmpl_p._p.pPr is not None:
                for old in list(p._p):
                    if old.tag.endswith("pPr"):
                        p._p.remove(old)
                p._p.insert(0, copy.deepcopy(tmpl_p._p.pPr))
            for src_r in tmpl_p.runs[:2]:
                nr = p.add_run()
                if src_r._r.rPr is not None:
                    for old in list(nr._r):
                        if old.tag.endswith("rPr"):
                            nr._r.remove(old)
                    nr._r.insert(0, copy.deepcopy(src_r._r.rPr))

        if len(p.runs) >= 2:
            p.runs[0].text = head
            p.runs[1].text = f"\n{body}" if not body.startswith("\n") and p.runs[0].text and not head.endswith("\n") else body
            p.runs[1].font.bold = False
            for ex in p.runs[2:]:
                ex.text = ""
        elif len(p.runs) == 1:
            p.runs[0].text = f"{head}\n{body}" if head else body
        else:
            p.add_run().text = f"{head}\n{body}" if head else body


def set_group_text(group_sh, text: str, bg_hex: str | None = None, inner_idx: int = 1) -> None:
    if bg_hex is not None:
        shp = group_sh.shapes[0]
        shp.fill.solid()
        shp.fill.fore_color.rgb = RGBColor.from_string(bg_hex)
    set_shape_text(group_sh.shapes[inner_idx], text)


def make_slide4_donut(out_png: Path) -> None:
    """Create crisp dual-tier Donut chart matching Slide 4 reference aesthetic (950x677 aspect)."""
    fig = plt.figure(figsize=(9.50, 6.77), dpi=200, facecolor="#FFFFFF")
    fig.suptitle(
        "Tier 1 (n=59, +9 RCTs) vs. Tier 2 Balanced (n=86, 1:1)",
        fontsize=14.5,
        fontweight="bold",
        color="#141033",
        y=0.92,
        fontfamily="sans-serif",
    )

    # Legend at top matching reference
    from matplotlib.patches import Patch
    handles = [
        Patch(facecolor="#5B4CE2", label="Positive (pair works)"),
        Patch(facecolor="#E8590C", label="Negative (RCT fail / Ctrl)"),
    ]
    fig.legend(
        handles=handles,
        loc="upper center",
        bbox_to_anchor=(0.5, 0.86),
        ncol=2,
        frameon=False,
        fontsize=11.5,
    )

    # Left Donut: Tier 1 (n=59: 43 Pos, 16 Neg)
    ax1 = fig.add_axes([0.04, 0.08, 0.44, 0.68])
    ax1.pie(
        [43, 16],
        colors=["#5B4CE2", "#E8590C"],
        startangle=90,
        counterclock=False,
        wedgeprops={"width": 0.40, "edgecolor": "white", "linewidth": 2},
    )
    ax1.text(0, 0.06, "73%", ha="center", va="center", fontsize=22, fontweight="bold", color="#141033")
    ax1.text(0, -0.18, "Tier 1 (59)\n43 Pos / 16 Neg", ha="center", va="center", fontsize=10.5, color="#4B5563")

    # Right Donut: Tier 2 Balanced (n=86: 43 Pos, 43 Neg)
    ax2 = fig.add_axes([0.52, 0.08, 0.44, 0.68])
    ax2.pie(
        [43, 43],
        colors=["#5B4CE2", "#E8590C"],
        startangle=90,
        counterclock=False,
        wedgeprops={"width": 0.40, "edgecolor": "white", "linewidth": 2},
    )
    ax2.text(0, 0.06, "50%", ha="center", va="center", fontsize=22, fontweight="bold", color="#0C845D")
    ax2.text(0, -0.18, "Tier 2 (86)\n43 Pos / 43 Neg", ha="center", va="center", fontsize=10.5, color="#4B5563")

    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(out_png), dpi=200, facecolor="#FFFFFF")
    plt.close(fig)


def make_slide9_barchart(out_png: Path) -> None:
    """Create grouped bar chart matching exact Slide 9 visual style & axis slots (13.15x8.33 aspect)."""
    fig = plt.figure(figsize=(13.15, 8.33), dpi=200, facecolor="#FFFFFF")
    # Position axes so 4 metric groups align cleanly above shapes [14..17] (at x_fig ~ 0.20, 0.41, 0.61, 0.82)
    ax = fig.add_axes([0.09, 0.19, 0.86, 0.66])
    ax.set_facecolor("#FFFFFF")

    metrics = ["Balanced accuracy", "MCC", "AUROC", "AUPRC"]
    arms = [
        ("Naive overlap", "#D6D4E4", "#374151", [0.535, 0.092, 0.535, 0.521]),
        ("KG-only (z-scores)", "#AAA5C4", "#1F2937", [0.574, 0.150, 0.558, 0.535]),
        ("LLM-only (Judge v1.1)", "#5B4CE2", "#FFFFFF", [0.500, 0.000, 0.784, 0.750]),
        ("LLM + KG + PubMed RAG", "#0C845D", "#FFFFFF", [0.565, 0.131, 0.621, 0.601]),
    ]

    # Exact center x positions tuned to align over slide's sh[14..17]
    # Axes spans 0.09..0.95 (width 0.86). Targets in figure: 0.201, 0.408, 0.611, 0.821 -> axes coords: 0.129, 0.370, 0.606, 0.850
    centers = np.array([0.13, 0.37, 0.61, 0.85]) * 10.0
    width = 0.42
    offsets = [-1.5 * width - 0.04, -0.5 * width - 0.015, 0.5 * width + 0.015, 1.5 * width + 0.04]

    ax.axhline(0, color="#9CA3AF", linewidth=1.1, zorder=1)
    for y_g in [0.2, 0.4, 0.6, 0.8, 1.0, -0.2]:
        ax.axhline(y_g, color="#E5E7EB", linewidth=0.9, zorder=0)

    for idx, (label, color, txt_clr, vals) in enumerate(arms):
        xs = centers + offsets[idx]
        bars = ax.bar(xs, vals, width=width, color=color, edgecolor="none", zorder=3, label=label)
        for bx, val in zip(xs, vals):
            if abs(val) < 0.005:
                ax.text(bx, 0.03, "0.00", ha="center", va="bottom", fontsize=11.0, fontweight="bold", color="#374151", zorder=4)
            elif val >= 0.16:
                ax.text(bx, val - 0.045, f"{val:.2f}", ha="center", va="top", fontsize=11.0, fontweight="bold", color=txt_clr, zorder=4)
            else:
                ax.text(bx, val + 0.025, f"{val:.2f}", ha="center", va="bottom", fontsize=11.0, fontweight="bold", color="#1F2937", zorder=4)

    ax.set_xlim(0.2, 9.6)
    ax.set_ylim(-0.22, 1.04)
    ax.set_yticks([-0.2, 0.0, 0.2, 0.4, 0.6, 0.8, 1.0])
    ax.set_yticklabels(["-0.2", "0", "0.2", "0.4", "0.6", "0.8", "1.0"], fontsize=12.5, color="#374151")
    ax.set_xticks([])
    for spine in ("top", "right", "bottom", "left"):
        ax.spines[spine].set_visible(False)
    ax.tick_params(axis="y", length=0)

    fig.text(
        0.52,
        0.955,
        "Tier 2 Balanced (n = 86: 43 Pos / 43 Neg); 50-repeat CV grouped by paper",
        ha="center",
        va="top",
        fontsize=15.0,
        color="#141033",
        fontfamily="sans-serif",
    )
    from matplotlib.lines import Line2D
    handles = [
        Line2D([0], [0], marker="o", color="w", label=lbl, markerfacecolor=col, markersize=12)
        for lbl, col, _, _ in arms
    ]
    fig.legend(
        handles=handles,
        loc="upper center",
        bbox_to_anchor=(0.52, 0.905),
        ncol=4,
        frameon=False,
        fontsize=11.8,
        handletextpad=0.35,
        columnspacing=1.2,
    )

    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(out_png), dpi=200, facecolor="#FFFFFF")
    plt.close(fig)


def replace_picture_blob(slide, pic_shape, new_png: Path) -> None:
    """Replace an embedded picture's image bytes in-place without changing geometry or z-order."""
    new_bytes = new_png.read_bytes()
    blip = pic_shape._element.xpath(".//a:blip")[0]
    rId = blip.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
    img_part = slide.part.related_part(rId)
    img_part._blob = new_bytes


def export_pdf(pptx_path: Path, pdf_path: Path) -> None:
    import win32com.client
    app = win32com.client.Dispatch("PowerPoint.Application")
    pres = None
    try:
        pres = app.Presentations.Open(str(pptx_path.resolve()), WithWindow=False)
        pres.SaveAs(str(pdf_path.resolve()), 32)
    finally:
        if pres is not None:
            pres.Close()
        app.Quit()


def main() -> None:
    SCRATCH.mkdir(parents=True, exist_ok=True)
    donut_png = SCRATCH / "slide4_donut_v2.png"
    bar_png = SCRATCH / "slide9_bars_v2.png"
    make_slide4_donut(donut_png)
    make_slide9_barchart(bar_png)

    prs = Presentation(str(REF_PPTX))

    # --- SLIDE 1 ---
    s1 = prs.slides[0]
    set_shape_text(s1.shapes[2], "Auditing AI-generated Alzheimer’s drug mechanisms with PrimeKG, Blind PubMed RAG & RCTs")
    set_shape_text(s1.shapes[3], "Does verifying LLM claims against PrimeKG and blind PubMed abstracts improve Alzheimer’s drug-pair prediction?")

    # --- SLIDE 2 ---
    s2 = prs.slides[1]
    set_shape_text(
        s2.shapes[15],
        "Incomplete: misses gene regulation, natural compounds and aliases\nFixed via Blind PubMed RAG (unresolved links stay neutral)",
    )
    set_group_text(
        s2.shapes[17],
        "The fix: we audit LLM debate + PrimeKG + Blind PubMed RAG (283 triples) across 59 real AD pairs (+9 failed RCTs) & 86 balanced Tier 2 pairs.",
        inner_idx=1,
    )

    # --- SLIDE 3 ---
    s3 = prs.slides[2]
    set_shape_text(
        s3.shapes[22],
        "Each hypothesis is tested by ablation across Tier 1 (n=59, +9 failed RCTs) & Tier 2 balanced (n=86). Verdicts are on slide 9.",
    )

    # --- SLIDE 4 ---
    s4 = prs.slides[3]
    set_group_text(s4.shapes[1], "Data: 280 pairs -> 59 Tier 1 (+9 RCTs) & 86 Tier 2", inner_idx=1)
    set_group_text(s4.shapes[3], "59  Tier 1 AD pairs (+9 failed RCTs: 43 Pos, 16 Neg) -> 86 Tier 2 (1:1)", inner_idx=1)
    set_group_text(s4.shapes[4], "283 RAG triples + 30 human: 256 verified, 20 refuted", inner_idx=1)
    replace_picture_blob(s4, s4.shapes[5], donut_png)
    s4.shapes[5].top = int(1.68 * 914400)
    s4.shapes[5].height = int(6.80 * 914400)
    set_shape_text(s4.shapes[17], "Tier 1 adds 9 failed AD RCTs (7->16 negs); Tier 2 balances 1:1 with 27 CNS controls (KS p = 0.986).")

    # --- SLIDE 5 ---
    s5 = prs.slides[4]
    set_group_text(s5.shapes[1], "Method: score, hypothesize, verify via PrimeKG + Blind PubMed RAG", inner_idx=1)
    set_shape_text(s5.shapes[15], "PrimeKG + Blind PubMed RAG label 283 Unverifiable claims without seeing synergy labels.")
    set_shape_text(s5.shapes[20], "30 human audits + 3-pass Judge v1.1 (temp=0.3, neutral on missing), published in Explorer.")
    set_shape_text(s5.shapes[22], "How we evaluated: four arms on Tier 1 (n=59) & Tier 2 balanced (n=86)")
    set_group_text(s5.shapes[26], "LLM + KG + RAG", inner_idx=1)
    set_shape_text(s5.shapes[27], "50-repeat 5-fold CV grouped by source paper + 1,000 label permutations. Metrics: balanced accuracy, MCC, AUROC, AUPRC.")

    # --- SLIDE 6 ---
    s6 = prs.slides[5]
    set_shape_text(s6.shapes[9], "Cleans 280 pairs, adds 9 failed RCTs & 27 CNS controls (n=59 / 86).")
    set_shape_text(s6.shapes[29], "Advocate & Skeptic (20b); 3-pass Judge v1.1 (120b).")
    set_shape_text(s6.shapes[37], "KG edge check\nBlind PubMed RAG\nL2 Logistic ranker")
    set_shape_text(s6.shapes[39], "Verifies PrimeKG + 283 PubMed triples blindly, then ranks.")
    set_shape_text(s6.shapes[41], "run_pipeline + pubmed_rag")

    # --- SLIDE 7 ---
    s7 = prs.slides[6]
    set_shape_text(s7.shapes[10], "A PrimeKG gap triggers Blind PubMed RAG; still-missing evidence stays strictly neutral in Judge v1.1.")
    set_shape_text(s7.shapes[12], "Fixed polarity check")
    set_shape_text(s7.shapes[13], "Graph edges ignore direction, so Blind PubMed RAG reads abstracts directly and catches flips (Metformin-AMPK).")

    # --- SLIDE 8 ---
    s8 = prs.slides[7]
    set_shape_text(
        s8.shapes[24],
        "Human ground truth: 30 of 50 claims reviewed (16 supported, 13 unverifiable, 1 refuted) applied first.\nScaled blindly via PubMed + Groq RAG across 283 Unverifiable triples (14/23 exact overlap; 58 rescued, 18 refuted, 218 neutral).",
    )

    # --- SLIDE 9 ---
    s9 = prs.slides[8]
    set_group_text(s9.shapes[1], "Benchmark: Blind RAG & balanced Tier 2 restore significant signal (n = 86)", inner_idx=1)
    replace_picture_blob(s9, s9.shapes[2], bar_png)
    set_shape_text(
        s9.shapes[3],
        "Tier 2 adds 9 failed AD RCTs + 27 matched CNS controls (KS p = 0.986). On Tier 1 alone (n=59, 16 negs): LLM-only AUROC 0.61 (p=0.099), KG 0.51, Fusion 0.47 — failed trials share real target edges.",
    )
    set_group_text(s9.shapes[5], "H1  Partly supported", bg_hex="F59F00", inner_idx=1)
    set_shape_text(s9.shapes[6], "LLM-only ranks Tier 2 (AUROC 0.78, p=0.001) yet collapses at cutoff (MCC 0.00 vs KG+RAG 0.131)")
    set_group_text(s9.shapes[7], "H2  Supported (Tier 2)", bg_hex="0C845D", inner_idx=1)
    set_shape_text(s9.shapes[8], "Separation s_AB (p=0.029) & LLM+KG+RAG (BalAcc 0.57, AUROC 0.62, p=0.041) beat chance")
    set_group_text(s9.shapes[9], "H3  Supported", bg_hex="0C845D", inner_idx=1)
    set_shape_text(s9.shapes[10], "7/7 KG-Supported confirmed; Blind RAG rescued 58 claims & refuted 18 (Judge p=0.0025)")
    set_group_text(s9.shapes[11], "H4  Supported", bg_hex="0C845D", inner_idx=1)
    set_shape_text(s9.shapes[12], "3-pass Judge v1.1 (temp=0.3, neutral on gaps) lifts calibrated MCC from 0.00 to 0.131")

    # --- SLIDE 10 ---
    s10 = prs.slides[9]
    set_shape_text(
        s10.shapes[12],
        "Stratified human audit (30/50 claims; 22–59% CI for 9/23). Scaled blindly across 283 Unverifiable triples: 58 rescued (+PMID), 18 refuted, 218 neutral.",
    )

    # --- SLIDE 11 ---
    s11 = prs.slides[10]
    set_group_text(s11.shapes[1], "Who wins what: LLM-only ranks continuous priors; KG + RAG wins decisions", inner_idx=1)
    set_split_heading_body(
        s11.shapes[4],
        [("Continuous ranking", "Tier 2 AUROC 0.784 vs 0.621 and AUPRC 0.750 vs 0.601 for KG + RAG (Tier 1 drops to 0.611).")],
    )
    set_split_heading_body(
        s11.shapes[5],
        [("Uncalibrated cutoff fails", "Balanced accuracy stays 0.500 and MCC 0.000 (every raw Judge score sits below 0.50).")],
    )
    set_split_heading_body(
        s11.shapes[6],
        [("Drug-identity bias", "Spots famous AD drugs vs non-AD CNS controls, but struggles on real failed AD trials alone.")],
    )
    set_split_heading_body(
        s11.shapes[9],
        [("Calibrated decision winner", "Tier 2 BalAcc 0.565 vs 0.500 and MCC 0.131 vs 0.000 (p = 0.041 vs 1,000 perms; Judge p = 0.0025).")],
    )
    set_split_heading_body(
        s11.shapes[10],
        [("Catching errors & rescues", "Verified 7/7 KG edges; Blind RAG rescued 58 claims & refuted 18 errors (Metformin–AMPK, PAIR_036).")],
    )
    set_split_heading_body(
        s11.shapes[11],
        [("Mechanisms != RCT success", "Proved via 9 failed AD trials (e.g., LEADe Donepezil+Atorvastatin): targets exist yet trials fail.")],
    )
    set_group_text(
        s11.shapes[13],
        "Bottom line: combine LLM hypotheses with PrimeKG + Blind PubMed RAG — and test against failed AD clinical trials for honest clinical evaluation.",
        inner_idx=1,
    )

    # --- SLIDE 13 ---
    s13 = prs.slides[12]
    set_shape_text(
        s13.shapes[4],
        "Expanded negatives: +9 failed AD RCTs (Tier 1 n=59) & +27 CNS controls (Tier 2 n=86, KS p=0.986)\nBlind PubMed RAG rescued 58 links & caught 18 errors (Metformin–AMPK)\nSignificant Tier 2 fusion (p=0.041, BalAcc 0.565) & Judge score (p=0.0025)",
    )
    set_shape_text(s13.shapes[6], "What remains hard")
    set_shape_text(
        s13.shapes[7],
        "Failed AD trials also hit valid targets (mechanisms != RCT efficacy; rag_supported_ratio p=0.354)\nUncalibrated Judge probabilities stay <0.50 (LLM-only MCC=0.000)\nBackbone drug order affects single-drug z_A (-1.63 vs -0.70)",
    )
    set_shape_text(
        s13.shapes[10],
        "Add gene-regulation & phytochemical edges to PrimeKG\nApply pair-symmetric proximity features & probability temperature scaling\nComplete dual-reviewer audit on remaining 20 Pending claims",
    )

    # --- SLIDE 14 ---
    s14 = prs.slides[13]
    t14 = s14.shapes[2].table
    set_shape_text(t14.cell(3, 1), "AD target curation, salt stripping, 9 failed AD RCT negatives (Tier 1 n=59) & degree-matched Tier 2 (rebuild_dataset.py).")
    set_shape_text(t14.cell(5, 1), "Agentic workflow, 3-pass Judge v1.1 (run_pipeline.py), 50-repeat CV/permutation suite (robust_eval.py) & Robustness tab.")
    set_shape_text(t14.cell(7, 1), "Automated NCBI PubMed retrieval & blind PubMed+Groq RAG verifier (pubmed_groq_verify.py).")
    set_shape_text(t14.cell(12, 1), "30-claim human audit, 4 error modes, 5-key parallel Judge orchestration, Tier 1/2 UI upgrades & GitHub Pages deployment.")

    # --- SLIDE 15 ---
    s15 = prs.slides[14]
    set_shape_text(s15.shapes[5], "OpenAI gpt-oss-20b (Advocate, Skeptic) and gpt-oss-120b (3-pass Judge v1.1 & Blind PubMed RAG), served by Groq.")
    set_shape_text(s15.shapes[8], "AI coding assistants: dataset balancing (rebuild_dataset.py), blind RAG verifier (pubmed_groq_verify.py), 50x CV & explorer UI.")
    set_shape_text(s15.shapes[11], "AI writing/slide assistance: results synthesis and matching updated presentation slides.")

    prs.save(str(OUT_PPTX))
    print(f"Saved PPTX: {OUT_PPTX} ({OUT_PPTX.stat().st_size:,} bytes, {len(prs.slides)} slides)")
    export_pdf(OUT_PPTX, OUT_PDF)
    print(f"Saved PDF : {OUT_PDF} ({OUT_PDF.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
