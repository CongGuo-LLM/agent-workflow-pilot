import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from automation.flow import Pilot
from automation.policy import validate_changes

APP = "pilot-flow[bot]"
REVIEWER = 41
BASE = "a" * 40
HEAD = "b" * 40
MERGE = "c" * 40
ZIP = b"example pilot ZIP bytes"


class FakeGitHub:
    repository = "example/agent-workflow-pilot"

    def __init__(self):
        self.issue = {
            "number": 7, "node_id": "I_7", "title": "[Pilot] /health",
            "body": "GET /health returns 200 and a JSON status.",
            "state": "open", "labels": [{"name": "agent-pilot"}], "html_url": "https://example/issues/7",
        }
        self.comments = {}
        self.pull = None
        self.refs = {"heads/main": BASE}
        self.commits = {BASE: {"sha": BASE, "tree": {"sha": "base-tree"}}}
        self.runs = {}
        self.releases = []
        self.assets = []
        self.uploads = 0
        self.fail_upload = False

    def comment(self, user, body):
        comment_id = len(self.comments) + 1
        comment = {"id": comment_id, "user": user, "body": body, "created_at": "now",
                   "updated_at": "now", "html_url": f"https://example/issues/7#comment-{comment_id}"}
        self.comments[comment_id] = comment
        return deepcopy(comment)

    def ref(self, kind, value):
        key = f"{kind}/{value}"
        return {"object": {"type": "commit", "sha": self.refs[key]}} if key in self.refs else None

    def pages(self, path):
        if path == "/issues/7/comments":
            return iter(deepcopy(list(self.comments.values())))
        if path.startswith(("/pulls?", "/commits/")):
            return iter([deepcopy(self.pull)] if self.pull else [])
        if path == "/releases":
            return iter(deepcopy(self.releases))
        if path == "/releases/1/assets":
            return iter(deepcopy(self.assets))
        raise AssertionError(path)

    def repo(self, path, *, method="GET", data=None, missing=False):
        match path, method:
            case "/issues/7", "GET":
                return deepcopy(self.issue)
            case "/issues/7", "PATCH":
                self.issue.update(data)
                return deepcopy(self.issue)
            case "/issues/7/comments", "POST":
                return self.comment({"login": APP, "type": "Bot", "id": 900}, data["body"])
            case _, "GET" if path.startswith("/issues/comments/"):
                return deepcopy(self.comments.get(int(path.split("/")[-1])))
            case _, "PATCH" if path.startswith("/issues/comments/"):
                self.comments[int(path.split("/")[-1])].update(data)
                return None
            case _, "GET" if path.startswith("/git/commits/"):
                return deepcopy(self.commits[path.split("/")[-1]])
            case "/git/trees", "POST":
                assert data["tree"][0]["path"] == "src/pilot_demo/__main__.py"
                return {"sha": "new-tree"}
            case "/git/commits", "POST":
                self.commits[HEAD] = {"sha": HEAD, "message": data["message"],
                                      "parents": [{"sha": sha} for sha in data["parents"]]}
                return self.commits[HEAD]
            case "/git/refs", "POST":
                self.refs[data["ref"].removeprefix("refs/")] = data["sha"]
                return {"object": {"type": "commit", "sha": data["sha"]}}
            case "/pulls", "POST":
                self.pull = {
                    "number": 17, "state": "open", "merged": False, "html_url": "https://example/pull/17",
                    "head": {"ref": data["head"], "sha": self.refs[f"heads/{data['head']}"],
                             "repo": {"full_name": self.repository}},
                    "base": {"ref": "main"}, "user": {"login": APP},
                }
                return deepcopy(self.pull)
            case "/pulls/17", "GET":
                return deepcopy(self.pull)
            case "/pulls/17", "PATCH":
                self.pull.update(data)
                return deepcopy(self.pull)
            case "/actions/workflows/pilot-ci.yml", "GET":
                return {"id": 100}
            case "/actions/runs/300/artifacts?per_page=100", "GET":
                attempt = self.runs[300]["run_attempt"]
                return {"artifacts": [{"name": f"pilot-300-{attempt}", "id": 301, "expired": False}]}
            case "/actions/runs/300/rerun", "POST":
                return None
            case _, "GET" if path.startswith("/actions/runs/"):
                return deepcopy(self.runs[int(path.split("/")[-1])])
            case "/releases", "POST":
                release = {"id": 1, "html_url": "https://example/release/1",
                           "upload_url": "https://example/upload", **data}
                self.releases.append(release)
                return deepcopy(release)
            case "/releases/1", "PATCH":
                self.releases[0].update(**data, published_at="today")
                return deepcopy(self.releases[0])
            case _:
                raise AssertionError((path, method))

    def upload_release_asset(self, url, name, content):
        if self.fail_upload:
            raise RuntimeError("Simulated upload failure")
        assert content == ZIP
        self.uploads += 1
        asset = {"id": 1, "name": name, "state": "uploaded", "browser_download_url": "https://example/asset"}
        self.assets.append(asset)
        return asset

    def download(self, path):
        if path == "/releases/assets/1":
            return ZIP
        assert path == "/actions/artifacts/301/zip"
        bundle = io.BytesIO()
        with zipfile.ZipFile(bundle, "w") as archive:
            archive.writestr("pilot.zip", ZIP)
            archive.writestr("manifest.json", json.dumps({
                "commit": MERGE, "file": "pilot.zip", "sha256": hashlib.sha256(ZIP).hexdigest(),
            }))
        return bundle.getvalue()


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.github = FakeGitHub()
        self.counter = 1
        self.pilot = self.new_run()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        old_cwd = Path.cwd()
        os.chdir(self.folder.name)
        self.addCleanup(os.chdir, old_cwd)
        project = self.enterContext(patch("automation.flow.sync_project"))
        self.project = project
        self.pilot.route("issues", {"issue": self.github.issue})

    def new_run(self):
        self.counter += 1
        return Pilot(self.github, {REVIEWER}, APP, 1, self.counter, 1)

    @property
    def state(self):
        return self.pilot.load(7)[1]

    def command(self, text, actor=REVIEWER):
        self.pilot = self.new_run()
        item = self.github.comment({"login": "reviewer", "type": "User", "id": actor}, text)
        event = {"issue": self.github.issue, "comment": item}
        return self.pilot.route("issue_comment", event), event

    def design(self):
        requirement = self.state["requirement"]["version"]
        action, _ = self.command(f"/approve requirement {requirement}")
        self.assertEqual(action["action"], "design")
        output = Path("design.md")
        output.write_text("Implement and test the approved health check.")
        self.pilot.apply_design(7, output)

    def code(self):
        self.design()
        action, _ = self.command(f"/approve design {self.state['design']['version']}")
        self.assertEqual(action["base"], BASE)
        output = Path("changes.json")
        output.write_text(json.dumps([{"path": "src/pilot_demo/__main__.py", "content": "# test fixture\n"}]))
        self.pilot.apply_code(7, output)

    def ci_event(self, run_id, kind, result="success", attempt=1):
        self.github.runs[run_id] = {
            "id": run_id, "workflow_id": 100, "head_repository": {"full_name": self.github.repository},
            "head_sha": HEAD if kind == "pull_request" else MERGE,
            "head_branch": self.github.pull["head"]["ref"] if kind == "pull_request" else "main",
            "event": kind, "run_attempt": attempt, "status": "completed", "conclusion": result,
            "html_url": f"https://example/actions/runs/{run_id}",
        }
        self.pilot = self.new_run()
        self.pilot.route("workflow_run", {"workflow_run": {"id": run_id}})

    def candidate(self):
        self.code()
        self.ci_event(200, "pull_request")
        self.assertEqual(self.state["phase"], "merge")
        self.github.pull.update(merged=True, state="closed", merge_commit_sha=MERGE)
        self.ci_event(300, "push")
        self.assertEqual(self.state["phase"], "release")
        return self.state["candidate"]["version"]

    def test_full_run_and_release_retry_use_the_same_asset(self):
        revision = self.candidate()
        self.assertEqual(self.github.issue["state"], "open")
        self.assertEqual(self.github.releases, [])
        action, event = self.command(f"/approve release {revision}")
        self.assertEqual(action["action"], "release")
        self.assertIsNone(self.pilot.route("issue_comment", event))
        self.github.fail_upload = True
        with self.assertRaisesRegex(RuntimeError, "Simulated upload"):
            self.pilot.publish(7, self.github)
        self.pilot.failed_job(7, "release")
        self.assertTrue(self.github.releases[0]["draft"])
        self.assertEqual(self.github.issue["state"], "open")

        _, _ = self.command(f"/retry release {revision}")
        self.github.fail_upload = False
        self.pilot.publish(7, self.github)
        self.assertEqual(self.state["phase"], "published")
        self.assertEqual(self.github.issue["state"], "closed")
        self.assertEqual(len(self.github.releases), 1)
        self.assertEqual(self.github.uploads, 1)
        self.assertFalse(self.github.releases[0]["draft"])

    def test_outsider_and_old_revision_do_not_start_a_job(self):
        old = self.state["requirement"]["version"]
        action, _ = self.command(f"/approve requirement {old}", actor=99)
        self.assertIsNone(action)
        self.github.issue["body"] = "Changed scope"
        self.pilot.route("issues", {"issue": self.github.issue})
        action, _ = self.command(f"/approve requirement {old}")
        self.assertIsNone(action)
        self.assertEqual(self.state["phase"], "requirements")

    def test_ci_failure_preserves_pr_and_blocks_merge(self):
        self.code()
        self.ci_event(200, "pull_request", "failure")
        self.assertEqual(self.state["phase"], "blocked")
        self.assertEqual(self.state["failure"]["stage"], "code")
        self.assertEqual(self.github.issue["state"], "open")
        self.assertEqual(self.github.pull["state"], "open")
        self.assertEqual(self.github.releases, [])

    def test_an_untracked_pr_commit_cannot_become_a_release_candidate(self):
        self.code()
        self.ci_event(200, "pull_request")
        self.github.pull["head"]["sha"] = "d" * 40
        self.github.pull.update(merged=True, state="closed", merge_commit_sha=MERGE)
        self.ci_event(300, "push")
        self.assertEqual(self.state["phase"], "blocked")
        self.assertIsNone(self.state.get("candidate"))
        self.assertEqual(self.github.issue["state"], "open")

    def test_release_requires_current_unchanged_approval(self):
        revision = self.candidate()
        _, event = self.command(f"/approve release {revision}")
        self.github.comments[event["comment"]["id"]]["body"] = "approval withdrawn"
        with self.assertRaisesRegex(ValueError, "approval comment has changed"):
            self.pilot.publish(7, self.github)
        self.assertEqual(self.github.releases, [])

    def test_rebuilt_candidate_requires_a_new_version_even_when_bytes_match(self):
        old = self.candidate()
        original_checksum = self.state["candidate"]["sha256"]
        self.command(f"/retry build {old}")
        self.ci_event(300, "push", attempt=2)
        self.assertNotEqual(self.state["candidate"]["version"], old)
        self.assertEqual(self.state["candidate"]["sha256"], original_checksum)
        action, _ = self.command(f"/approve release {old}")
        self.assertIsNone(action)
        self.assertEqual(self.state["phase"], "release")

    def test_proposal_rejects_workflows_and_path_traversal(self):
        for name in [".github/workflows/pilot-ci.yml", "src/pilot_demo/../../subprocess.py"]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_changes([{"path": name, "content": "bad"}])

    def test_personal_project_uses_its_separate_client(self):
        personal_client = object()
        pilot = Pilot(self.github, {REVIEWER}, APP, 2, 1, 1, project_owner_type="user",
                      project_client=personal_client)
        pilot.sync(self.github.issue, self.state)
        self.project.assert_called_with(personal_client, 2, self.github.issue, self.state, {REVIEWER}, "user")

    def test_public_repository_only_onboards_issues_from_reviewers(self):
        self.github.comments.clear()
        self.github.issue["user"] = {"id": 99}
        event = {"issue": self.github.issue, "repository": {"private": False}}
        self.pilot.route("issues", event)
        self.assertIsNone(self.state)
        self.github.issue["user"]["id"] = REVIEWER
        self.pilot.route("issues", event)
        self.assertEqual(self.state["phase"], "requirements")
