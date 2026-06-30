# {{skill_name}} — QA Rubric

## Primary Checks
{{primary_checks}}

## Severity Classification
| Severity | Criteria | Action |
|----------|----------|--------|
| critical | Violates a non-negotiable rule in AGENTS.md | Block downstream |
| major | Data contract breach or evidence gap | Warn + require fix |
| minor | Style or convention deviation | Log only |
| info | Observation, no violation | Log only |

## Pass/Fail Criteria
- **pass**: No critical or major findings
- **warn**: Major findings present but not blocking
- **fail**: One or more critical findings

## Artifact Traceability
All findings must reference:
- source artifact path
- specific location (line, section, or JSON path)
- rule violated (from AGENTS.md or schema)
