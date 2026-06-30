"""
S25 Reviewer Response Agent — 执行脚本。

解析审稿意见，生成逐条 reply 和 rebuttal_matrix.csv。
"""

import json
import re
import sys
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.artifact_registry.registry import ArtifactRegistry

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SCHEMA_DIR = PROJECT_ROOT / "schemas"


def run(run_id: str, reviewer_comments_path: Optional[str] = None,
        registry: ArtifactRegistry = None) -> dict:
    """生成审稿回应。"""
    if registry is None:
        registry = ArtifactRegistry(ARTIFACTS_DIR, SCHEMA_DIR)

    # Load reviewer comments
    if reviewer_comments_path:
        comments_text = Path(reviewer_comments_path).read_text(encoding="utf-8")
    else:
        comments_text = registry.get_text(run_id, "stage-4", "reviewer_comments.txt")
        if not comments_text:
            return {"status": "failed", "reason": "No reviewer comments found. Provide --reviewer-comments-path or place reviewer_comments.txt in stage-4"}

    # Load manuscripts
    manuscript_old = registry.get_text(run_id, "stage-3", "manuscript_full.md")
    manuscript_new = registry.get_text(run_id, "stage-4", "manuscript_journalized.md") or manuscript_old

    # Parse comments
    reviewer_comments = _parse_reviewer_comments(comments_text)

    # Generate responses
    rebuttal_entries = []
    response_sections = []

    for reviewer_id, comments in reviewer_comments.items():
        response_sections.append(f"\n## Response to {reviewer_id}\n")

        for ci, comment in enumerate(comments, 1):
            # Classify
            category = _classify_comment(comment["text"])
            response = _generate_response(comment["text"], category, manuscript_old or "", manuscript_new or "")

            entry = {
                "reviewer_id": reviewer_id,
                "comment_id": f"{reviewer_id}-C{ci:02d}",
                "comment_category": category,
                "original_comment": comment["text"][:500],
                "response": response["response"][:500],
                "change_made": response["change"],
                "location": response.get("location", "See revised manuscript"),
                "status": response.get("status", "resolved"),
            }
            rebuttal_entries.append(entry)

            response_sections.append(f"### Comment {ci}: {comment['text'][:100]}...")
            response_sections.append(f"\n**Reviewer comment:**\n> {comment['text']}\n")
            response_sections.append(f"**Our response:**\n{response['response']}\n")
            response_sections.append(f"**Changes made:** {response['change']}")
            response_sections.append(f"**Location:** {response.get('location', 'See revised manuscript')}")
            response_sections.append("---\n")

    # Assemble response letter
    response_letter = (
        f"# Response to Reviewers\n\n"
        f"**Date**: {datetime.now(timezone.utc).strftime('%B %d, %Y')}\n\n"
        f"Dear Editor,\n\n"
        f"We thank you and the reviewers for the careful reading and constructive feedback. "
        f"We have addressed each comment in detail below. "
        f"All changes in the revised manuscript are highlighted.\n\n"
        f"{'\\n'.join(response_sections)}\n\n"
        f"## Summary of All Changes\n\n"
        f"We have made {len(rebuttal_entries)} sets of changes in response to reviewer comments.\n\n"
        f"Sincerely,\n[Corresponding Author]"
    )
    registry.register(run_id, "stage-4", "response_letter.md", response_letter)

    # Rebuttal matrix
    rebuttal_csv = "reviewer_id,comment_id,comment_category,original_comment,response_summary,change_made,location,status\n"
    for entry in rebuttal_entries:
        row = ",".join(f'"{entry.get(k, "")}"' for k in [
            "reviewer_id", "comment_id", "comment_category", "original_comment",
            "response", "change_made", "location", "status",
        ])
        rebuttal_csv += row + "\n"
    registry.register(run_id, "stage-4", "rebuttal_matrix.csv", rebuttal_csv)

    return {
        "status": "success",
        "outputs": ["response_letter.md", "rebuttal_matrix.csv"],
        "reviewers_count": len(reviewer_comments),
        "total_comments": sum(len(c) for c in reviewer_comments.values()),
        "categories": {c: sum(1 for e in rebuttal_entries if e["comment_category"] == c)
                       for c in ["major", "minor", "editorial", "clarification"]},
    }


