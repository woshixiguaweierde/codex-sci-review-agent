# Study Card Example

```json
{
  "source_id": "doi:10.1038/nrcardio.2024.001",
  "citation_key": "Smith_2024",
  "study_type": "in_vivo",
  "population_model": "ApoE-/- mouse model (8-week-old males, western diet 12 weeks)",
  "model_system": "ApoE-/- mice + primary mouse VSMCs",
  "intervention_exposure": "lncRNA-MALAT1 (GapmeR-mediated knockdown, 10 mg/kg, biweekly i.p.)",
  "comparator": "Scramble GapmeR control",
  "primary_outcomes": [
    "Aortic plaque area (Oil Red O staining, en face)",
    "VSMC contractile marker expression (ACTA2, MYH11, CNN1 by qPCR and WB)",
    "VSMC synthetic marker expression (KLF4, VIM)",
    "Macrophage content (CD68 IHC)"
  ],
  "key_findings": [
    {
      "finding": "MALAT1 knockdown reduced aortic plaque area by 35% compared to scramble control (p<0.01, n=8/group)",
      "support": "Fig 2C — Oil Red O en face quantification"
    },
    {
      "finding": "MALAT1 knockdown increased contractile markers (ACTA2 +2.3-fold, MYH11 +1.8-fold, p<0.05) and decreased synthetic markers (KLF4 -60%, p<0.01)",
      "support": "Fig 3A-D — qPCR and Western blot quantification"
    },
    {
      "finding": "MALAT1 acts as a ceRNA for miR-145, as confirmed by dual luciferase reporter assay and AGO2-RIP",
      "support": "Fig 4E-G — Luciferase assay and RIP-qPCR"
    }
  ],
  "mechanistic_insights": [
    "MALAT1 → sponges miR-145 → derepresses SRF/myocardin → restores contractile phenotype",
    "MALAT1 also interacts with SUZ12 (PRC2 component) — may have scaffold function independent of ceRNA activity"
  ],
  "limitations": [
    "Single timepoint assessment (20 weeks); dynamic changes during atherosclerosis progression not captured",
    "Male mice only — sex differences in ncRNA biology not assessed",
    "GapmeR delivery: ~40% knockdown efficiency in VSMC; incomplete target suppression",
    "ApoE-/- model lacks human-relevant lipid profile and plaque complications"
  ],
  "limitations_sources": [
    "Small sample (n=8/group) — power to detect small effect sizes is limited",
    "Single cell line for in vitro validation — donor variability not assessed"
  ],
  "relevance_score": 5,
  "review_relevance": 5,
  "review_relevance_note": "Directly addresses central review question — lncRNA mechanism in VSMC switching with atherosclerosis endpoint. High-quality in vivo data with mechanistic validation.",
  "fulltext_verified": true,
  "doi": "10.1038/nrcardio.2024.001",
  "pmid": "38000001",
  "year": 2024,
  "journal": "Nature Reviews Cardiology",
  "authors": "Smith JA, Jones MB, Williams RC, et al.",
  "title": "MALAT1 regulates vascular smooth muscle cell phenotype via miR-145 ceRNA network and modulates atherosclerosis progression in vivo"
}
```
