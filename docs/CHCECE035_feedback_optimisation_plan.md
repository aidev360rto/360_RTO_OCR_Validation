# Validation360 – Optimisation Plan from CHCECE035 Client Difference Report

Source: *CHCECE035_ATV_AI_Tool_Difference_Report_23-10-2026.docx* (Bernard Roxas, Compliance Services Manager, 30/10/2026).
Constraint: production system, so we want the smallest changes that work. Anything that needs a major change is flagged **⚠ MAJOR**.

---

## 1. What the client is actually saying

The client compared our AI report (A) with a panel-revised validation (B) of the same Assessor Workbook and Assessment Matrix. Their points:

1. **Ratings were wrong in both directions.**
   - Under-rated (PC 2.1, 2.6) because evidence was "not retrieved".
   - Over-rated (PC 1.2, 4.2, 4.3, 5.2, 5.7, 5.8, PE, KE 9) because written answers were accepted for practical PCs, multi-part requirements weren't split up, and benchmarks weren't checked for accuracy.
2. **A correct rating with a wrong reason still fails audit.** About eight PCs had "not retrieved" rationales, and one cited "Observation 7", which doesn't exist.
3. **The report contradicts itself.** Rings and totals don't reconcile, summary and detail ratings differ (PC 6.5, AC 3, KE 8), panels contain text from another unit, internal IDs and search strings leaked into the output, and words are truncated.
4. **Missing checks that a human validator always does:** instruction ↔ answer guide ↔ checklist consistency, Matrix verification, language screening, and a whole-of-tool review against the Principles of Assessment and Rules of Evidence with an overall outcome.

Their acceptance test is concrete: re-run CHCECE035 and meet the Section 5 regression table.

---

## 2. How the pipeline works today (relevant to the feedback)

```
extract_uoc → create_vector_store (OpenAI file_search, 2560-token chunks)
           → summary_agent (text of FIRST uploaded file only)
           → EAPC | FS | PE | KE | AC agents (one LLM call each, all items at once, file_search)
           → cv_agent (gpt-4.1 writes summary findings; totals recomputed in code)
           → mapping_agent → rectification_plan_agent
```

Root causes found in the code:

| Client symptom | Cause in code |
|---|---|
| "Not retrieved" / "could not be verified" (RC1) | Each agent validates **every** PC in **one** `file_search` call ([EAPC_Agent.py:151](../Agent/EAPC_Agent.py)). Retrieval returns a limited set of chunks per call, so many PCs get thin or no evidence. |
| Workbook tasks missing from the agents' map; Matrix trusted (RC1/RC4) | [summary_report_agent.py:20](../Agent/summary_report_agent.py) uses only `file_paths[0]`. If the Matrix was uploaded first, the task list given to every agent came from the Matrix, not the Workbook. |
| Written evidence accepted for practical PCs (RC2) | The EAPC "Evidence Hierarchy" ([prompt.py:176-186](../scr/prompts/prompt.py)) treats *Simulated Workplace Assessment Instructions* as top-level practical evidence. Nothing reads the workbook's "will / will not require observation" labels. |
| Multi-part PCs/PE not split (RC6) | The KE prompt has plural / multiple-noun rules ([prompt.py:847-849](../scr/prompts/prompt.py)), but the EAPC and PE prompts don't. |
| Search strings and file IDs in the report (RC10) | Prompts **tell** the model to record "search queries and file identifiers" ([prompt.py:663, 712, 762, 871, 988, 1001](../scr/prompts/prompt.py)), and these are rendered verbatim. No sanitiser exists. |
| FS panels contain "policy extract" text from another tool (RC10) | **Hard-coded fallback strings** in [assessment.html:2280-2283](../Templeats/assessment.html). The FS schema ([fs_state.py](../utils/schema/fs_state.py)) has no `marking_guide` / `assessment_instrument` fields, so this fallback text appears in **every** report for every unit. |
| Totals 122 / 192 / 1 / 1 and rings that don't match (RC10) | [CV_Agent.py:48-103](../Agent/CV_Agent.py) counts one status per *artefact block* (3 per PC plus every sub-node), not one per item. The ring JS [assessment.html:3272](../Templeats/assessment.html) walks the whole JSON tree and counts every status it finds. |
| Summary ≠ detail (PC 6.5, AC 3, KE 8) | Summary `findings` statuses are **LLM-written** by the CV agent (gpt-4.1). Detail cards compute min-of-three ([assessment.html:1908](../Templeats/assessment.html)). Nothing enforces that a group row takes the lowest rating of its children. |
| Summary shows "Not applicable" where the detail rating is Fully (AC 3) | [assessment.html:4373](../Templeats/assessment.html): `statusConfig[severityKey] \|\| statusConfig.not_applicable` displays any missing or unknown summary rating as N/A. [commentary_validator.py:17](../utils/commentary_validator.py) also turns an **empty** status into "Not Applicable", which inflates the N/A total. |
| Missing ratings shown as Fully | [assessment.html:1932-1934](../Templeats/assessment.html) treats a missing column status as "Fully Mapped", so incomplete agent output looks compliant. |
| Validator name/date "--" | Web export prints "--" when no validator info has been saved ([assessment.html:4557, 4564](../Templeats/assessment.html)). The **emailed PDF always shows "--"**: [app.py:775](../app.py) calls `generate_full_pdf(...)` without `document_meta`, and it runs before anyone can enter validator details. |
| Document/s Validated lists one file | The upload stores only the first trainer-guide file name ([app.py:3290](../app.py), also :3609). The full list is kept, joined with ";", in `storage_path`. |
| PE not in unit order | [persistence.py:449](../utils/persistence.py) orders PE rows by `created_at, id`. Rows from one batch share a timestamp, so the order comes from a **random UUID**. AC `order_by(created_at, number)` also sorts "10" before "2". |
| "Recommendation: tain…" (48×) | **Found.** [text_cleaner.py:22](../utils/text_cleaner.py) `re.sub(r"^MAIN\s*:?\s*", "", text, flags=re.IGNORECASE)` removes the start of any text beginning "Main…". So "**Main**tain the checklist" becomes "tain the checklist" (reproduced). The client's "Retain" is really "Maintain". This runs on every read, and stored data is intact, so fixing it repairs existing reports too. |

