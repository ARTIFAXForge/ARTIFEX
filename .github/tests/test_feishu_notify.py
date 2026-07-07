import importlib.util
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github" / "scripts" / "feishu_notify.py"
WORKFLOW = ROOT / ".github" / "workflows" / "feishu_pusher.yml"


def load_module():
    spec = importlib.util.spec_from_file_location("feishu_notify", SCRIPT)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class FeishuNotifyTests(unittest.TestCase):
    def test_push_message_includes_commit_and_file_changes(self) -> None:
        module = load_module()
        event = {
            "ref": "refs/heads/feature/demo",
            "compare": "https://github.com/ARTIFAXForge/ARTIFEX/compare/a...b",
            "commits": [
                {
                    "id": "abcdef123456",
                    "message": "feat: add demo",
                    "url": "https://github.com/ARTIFAXForge/ARTIFEX/commit/abcdef1",
                    "author": {"name": "Ada"},
                    "added": ["backend/src/demo.py"],
                    "modified": ["backend/README.md"],
                    "removed": ["old.txt"],
                }
            ],
        }

        message = module.build_message(
            event_name="push",
            event=event,
            env={
                "GITHUB_REPOSITORY": "ARTIFAXForge/ARTIFEX",
                "GITHUB_ACTOR": "zyw",
                "GITHUB_SERVER_URL": "https://github.com",
                "GITHUB_RUN_ID": "123",
            },
        )

        self.assertIn("ARTIFAXForge/ARTIFEX", message)
        self.assertIn("feature/demo", message)
        self.assertIn("abcdef1 feat: add demo", message)
        self.assertIn("新增: backend/src/demo.py", message)
        self.assertIn("修改: backend/README.md", message)
        self.assertIn("删除: old.txt", message)
        self.assertIn("https://github.com/ARTIFAXForge/ARTIFEX/compare/a...b", message)

    def test_missing_webhook_skips_delivery(self) -> None:
        module = load_module()
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as handle:
            json.dump({"ref": "refs/heads/main", "commits": []}, handle)
            event_path = handle.name

        try:
            with mock.patch.dict(
                os.environ,
                {
                    "GITHUB_EVENT_NAME": "push",
                    "GITHUB_EVENT_PATH": event_path,
                    "GITHUB_REPOSITORY": "ARTIFAXForge/ARTIFEX",
                    "GITHUB_ACTOR": "zyw",
                    "GITHUB_SERVER_URL": "https://github.com",
                    "GITHUB_RUN_ID": "123",
                },
                clear=True,
            ):
                with mock.patch.object(module, "post_to_feishu") as post:
                    self.assertEqual(module.main(), 0)
                    post.assert_not_called()
        finally:
            os.unlink(event_path)

    def test_workflow_uses_feishu_webhook_secret(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")

        self.assertIn("FEISHU_WEBHOOK: ${{ secrets.FEISHU_WEBHOOK }}", workflow)
        self.assertIn("push:", workflow)
        self.assertIn("pull_request:", workflow)
        self.assertIn("issues:", workflow)
        self.assertNotIn("FEISHU_BOT_WEBHOOK", workflow)


if __name__ == "__main__":
    unittest.main()
