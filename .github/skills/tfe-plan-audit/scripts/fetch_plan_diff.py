from __future__ import annotations
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request


TFE_HOST = os.environ.get("TFE_HOST", "app.terraform.io")


def fail(message: str, code: int = 1) -> None:
    print(json.dumps({"error": message}, indent=2))
    sys.exit(code)


def tfe_get(url: str, token: str) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/vnd.api+json",
        },
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        fail(f"TFE API HTTP {e.code} for {url}: {body[:300]}")
    except urllib.error.URLError as e:
        fail(f"Network error calling {url}: {e.reason}")


def auto_discover_run_id(token: str) -> str | None:
    try:
        rollup_raw = subprocess.check_output(
            ["gh", "pr", "view", "--json", "statusCheckRollup"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        rollup = json.loads(rollup_raw).get("statusCheckRollup", [])
    except Exception:
        return None

    org = None
    for check in rollup:
        url = check.get("targetUrl") or check.get("detailsUrl") or ""
        # Direct run URL (legacy OAuth / direct check)
        run_match = re.search(r"(run-[A-Za-z0-9]+)", url)
        if run_match:
            return run_match.group(1)
        # Aggregated Commit Status URL (GitHub App) -> extract org name
        org_match = re.search(rf"{re.escape(TFE_HOST)}/app/([^/]+)/", url)
        if org_match:
            org = org_match.group(1)

    if not org:
        return None

    try:
        repo = subprocess.check_output(
            ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip().lower()
        head_sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        return None

    # Dynamically find the workspace connected to this GitHub repo
    ws_data = tfe_get(
        f"https://{TFE_HOST}/api/v2/organizations/{org}/workspaces?page[size]=100",
        token,
    )
    ws_id = None
    for ws in ws_data.get("data", []):
        vcs = ws.get("attributes", {}).get("vcs-repo") or {}
        if (vcs.get("identifier") or "").lower() == repo:
            ws_id = ws["id"]
            break

    if not ws_id:
        return None

    # Find the latest run matching the current HEAD commit SHA
    runs_data = tfe_get(
        f"https://{TFE_HOST}/api/v2/workspaces/{ws_id}/runs"
        "?filter[operation]=plan_only&page[size]=10&include=configuration_version.ingress_attributes",
        token,
    )
    included = {
        (item["type"], item["id"]): item for item in runs_data.get("included", [])
    }

    for run in runs_data.get("data", []):
        cv_ref = run.get("relationships", {}).get("configuration-version", {}).get("data")
        if not cv_ref:
            continue
        cv = included.get(("configuration-versions", cv_ref["id"]), {})
        ia_ref = cv.get("relationships", {}).get("ingress-attributes", {}).get("data")
        if not ia_ref:
            continue
        ia = included.get(("ingress-attributes", ia_ref["id"]), {})
        if ia.get("attributes", {}).get("commit-sha") == head_sha:
            return run["id"]

    return None


def normalize_action(actions: list[str]) -> str:
    if actions == ["create"]:
        return "create"
    if actions == ["delete"]:
        return "delete"
    if actions == ["update"]:
        return "update"
    if set(actions) == {"create", "delete"}:
        return "replace"
    return ",".join(actions)


def extract_changed_attributes(before: dict | None, after: dict | None) -> dict:
    before = before or {}
    after = after or {}
    changed = {}
    for key in sorted(set(before.keys()) | set(after.keys())):
        b_val = before.get(key)
        a_val = after.get(key)
        if b_val != a_val:
            changed[key] = {"before": b_val, "after": a_val}
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch filtered HCP Terraform plan diff.")
    parser.add_argument("--run-id", help="Explicit TFE run ID (e.g., run-xxxxxxxx)")
    args = parser.parse_args()

    token = os.environ.get("TFE_TOKEN", "").strip()
    if not token:
        fail("TFE_TOKEN environment variable is not set.")

    run_id = args.run_id or auto_discover_run_id(token)
    if not run_id:
        fail("Could not auto-discover a TFE run ID from PR checks. Please pass --run-id <run-xxxxxxxx>.")

    run_payload = tfe_get(
        f"https://{TFE_HOST}/api/v2/runs/{run_id}?include=configuration_version.ingress_attributes",
        token,
    )
    run_data = run_payload.get("data", {})
    status = run_data.get("attributes", {}).get("status")
    plan_id = run_data.get("relationships", {}).get("plan", {}).get("data", {}).get("id")

    commit_sha = None
    for item in run_payload.get("included", []):
        if item.get("type") == "ingress-attributes":
            commit_sha = item.get("attributes", {}).get("commit-sha")
            break

    if not plan_id:
        fail(f"No plan found for run {run_id} (status: {status}).")

    plan_json = tfe_get(f"https://{TFE_HOST}/api/v2/plans/{plan_id}/json-output", token)
    resource_changes = plan_json.get("resource_changes", [])

    filtered_changes = []
    for rc in resource_changes:
        change = rc.get("change", {})
        actions = change.get("actions", [])
        if actions in (["no-op"], ["read"]):
            continue
        filtered_changes.append(
            {
                "address": rc.get("address"),
                "type": rc.get("type"),
                "action": normalize_action(actions),
                "changed_attributes": extract_changed_attributes(
                    change.get("before"), change.get("after")
                ),
            }
        )

    result = {
        "run_id": run_id,
        "status": status,
        "commit_sha": commit_sha,
        "total_resources_in_plan": len(resource_changes),
        "non_noop_changes_count": len(filtered_changes),
        "changes": filtered_changes,
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()