---

## 3. Plan: three phases, ordered by risk

### Phase 1: Report integrity and hygiene (low risk, no change to how agents rate)

These are deterministic code fixes. Do them first: they close most of RC10 and backlog items 3 and 12.

| # | Change | Where | Size |
|---|---|---|---|
| 1.1 | Remove the hard-coded FS fallback text; show "—" or hide the column when empty | `assessment.html:2280, 2283` (plus the same in the PDF template if present) | Trivial |
| 1.2 | Count **one verdict per item** (lowest of instructions/guide/instrument, and lowest of children for group rows) for totals and rings | `CV_Agent.compute_traffic_light_totals`; `assessment.html countStatuses()` | Small |
| 1.3 | After the CV agent runs, **overwrite** each summary finding's status with the deterministic item verdict (same helper as 1.2). Group row = lowest sub-item (fixes KE 8). AC "Not applicable" uses the same source in summary and detail (fixes AC 3). | `CV_Agent.py` post-processing (next to the existing totals override at L209) | Small–Medium |
| 1.4 | Pre-export consistency check: if any summary and detail status differ, log it and show a warning banner (client asked for "export fails"; we propose warn first, then block once stable) | `CV_Agent.py` / export route | Small |
| 1.5 | Stop asking for "search queries / file identifiers" in prompts; ask for "document name, section, Task #/Activity ID" instead | `prompt.py` L663, 712, 762, 833, 839, 871, 876, 988, 1001 | Trivial |
| 1.6 | Sanitiser: strip `file-[A-Za-z0-9]{10,}`, `【…】` citation markers and `Searches: "…"` text. Apply it to `mapped_tasks`, `tasks`, `tools` and `source_references` too, which the cleaner skips today. | `utils/text_cleaner.py` + `commentary_validator.reconcile_section_item` (already runs on every read) | Small |
| 1.0 | **Fix the "tain…" truncation:** require the colon, i.e. `r"^MAIN\s*:\s*"` | `utils/text_cleaner.py:22` | Trivial, one line |
| 1.0b | Summary fallback: an unknown rating must not display as N/A; an empty status must not become "Not Applicable"; a missing column status must not default to "Fully Mapped" | `assessment.html:4373, 1932-1934`; `commentary_validator.py:17` | Small |
| 1.7 | Summary agent reads **all** uploaded files, not just the first | `summary_report_agent.py:20` | Trivial |
| 1.8 | "Document/s Validated" lists every uploaded file name, built from the ";"-joined `storage_path` | `app.py:3290, 3609` | Small |
| 1.9 | Keep PE/AC/FS in unit order: sort by the parsed item number when reading (no migration), or add a `sort_order` column | `persistence.py:428, 449, 486` | Small (sort on read) |
| 1.10 | Pass `document_meta` (validator info, unit title, document names) to the emailed PDF; prompt for validator details before web export instead of printing "--" | `app.py:775`; `assessment.html` export flow | Small |
| 1.11 | Add an `@media print` rule that hides the feedback card, so a browser print or save-as-PDF doesn't include it | `assessment.html` | Trivial |

