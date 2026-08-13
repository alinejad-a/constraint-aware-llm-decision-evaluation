# Public repository validation report

Date: 2026-08-13

## Release decision

PASS. The public repository copy is structurally complete, internally consistent, and clear of the sensitive identifiers and machine-local paths checked by the release audit.

## Verified identities

- Version: `6.0.0-alpha8`
- Executable source-tree SHA-256: `bb4d1d677ab01e7909a09197249d834dafc81db2f1671f41e0efa92528b81641`
- Controlled dataset SHA-256: `beef50a9ba5565c3010b8a3f34403a39e4e6c5bee4406b2a824d179f4e18d8df`
- External canonical dataset SHA-256: `d6aab2c4e92d7727eae1e67a099afec2988120b16e0d60c922985a77ba722629`
- External run-ready dataset SHA-256: `03ee34559495981226c77c24c9a15a4b22672fbfe5e3e469365300d7dc90a4fb`
- Analysis Protocol SHA-256: `de3ffa34226063218e40a73ad0491adb9f77343a49d8892cf59b2c3a27607809`
- External Validation Protocol SHA-256: `68f701c7885e9f481b17b37b980ac02b6823d2979584a57c7b4f78d877a77a82`

## Dataset verification

- Controlled dataset regeneration audit: PASS; reproduced audit is byte-identical.
- External dataset validation: PASS; 80 cases.
- External run-ready regeneration: PASS; reproduced JSONL is byte-identical.
- External human review: 80/80 complete, 80/80 clear, and 80/80 approved.

## Result verification

- Main: seven model files, 18,480 successful rows, no duplicate job keys.
- Repeatability: seven model files, 1,260 successful rows, no duplicate job keys.
- External validation: seven model files, 560 successful rows, no duplicate job keys.
- Validation reports: 21/21 have `overall_pass: true`.
- Every aggregate input hash resolves to the corresponding released JSONL file.

All five aggregate-analysis directories were regenerated from the complete seven-model inputs. Article tables were unchanged after this rebuild. The seven zero-byte CSV files retained in the combined analysis directories represent analyses that are not applicable to that run type; the 70 empty per-model intermediate CSV files from the submitted archive were excluded.

## Workbook and figure verification

- Review workbook: four worksheets; cell values and formulas unchanged after metadata-safe re-export.
- Formula-error scan: zero matches.
- Office absolute-path metadata: absent.
- VBA content: absent.
- PDF figure: one valid, unencrypted page; no author metadata, JavaScript, or embedded form.
- PDF, SVG, and PNG figure variants are non-empty.

## Security and authorship-marker scan

No matches were found for:

- machine-local home-directory and project paths;
- OpenAI organization, project, request, or response identifiers;
- API-key, GitHub-token, AWS-key, private-key, or Bearer-token signatures;
- explicit assistant-artifact, generated-text, or internal citation markers.

References to OpenAI and LLMs remain where scientifically required by the study design and provider description.

## Frozen unit-test evidence

`TEST_REPORT_ALPHA8.txt` records 50/50 passing tests in the frozen study environment. A fresh full-suite run was attempted in the release-audit runtime but stopped during import because that runtime did not contain the declared `jsonschema` package. This is an environment limitation rather than a test assertion failure. Installing `requirements.txt` supplies the missing dependency.

## Packaging

- `.git` metadata, SQLite databases, WAL/SHM files, caches, and temporary files are excluded.
- No released file exceeds 100 MB.
- `PUBLIC_ARTIFACT_MANIFEST.json` records the byte size and SHA-256 of every released file except itself.
- `PUBLIC_SANITIZATION_REPORT.json` records the public-release transformations and original/private-to-public hash mappings.
