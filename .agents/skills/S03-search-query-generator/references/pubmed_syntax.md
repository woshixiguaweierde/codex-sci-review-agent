# PubMed Search Query Construction Reference

## MeSH Terms
- MeSH (Medical Subject Headings) is the NLM controlled vocabulary thesaurus
- Use the MeSH Browser: https://meshb.nlm.nih.gov/
- `[Mesh]` — explodes to include all narrower terms
- `[MAJR]` — MeSH Major Topic (restricts to articles where this is a main focus)
- `[MeSH:noexp]` — does NOT explode (only exact term)

## Free-Text Fields
- `[TIAB]` — Title + Abstract (most commonly used)
- `[TW]` — Text Word (broader, includes title, abstract, MeSH terms, substance names, etc.)
- `[TI]` — Title only (high precision, low recall)
- `[AU]` — Author

## Boolean Operators (MUST be uppercase)
- AND — intersection
- OR — union
- NOT — exclusion (use sparingly; may exclude relevant articles that mention the term in passing)

## Proximity
- PubMed does NOT support NEAR/n proximity searching
- Use AND within the same field restriction for approximate proximity

## Filters (use the Filter sidebar or equivalent query terms)
- Publication date: `("2019"[Date - Publication] : "3000"[Date - Publication])`
- Language: `(english[Language])`
- Article type: `(review[Publication Type])` or `(journal article[Publication Type])`
- Species: `(humans[MeSH])` or `(animals[MeSH] NOT humans[MeSH])`

## PubMed Query Optimization
- Check `Search Details` to see how PubMed translated your query
- If results < 50: broaden by removing the least specific concept block or adding synonyms
- If results > 5000: narrow by restricting key concepts to [MAJR] or [TI] fields
- Use `NOT` cautiously — a single relevant article accidentally excluded is worse than 10 irrelevant articles included

## References
- PubMed Help: https://pubmed.ncbi.nlm.nih.gov/help/
- MeSH Browser: https://meshb.nlm.nih.gov/
- NCBI Entrez Programming Utilities: https://www.ncbi.nlm.nih.gov/books/NBK25501/