### Phase 2: Agent accuracy (medium risk: prompt changes plus a light deterministic pre-pass)

These change ratings, so each must be regression-tested against CHCECE035 **and** 2–3 previously accepted units, so we don't start under-rating units that were already right.

**2.1 Workbook task index (core enabler for RC1, RC2 and RC3).** ⚙ Small new helper, no architecture change.
- Before the agents run, deterministically parse every uploaded DOCX (reuse the existing `utils/docx_structure.py`) into a compact index. For each Activity/Task # it records: the ID, title, the "will / will not require observation" label, question numbers, and checklist line items.
- Pass this index to every agent in place of (or alongside) the free-text `summary_report`. This gives:
  - a **coverage list**: every activity is known to exist, so the model can't say "not retrieved";
  - an **evidence type** per task (Observed / Written / Role play / Product) for RC2;
  - **checklist lines** to match against PCs for RC3 (PC 1.4, 1.5, 5.1).
- **Grounding check** after each agent: any cited Activity/Task/Observation ID that isn't in the index is flagged (catches "Observation 7").

**2.2 Performance-PC rule (RC2).** Prompt change in the EAPC (and PE) instructions:
- Replace the "Simulated Workplace = Level 1" hierarchy.
- New rule: *if the unit's PE/AC require workplace performance, a PC with a performance verb cannot be Fully Maps unless at least one **observed** task with a checklist covers it; role play or simulation is supplementary only.*
- Keep the rule conditional on the unit's own PE/AC, so units that legitimately allow simulation are not broken.
- Add an optional `evidence_type` field to each mapped task (additive schema field with a default, so it's backward compatible) and show it in the UI.

**2.3 Decomposition (RC6).** Copy the KE plural / multiple-noun / "range of" rules into the EAPC and PE prompts. Require each verb × object component to be evidenced before Fully Maps.

**2.4 "Unable to verify" (RC1).**
- *Minimal version:* ban "not retrieved / could not be verified" wording in prompts. A post-check detects that wording anyway, sets `needs_human_review: true` on the item, and the UI shows a badge.
- ⚠ **Medium:** a true new status "Unable to verify" touches 5 Pydantic enums, the status normalisers in JS/PDF/CV agent, and the `NOT_MAPPED` sets in every agent's rectification logic. Recommend the flag now and the status later.

**2.5 Instruction ↔ guide ↔ checklist alignment (RC5).**
- Prompt addition per PC: list what the instruction, answer guide and checklist each require, and report anything missing, extra or contradictory. Targets: 2C small/large group, 4C "extend thinking", 4A "rapport with the adult".
- Deterministic extras from the 2.1 index: checklist header ≠ parent activity (2F labelled "2A"), and near-duplicate checklists across activities (difflib ratio, 5H vs 5B).

**2.6 Assessment Matrix verification (RC4).** Prompt step: treat Matrix mappings as claims to verify against the indexed task content. Report mismatches in `gaps` prefixed with **"Mapping document error:"**, and flag a missing Assessment Conditions section. Using a prefix avoids a new finding type in the schema and UI.

**2.7 Benchmark sanity checks that don't need a knowledge base (part of RC7).** Prompt additions:
- answer guides that say "must acknowledge the following key points" but list none;
- single-correct-answer questions where practice allows several;
- benchmarks that contradict the unit's own wording (e.g. "6 areas" vs the PE's five domains).

### Phase 3: ⚠ MAJOR, needs scoping and a decision from you or the client

