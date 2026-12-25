"""The container files agree with each other and with the tools they call. No Docker daemon needed."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DockerfileTest(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    def test_the_base_is_pinned_by_tag_and_digest(self):
        self.assertRegex(self.text, r"FROM python:3\.\d+-slim@sha256:[0-9a-f]{64} AS base")

    def test_there_is_a_cpu_and_a_gpu_target_and_cpu_is_the_default(self):
        stages = re.findall(r"^FROM \S+ AS (\w+)$", self.text, flags=re.M)
        self.assertIn("cpu", stages)
        self.assertIn("gpu", stages)
        self.assertEqual(stages[-1], "cpu")

    def test_a_model_is_never_copied_in_and_the_three_volumes_exist(self):
        self.assertNotIn("provision_model.py small", self.text)
        self.assertIn('VOLUME ["/models", "/config", "/media"]', self.text)
        self.assertIn("mkdir -p /app /models /config /media", self.text)

    def test_the_cpu_image_installs_the_pinned_speech_requirements(self):
        self.assertIn("pip install --no-cache-dir -r requirements-speech.txt", self.text)

    def test_the_gpu_target_names_the_cuda_libraries_on_the_library_path(self):
        self.assertIn("nvidia-cublas-cu12", self.text)
        self.assertIn("nvidia-cudnn-cu12", self.text)
        self.assertIn("LD_LIBRARY_PATH=", self.text)


class ComposeTest(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "compose.yaml").read_text(encoding="utf-8")

    def test_the_three_volumes_are_the_ones_the_tools_use(self):
        for line in (
            ":/models:ro",
            ":/config",
            ":/media:ro",
        ):
            self.assertIn(line, self.text)
        self.assertIn("--state /config/state", self.text)

    def test_the_service_is_offline_and_built_from_the_cpu_target(self):
        self.assertIn("network_mode: none", self.text)
        self.assertIn("target: cpu", self.text)

    def test_the_healthcheck_runs_the_install_check_against_the_model_volume(self):
        self.assertIn("tools/check_install.py", self.text)
        self.assertIn("--model /models/", self.text)

    def test_the_environment_names_the_model_the_healthcheck_uses(self):
        self.assertIn("CAPTIONARR_MODEL", self.text)
        self.assertIn("/models/${CAPTIONARR_MODEL:-small}", self.text)


class DockerignoreTest(unittest.TestCase):
    def test_host_folders_and_state_never_enter_the_build_context(self):
        lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        for name in ("models", "config", "media", "state"):
            self.assertIn(name, lines)


class InstallPageTest(unittest.TestCase):
    def test_the_page_documents_the_container_path_with_the_same_paths(self):
        page = (ROOT / "docs/install.md").read_text(encoding="utf-8")
        self.assertIn("docker build -t captionarr:cpu .", page)
        self.assertIn("docker compose up -d", page)
        self.assertIn("/models", page)
        self.assertIn("/config", page)
        self.assertIn("what leaves the machine", page.lower())
        self.assertIn("nothing, until a provider is enabled", page.lower())


if __name__ == "__main__":
    unittest.main()
