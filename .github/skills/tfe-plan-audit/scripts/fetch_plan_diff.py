import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

TFE_HOST = os.environ.get("TFE_HOST", "app.terraform.io")


class StripAuthRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req and TFE_HOST not in newurl:
            new_req.remove_header("Authorization")
        return new_req


OPENER = urllib.request.build_opener(StripAuthRedirectHandler)


def tfe_get(path, token):
    url = f"https://{TFE_HOST}{path}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/vnd.api+json",
        },
    )
    with OPENER.open(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def discover_run_id():
    try:
        out = subprocess.check_output(
            ["gh", "pr", "checks", "--json", "name,link"],
            stderr=subprocess.STDOUT,
            text=True,
        )
        checks = json.loads(out)
        for c in checks:
            match = re.search(r"(run-[a-zA-Z0-9]+)", c.get("link", ""))
            if match:
                return match.group(1)
    except Exception:
        return None
    return None


def summarize_changes(plan_json):
    changes = []
    for rc in plan_json.get("resource_changes", []):
        actions = rc.get("change", {}).get("actions", [])
        if actions in (["no-op"], ["read"]):
            continue

        if "delete" in actions and "create" in actions:
            action_type = "replace"
        elif actions == ["delete"]:
            action_type = "delete"
        elif actions == ["create"]:
            action_type = "create"
        else:
            action_type = "update"

        before = rc.get("change", {}).get("before") or {}
        after = rc.get("change", {}).get("after") or {}
        changed_attrs = {}
        for key in set(before.keys()) | set(after.keys()):
            if before.get(key) != after.get(key):
                changed_attrs[key] = {"before": before.get(key), "after": after.get(key)}

        changes.append(
            {
                "address": rc.get("address"),
                "type": rc.get("type"),
                "action": action_type,
                "changed_attributes": changed_attrs,
            }
        )
    return changes


def main():
    parser = argparse.ArgumentParser(description="Fetch and filter an HCP Terraform plan.")
    parser.add_argument("--run-id", help="Explicit TFE run ID (e.g., run-xxxxxxxx)")
    args = parser.parse_args()

    token = os.environ.get("TFE_TOKEN")
    if not token:
        print(json.dumps({"error": "TFE_TOKEN environment variable is not set."}))
        sys.exit(1)

    run_id = args.run_id or discover_run_id()
    if not run_id:
        print(
            json.dumps(
                {
                    "error": "Could not auto-discover a TFE run ID from PR checks. Please pass --run-id <run-xxxxxxxx>."
                }
            )
        )
        sys.exit(1)

    try:
        run_resp = tfe_get(
            f"/api/v2/runs/{run_id}?include=configuration_version.ingress_attributes",
            token,
        )
    except urllib.error.HTTPError as e:
        print(json.dumps({"error": f"TFE API error {e.code} fetching run {run_id}"}))
        sys.exit(1)

    status = run_resp["data"]["attributes"]["status"]
    in_progress = {"pending", "fetching", "queuing", "plan_queued", "planning"}
    if status in in_progress:
        print(
            json.dumps(
                {
                    "run_id": run_id,
                    "status": status,
                    "message": f"Run {run_id} is still {status}. Re-run once the plan finishes.",
                }
            )
        )
        sys.exit(0)

    commit_sha = None
    for inc in run_resp.get("included", []):
        if inc.get("type") == "ingress-attributes":
            commit_sha = inc.get("attributes", {}).get("commit-sha")
            break

    plan_id = run_resp["data"]["relationships"]["plan"]["data"]["id"]
    plan_json = tfe_get(f"/api/v2/plans/{plan_id}/json-output", token)
    changes = summarize_changes(plan_json)

    output = {
        "run_id": run_id,
        "status": status,
        "commit_sha": commit_sha,
        "total_resources_in_plan": len(plan_json.get("resource_changes", [])),
        "non_noop_changes_count": len(changes),
        "changes": changes,
    }
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
