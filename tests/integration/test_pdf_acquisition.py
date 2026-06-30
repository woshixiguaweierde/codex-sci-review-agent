#!/usr/bin/env python3
"""
PDF Acquisition Layer — 集成测试。

测试 4 条渠道：（1）Unpaywall 查询 （2）PMC 下载 （3）统一下载器 （4）批量处理
"""

import json, sys, tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))


def test_unpaywall_query():
    """测试 Unpaywall OA 查询能力。"""
    from data.unpaywall_client import UnpaywallClient
    client = UnpaywallClient()
    # 使用已知的 OA DOI
    doi = "10.1371/journal.pbio.0030042"  # PLoS Biology — known OA
    info = client.get_oa_info(doi)
    assert info is not None, "Should get a response"
    assert "is_oa" in info, f"Response should have is_oa field: {list(info.keys())}"
    print(f"  ✓ Unpaywall: DOI {doi} — is_oa={info.get('is_oa')}, oa_status={info.get('oa_status')}")

    # Test batch
    dois = ["10.1371/journal.pbio.0030042", "10.1038/nature12373", "10.1126/science.1058040"]
    batch = client.batch_check(dois)
    oa_count = sum(1 for v in batch.values() if v and v.get("is_oa"))
    print(f"  ✓ Batch: {len(batch)} DOIs checked, {oa_count} OA found")


def test_pmc_lookup():
    """测试 PMC 查找能力。"""
    from data.pmc_client import PMCClient
    client = PMCClient()
    stats = client.stats()
    assert "cached_pdfs" in stats
    print(f"  ✓ PMC: cache stats = {json.dumps(stats)}")

    # Test PMID→PMCID conversion with a known PMC article
    pmid = "16381832"  # Known PMC OA article
    pmcid = client._pmid_to_pmcid(pmid)
    print(f"  ✓ PMID {pmid} → PMCID: {pmcid}")


def test_pdf_downloader():
    """测试统一 PDF 下载器（不实际下载——只测试结构）。"""
    from data.pdf_downloader import PDFDownloader, DownloadConfig
    config = DownloadConfig(max_concurrent=2)
    downloader = PDFDownloader(config)
    assert downloader.unpaywall is not None
    assert downloader.pmc is not None
    print(f"  ✓ PDFDownloader initialized with {len(config.channel_priority)} channels")
    print(f"  ✓ Channels: {config.channel_priority}")

    # Test DOI normalization
    norm = downloader._normalize_doi("https://doi.org/10.1234/test.001")
    assert norm == "10.1234/test.001"
    print(f"  ✓ DOI normalization: OK")


def test_pdf_acquisition_skill():
    """测试 S04.5 PDF 采集 skill 独立执行。"""
    from orchestrator.artifact_registry.registry import ArtifactRegistry
    import tempfile, csv, io

    tmp = Path(tempfile.mkdtemp(prefix="test_pdf_"))
    registry = ArtifactRegistry(tmp, PROJECT_ROOT / "schemas")
    run_id = "TEST-PDF-001"

    # Setup mock data
    for s in ["stage-1", "stage-2"]:
        (tmp / f"run-{run_id}" / s).mkdir(parents=True, exist_ok=True)

    # Create mock master_records.csv with known OA and closed DOIs
    mock_csv = io.StringIO()
    writer = csv.DictWriter(mock_csv, fieldnames=["source_id", "doi", "title", "authors", "year", "journal"])
    writer.writeheader()
    writer.writerow({"source_id": "doi:10.1371/journal.pbio.0030042", "doi": "10.1371/journal.pbio.0030042", "title": "OA Test", "authors": "Test", "year": "2005", "journal": "PLoS Biology"})
    writer.writerow({"source_id": "doi:10.5555/nonexistent.test.99999", "doi": "10.5555/nonexistent.test.99999", "title": "Closed Test", "authors": "Test", "year": "2025", "journal": "Fake Journal"})
    csv_content = mock_csv.getvalue()

    # Write mock records
    master_dir = tmp / f"run-{run_id}" / "stage-1"
    master_dir.mkdir(parents=True, exist_ok=True)
    (master_dir / "master_records.csv").write_text(csv_content, encoding="utf-8")

    # Run the skill (won't actually download — Unpaywall call + PMC lookup)
    sys.path.insert(0, str(PROJECT_ROOT / ".agents/skills/S04-retrieval-runner/scripts"))
    from pdf_acquisition import run as pdf_skill_run

    from unittest.mock import patch
    # Mock the actual download to avoid network during test
    with patch("data.unpaywall_client.UnpaywallClient.get_oa_info") as mock_uw, \
         patch("data.pmc_client.PMCClient.download_by_doi") as mock_pmc:

        mock_uw.return_value = {"is_oa": True, "oa_status": "gold", "best_oa_location": None, "oa_locations": []}
        mock_pmc.return_value = None  # No PMC access for test

        result = pdf_skill_run(run_id, registry)

    assert result is not None
    assert "total_attempted" in result
    print(f"  ✓ PDF skill: {result['total_attempted']} DOIs attempted, {result.get('downloaded', 0)} downloaded")
    print(f"  ✓ Status: {result['status']}")

    import shutil
    shutil.rmtree(tmp)


if __name__ == "__main__":
    print("=" * 55)
    print("  PDF Acquisition Layer — Integration Tests")
    print("=" * 55)

    passed = 0
    failed = 0

    tests = [
        ("Unpaywall Query", test_unpaywall_query),
        ("PMC Lookup", test_pmc_lookup),
        ("PDF Downloader (unit)", test_pdf_downloader),
        ("S04.5 PDF Acquisition Skill", test_pdf_acquisition_skill),
    ]

    for name, fn in tests:
        try:
            print(f"\n--- {name} ---")
            fn()
            passed += 1
        except Exception as e:
            print(f"  ✗ FAILED: {e}")
            import traceback
            traceback.print_exc()
            failed += 1

    total = passed + failed
    print(f"\n{'=' * 55}")
    print(f"  Results: {passed}/{total} passed")
    print(f"{'=' * 55}")
