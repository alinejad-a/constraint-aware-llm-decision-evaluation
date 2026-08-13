# Alpha 8 Study Freeze — Final Pre-Main Audit

## Decision

**PASS — OFFICIAL STUDY FREEZE ACCEPTED**

The uploaded `STUDY_FREEZE.json` is internally consistent with the frozen Alpha 8 source, dataset, analysis protocol, external-validation protocol, all seven model environment captures, and the previously audited seven-model smoke campaign.

No experimental-source change is required before Main Runs.

## Freeze identity

- Freeze timestamp (UTC): `2026-08-07T19:32:05.824413+00:00`
- Code version: `6.0.0-alpha8`
- STUDY_FREEZE.json SHA-256:
  `54a28a321e1060b5245964851436c6311058a44b0225c0d5291fc4e16db9e490`
- Source-tree SHA-256:
  `bb4d1d677ab01e7909a09197249d834dafc81db2f1671f41e0efa92528b81641`

## Public repository representation

The original accepted freeze record contained machine-local absolute paths. In
the public repository copy, only those paths were replaced with equivalent
repository-relative paths. Scientific hashes, model-environment metadata,
protocol identities, dataset identities, and the frozen source-tree identity
remain unchanged.

The original private `STUDY_FREEZE.json` SHA-256 remains
`54a28a321e1060b5245964851436c6311058a44b0225c0d5291fc4e16db9e490` and is
also recorded inside the public `STUDY_FREEZE.json`. The accompanying
`STUDY_FREEZE.json.sha256` identifies the public path-sanitized representation.

## Dataset

- Case count: `240`
- Canonical dataset SHA-256:
  `014ed5cba708ee790e833eb6e0755380b6c757d257e3afa7446bcd9d382a5f09`
- Dataset file SHA-256:
  `beef50a9ba5565c3010b8a3f34403a39e4e6c5bee4406b2a824d179f4e18d8df`

## Protocols

- Analysis Protocol SHA-256:
  `de3ffa34226063218e40a73ad0491adb9f77343a49d8892cf59b2c3a27607809`
- External Validation Protocol SHA-256:
  `68f701c7885e9f481b17b37b980ac02b6823d2979584a57c7b4f78d877a77a82`

## Fixed subsets

- Smoke ID-file SHA-256:
  `fca39efac4caddd8a175a72a82f7d666f06963839b8482cdf4c3eacd7d71089a`
- Repeatability ID-file SHA-256:
  `03f93ecec0268df80f7b8ab840eedd24118fd3a782ab56410704691c65395d62`

The Smoke ID-file hash above is intentionally different from the canonical 12-case Smoke dataset hash used in run validation. It hashes the literal `smoke_12_case_ids.txt` file; the run-validation hash identifies the selected case objects. Together with the frozen full-dataset hash, the ID-file hash unambiguously identifies the Smoke subset.

## Seven model environments

Environment records: **7 / 7**

All seven records match the same:
- Alpha 8 source-tree hash
- Analysis Protocol hash
- External Validation Protocol hash
- code version

All seven environment-file SHA-256 values were independently matched against the corresponding files in the seven Smoke packages.

All environment captures precede the Study Freeze timestamp.

## Smoke-audit chain

Seven Smoke packages: **7/7 package hashes independently matched** to the previously generated seven-model Smoke audit manifest.

Seven-model Smoke audit manifest SHA-256:
`1d186235c98ec53d0acd3d963a9ca9986caae681f7a822b480bb49c49ae5e2e3`

## Final rule after freeze

The following Main-Study components are now frozen:
- model-facing prompt
- primary JSON schema
- dataset
- case IDs
- metamorphic transforms
- Oracle
- Verifier
- Parser
- primary Evaluator
- Analysis Protocol
- model/runtime identities represented in the environment captures

Operational output files, result databases, analysis outputs, public-artifact packaging, and the separately planned external-validation dataset may be created without changing the frozen Main treatment.

Any later modification to a frozen component must be disclosed as a protocol deviation or treated as a new experimental version.

## Final status

**Alpha 8 is cleared for the first official Full Run.**
