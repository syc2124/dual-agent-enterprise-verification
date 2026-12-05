# A0 Poster Production Pack

This directory contains the files needed to prepare the FTEC5660 poster without relying on local, unshared experiment folders.

## 1. Poster requirements

Source: `Poster_Session_Brief.pdf`

- Poster size: A0 portrait
- Required setup time: up to 9:45 AM on 8 December
- Presentation format: 10 minutes per group, demo laptop only, no slides
- Individual members may be selected randomly to answer questions
- Every member should understand the whole project
- Editable template: `A0_Poster_Template.pptx` (36 x 48 inches)

Use the following author order consistently:

> Li Xinrui, Zhang Meiwen

## 2. Recommended title and positioning

Suggested title:

> Human-in-the-Loop Dual-Agent Verification for Enterprise Customer Data Updates

Suggested subtitle:

> Extraction, evidence-linked rule checks, risk-adaptive verification, and simulated write-back

Core positioning:

> The system does not replace the customer manager. It drafts structured field values, detects missing or conflicting evidence, highlights risk, and leaves the final decision and confirmation to the customer manager.

Do not describe the prototype as a production banking system.

## 3. Recommended A0 three-column layout

### Left column: problem and design

1. Problem
   - Enterprise customer updates require repeated field entry across multiple documents.
   - Managers must compare new documents with an existing customer archive.
   - Missing authorization, expired proof, conflicting addresses, and incorrect statistical periods are easy to miss.
2. Objective
   - Reduce repetitive data handling while preserving human accountability.
   - Produce evidence-linked field statuses rather than an unsupported final answer.
3. Scope
   - Four material types: business license, premises proof, change application, authorization letter.
   - Twenty structured customer fields.
   - New-record and information-update scenarios.

### Middle column: architecture and workflow

Use a simple horizontal or vertical flow:

1. Upload customer materials and load the existing archive.
2. Extraction agent returns 20 fields with source document, page, quote, candidates, and confidence.
3. Deterministic rule engine checks missing documents, expired materials, USCC validity, conflicting evidence, missing values or sources, quarterly revenue misuse, archive conflicts, and stale material dates.
4. Risk router decides whether a second verification agent is needed.
5. Verification agent independently reads the original materials and cannot weaken critical rule findings.
6. System merges statuses using: prohibited > needs confirmation > needs evidence > submitable.
7. Customer manager reviews or edits values with a written reason.
8. System checks scope, archive version, and idempotency; then performs simulated write-back and read-back auditing.

Key implementation point:

> Critical deterministic findings override a more optimistic model result.

### Right column: evaluation, findings, and limitations

Recommended results block:

| Frozen test | Success | Status accuracy | Anomaly recall | Avg time | Avg cost |
|---|---:|---:|---:|---:|---:|
| Single model | 40/40 | 100% | 100% | 10.06 s | CNY 0.0216 |
| Fixed dual-agent | 40/40 | 100% | 100% | 31.17 s | CNY 0.0693 |
| Risk-adaptive | 40/40 | 100% | 100% | 16.39 s | CNY 0.0333 |

Additional result:

- Risk-adaptive routing triggered on 30% of the 40 frozen cases.
- False-prohibited fields: 0 in all three modes.
- Fixed dual-agent processing did not improve status accuracy over the single model in this test set.
- Risk-adaptive routing retained the same observed accuracy while reducing runtime and cost relative to always-on dual processing.

Human-versus-model comparison:

| Workflow | Cases / fields | Status accuracy | Field-value accuracy | Avg time |
|---|---:|---:|---:|---:|
| Human baseline | 10 cases x 7 fields | 70.00% | 75.71% | 78.80 s |
| Single model | 10 cases x 7 fields | 100.00% | 97.14% | 10.36 s |
| Fixed dual-agent | 10 cases x 7 fields | 100.00% | 97.14% | 34.29 s |
| Risk-adaptive | 10 cases x 7 fields | 100.00% | 97.14% | 16.02 s |

Both team members are included:

- Li Xinrui completed 5 human cases.
- Zhang Meiwen completed 5 human cases.
- The aggregate human baseline uses all 10 cases.

For the poster, use the aggregate result. Do not single out either reviewer's individual accuracy.

## 4. Main findings to state

Use these five findings:

1. Combining model extraction with deterministic rules produces evidence-linked field statuses.
2. Critical rules remain authoritative even when a model returns a more optimistic result.
3. Fixed dual-agent processing adds runtime without an observed accuracy gain on the frozen test set.
4. Risk routing is a more defensible compromise: single-model processing for low-risk cases and escalation for ambiguity or high-risk fields.
5. Human confirmation remains necessary for authorization, conflict resolution, and final submission.

