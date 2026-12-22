---
name: tfe-plan-audit
description: 'Audit an HCP Terraform or TFE speculative plan against the local Git diff to detect unintended destroys, replacements, out-of-scope creates, or drift. Use when asked to audit a PR, check a Terraform run ID, or validate a TFE plan before merging.'
---

# TFE Plan Alignment Audit

## Workflow
1. **Fetch Filtered Plan**:
   - If the user provided a `run-*` ID, run:
     `python .github/skills/tfe-plan-audit/scripts/fetch_plan_diff.py --run-id <RUN_ID>`
   - Otherwise, run:
     `python .github/skills/tfe-plan-audit/scripts/fetch_plan_diff.py`
   - If the script reports the run is still `pending` or `planning`, stop immediately and tell the user to re-run once the plan finishes.
   - If auto-discovery fails, ask the user for the `run-xxxxxxxx` ID.
2. **Collect Git Intent**:
   - Run `git diff origin/main...HEAD` to capture all intentional `.tf` / `.tfvars` changes on the current branch.
3. **Cross-Reference Intent vs. Reality**:
   Compare every item in `changes` from the script output against the Git diff and classify each resource:
   - **CRITICAL (Blocker)**: Any `delete` or `replace` not explicitly intended by the Git diff.
   - **WARNING (Out-of-Scope Create)**: Any `create` for a resource not introduced in the Git diff.
   - **WARNING (Drift / Unintended Update)**: Any `update` on a resource untouched by the Git diff.
   - **ALIGNED**: Changes that map cleanly 1-to-1 to the Git diff.
4. **Root Cause & Fix**:
   - For every CRITICAL or WARNING finding, explain *why* Terraform is planning it (e.g., force-new attribute like `location` or `account_tier` change) and provide the exact HCL fix or `lifecycle` block.
5. **Final Verdict**:
   - End with **VERDICT: DO NOT MERGE** if there is any CRITICAL finding, **VERDICT: REVIEW WARNINGS** if only warnings exist, or **VERDICT: SAFE TO MERGE** if all changes are aligned.

## Guardrails
- Never print or log `$env:TFE_TOKEN` or `TFE_TOKEN`.
- Never run `terraform apply` or approve runs in HCP Terraform.
