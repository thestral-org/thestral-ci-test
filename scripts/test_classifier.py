import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from classify import changed_paths, classify, main

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/bootstrap-classifier"
HEAD = "a" * 40


class Bootstrap(unittest.TestCase):
    def test_paths(self):
        for path in sorted(FIXTURES.glob("*.json")):
            with self.subTest(path=path):
                case = json.loads(path.read_text())
                self.assertEqual(classify(case["paths"], HEAD, ""), case["expected"])

    def test_root_compares_all_additions_and_needs_exact_approval(self):
        paths = json.loads((FIXTURES / "root.json").read_text())["paths"]
        tree = [{"type": "blob", "path": p} for p in paths]
        added = changed_paths({"truncated": False, "tree": tree}, root=True)
        self.assertEqual(added, paths)
        self.assertEqual(classify(added, HEAD, "b" * 40), "needs-approval")
        self.assertEqual(classify(added, HEAD, HEAD), "eligible")

    def test_rename_cannot_hide_pipeline_deletion(self):
        rename = {"status": "renamed", "previous_filename": "scripts/ci.sh", "filename": "README"}
        paths = changed_paths({"files": [rename]}, root=False)
        self.assertEqual(classify(paths, HEAD, ""), "needs-approval")

    def test_force_push_cannot_use_a_merge_base_diff(self):
        with tempfile.NamedTemporaryFile() as output:
            env = {
                "BASE_SHA": "b" * 40, "HEAD_SHA": HEAD, "FORCED": "True",
                "GITHUB_OUTPUT": output.name, "GITHUB_API_URL": "https://example.invalid",
                "GITHUB_REPOSITORY": "test/repo", "GH_TOKEN": "",
            }
            with patch.dict("os.environ", env, clear=True), patch(
                "classify.urlopen", side_effect=AssertionError("unsafe comparison")
            ):
                main()
            self.assertEqual(output.read().decode(), f"head={HEAD}\neligible=false\n")

    def test_incomplete_lists_require_approval(self):
        for data, root in [
            ({"tree": [], "truncated": True}, True),
            ({"files": [{"status": "added", "filename": str(i)} for i in range(300)]}, False),
            ({"files": [{"status": "renamed", "filename": "README"}]}, False),
        ]:
            paths = changed_paths(data, root)
            self.assertEqual(classify(paths, HEAD, ""), "needs-approval")


if __name__ == "__main__":
    unittest.main()
