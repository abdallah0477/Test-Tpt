- source_spec: `_bmad-output/implementation-artifacts/spec-6-7-plan-a-test-across-several-pages.md`
  summary: Generate, validate and live-verify code from a multi-page plan (now Story 6.8).
  evidence: Split at the tester's choice; the full 6.7 spec exceeded the size guideline.
- source_spec: none
  summary: In Epic 10, fix the `gen:types` script in `frontend/package.json` so it stops adding `frontend: file:../..` to `tools/typegen`.
  evidence: `npm --prefix tools/typegen install` on Windows is the likely cause (not confirmed); the stray entry was committed once and removed. The tester chose to wait until the project is finished. Until then, check those two files before each commit.