## 5. Limitations to state explicitly

- The evaluation uses synthetic, text-layer documents.
- OCR for scanned images and image-only PDFs is future work.
- The system does not connect to a real bank core system.
- Write-back is simulated and followed by local read-back verification.
- Human baselines cover 10 cases x 7 fields, not the full 20-field task.
- No real customer-manager field study or production security review has been completed.
- The measured model runtime excludes customer-manager review time.

## 6. Claims to avoid

Do not write:

- "The dual-agent system improved accuracy."
- "The system replaces customer managers."
- "The system has been validated in a real bank."
- "The system supports OCR or handwritten documents."
- "The system reduced real employee workload by X%."

Use instead:

- "The prototype creates structured drafts and highlights risk; final submission remains human-controlled."
- "Risk-adaptive orchestration is more cost-efficient than always-on dual verification in the frozen test."
- "OCR and real core-banking integration are future work."

## 7. Assets included

Use these high-resolution images:

- `assets/01_workbench_overview.png`: customer-manager workbench and ledger
- `assets/02_verification_review.png`: field verification and manual review
- `assets/03_simulated_writeback_audit.png`: simulated write-back and read-back audit
- `assets/04_material_preview.png`: source-material preview
- `assets/05_offline_report.png`: offline report backup

Recommended captions:

- Figure 1: Customer-manager workbench with materials, archive, and readiness checks.
- Figure 2: Evidence-linked field statuses and human review controls.
- Figure 3: Scope, version, idempotency, and read-back verification.

Use at most three screenshots on the poster. Prefer Figures 1-3.

## 8. Supporting source files in the repository

- `README.md`: project scope and run instructions
- `docs/Proposal对齐审计.md`: proposal-to-implementation alignment and claim boundaries
- `docs/人工基线最终对照.md`: combined human and model comparison
- `docs/冻结测试集评估报告.md`: frozen-test evaluation
- `docs/风险路由补充报告.md`: routing rationale and results
- `docs/客户经理全流程演示脚本.md`: complete demo scenarios
- `app/workbench.html`: implementation entry page
- `examples/C-001/test_variants/`: five self-contained demonstration cases

## 9. One-minute explanation

> We built a human-in-the-loop verification prototype for enterprise customer data updates. The system extracts twenty fields from four types of materials, links every value to page-level evidence, and applies deterministic checks for missing documents, expired proof, conflicting values, unauthorized archive changes, and statistical-period misuse. A risk router sends ambiguous or high-risk cases to an independent verification agent. The customer manager then confirms or corrects the results before a simulated write-back and read-back audit. On forty frozen synthetic cases, all three model configurations reached the same observed status accuracy and anomaly recall. Always-on dual verification cost more time without an accuracy gain, while risk-adaptive routing retained the result with lower runtime and cost. The next steps are OCR, a real customer-manager study, and secure core-banking integration.

## 10. Quick question-and-answer notes

### Why use two agents?

The extraction agent creates structured candidates. The verification agent independently rereads the materials and looks for unsupported extraction or evidence mismatch. However, the frozen test did not show an accuracy gain from always-on dual processing, so the final design uses risk-based escalation rather than claiming dual-agent superiority.

### What was the most challenging part?

Making model output auditable and preventing a second model call from weakening deterministic safety rules. The system therefore merges findings by maximum severity and verifies that every model quote exists in the source text.

### How was the design validated?

With 20 development cases, 40 frozen test cases, deterministic scenario assertions, 60 automated tests, a 10-case human quick baseline, and browser-level end-to-end verification.

### What would you improve with more time?

Add OCR and layout parsing, run a larger study with real customer managers, integrate with a sandboxed core-banking API, and add production authentication, encryption, PII masking, and audit controls.

## 11. Final checklist

- [ ] Use A0 portrait and the supplied template.
- [ ] Confirm the author order.
- [ ] Use the frozen-test table and the aggregate 10-case human baseline.
- [ ] State that dual-agent processing did not improve accuracy.
- [ ] State that risk-adaptive routing reduced cost and runtime relative to fixed dual.
- [ ] State that write-back is simulated.
- [ ] State that OCR is not implemented.
- [ ] Include at least one system screenshot and one workflow diagram.
- [ ] Keep body text readable from approximately five feet away.
- [ ] Export both PDF and editable source.
- [ ] Rehearse the one-minute explanation and the four Q&A notes.
