"""
Q02 Evidence-Claim Verifier — 执行脚本。

逐条核查文本中的科学论断是否能回链到 evidence_matrix。
核心 QA skill — 阻断无证据论断的下游传播。
"""

import json
import re
import sys
from pathlib import Path
from typing import Optional


PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


# Keywords indicating a scientific claim (not a structural sentence)
CLAIM_INDICATORS = [
    # Causal
    r'\b(causes?|contributes?\sto|leads?\sto|results?\sin|triggers?|drives?|mediates?|modulates?)\b',
    # Directional
    r'\b(increases?|decreases?|upregulates?|downregulates?|enhances?|suppresses?|inhibits?|activates?|promotes?|reduces?|elevates?)\b',
    # Quantitative
    r'\b\d+%|\bp\s*[<>=]\s*0?\.\d+\b|\bn\s*=\s*\d+\b|fold.change|odds.ratio|hazard.ratio',
    # Comparative
    r'\b(more\s+effective|compared\s+to|in\s+contrast\s+to|consistent\s+with|similar\s+to|greater\s+than)\b',
    # Evidential
    r'\b(studies\s+have\s+shown|it\s+is\s+well\s+established|evidence\s+suggests|data\s+demonstrate|has\s+been\s+reported)\b',
]

NON_CLAIM_SENTENCES = [
    r'^(This\s+review|We|In\s+this\s+section|The\s+following|Here\s+we|This\s+paper)',
    r'^(Figure|Table|Supplementary|As\s+shown)',
    r'^(For\s+example|Firstly|Secondly|Finally|In\s+addition|Moreover|Furthermore)',
]


def run(run_id: str, text_path: Optional[str] = None, registry: ArtifactRegistry = None) -> dict:
    """
    执行证据-论断验证。

    Args:
        run_id: 运行 ID
        text_path: 可选，待审核的文本文件路径（若为 None 则审核 stage-3/manuscript_full.md）
        registry: artifact registry

    返回: QA 结果（符合 qa_report.schema.json 的结构）
    """
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    # --- 1. 加载 evidence_matrix ---
    matrix = registry.get_json(run_id, "stage-2", "evidence_matrix.json")
    if not matrix:
        result = _qa_result("Q02", "fail", [{"severity": "critical",
                                             "message": "Evidence matrix not found — cannot verify claims"}],
                            blocking=True)
        registry.register(run_id, "qa", "qa_evidence_claim.json", result, schema_name="qa_report.schema.json")
        return result

    # --- 2. 加载待审核文本 ---
    if text_path:
        text = Path(text_path).read_text(encoding="utf-8")
    else:
        text = registry.get_text(run_id, "stage-3", "manuscript_full.md")
        if not text:
            result = _qa_result("Q02", "fail", [{"severity": "critical",
                                                 "message": "No manuscript text found to verify"}],
                                blocking=True)
            registry.register(run_id, "qa", "qa_evidence_claim.json", result, schema_name="qa_report.schema.json")
            return result

    # --- 3. 提取科学论断 ---
    claims = _extract_claims(text)

    # --- 4. 逐条验证 ---
    findings = []
    critical_count = 0
    major_count = 0

    for claim in claims:
        match = _match_claim_to_evidence(claim["text"], matrix)
        finding = {
            "severity": match["severity"],
            "message": f"Claim: '{claim['text'][:120]}...' — {match['verdict']}",
            "location": f"paragraph {claim['para']}, sentence {claim['sent']}",
            "suggestion": match.get("suggestion", ""),
        }
        if match["severity"] == "critical":
            critical_count += 1
        elif match["severity"] == "major":
            major_count += 1
        findings.append(finding)

    # --- 5. 判定 ---
    if critical_count > 0:
        status = "fail"
        blocking = True
    elif major_count > 3:
        status = "warn"
        blocking = False
    else:
        status = "pass"
        blocking = False

    result = _qa_result("Q02", status, findings, blocking,
                        summary=f"Verified {len(claims)} claims: {critical_count} critical, {major_count} major, "
                                f"{len(claims) - critical_count - major_count} minor/pass")

    registry.register(run_id, "qa", "qa_evidence_claim.json", result, schema_name="qa_report.schema.json")
    return result


