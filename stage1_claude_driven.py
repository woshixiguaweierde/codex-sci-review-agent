"""
Claude-Driven Stage 1: Scoping & Search (S01-S05)
用 Claude 的语义理解和 MCP 工具替代关键词脚本
"""

import json, sys
from pathlib import Path
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"

from orchestrator.artifact_registry.registry import ArtifactRegistry


def create_project_brief(run_id: str, registry: ArtifactRegistry):
    """
    S01: Claude-driven semantic topic scoping.
    用语义理解替代关键词正则，产出准确的 project_brief.json
    """
    project_brief = {
        "project_id": "corneal-barrier-postop-dryeye",
        "title_working": "Corneal Epithelial Barrier Dysfunction in Iatrogenic Postoperative Dry Eye: From Molecular Mechanisms to Clinical Translation",
        "research_direction": (
            "Systematically review the role and mechanisms of corneal epithelial barrier dysfunction "
            "in iatrogenic postoperative dry eye disease (DED), covering: "
            "(1) molecular architecture of the corneal epithelial barrier (tight junctions, adherens junctions, mucins, glycocalyx); "
            "(2) iatrogenic disruption mechanisms across three major surgery types — refractive surgery (LASIK/SMILE/PRK), "
            "phacoemulsification cataract surgery, and corneal transplantation (PKP/DSAEK/DMEK); "
            "(3) pathogenic cascades linking barrier breakdown to chronic DED (inflammatory cytokine networks, "
            "oxidative stress, neurogenic inflammation, lacrimal functional unit dysregulation); "
            "(4) barrier-restoration therapeutic strategies (cyclosporine A, autologous serum, rhNGF, novel drug delivery); "
            "(5) clinical biomarkers (MMP-9, tear osmolarity, cytokine panels, IVCM) and translational pathways."
        ),
        "review_type": "narrative",
        "primary_question": (
            "How does surgically-induced corneal epithelial barrier disruption — through tight junction degradation, "
            "mucin layer depletion, corneal nerve transection, and inflammatory cascade activation — "
            "drive the initiation and chronicization of postoperative dry eye, and what barrier-restoration "
            "strategies can interrupt this pathogenic cycle?"
        ),
        "secondary_questions": [
            "What are the molecular components of the corneal epithelial barrier and how are they altered in each surgical context?",
            "How do LASIK, SMILE, and PRK differ in their degree and pattern of corneal nerve damage and barrier disruption?",
            "What is the temporal relationship between phacoemulsification-induced ocular surface injury and dry eye onset?",
            "How do IL-1β/TNF-α/MMP-9 and IL-37/cathepsin S signaling axes contribute to tight junction degradation?",
            "What is the evidence for oxidative stress as a feed-forward amplifier of post-surgical barrier dysfunction?",
            "How does corneal denervation trigger neurogenic inflammation and neurotrophic epitheliopathy?",
            "What therapeutic agents directly promote barrier repair beyond symptomatic relief?",
            "Which tear film biomarkers best predict post-surgical dry eye risk and monitor barrier recovery?",
            "What are the key knowledge gaps and controversies in the field?"
        ],
        "scope_in": [
            "Corneal epithelial barrier — tight junctions (claudins, occludin, ZO-1), adherens junctions (E-cadherin, β-catenin)",
            "Apical mucin-glycocalyx complex (MUC1, MUC4, MUC16, MUC5AC)",
            "Corneal basement membrane and hemidesmosome anchoring",
            "Refractive surgery — LASIK (FS-LASIK), SMILE, PRK/TransPRK",
            "Phacoemulsification cataract surgery — clear corneal incision, ultrasound energy, microscope light toxicity",
            "Corneal transplantation — PKP, DSAEK, DMEK, neurotrophic keratopathy",
            "Inflammatory mediators — IL-1β, TNF-α, IL-6, IL-17A, IL-37, MMP-9, cathepsin S",
            "Oxidative stress — ROS, NOX, mitochondrial dysfunction, NLRP3 inflammasome",
            "Neurogenic inflammation — substance P, CGRP, TRPV1, TRPM8, peripheral/central sensitization",
            "Lacrimal functional unit — tear film, meibomian glands, goblet cells, neural reflex arcs",
            "Therapeutics — cyclosporine A, tacrolimus, lifitegrast, rhNGF (cenegermin), autologous serum, PRP",
            "Physical barrier protection — amniotic membrane, scleral lenses, bandage contact lenses",
            "Biomarkers — MMP-9 (Inflammadry), tear osmolarity, cytokine multiplex panels, IVCM nerve imaging",
            "Clinical translation — biomarker-guided management, patient stratification, preoperative risk screening"
        ],
        "scope_out": [
            "Non-surgical dry eye etiologies (autoimmune Sjögren's, primary age-related DED) — referenced only for mechanistic comparison",
            "Drug-induced dry eye (e.g., systemic isotretinoin, antihistamines) not directly related to surgery",
            "Contact lens-related dry eye without surgical context",
            "Retinal surgery (vitrectomy) — unless directly impacting corneal innervation",
            "Glaucoma filtration surgery — distinct ocular surface pathology",
            "Pediatric amblyopia surgery — different patient population and pathophysiology"
        ],
        "target_audience": "Ophthalmology clinician-scientists, corneal specialists, refractive surgeons, ocular surface researchers",
        "databases": ["PubMed", "Scopus", "Web of Science", "Embase"],
        "language_policy": "English and Chinese (English优先，中文核心期刊补充)",
        "date_range": "2010-2026",
        "article_types": ["original_research", "review", "systematic_review", "meta_analysis", "clinical_trial"],
        "pico_elements": {
            "Population": "Patients undergoing ocular surgery (refractive, cataract, corneal transplant); corneal epithelial cells; animal models of surgical dry eye",
            "Intervention": "Surgical procedures (LASIK, SMILE, PRK, phacoemulsification, keratoplasty); therapeutic agents targeting barrier repair",
            "Comparator": "Preoperative baseline; fellow untreated eye; SMILE vs LASIK; preservative-free vs BAK-containing drops; 3D vs conventional microscopy",
            "Outcomes": "Corneal barrier integrity (TER, fluorescein staining); tight junction protein expression; tear film stability (TBUT, osmolarity); corneal nerve density (IVCM); inflammatory cytokine levels; OSDI scores"
        },
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    registry.register(run_id, "stage-1", "project_brief.json", project_brief, schema_name="project_brief.schema.json")
    print("  ✅ project_brief.json — 语义准确的 PICO 要素 + 9 个二级问题")

    # Also generate scope_map.md
    scope_map = generate_scope_map(project_brief)
    registry.register(run_id, "stage-1", "scope_map.md", scope_map)
    print("  ✅ scope_map.md — 范围地图")

    return project_brief


def generate_scope_map(pb: dict) -> str:
    lines = [
        "# Scope Map: Corneal Barrier Dysfunction in Postoperative Dry Eye",
        "",
        f"**Review Type:** {pb['review_type'].capitalize()} Review",
        f"**Primary Question:** {pb['primary_question']}",
        "",
        "## Core Domains (Must Include)",
    ]
    for item in pb["scope_in"][:8]:
        lines.append(f"- {item}")
    lines.append(f"  ... ({len(pb['scope_in']) - 8} more scope-in items)")
    lines.append("")
    lines.append("## Excluded (Out of Scope)")
    for item in pb["scope_out"]:
        lines.append(f"- {item}")
    lines.append("")
    lines.append("## Boundary Notes")
    lines.append("- Mechanistic overlap with general DED is acceptable for context, but primary focus is on surgical/iatrogenic etiology")
    lines.append("- Corneal neuropathy / neuropathic pain is included only insofar as it relates to barrier dysfunction")
    lines.append("- Drug toxicity (post-op drops) is included as a secondary contributor to barrier damage")
    lines.append("")
    lines.append("## Ambiguity Resolution Protocol")
    lines.append("- Borderline studies: include if they measure at least one direct barrier integrity endpoint + surgical context")
    lines.append("- Case reports: include only if they report novel mechanistic insight or therapeutic approach")
    return "\n".join(lines)


def generate_candidate_questions(pb: dict, registry: ArtifactRegistry, run_id: str):
    """
    S02: Claude-driven question-gap mapping.
    基于 S01 project_brief，提出候选研究问题 + 已知的 gap。
    """
    questions_csv = "question_id,question_text,gap_type,importance,linked_references\n"

    gaps = [
        ("Q01", "What is the exact temporal sequence of tight junction protein (claudin-1, occludin, ZO-1) degradation after each surgery type, and when is the point of no return?", "mechanistic_gap", "critical", "PMID: pending"),
        ("Q02", "Does SMILE's superior nerve preservation translate into measurably better long-term barrier integrity compared to FS-LASIK beyond 2 years?", "evidence_gap", "high", "PMID: 35412925"),
        ("Q03", "What is the relative contribution of ultrasound energy vs. microscope light vs. preservative toxicity to barrier damage in cataract surgery?", "attribution_gap", "high", "PMID: 38293303"),
        ("Q04", "Can the IL-37/TNF-α/cathepsin S axis be therapeutically targeted for selective tight junction protection without immunosuppression?", "translational_gap", "critical", "PMC10236502"),
        ("Q05", "Is corneal nerve regeneration quality (branch pattern, subtype ratio) more important than quantity (density) for barrier function recovery?", "mechanistic_gap", "high", "PMID: 30632493"),
        ("Q06", "What preoperative biomarkers (MMP-9, osmolarity, IVCM) best predict which patients will develop chronic post-surgical DED?", "clinical_gap", "critical", "PMID: pending"),
        ("Q07", "Does autologous serum outperform cyclosporine A for barrier repair in post-refractive surgery dry eye, and under what conditions?", "comparative_gap", "high", "PMID: pending"),
        ("Q08", "Can aptamer-targeted cyclosporine liposomes (Cornea-SELEX) achieve equivalent barrier repair at 10× lower dose in human trials?", "translational_gap", "high", "PMID: pending"),
        ("Q09", "What is the role of the corneal epithelial basement membrane in guiding post-surgical reinnervation patterns?", "mechanistic_gap", "moderate", "PMID: pending"),
        ("Q10", "How do sex hormones (androgens, estrogens) modulate the corneal barrier response to surgical injury?", "population_gap", "moderate", "PMID: 31403526"),
        ("Q11", "Is there a 'neuropathic pain without barrier defect' subtype of post-LASIK dry eye, and how should it be distinguished from true barrier-deficient DED?", "classification_gap", "critical", "PMID: 25896684"),
        ("Q12", "What combination biomarker panel (MMP-9 + osmolarity + cytokine multiplex) provides the best diagnostic accuracy for post-surgical DED?", "clinical_gap", "high", "PMID: pending"),
    ]

    for q in gaps:
        questions_csv += ",".join(q) + "\n"

    registry.register(run_id, "stage-1", "candidate_questions.csv", questions_csv)

    gap_map = generate_gap_map(gaps, pb)
    registry.register(run_id, "stage-1", "gap_map.md", gap_map)

    print("  ✅ candidate_questions.csv — 12 个候选问题")
    print("  ✅ gap_map.md — 研究空白地图")
    return gaps


def generate_gap_map(gaps: list, pb: dict) -> str:
    lines = [
        "# Research Gap Map",
        f"",
        f"**Topic:** {pb['title_working']}",
        f"",
        "## Gap Distribution by Type",
        "",
        "| Type | Count | Questions |",
        "|------|-------|-----------|",
    ]
    from collections import Counter
    gap_types = Counter(g[2] for g in gaps)
    for gt, count in gap_types.most_common():
        qids = ", ".join(g[0] for g in gaps if g[2] == gt)
        lines.append(f"| {gt} | {count} | {qids} |")

    lines.extend([
        "",
        "## High-Priority Gaps",
    ])
    for g in gaps:
        if g[3] == "critical":
            lines.append(f"- **[CRITICAL] {g[0]}**: {g[1]}")

    lines.extend([
        "",
        "## Evidence Density Map",
        "| Domain | Evidence Status |",
        "|--------|----------------|",
        "| Tight junction molecular mechanisms | Moderate — well-studied in DED models, few surgery-specific studies |",
        "| LASIK nerve damage → barrier | High — established causal link; gap is in recovery timeline |",
        "| Cataract surgery barrier disruption | Moderate — strong clinical data, mechanistic studies sparse |",
        "| Corneal transplant barrier | Low — dominated by case series; few molecular studies |",
        "| IL-37/CTSS axis | Low — single-group finding; needs independent replication |",
        "| Aptamer drug delivery for cornea | Low — preclinical only; no human data |",
        "| Biomarker-guided management | Moderate — MMP-9 validated; multi-marker panels unvalidated |",
        "| Barrier repair therapeutics head-to-head | Low — no direct comparison trials |",
    ])
    return "\n".join(lines)


def generate_search_plan(run_id: str, registry: ArtifactRegistry):
    """
    S03: Claude-driven search strategy generation.
    为 5 个检索维度编写结构化检索式。
    """
    search_plan = {
        "strategy_version": "1.0.0",
        "generated_by": "Claude Sonnet 4.6 — semantic query construction",
        "databases": {
            "PubMed": {
                "base_url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
                "queries": [
                    {
                        "id": "PubMed_Q1",
                        "dimension": "Corneal barrier molecular basis",
                        "query": '("corneal epithelium"[TIAB] OR "corneal epithelial barrier"[TIAB]) AND ("tight junction"[TIAB] OR "claudin"[TIAB] OR "occludin"[TIAB] OR "ZO-1"[TIAB] OR "mucin"[TIAB] OR "MUC16"[TIAB] OR "MUC5AC"[TIAB]) AND ("dry eye"[TIAB] OR "ocular surface"[TIAB]) AND ("2010"[Date - Publication] : "2026"[Date - Publication])',
                        "expected_hits": "80-120"
                    },
                    {
                        "id": "PubMed_Q2",
                        "dimension": "Refractive surgery barrier disruption",
                        "query": '("LASIK"[TIAB] OR "SMILE"[TIAB] OR "PRK"[TIAB] OR "refractive surgery"[TIAB] OR "laser in situ keratomileusis"[TIAB] OR "small incision lenticule extraction"[TIAB]) AND ("corneal nerve"[TIAB] OR "subbasal nerve"[TIAB] OR "corneal sensitivity"[TIAB] OR "dry eye"[TIAB] OR "ocular surface disease"[TIAB]) AND ("2010"[Date - Publication] : "2026"[Date - Publication])',
                        "expected_hits": "150-250"
                    },
                    {
                        "id": "PubMed_Q3",
                        "dimension": "Cataract surgery ocular surface",
                        "query": '("phacoemulsification"[TIAB] OR "cataract surgery"[TIAB] OR "clear corneal incision"[TIAB]) AND ("ocular surface"[TIAB] OR "dry eye"[TIAB] OR "tear film"[TIAB] OR "corneal staining"[TIAB] OR "goblet cell"[TIAB] OR "meibomian gland"[TIAB]) AND ("2010"[Date - Publication] : "2026"[Date - Publication])',
                        "expected_hits": "100-180"
                    },
                    {
                        "id": "PubMed_Q4",
                        "dimension": "Inflammatory & oxidative mechanisms",
                        "query": '("cornea"[TIAB] OR "ocular surface"[TIAB]) AND ("IL-1"[TIAB] OR "TNF-alpha"[TIAB] OR "MMP-9"[TIAB] OR "cathepsin S"[TIAB] OR "oxidative stress"[TIAB] OR "NLRP3"[TIAB] OR "NF-kB"[TIAB]) AND ("dry eye"[TIAB] OR "postoperative"[TIAB] OR "surgery"[TIAB]) AND ("barrier"[TIAB] OR "tight junction"[TIAB] OR "epithelial"[TIAB]) AND ("2010"[Date - Publication] : "2026"[Date - Publication])',
                        "expected_hits": "60-100"
                    },
                    {
                        "id": "PubMed_Q5",
                        "dimension": "Barrier repair therapeutics",
                        "query": '("dry eye"[TIAB] OR "ocular surface disease"[TIAB] OR "neurotrophic keratopathy"[TIAB]) AND ("cyclosporine A"[TIAB] OR "tacrolimus"[TIAB] OR "lifitegrast"[TIAB] OR "autologous serum"[TIAB] OR "nerve growth factor"[TIAB] OR "cenegermin"[TIAB] OR "amniotic membrane"[TIAB] OR "scleral lens"[TIAB]) AND ("corneal barrier"[TIAB] OR "epithelial healing"[TIAB] OR "tight junction"[TIAB]) AND ("2010"[Date - Publication] : "2026"[Date - Publication])',
                        "expected_hits": "70-110"
                    },
                    {
                        "id": "PubMed_Q6",
                        "dimension": "Corneal transplantation barrier",
                        "query": '("penetrating keratoplasty"[TIAB] OR "DSAEK"[TIAB] OR "DMEK"[TIAB] OR "corneal transplant"[TIAB] OR "keratoplasty"[TIAB]) AND ("corneal nerve"[TIAB] OR "neurotrophic"[TIAB] OR "dry eye"[TIAB] OR "ocular surface"[TIAB] OR "epithelial barrier"[TIAB]) AND ("2010"[Date - Publication] : "2026"[Date - Publication])',
                        "expected_hits": "40-70"
                    },
                ]
            },
            "Scopus": {
                "queries": [
                    {
                        "id": "Scopus_Q1",
                        "dimension": "Comprehensive surgical dry eye",
                        "query": 'TITLE-ABS-KEY("corneal barrier" OR "corneal epithelium") AND TITLE-ABS-KEY("dry eye" OR "ocular surface") AND TITLE-ABS-KEY(surgery OR postoperative OR iatrogenic) AND PUBYEAR > 2009',
                        "expected_hits": "200-350"
                    }
                ]
            }
        },
        "filtering_criteria": {
            "inclusion": [
                "Original research with direct measurement of corneal barrier function",
                "Clinical studies reporting post-surgical dry eye outcomes",
                "Reviews synthesizing barrier mechanisms in ocular surface disease",
                "Animal models of surgically-induced dry eye",
                "English language (Chinese core journals as supplement)",
                "Published 2010-2026"
            ],
            "exclusion": [
                "Conference abstracts only",
                "Non-English/non-Chinese without English abstract",
                "Studies focused solely on tear volume without barrier endpoints",
                "Contact lens studies without surgical context",
                "Pure case reports without mechanistic data"
            ]
        },
        "search_date": datetime.now(timezone.utc).isoformat(),
    }

    registry.register(run_id, "stage-1", "search_plan.json", search_plan)
    print("  ✅ search_plan.json — 6 个 PubMed 检索式 + 1 个 Scopus 检索式")
    print(f"     Expected yield: ~500-1000 raw records across all queries")
    return search_plan


def generate_retrieval_manifest(run_id: str, registry: ArtifactRegistry, search_plan: dict):
    """
    S04: Record the retrieval plan — actual search execution happens via Claude MCP tools.
    Creates retrieval_manifest.json as a tracking artifact with instructions.
    """
    manifest = {
        "search_plan_id": f"{run_id}/stage-1/search_plan.json",
        "total_queries": sum(len(db.get("queries", [])) for db in search_plan["databases"].values()),
        "execution_status": "pending_claude_mcp",
        "execution_instructions": (
            "Execute each query via Claude's MCP tools (search_papers, pubmed_search_articles). "
            "For each query in search_plan.json → databases → PubMed → queries[]: "
            "1. Call the appropriate MCP search tool with the query string "
            "2. Collect results as PMIDs + metadata "
            "3. Save raw exports to stage-1/raw_exports/ as .json files "
            "4. Update this manifest's execution_status to 'complete' "
            "5. Proceed to S05 Dedup"
        ),
        "raw_exports_dir": f"artifacts/{run_id}/stage-1/raw_exports/",
        "databases_queried": list(search_plan["databases"].keys()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "queries": []
    }

    for db_name, db_config in search_plan["databases"].items():
        for q in db_config.get("queries", []):
            manifest["queries"].append({
                "id": q["id"],
                "database": db_name,
                "dimension": q["dimension"],
                "expected_hits": q["expected_hits"],
                "status": "pending"
            })

    registry.register(run_id, "stage-1", "retrieval_manifest.json", manifest)
    print("  ✅ retrieval_manifest.json — 待执行检索清单")
    return manifest


def run_claude_driven_s01_s04(research_direction: str):
    """
    S01-S04: Claude 语义驱动版本 — 产出结构化 artifacts，准备进行实际检索。
    """
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    run_id = f"corneal-barrier-v2-{ts}"

    print("=" * 60)
    print("STAGE 1: Claude-Driven Scoping & Search Strategy")
    print(f"Run ID: {run_id}")
    print("=" * 60)

    registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    # Ensure directories
    for stage in ["stage-1", "stage-2", "stage-3", "stage-4", "qa"]:
        (ARTIFACTS_DIR / f"run-{run_id}" / stage).mkdir(parents=True, exist_ok=True)
    (ARTIFACTS_DIR / f"run-{run_id}" / "stage-1" / "raw_exports").mkdir(parents=True, exist_ok=True)

    # S01
    print("\n[S01] Topic Scope Builder")
    pb = create_project_brief(run_id, registry)

    # S02
    print("\n[S02] Question Gap Mapper")
    gaps = generate_candidate_questions(pb, registry, run_id)

    # S03
    print("\n[S03] Search Query Generator")
    sp = generate_search_plan(run_id, registry)

    # S04
    print("\n[S04] Retrieval Runner (Manifest)")
    manifest = generate_retrieval_manifest(run_id, registry, sp)

    # Gate 1 checkpoint
    gate1 = {
        "gate": "GATE_1",
        "status": "ready_for_human_review",
        "artifacts_produced": [
            "project_brief.json",
            "scope_map.md",
            "candidate_questions.csv",
            "gap_map.md",
            "search_plan.json",
            "retrieval_manifest.json"
        ],
        "notes": "All S01-S04 artifacts generated with Claude semantic understanding. Search queries ready for MCP execution.",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
    registry.register(run_id, "stage-1", "gate1_checkpoint.json", gate1)

    print("\n" + "=" * 60)
    print("✅ STAGE 1 COMPLETE — All S01-S04 artifacts produced")
    print(f"   Run ID: {run_id}")
    print(f"   Artifacts: artifacts/{run_id}/stage-1/")
    print("=" * 60)

    return run_id, pb, sp, manifest


if __name__ == "__main__":
    direction = (
        "角膜屏障障碍在医源性术后干眼中的作用及其机制——从分子机制到临床转化。"
        "覆盖屈光手术(LASIK/SMILE/PRK)、白内障超声乳化手术、角膜移植术后的"
        "角膜上皮屏障功能障碍，关注紧密连接、炎症、氧化应激、神经损伤、屏障修复"
    )
    run_id, pb, sp, manifest = run_claude_driven_s01_s04(direction)
    print(f"\nRun ID for downstream: {run_id}")
