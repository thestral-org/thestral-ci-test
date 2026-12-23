"""CI owners install this reviewed file as CIE_BOOTSTRAP_CLASSIFIER before first push."""

import json
import os
import re
from urllib.request import Request, urlopen


def classify(paths, head, approved):
    if head and head == approved:
        return "eligible"
    protected = (".github/workflows/", ".github/actions/", ".cargo/", "ci/", "scripts/", "checks/")
    controls = ("Cargo.toml", "Cargo.lock", "build.rs", "rust-toolchain.toml", "clippy.toml", "Makefile")
    if paths is None or any(p.startswith(protected) or p.split("/")[-1] in controls for p in paths):
        return "needs-approval"
    return "eligible"


def changed_paths(data, root):
    if root:
        # The empty tree has no paths, so every leaf in the head tree is an addition.
        if data.get("truncated") is not False:
            return None
        return [item["path"] for item in data["tree"] if item["type"] != "tree"]

    files = data["files"]
    if len(files) >= 300:  # Compare caps its file list, even with pagination.
        return None
    paths = []
    for file in files:
        paths.append(file["filename"])
        if file["status"] == "renamed":
            if not file.get("previous_filename"):
                return None
            paths.append(file["previous_filename"])
    return paths


def main():
    env = os.environ
    base, head = env["BASE_SHA"], env["HEAD_SHA"]
    if not all(re.fullmatch("[0-9a-f]{40}", sha) for sha in (base, head)):
        raise SystemExit("Expected full base and head SHAs")

    # A force push can remove files absent from a merge-base comparison.
    paths = None
    if env.get("FORCED", "").lower() in ("", "false"):
        root = base == "0" * 40
        endpoint = f"git/trees/{head}?recursive=1" if root else f"compare/{base}...{head}?per_page=1"
        url = f"{env['GITHUB_API_URL']}/repos/{env['GITHUB_REPOSITORY']}/{endpoint}"
        request = Request(url, headers={"Authorization": f"Bearer {env['GH_TOKEN']}"})
        with urlopen(request, timeout=20) as response:
            paths = changed_paths(json.load(response), root)

    verdict = classify(paths, head, env.get("APPROVED_HEAD"))
    with open(env["GITHUB_OUTPUT"], "a") as output:
        print(f"head={head}", file=output)
        print("eligible=" + str(verdict == "eligible").lower(), file=output)


if __name__ == "__main__":
    main()