def _extract_claims(text: str) -> list[dict]:
    """从文本中提取科学论断。"""
    # Split into paragraphs
    paragraphs = text.split("\n\n")
    claims = []

    for para_i, para in enumerate(paragraphs):
        # skip markdown headers
        if para.strip().startswith("#"):
            continue
        sentences = re.split(r'(?<=[.!?])\s+', para)
        for sent_i, sent in enumerate(sentences):
            sent = sent.strip()
            if len(sent) < 20:
                continue
            # skip non-claim sentences
            if any(re.search(p, sent, re.IGNORECASE) for p in NON_CLAIM_SENTENCES):
                continue
            # check if contains claim indicators
            if any(re.search(p, sent, re.IGNORECASE) for p in CLAIM_INDICATORS):
                claims.append({"text": sent, "para": para_i + 1, "sent": sent_i + 1})

    return claims


def _match_claim_to_evidence(claim: str, matrix: list[dict]) -> dict:
    """将一条论断与 evidence matrix 匹配。"""
    # Extract key entities from claim
    entities = _extract_entities(claim)
    claim_lower = claim.lower()

    best_match = None
    best_score = 0

    for row in matrix:
        score = 0
        # Match on key_findings
        for f in row.get("key_findings", []):
            f_lower = str(f).lower()
            for entity in entities:
                if entity in f_lower:
                    score += 2
            # partial text overlap
            words = set(claim_lower.split()) & set(f_lower.split())
            score += len(words) * 0.1

        # Match on intervention/population
        if any(entity in row.get("intervention_exposure", "").lower() for entity in entities):
            score += 1
        if any(entity in row.get("population_model", "").lower() for entity in entities):
            score += 1

        if score > best_score:
            best_score = score
            best_match = row

    if best_score >= 3:
        return {"verdict": "exact_match", "severity": "info", "matched_source": best_match.get("source_id", "unknown")}
    elif best_score >= 1.5:
        return {"verdict": "partial_match", "severity": "minor",
                "matched_source": best_match.get("source_id", "unknown") if best_match else "none",
                "suggestion": "Consider strengthening evidence citation or qualifying the claim"}
    elif best_score > 0:
        return {"verdict": "weak_match — possible hallucination", "severity": "major",
                "matched_source": best_match.get("source_id", "unknown") if best_match else "none",
                "suggestion": "Add explicit citation anchor or rephrase to match available evidence"}
    else:
        return {"verdict": "no_match — potential hallucination", "severity": "critical",
                "matched_source": "none",
                "suggestion": "This claim has no detectable evidence support. Remove or provide citation."}


def _extract_entities(text: str) -> list[str]:
    """从文本中提取关键实体词。"""
    # Extract potential gene names, protein names, disease terms, etc.
    # Simplified: extract quoted terms, capitalized abbreviations, key biological terms
    entities = []

    # Quoted phrases
    entities.extend(re.findall(r'"([^"]+)"', text))

    # Capitalized abbreviations (2+ uppercase letters)
    entities.extend(re.findall(r'\b[A-Z]{2,}(?:\d+)?\b', text))

    # Known biological suffix terms
    bio_terms = re.findall(r'\b(\w+(?:ase|kinase|factor|receptor|channel|transporter|ligand|cytokine|chemokine))\b', text)
    entities.extend(bio_terms)

    # Lowercase all for matching
    return [e.lower().strip() for e in entities if len(e) > 2]


def _qa_result(qa_id: str, status: str, findings: list, blocking: bool,
               summary: str = "", artifacts: list = None) -> dict:
    from datetime import datetime, timezone
    return {
        "qa_id": qa_id,
        "status": status,
        "checked_artifacts": artifacts or ["evidence_matrix.json", "manuscript_full.md"],
        "findings": findings,
        "blocking": blocking,
        "summary": summary,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Q02 Evidence-Claim Verifier")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--text", default=None, help="Path to text file to verify")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = run(args.run_id, args.text)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