| Item | Why it's major | Suggested approach |
|---|---|---|
| **3.1 Whole-of-tool review plus Principles/Rules of Evidence section and overall tool outcome (RC9, backlog #5, client priority *High*)** | New agent node in the LangGraph, new schema, DB persistence, new UI and PDF section, and rectification-plan integration | Add a 6th agent that reads Instructions to Assessor, Reasonable Adjustments and Additional Evidence from the index and outputs the principles/rules ratings plus Valid / Valid with minor amendments / Not valid. Interim: extend the AC agent prompt to scan those sections. |
| **3.2 Sector reference knowledge base (RC7)**: NQS elements, EYLF V2.0 / MTOP V2.0, AEDC, National Law/Regs | Needs curated, maintained content, per industry sector, and a policy for when it goes out of date | Start with an Early Childhood KB file attached as a second vector store for CHC units only. Ongoing content ownership is needed. |
| **3.3 Language and appropriateness screen (RC8)**: body/food shaming, gendered or deficit language, spelling | New pass over all model answers and case studies, plus a new report section | One extra low-cost LLM call over answer-guide text from the index. Findings go into the relevant PC/KE gaps (no new section) as the minimal version. |
| **3.4 Full-document in-context validation** (instead of `file_search` retrieval) | Changes the core retrieval design, increases tokens and cost per run about 5×, and needs context-size checks per workbook | Only if Phase 2.1 (index plus coverage list) doesn't remove the "not retrieved" findings. Alternatively, batch PCs per element so each call does focused retrieval. |
| **3.5 Template changes**: Validator Qualifications, Validation Panel section, remove feedback-widget text from export | Report template plus DB columns for qualifications/panel | Small to medium on its own; bundle with 3.1 since both touch the report layout. |

---

## 4. Suggested order and effort

| Order | Scope | Covers backlog | Effort (rough) |
|---|---|---|---|
| Sprint 1 | Phase 1 (1.1–1.10) | #3, #12, part of #11 | 3–4 dev days |
| Sprint 2 | 2.1 index, 2.2 PC rule, 2.3 decomposition, 2.4 flag | #1, #2, #6, #7 | 5–7 dev days + regression |
| Sprint 3 | 2.5 alignment, 2.6 Matrix, 2.7 benchmark sanity | #4, #8, part of #9 | 4–5 dev days + regression |
| Decision | 3.1–3.5 | #5, #9, #10, #11 | Scope separately |

### Implementation status (2/11/2026)

- **Phase 1: implemented.** It applies at read time, so existing reports are corrected as well.
- **Phase 2: implemented behind `VALIDATION_RULESET=v2`.** The default `v1` leaves production behaviour unchanged.
  - [utils/task_index.py](../utils/task_index.py) builds the item index: evidence types, checklist lines, and detection of mislabelled and duplicated checklists. It also does the grounding and human-review check.
  - `validation_rules_v2()` in [prompt.py](../scr/prompts/prompt.py) adds the performance-PC rule, requirement decomposition, checklist cross-referencing, instruction/guide/checklist alignment, Matrix verification ("Mapping document error:"), benchmark sanity checks and language checks.
  - [main.py](../main.py) flags blocks for review before they are saved. Flags show as a "Needs human review" banner on PC, PE and KE cards.
  - **Not yet done:** flags are not shown on AC cards or in the PDF, and demo agents are unchanged. **Ratings have not yet been validated on a live run.**

## 5. Regression approach

- Use the client's Section 5 table as an automated check against a stored CHCECE035 run: PC 2.1 Fully, PC 1.2 / 4.3 not Fully, 2C/4A/4C/5H flags, totals equal item-level counts, and PC 6.5 / AC 3 / KE 8 consistent.
- Re-run 2–3 units the client previously accepted, before and after each Phase 2 change. Phase 2 tightens Fully Maps, so check we're not over-correcting on units without a workplace requirement.
- Ship Phase 2 prompt changes behind an env flag (e.g. `VALIDATION_RULESET=v2`) so production can roll back without a deploy.

## 6. Open questions for the client / team

1. Was the Assessment Matrix uploaded as a separate file alongside the Workbook? Which order? (This decides how much of RC1/RC4 fix 1.7 solves on its own.)
2. Is "warn before export" acceptable instead of "export fails" for summary/detail mismatches?
3. Who owns the content of the sector knowledge base (3.2) and keeps it current?
4. ~~Run ID needed for the "tain…" truncation~~: resolved, caused by `text_cleaner.py:22` (see section 2).

## 7. Note on adding a new status

A true "Unable to verify" status would touch about 25 places: 5 Pydantic enums, `cv_state.py` Literals, the CV totals, about 12 JS status helpers and `<select>`s in `assessment.html`, and about 14 Jinja class chains in `assessment_pdf_report.html`. Today an unknown status shows as red, "PARTIALLY MAPS", "N/A", or a dropdown preset to "FULLY MAPS", depending on where it appears. This confirms the recommendation in 2.4: use a `needs_human_review` flag now, and only add the status after we centralise the status map (**medium–large**).
