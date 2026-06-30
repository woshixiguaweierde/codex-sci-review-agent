# Ontology directory for term normalization
# Place domain-specific ontology YAML/JSON files here.
# Each file maps variant terms → canonical terms for a specific domain.
#
# Example structure:
# ontology/
#   cardiovascular.yaml    # CVD-specific gene/protein/pathway terms
#   oncology.yaml           # Oncology-specific
#   neuroscience.yaml       # Neuroscience-specific
#   general_biology.yaml    # Cross-domain terms

# Format (yaml):
# canonical_term:
#   variants:
#     - variant1
#     - variant2
#   type: gene|protein|pathway|disease|cell_type|model
#   external_ids:
#     ncbi_gene: "12345"
#     uniprot: "P12345"
