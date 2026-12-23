"""Regression checks for sanitized Gemini schema diagnostics."""
import unittest

from research.ai_reflection import INSTRUCTIONS, schema_rejection_code
from seiko_v3.engine import _confirmation, _signal


class SchemaDiagnosticsTests(unittest.TestCase):
    def test_known_failure_is_classified(self):
        self.assertEqual(
            schema_rejection_code(ValueError("Strategy outside approved research grammar")),
            "invalid_research_schema_design_grammar",
        )

    def test_unknown_failure_never_leaks_content(self):
        sensitive = "private-response-content-123"
        result = schema_rejection_code(ValueError(sensitive))
        self.assertEqual(result, "invalid_research_schema_unknown")
        self.assertNotIn(sensitive, result)

    def test_missing_fields_are_distinct(self):
        self.assertEqual(
            schema_rejection_code(ValueError("Missing or oversized experiment field")),
            "invalid_research_schema_experiment_fields",
        )


class V3PromptSemanticsTests(unittest.TestCase):
    def test_instruction_describes_direction_and_distinct_windows(self):
        for text in (
            "strictement inférieure à 50 % sur les 20 rendements précédents",
            "au moins 50 % sur cette fenêtre",
            "inférieure à 60 % sur lookback_days",
            "conditionnent l'entrée, pas la conservation de la position",
            "dual_confirmation exige exactement deux confirmations",
        ):
            self.assertIn(text, INSTRUCTIONS)

    def test_ordinary_gate_is_entry_only_and_can_block_quiet_market(self):
        closes = tuple(100 * 1.0015 ** i for i in range(61))
        i = len(closes)
        spec = {"family": "volatility_gate", "lookback": 40, "threshold": .02}
        self.assertTrue(_confirmation("quiet_volatility", closes, i))
        self.assertFalse(_confirmation("active_volatility", closes, i))
        self.assertIsNotNone(_signal(spec, closes, i, False))
        active = dict(spec, confirmations=["active_volatility"])
        self.assertIsNone(_signal(active, closes, i, False))
        self.assertIsNotNone(_signal(active, closes, i, True))

    def test_active_gate_does_not_make_high_volatility_safe(self):
        closes = tuple(100 * 1.033 ** ((i + 1) // 2) * .976 ** (i // 2)
                       for i in range(61))
        i = len(closes)
        spec = {"family": "volatility_gate", "lookback": 40, "threshold": .02,
                "confirmations": ["active_volatility"]}
        self.assertTrue(_confirmation("active_volatility", closes, i))
        self.assertIsNotNone(_signal(spec, closes, i, False))
        extreme = tuple(100 * 1.05 ** ((i + 1) // 2) * .96 ** (i // 2)
                        for i in range(61))
        self.assertTrue(_confirmation("active_volatility", extreme, len(extreme)))
        self.assertIsNone(_signal(spec, extreme, len(extreme), False))


if __name__ == "__main__":
    unittest.main()