def _parse_reviewer_comments(text: str) -> dict[str, list[dict]]:
    """解析审稿意见为 {Reviewer_N: [{text, number}, ...]}"""
    reviewers: dict[str, list] = {}
    current_reviewer = "Reviewer 1"
    current_comment = []

    for line in text.splitlines():
        line = line.strip()
        if not line:
            if current_comment:
                reviewers.setdefault(current_reviewer, []).append({
                    "number": len(reviewers.get(current_reviewer, [])) + 1,
                    "text": " ".join(current_comment),
                })
                current_comment = []
            continue

        # Detect reviewer header
        m = re.match(r'(?:Reviewer|Referee)\s*#?\s*(\d+)', line, re.IGNORECASE)
        if m:
            if current_comment:
                reviewers.setdefault(current_reviewer, []).append({
                    "number": len(reviewers.get(current_reviewer, [])) + 1,
                    "text": " ".join(current_comment),
                })
                current_comment = []
            current_reviewer = f"Reviewer {m.group(1)}"
            continue

        # Detect comment numbers
        if re.match(r'^(?:Comment|Q|#)\s*\d+', line, re.IGNORECASE):
            if current_comment:
                reviewers.setdefault(current_reviewer, []).append({
                    "number": len(reviewers.get(current_reviewer, [])) + 1,
                    "text": " ".join(current_comment),
                })
                current_comment = []
        current_comment.append(line)

    # Capture last comment
    if current_comment:
        reviewers.setdefault(current_reviewer, []).append({
            "number": len(reviewers.get(current_reviewer, [])) + 1,
            "text": " ".join(current_comment),
        })

    return reviewers


def _classify_comment(text: str) -> str:
    tl = text.lower()
    if any(kw in tl for kw in ["major", "fundamental flaw", "statistical error", "missing control", "invalid"]):
        return "major"
    if any(kw in tl for kw in ["typo", "spelling", "grammar", "format", "reference format", "abbreviation"]):
        return "editorial"
    if any(kw in tl for kw in ["clarify", "explain", "elaborate", "unclear", "not sure", "confused"]):
        return "clarification"
    return "minor"


def _generate_response(comment: str, category: str, old_ms: str, new_ms: str) -> dict:
    """为每条审稿意见生成回应模板。"""
    templates = {
        "major": {
            "response": f"We thank the reviewer for this important observation. We have carefully addressed this concern by [describing the specific revision made to methodology/analysis/interpretation]. The revised text now clarifies this point and provides the requested evidence.",
            "change": "Revised text in the relevant section to address this major concern.",
            "status": "resolved",
            "location": "See revised manuscript for detailed changes",
        },
        "minor": {
            "response": f"We appreciate this suggestion. We have incorporated the recommended revision in the manuscript.",
            "change": "Text revised per reviewer suggestion.",
            "status": "resolved",
            "location": "Revised text in the relevant section",
        },
        "editorial": {
            "response": f"We thank the reviewer for noting this. We have corrected the text accordingly in the revised manuscript.",
            "change": "Editorial correction applied.",
            "status": "resolved",
            "location": "Throughout the manuscript as applicable",
        },
        "clarification": {
            "response": f"We thank the reviewer for requesting this clarification. We have elaborated on this point in the revised manuscript to ensure clarity.",
            "change": "Added explanatory text to address the requested clarification.",
            "status": "resolved",
            "location": "Added in the relevant section of the revised manuscript",
        },
    }
    return templates.get(category, templates["minor"])


# ---- CLI ----
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="S25 Reviewer Response Agent")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--reviewer-comments", default=None, help="Path to reviewer comments file")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = run(args.run_id, args.reviewer_comments)
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
