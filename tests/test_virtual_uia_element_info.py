import ast
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


def _load_basic_grounding_module():
    module_path = (
        Path(__file__).resolve().parents[1]
        / "ufo"
        / "automator"
        / "ui_control"
        / "grounding"
        / "basic.py"
    )
    stub_target = types.ModuleType("ufo.agents.processors.schemas.target")
    stub_target.TargetInfo = object
    stub_llm = types.ModuleType("ufo.llm.base")
    stub_llm.BaseService = object

    with patch.dict(
        sys.modules,
        {
            "ufo": types.ModuleType("ufo"),
            "ufo.agents": types.ModuleType("ufo.agents"),
            "ufo.agents.processors": types.ModuleType("ufo.agents.processors"),
            "ufo.agents.processors.schemas": types.ModuleType("ufo.agents.processors.schemas"),
            "ufo.agents.processors.schemas.target": stub_target,
            "ufo.llm": types.ModuleType("ufo.llm"),
            "ufo.llm.base": stub_llm,
        },
    ):
        spec = importlib.util.spec_from_file_location("basic_grounding_under_test", module_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    return mod, module_path


class TestVirtualUIAElementInfo(unittest.TestCase):
    def test_virtual_uia_element_info_overrides_enabled_visible_and_deduplicates_rectangle(self):
        mod, module_path = _load_basic_grounding_module()
        mod.RECT = lambda x0, y0, x1, y1: (x0, y0, x1, y1)

        elem = mod.VirtualUIAElementInfo("Button", "Submit", 10, 20, 110, 60)
        self.assertEqual(elem.rectangle, (10, 20, 110, 60))
        self.assertTrue(elem.enabled)
        self.assertTrue(elem.visible)

        tree = ast.parse(module_path.read_text(encoding="utf-8"))
        cls_node = next(
            n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "VirtualUIAElementInfo"
        )
        prop_names = [n.name for n in cls_node.body if isinstance(n, ast.FunctionDef)]
        self.assertEqual(prop_names.count("rectangle"), 1)
        self.assertIn("enabled", prop_names)
        self.assertIn("visible", prop_names)


if __name__ == "__main__":
    unittest.main()
