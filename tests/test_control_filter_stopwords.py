import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


def _load_control_filter_module():
    module_path = (
        Path(__file__).resolve().parents[1]
        / "ufo"
        / "automator"
        / "ui_control"
        / "control_filter.py"
    )
    spec = importlib.util.spec_from_file_location("control_filter", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestRemoveStopwords(unittest.TestCase):
    def test_remove_stopwords_filters_out_stopwords_case_insensitively(self):
        fake_nltk_corpus = types.ModuleType("nltk.corpus")
        fake_stopwords = types.SimpleNamespace(
            words=lambda lang: ["the", "in", "a", "and", "to"]
        )
        fake_nltk_corpus.stopwords = fake_stopwords
        fake_nltk = types.ModuleType("nltk")
        fake_nltk.corpus = fake_nltk_corpus

        with patch.dict(
            sys.modules, {"nltk": fake_nltk, "nltk.corpus": fake_nltk_corpus}
        ):
            mod = _load_control_filter_module()
            result = mod.BasicControlFilter.remove_stopwords(
                ["Save", "the", "document", "IN", "Excel"]
            )
            self.assertEqual(result, ["Save", "document", "Excel"])


if __name__ == "__main__":
    unittest.main()
