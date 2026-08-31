import importlib.util
import contextlib
import io
import json
import os
import pathlib
import re
import sys
import tempfile
import tomllib
import unittest
import urllib.error
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github" / "scripts" / "ocr_review_gate.py"
WORKFLOW = ROOT / ".github" / "workflows" / "ai_pr_review.yml"
BACKEND_PYPROJECT = ROOT / "backend" / "pyproject.toml"
FRONTEND_PACKAGE = ROOT / "frontend" / "package.json"
FRONTEND_COVERAGE_CONFIG = ROOT / "frontend" / "vitest.coverage.config.ts"


def load_module():
    spec = importlib.util.spec_from_file_location("ocr_review_gate", SCRIPT)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class OcrReviewGateTests(unittest.TestCase):
    def test_blocks_high_confidence_bug_security_breaking_and_test_findings(self) -> None:
        module = load_module()
        result = module.evaluate_review(
            {
                "comments": [
                    {
                        "path": "backend/src/artifex/main.py",
                        "start_line": 42,
                        "category": "bug",
                        "severity": "high",
                        "content": "This branch can return a 500 response.",
                    },
                    {
                        "path": "backend/src/artifex/auth.py",
                        "line": 7,
                        "category": "security",
                        "severity": "critical",
                        "content": "Token validation can be bypassed.",
                    },
                    {
                        "file": "backend/src/artifex/api.py",
                        "line": 12,
                        "category": "breaking_change",
                        "severity": "high",
                        "content": "The public response body changed incompatibly.",
                    },
                    {
                        "path": "backend/tests/unit/test_main.py",
                        "line": 3,
                        "category": "test",
                        "severity": "high",
                        "content": "The new error path has no regression coverage.",
                    },
                ]
            }
        )

        self.assertFalse(result.passed)
        self.assertEqual(len(result.blocking_findings), 4)
        self.assertIn("backend/src/artifex/main.py:42", result.markdown)
        self.assertIn("security / critical", result.markdown)
        self.assertIn("breaking_change / high", result.markdown)
        self.assertIn("test / high", result.markdown)

    def test_does_not_block_style_or_low_severity_comments(self) -> None:
        module = load_module()
        result = module.evaluate_review(
            [
                {
                    "path": "backend/src/artifex/main.py",
                    "line": 10,
                    "category": "style",
                    "severity": "critical",
                    "content": "Consider renaming this variable.",
                },
                {
                    "path": "backend/src/artifex/main.py",
                    "line": 14,
                    "category": "bug",
                    "severity": "low",
                    "content": "This might be confusing later.",
                },
            ]
        )

        self.assertTrue(result.passed)
        self.assertEqual(result.blocking_findings, [])
        self.assertEqual(len(result.non_blocking_findings), 2)
        self.assertIn("未发现阻塞性 AI Review 问题", result.markdown)

    def test_extracts_nested_review_results(self) -> None:
        module = load_module()
        result = module.evaluate_review(
            {
                "result": {
                    "reviews": [
                        {
                            "filename": "backend/src/artifex/main.py",
                            "start_line": 5,
                            "category": "security",
                            "severity": "high",
                            "content": "Sensitive data is logged.",
                        }
                    ]
                }
            }
        )

        self.assertFalse(result.passed)
        self.assertEqual(len(result.blocking_findings), 1)

    def test_deeply_nested_input_does_not_raise_recursion_error(self) -> None:
        module = load_module()
        data = {
            "comments": [
                {
                    "path": "backend/src/artifex/main.py",
                    "line": 1,
                    "category": "bug",
                    "severity": "high",
                    "content": "Real finding",
                }
            ]
        }
        for _ in range(1500):
            data = {"result": data}

        result = module.evaluate_review(data)

        self.assertFalse(result.passed)
        self.assertEqual(len(result.blocking_findings), 1)

    def test_invalid_json_file_fails_closed(self) -> None:
        module = load_module()
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "invalid-review.json"
            path.write_text("{not valid", encoding="utf-8")

            with self.assertRaises(module.GateInputError):
                module.load_review_json(path)

    def test_github_request_fails_closed_on_non_json_response(self) -> None:
        module = load_module()

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, traceback):
                return False

            def read(self) -> bytes:
                return b"not json"

        with mock.patch("urllib.request.urlopen", return_value=FakeResponse()):
            with self.assertRaises(module.GateInputError):
                module.github_request("https://api.github.local/example", "token")

    def test_writes_github_step_summary_when_requested(self) -> None:
        module = load_module()
        result = module.evaluate_review({"comments": []})

        with tempfile.NamedTemporaryFile(delete=False) as handle:
            summary_path = pathlib.Path(handle.name)

        try:
            module.write_summary(summary_path, result)
            self.assertIn("AI Review 门禁", summary_path.read_text(encoding="utf-8"))
        finally:
            summary_path.unlink(missing_ok=True)

    def test_main_prints_review_summary_before_comment_failure(self) -> None:
        module = load_module()

        with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8") as handle:
            json.dump({"comments": []}, handle)
            review_path = pathlib.Path(handle.name)

        stdout = io.StringIO()
        stderr = io.StringIO()
        try:
            with (
                mock.patch.object(
                    sys,
                    "argv",
                    [
                        "ocr_review_gate.py",
                        "--input",
                        str(review_path),
                        "--comment",
                        "--fail-on-blocking",
                    ],
                ),
                mock.patch.dict(
                    os.environ,
                    {
                        "GITHUB_REPOSITORY": "owner/repo",
                        "PR_NUMBER": "1",
                        "GITHUB_TOKEN": "token",
                    },
                    clear=False,
                ),
                mock.patch(
                    "urllib.request.urlopen",
                    side_effect=urllib.error.HTTPError(
                        "https://api.github.local/comments",
                        403,
                        "Forbidden",
                        hdrs=None,
                        fp=None,
                    ),
                ),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                exit_code = module.main()

            self.assertEqual(exit_code, 1)
            self.assertIn("AI Review 门禁", stdout.getvalue())
            self.assertIn("HTTP Error 403", stderr.getvalue())
        finally:
            review_path.unlink(missing_ok=True)

    def test_workflow_reviews_and_merges_every_non_draft_pr_without_label_gate(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")

        self.assertIn("pull_request:", workflow)
        self.assertNotIn("pull_request_target:", workflow)
        self.assertIn("@alibaba-group/open-code-review", workflow)
        self.assertIn("ocr review", workflow)
        self.assertIn("--background", workflow)
        self.assertIn("请使用中文输出审查结果", workflow)
        self.assertIn("for attempt in 1 2 3", workflow)
        self.assertIn("if ocr llm test; then", workflow)
        self.assertIn("retry_delay=$((attempt * 15))", workflow)
        self.assertIn("failed after 3 attempts", workflow)
        self.assertIn("ocr_review_gate.py", workflow)
        self.assertIn("secrets.OCR_LLM_TOKEN || secrets.OCR_LLM_AUTH_TOKEN", workflow)
        self.assertIn("LLM_URL: ${{ secrets.OCR_LLM_URL }}", workflow)
        self.assertIn("normalized_url=", workflow)
        self.assertNotIn("OCR_LLM_URL: ${{", workflow)
        self.assertIn("concurrency:", workflow)
        self.assertIn("BASE_REF: ${{ github.event.pull_request.base.ref }}", workflow)
        self.assertIn('origin/${BASE_REF}', workflow)
        self.assertNotIn('origin/${{ github.event.pull_request.base.ref }}', workflow)
        self.assertIn("actions/checkout@34e114876b0b11c390a56381ad16ebd13914f8d5", workflow)
        self.assertIn("astral-sh/setup-uv@d4b2f3b6ecc6e67c4457f6d3e41ec42d3d0fcb86", workflow)
        self.assertNotIn("astral-sh/setup-uv@v5", workflow)
        self.assertNotIn("automerge", workflow)
        self.assertNotIn("--auto", workflow)
        self.assertIn("gh pr merge", workflow)
        self.assertIn("--squash --delete-branch", workflow)
        ai_review_job = workflow.split("  ai-review:", 1)[1]
        ai_review_permissions = ai_review_job.split("    env:", 1)[0]
        self.assertIn("timeout-minutes: 25", ai_review_permissions)
        self.assertIn("pull-requests: write", ai_review_permissions)

    def test_workflow_enforces_backend_and_frontend_coverage_gates(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        backend_pyproject = tomllib.loads(BACKEND_PYPROJECT.read_text(encoding="utf-8"))
        backend_coverage = backend_pyproject["tool"]["coverage"]
        frontend_package = json.loads(FRONTEND_PACKAGE.read_text(encoding="utf-8"))
        frontend_coverage = frontend_package["scripts"]["test:coverage"]
        frontend_scripts = frontend_package["scripts"]
        frontend_coverage_config = FRONTEND_COVERAGE_CONFIG.read_text(encoding="utf-8")

        self.assertIn("uv run coverage run -m pytest", workflow)
        self.assertIn("uv run coverage report", workflow)
        self.assertIn("npm run test:coverage", workflow)
        self.assertTrue(backend_coverage["run"]["branch"])
        self.assertEqual(backend_coverage["run"]["source"], ["artifex"])
        self.assertEqual(backend_coverage["report"]["fail_under"], 70)
        self.assertEqual(
            frontend_coverage,
            "npm run test:coverage:node && npm run test:coverage:instrumented && npm run test:config",
        )
        self.assertIn("--coverage", frontend_scripts["test:coverage:instrumented"])
        for metric in ("lines", "branches", "functions", "statements"):
            self.assertRegex(
                frontend_coverage_config,
                rf"{re.escape(metric)}\s*:\s*60",
            )
        self.assertIn("include: ['src/**/*.ts', 'src/**/*.tsx']", frontend_coverage_config)
        self.assertIn("src/**/*.test.ts", frontend_coverage_config)
        self.assertIn("src/**/*.test.tsx", frontend_coverage_config)
        self.assertNotIn("src/features/**", frontend_coverage_config)
        self.assertNotIn("src/components/**", frontend_coverage_config)
        self.assertEqual(
            frontend_scripts["audit:production"],
            "npm audit --omit=dev --audit-level=high",
        )
        self.assertEqual(
            frontend_scripts["audit:all"],
            "npm audit --audit-level=high",
        )
        self.assertEqual(frontend_scripts["lint"], "eslint . --max-warnings=0")
        self.assertIn("npm sbom --omit=dev", frontend_scripts["sbom:production"])
        self.assertIn("--package-lock-only", frontend_scripts["sbom:production"])
        self.assertIn("--sbom-format=cyclonedx", frontend_scripts["sbom:production"])
        for command in (
            "npm run audit:all",
            "npm run sbom:production",
            "npm run check:deployment",
            "npm run check:artifacts",
            "npm run check:perf",
        ):
            self.assertIn(command, workflow)
        self.assertLess(
            workflow.index("npm run sbom:production"),
            workflow.index("npm run audit:all"),
        )
        self.assertLess(
            workflow.index("Upload production dependency SBOM"),
            workflow.index("npm run audit:all"),
        )
        self.assertEqual(
            workflow.count(
                "actions/upload-artifact@043fb46d1a93c77aae656e7c1c64a875d1fc6a0a"
            ),
            3,
        )
        self.assertIn("path: frontend/coverage", workflow)
        self.assertIn("path: frontend/test-results", workflow)
        self.assertIn("path: frontend/frontend-sbom.cdx.json", workflow)


if __name__ == "__main__":
    unittest.main()
