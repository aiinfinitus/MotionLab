"""Phase 10D — resolução de recursos do planner (dev + frozen)."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from planner import resources
from planner.resources import PlannerResourceError


class TestResourcePathDev(unittest.TestCase):
    def test_prompt_resolves_in_dev(self):
        p = resources.resource_path("planner/prompts/planner_v2.txt")
        self.assertTrue(os.path.isfile(p))
        self.assertIn("PROMPT_ID", resources.read_resource(
            "planner/prompts/planner_v2.txt"))

    def test_schema_resolves_in_dev(self):
        p = resources.resource_path(
            "planner/schema/storyboard_plan_v1.json")
        self.assertTrue(os.path.isfile(p))
        data = json.loads(resources.read_resource(
            "planner/schema/storyboard_plan_v1.json"))
        self.assertIn("asm-storyboard-plan-v1", data.get("$id", ""))

    def test_rejects_traversal_and_absolute(self):
        for bad in ("../outside.txt", "planner/../../x",
                    "..\\escape.txt", "/etc/passwd",
                    "C:/Windows/win.ini", "", None):
            with self.assertRaises(PlannerResourceError, msg=repr(bad)):
                resources.resource_path(bad)

    def test_missing_resource_fails_closed(self):
        with self.assertRaises(PlannerResourceError) as ctx:
            resources.resource_path("planner/prompts/nao_existe.txt")
        self.assertIn("ausente", str(ctx.exception))


class TestResourcePathFrozen(unittest.TestCase):
    """Simula runtime PyInstaller: sys.frozen + sys._MEIPASS."""

    def _frozen_tree(self, td):
        base = os.path.join(td, "_internal")
        for rel in ("planner/prompts/planner_v2.txt",
                    "planner/schema/storyboard_plan_v1.json"):
            src = resources.resource_path(rel)
            dst = os.path.join(base, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
        return base

    def test_frozen_resolves_under_meipass(self):
        with tempfile.TemporaryDirectory() as td:
            base = self._frozen_tree(td)
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "_MEIPASS", base,
                                      create=True):
                p = resources.resource_path(
                    "planner/prompts/planner_v2.txt")
                self.assertTrue(p.startswith(os.path.realpath(base)))
                self.assertIn("PROMPT_ID",
                              resources.read_resource(
                                  "planner/prompts/planner_v2.txt"))

    def test_frozen_missing_schema_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            base = self._frozen_tree(td)
            os.remove(os.path.join(
                base, "planner", "schema", "storyboard_plan_v1.json"))
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "_MEIPASS", base,
                                      create=True):
                with self.assertRaises(PlannerResourceError):
                    resources.resource_path(
                        "planner/schema/storyboard_plan_v1.json")

    def test_frozen_missing_prompt_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            base = self._frozen_tree(td)
            os.remove(os.path.join(
                base, "planner", "prompts", "planner_v2.txt"))
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "_MEIPASS", base,
                                      create=True):
                with self.assertRaises(PlannerResourceError):
                    resources.resource_path(
                        "planner/prompts/planner_v2.txt")


class TestSpecCoverage(unittest.TestCase):
    """build_desktop.spec deve empacotar os recursos do planner."""

    def test_spec_includes_planner_datas(self):
        spec_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "build_desktop.spec")
        spec = open(spec_path, encoding="utf-8").read()
        self.assertIn("planner_v2.txt", spec)
        self.assertIn("storyboard_plan_v1.json", spec)
        self.assertIn("planner/prompts", spec)
        self.assertIn("planner/schema", spec)
        self.assertIn("collect_submodules('planner')", spec)

    def test_spec_is_git_tracked(self):
        """10D-R — a fonte de build release-critical não pode depender
        de um arquivo ignorado: o spec deve estar versionado."""
        root = os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))
        gitignore = open(os.path.join(root, ".gitignore"),
                         encoding="utf-8").read()
        self.assertIn("!build_desktop.spec", gitignore)


if __name__ == "__main__":
    unittest.main()
