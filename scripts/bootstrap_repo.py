import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "configs" / "skills_manifest.json"
TEMPLATE_PATH = ROOT / "templates" / "SKILL.md.template"
SKILLS_ROOT = ROOT / ".agents" / "skills"


def bulletize(items):
    return "\n".join([f"- {x}" for x in items]) if items else "- None"


def ensure_dir(path: Path):
    path.mkdir(parents=True, exist_ok=True)


def write_if_absent(path: Path, content: str):
    if not path.exists():
        path.write_text(content, encoding="utf-8")


def build_skill_md(template: str, item: dict) -> str:
    mapping = {
        "id": item["id"],
        "slug": item["slug"],
        "name": item["name"],
        "stage": item["stage"],
        "purpose": item["purpose"],
        "trigger_when": item["trigger_when"],
        "trigger_not_when": item["trigger_not_when"],
        "human_gate": item.get("human_gate", "NONE"),
        "inputs_bullets": bulletize(item.get("inputs", [])),
        "outputs_bullets": bulletize(item.get("outputs", [])),
        "qa_hooks_bullets": bulletize(item.get("qa_hooks", [])),
    }
    out = template
    for k, v in mapping.items():
        out = out.replace("{{" + k + "}}", v)
    return out


def build_openai_yaml(item: dict) -> str:
    allow_implicit = "true" if item["id"].startswith("Q") else "false"
    return f"""interface:
  display_name: "{item['id']} {item['name']}"
  short_description: "{item['purpose']}"
  brand_color: "#3B82F6"

policy:
  allow_implicit_invocation: {allow_implicit}
"""


def main():
    ensure_dir(SKILLS_ROOT)
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    for item in manifest:
        dirname = f"{item['id']}-{item['slug']}"
        skill_dir = SKILLS_ROOT / dirname
        ensure_dir(skill_dir)
        ensure_dir(skill_dir / "scripts")
        ensure_dir(skill_dir / "references")
        ensure_dir(skill_dir / "assets")
        ensure_dir(skill_dir / "examples")
        ensure_dir(skill_dir / "agents")

        skill_md = build_skill_md(template, item)
        write_if_absent(skill_dir / "SKILL.md", skill_md)
        write_if_absent(skill_dir / "agents" / "openai.yaml", build_openai_yaml(item))
        write_if_absent(skill_dir / "scripts" / ".gitkeep", "")
        write_if_absent(skill_dir / "references" / ".gitkeep", "")
        write_if_absent(skill_dir / "assets" / ".gitkeep", "")
        write_if_absent(skill_dir / "examples" / ".gitkeep", "")

    print(f"Generated {len(manifest)} skill skeletons under: {SKILLS_ROOT}")


if __name__ == "__main__":
    main()
