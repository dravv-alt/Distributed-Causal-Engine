# Evidence inventory for the DCE build

Baseline code `e3cb6d2`, workflow `f4374d9`. This inventory leaves historical manifests and run records intact.

## Reproducing the checks

Run from the repository root after installing the foundation and test dependencies.

- `python scripts/check_project_governance.py` is authoritative for byte-level preservation. Its baseline is 14 failures. It describes a historical checkpoint.
- `python scripts/audit_preservation.py` reports each discrepancy and exits nonzero even for a line-ending match. It tries exact, LF and CRLF bytes in memory and checks same-path added/modified versions reachable in local Git history. It cannot rule out originals in other archives, renames or unpublished working copies.
- `PYTHONPATH=src python -m dce_foundation.benchmark.e036 --manifest` prints the candidate evaluator-only assignment, SHA-256 digest and leakage report. Historical generator code is parsed as data. No training occurs.

## Historical preservation

Eight E003-R001 sample files are missing (Bank 134 and 135, Market cloudbed-1 30 and 68, Market cloudbed-2 2 and 75, Telecom 2 and 52). They are explicitly ignored by .gitignore and have no matching local history. Recover original samples from an independently preserved archive and compare with the existing manifest before use.

The protected bytes of requirements.txt, DCE_Final.ipynb and both distributed-causal-engine-ntbk1-fixed notebooks match after CRLF conversion. This explains reproducible serialization differences without changing any record. README.md and .gitignore have documented edits in a49f596 and 0a871bb respectively, but none of the tested versions reproduce the adoption hashes. Keep both unresolved until archival comparison. Do not refresh hashes.

## Model evidence

- [E036 audit](../experiments/E036_neural_event_extraction/results/E036-R001/independent-audit-addendum-2026-11-09.md) concerns event extraction. The reconstructed train and test bytes match both published CRLF input hashes. Of 150 evaluation texts, 114 recur in training (45 unique strings). Both use the same 12 templates. Ground-truth files and original predictions are unavailable here. Accuracy was not recomputed.
- The diagnostic split groups exact matches, declared phrase families and normalized text clusters transitively before assignment. Normalize case, whitespace, numeric tokens and changing worker, attempt, timestamp and request IDs. Compare unique phrases in sorted order with SequenceMatcher, autojunk disabled and ratio at least 0.92. Reject conflicting labels and fewer than three groups per class. Hash-sort each class with seed dce-family-v1 and reserve at least one family for each holdout. The resulting 224/113/113 rows are a mechanics check only. These known phrases cannot become a fresh blind test by repartitioning. Author new independent families and review semantic near duplicates before any new extraction claim.
- [E016 generator](../experiments/E016_membership_adaptation/scripts/generate_fixtures.py) adds (2.8, 2.2) at the root and (1.2, 0.8) at descendants with noise SD 0.75. This permits a strongest-signal shortcut. Use downstream-dominant controls to test reliance on it. Text overlap in E036 says nothing about E016.
- [E037 run](../experiments/E037_neural_hypothesis_generation/run.md) reports 99.67% neural versus 100% metric argmax, with no abstentions among 300 synthetic test cases. Its [audit amendment](../experiments/E037_neural_hypothesis_generation/results/E037-R001/audit-amendment-2026-11-07.md) invalidates explanation fidelity because IDs encoded the root. Numeric accuracy did not use these IDs. Neither E016 nor E037 has original predictions or a verified portable learned checkpoint in this checkout. Treat scores as reported.
- The original OpenRCA archives needed by four tests are unavailable. They are separate from the proposed ops-lite pilot. No local ops-lite files were found. The metadata endpoint returned proxy HTTP 403. Access, revision and release schema remain unverified.
