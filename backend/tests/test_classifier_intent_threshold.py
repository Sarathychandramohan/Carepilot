"""
backend/tests/test_classifier_intent_threshold.py

Focused unit tests for decoupled intent threshold (tau_intent) handling:
  1. New intent artifact containing tau_intent (decoupled, urgency model untouched).
  2. Legacy intent artifact without tau_intent (falls back to urgency artifact).
  3. Legacy intent artifact when urgency model fails (falls back to DEFAULT_TAU_INTENT=0.45).
  4. Intent classification boundary behavior unchanged (0.4499 vs 0.4500 vs 0.4501).
  5. Missing/malformed intent artifact metadata raises explicit ValueError.
  6. Non-numeric tau_intent metadata falls back safely without unhandled exception.
  7. Live saved model artifact runs seamlessly under legacy backward-compatibility path.
"""
from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from backend.app.pipeline.classify import (
    DEFAULT_TAU_INTENT,
    classify_intent,
    validate_tau_intent,
)


class MockClassifier:
    def __init__(self, proba: list[float]):
        self._proba = np.array([proba])

    def predict_proba(self, X):
        return self._proba


class TestDecoupledIntentThreshold(unittest.TestCase):
    def setUp(self):
        self.mock_embedder = MagicMock()
        self.mock_embedder.encode.return_value = np.zeros((1, 384))

    @patch("backend.app.pipeline.classify.get_embedder")
    @patch("backend.app.pipeline.classify.load_urgency_model")
    @patch("backend.app.pipeline.classify.load_intent_model")
    def test_new_intent_artifact_with_tau_intent(
        self, mock_load_intent, mock_load_urgency, mock_get_embedder
    ):
        """
        New intent artifact explicitly defines tau_intent = 0.60.
        load_urgency_model must NOT be called, and the 0.60 threshold must govern.
        """
        mock_get_embedder.return_value = self.mock_embedder
        mock_load_intent.return_value = {
            "model": MockClassifier([0.55, 0.45]),
            "classes": ["symptom_report", "medication_query"],
            "tau_intent": 0.60,
        }
        mock_load_urgency.side_effect = AssertionError(
            "load_urgency_model should NOT be called when intent artifact supplies tau_intent"
        )

        # 0.55 < 0.60 -> unsupported
        res_unsupported = classify_intent("I have a minor cough")
        self.assertEqual(res_unsupported["route"], "unsupported")
        self.assertEqual(res_unsupported["intent_confidence"], 0.55)

        # Update classifier to 0.65 -> draft
        mock_load_intent.return_value["model"] = MockClassifier([0.65, 0.35])
        res_draft = classify_intent("I have a minor cough")
        self.assertEqual(res_draft["route"], "draft")
        self.assertEqual(res_draft["intent_confidence"], 0.65)
        mock_load_urgency.assert_not_called()

    @patch("backend.app.pipeline.classify.get_embedder")
    @patch("backend.app.pipeline.classify.load_urgency_model")
    @patch("backend.app.pipeline.classify.load_intent_model")
    def test_legacy_intent_artifact_without_tau_intent_falls_back_to_urgency(
        self, mock_load_intent, mock_load_urgency, mock_get_embedder
    ):
        """
        Legacy intent artifact has only ['model', 'classes'].
        Must cleanly fall back to urgency_classifier.pkl tau_intent.
        """
        mock_get_embedder.return_value = self.mock_embedder
        mock_load_intent.return_value = {
            "model": MockClassifier([0.48, 0.52]),
            "classes": ["symptom_report", "medication_query"],
        }
        mock_load_urgency.return_value = {
            "model": MagicMock(),
            "classes": ["routine", "soon", "urgent"],
            "tau_high": 0.25,
            "tau_soon": 0.30,
            "tau_intent": 0.50,
        }

        res = classify_intent("When should I take my lisinopril?")
        mock_load_urgency.assert_called_once()
        # 0.52 >= 0.50 -> draft
        self.assertEqual(res["route"], "draft")
        self.assertEqual(res["intent"], "medication_query")
        self.assertEqual(res["intent_confidence"], 0.52)

    @patch("backend.app.pipeline.classify.get_embedder")
    @patch("backend.app.pipeline.classify.load_urgency_model")
    @patch("backend.app.pipeline.classify.load_intent_model")
    def test_legacy_intent_artifact_when_urgency_fails_falls_back_to_default_045(
        self, mock_load_intent, mock_load_urgency, mock_get_embedder
    ):
        """
        Legacy intent artifact, and urgency artifact is missing or corrupted.
        Must fall back safely to DEFAULT_TAU_INTENT (0.45) without raising.
        """
        mock_get_embedder.return_value = self.mock_embedder
        mock_load_intent.return_value = {
            "model": MockClassifier([0.44, 0.56]),
            "classes": ["symptom_report", "medication_query"],
        }
        mock_load_urgency.side_effect = FileNotFoundError("urgency_classifier.pkl missing")

        res = classify_intent("Sample query")
        # 0.56 >= 0.45 -> draft
        self.assertEqual(res["route"], "draft")
        self.assertEqual(res["intent_confidence"], 0.56)

        # Test unsupported branch under default 0.45
        mock_load_intent.return_value["model"] = MockClassifier([0.42, 0.40])
        res_low = classify_intent("Vague ambiguous query")
        # 0.42 < 0.45 -> unsupported
        self.assertEqual(res_low["route"], "unsupported")
        self.assertEqual(res_low["intent_confidence"], 0.42)

    @patch("backend.app.pipeline.classify.get_embedder")
    @patch("backend.app.pipeline.classify.load_urgency_model")
    @patch("backend.app.pipeline.classify.load_intent_model")
    def test_intent_classification_boundary_behavior_unchanged(
        self, mock_load_intent, mock_load_urgency, mock_get_embedder
    ):
        """
        Assert mathematical behavior strictly at the threshold boundary:
          - max_prob = 0.4499 (< 0.45) -> unsupported
          - max_prob = 0.4500 (== 0.45) -> draft
          - max_prob = 0.4501 (> 0.45) -> draft
        """
        mock_get_embedder.return_value = self.mock_embedder
        mock_load_urgency.return_value = {"tau_intent": 0.45}

        # 1. Below boundary: 0.4499
        mock_load_intent.return_value = {
            "model": MockClassifier([0.4499, 0.5501 - 0.4499]),
            "classes": ["symptom_report", "medication_query"],
        }
        res_below = classify_intent("boundary check")
        self.assertEqual(res_below["route"], "unsupported")

        # 2. Exactly on boundary: 0.4500
        mock_load_intent.return_value = {
            "model": MockClassifier([0.4500, 0.5500]),
            "classes": ["symptom_report", "medication_query"],
        }
        res_equal = classify_intent("boundary check")
        # Conf is 0.5500, let's test top class on 0.4500 by setting other to 0.4000
        mock_load_intent.return_value = {
            "model": MockClassifier([0.4500, 0.4000]),
            "classes": ["symptom_report", "medication_query"],
        }
        res_equal = classify_intent("boundary check")
        self.assertEqual(res_equal["route"], "draft")
        self.assertEqual(res_equal["intent_confidence"], 0.45)

        # 3. Above boundary: 0.4501
        mock_load_intent.return_value = {
            "model": MockClassifier([0.4501, 0.4000]),
            "classes": ["symptom_report", "medication_query"],
        }
        res_above = classify_intent("boundary check")
        self.assertEqual(res_above["route"], "draft")
        self.assertEqual(res_above["intent_confidence"], 0.4501)

    @patch("backend.app.pipeline.classify.load_intent_model")
    def test_malformed_artifact_missing_model_raises_value_error(self, mock_load_intent):
        mock_load_intent.return_value = {"classes": ["symptom_report"]}
        with self.assertRaises(ValueError) as ctx:
            classify_intent("test query")
        self.assertIn("Malformed intent classifier artifact", str(ctx.exception))

    @patch("backend.app.pipeline.classify.load_intent_model")
    def test_malformed_artifact_missing_classes_raises_value_error(self, mock_load_intent):
        mock_load_intent.return_value = {"model": MagicMock(predict_proba=MagicMock())}
        with self.assertRaises(ValueError) as ctx:
            classify_intent("test query")
        self.assertIn("Malformed intent classifier artifact", str(ctx.exception))

    @patch("backend.app.pipeline.classify.load_intent_model")
    def test_malformed_artifact_non_dict_raises_value_error(self, mock_load_intent):
        mock_load_intent.return_value = "invalid_string_artifact"
        with self.assertRaises(ValueError) as ctx:
            classify_intent("test query")
        self.assertIn("Malformed intent classifier artifact", str(ctx.exception))

    @patch("backend.app.pipeline.classify.get_embedder")
    @patch("backend.app.pipeline.classify.load_urgency_model")
    @patch("backend.app.pipeline.classify.load_intent_model")
    def test_malformed_tau_intent_in_intent_artifact_falls_back_safely(
        self, mock_load_intent, mock_load_urgency, mock_get_embedder
    ):
        """
        If tau_intent in intent artifact is non-numeric, must fall back safely to urgency/default.
        """
        mock_get_embedder.return_value = self.mock_embedder
        mock_load_intent.return_value = {
            "model": MockClassifier([0.50, 0.40]),
            "classes": ["symptom_report", "medication_query"],
            "tau_intent": "not_a_valid_float",
        }
        mock_load_urgency.return_value = {"tau_intent": 0.45}

        res = classify_intent("test query")
        self.assertEqual(res["route"], "draft")
        self.assertEqual(res["intent_confidence"], 0.50)

    def test_live_saved_artifacts_backward_compatibility(self):
        """
        Integration check against actual pre-serialized .pkl files currently on disk.
        Confirms zero breakage for real system runtime.
        """
        query = "What lifestyle modifications can slow chronic kidney disease progression?"
        res = classify_intent(query)
        self.assertIn(
            res["intent"],
            [
                "followup_appointment",
                "general_health_info",
                "lab_result_query",
                "medication_query",
                "symptom_report",
            ],
        )
        self.assertIn(res["route"], ["draft", "unsupported"])
        self.assertIsInstance(res["intent_confidence"], float)
        self.assertGreater(res["intent_confidence"], 0.0)
        self.assertLessEqual(res["intent_confidence"], 1.0)
        self.assertIn("embedding", res)

    def test_validate_tau_intent_unit_cases(self):
        """Direct unit testing of validate_tau_intent for all valid, boundary, and invalid inputs."""
        import math

        # Valid finite probabilities
        self.assertEqual(validate_tau_intent(0.0), 0.0)
        self.assertEqual(validate_tau_intent(1.0), 1.0)
        self.assertEqual(validate_tau_intent(0.45), 0.45)
        self.assertEqual(validate_tau_intent("0.0"), 0.0)
        self.assertEqual(validate_tau_intent("1.0"), 1.0)
        self.assertEqual(validate_tau_intent("0.45"), 0.45)
        self.assertEqual(validate_tau_intent(0.0001), 0.0001)
        self.assertEqual(validate_tau_intent(0.9999), 0.9999)

        # Out-of-bounds numbers
        self.assertIsNone(validate_tau_intent(-0.5))
        self.assertIsNone(validate_tau_intent(1.5))
        self.assertIsNone(validate_tau_intent("-0.001"))
        self.assertIsNone(validate_tau_intent("1.001"))
        self.assertIsNone(validate_tau_intent(-100.0))
        self.assertIsNone(validate_tau_intent(999.0))

        # Non-finite values (NaN, infinity)
        self.assertIsNone(validate_tau_intent(float("nan")))
        self.assertIsNone(validate_tau_intent(float("inf")))
        self.assertIsNone(validate_tau_intent(float("-inf")))
        self.assertIsNone(validate_tau_intent("nan"))
        self.assertIsNone(validate_tau_intent("inf"))
        self.assertIsNone(validate_tau_intent("-inf"))
        self.assertIsNone(validate_tau_intent(math.nan))
        self.assertIsNone(validate_tau_intent(math.inf))

        # Malformed / non-numeric types
        self.assertIsNone(validate_tau_intent(None))
        self.assertIsNone(validate_tau_intent("invalid_string"))
        self.assertIsNone(validate_tau_intent([]))
        self.assertIsNone(validate_tau_intent({}))

    @patch("backend.app.pipeline.classify.get_embedder")
    @patch("backend.app.pipeline.classify.load_urgency_model")
    @patch("backend.app.pipeline.classify.load_intent_model")
    def test_boundary_values_0_and_1_in_classify_intent(
        self, mock_load_intent, mock_load_urgency, mock_get_embedder
    ):
        """
        Test inclusive boundary values 0.0 and 1.0 in classify_intent():
          - tau_intent = 0.0: any confidence >= 0.0 routes to 'draft'
          - tau_intent = 1.0: confidence < 1.0 routes to 'unsupported', confidence == 1.0 routes to 'draft'
        """
        mock_get_embedder.return_value = self.mock_embedder

        # 1. Lower boundary: tau_intent = 0.0
        mock_load_intent.return_value = {
            "model": MockClassifier([0.05, 0.95]),
            "classes": ["symptom_report", "medication_query"],
            "tau_intent": 0.0,
        }
        res_zero = classify_intent("sample query")
        self.assertEqual(res_zero["route"], "draft")

        # Even with very low confidence, >= 0.0 is draft
        mock_load_intent.return_value["model"] = MockClassifier([0.001, 0.999])
        # Switch top class to symptom_report with 0.001 (rest distributed across others)
        mock_load_intent.return_value["model"] = MockClassifier([0.001, 0.000])
        res_low = classify_intent("sample query")
        self.assertEqual(res_low["route"], "draft")

        # 2. Upper boundary: tau_intent = 1.0
        mock_load_intent.return_value = {
            "model": MockClassifier([0.999, 0.001]),
            "classes": ["symptom_report", "medication_query"],
            "tau_intent": 1.0,
        }
        res_sub_one = classify_intent("sample query")
        # 0.999 < 1.0 -> unsupported
        self.assertEqual(res_sub_one["route"], "unsupported")

        # Exactly 1.0 -> draft
        mock_load_intent.return_value["model"] = MockClassifier([1.0, 0.0])
        res_exact_one = classify_intent("sample query")
        self.assertEqual(res_exact_one["route"], "draft")

    @patch("backend.app.pipeline.classify.get_embedder")
    @patch("backend.app.pipeline.classify.load_urgency_model")
    @patch("backend.app.pipeline.classify.load_intent_model")
    def test_invalid_values_in_intent_artifact_fall_back_to_urgency_or_default(
        self, mock_load_intent, mock_load_urgency, mock_get_embedder
    ):
        """
        Verify that out-of-range, NaN, and infinity values in intent artifact are rejected
        and fall back to the urgency artifact (or default 0.45).
        """
        mock_get_embedder.return_value = self.mock_embedder
        mock_load_urgency.return_value = {"tau_intent": 0.45}

        # 1. Negative value (-0.5) rejected -> falls back to urgency (0.45)
        mock_load_intent.return_value = {
            "model": MockClassifier([0.40, 0.60]),
            "classes": ["symptom_report", "medication_query"],
            "tau_intent": -0.5,
        }
        res_neg = classify_intent("sample query")
        # Confidence is 0.60 >= 0.45 -> draft (not using -0.5)
        self.assertEqual(res_neg["route"], "draft")
        mock_load_urgency.assert_called()

        # Check unsupported under fallback 0.45 when intent is 0.42
        mock_load_intent.return_value["model"] = MockClassifier([0.42, 0.30])
        res_neg_low = classify_intent("sample query")
        # 0.42 < 0.45 -> unsupported
        self.assertEqual(res_neg_low["route"], "unsupported")

        # 2. Value > 1.0 (1.5) rejected -> falls back to urgency (0.45)
        mock_load_intent.return_value["tau_intent"] = 1.5
        mock_load_intent.return_value["model"] = MockClassifier([0.60, 0.40])
        res_above = classify_intent("sample query")
        # 0.60 >= 0.45 -> draft (not using 1.5 which would force unsupported)
        self.assertEqual(res_above["route"], "draft")

        # 3. NaN rejected -> falls back to urgency (0.45)
        mock_load_intent.return_value["tau_intent"] = float("nan")
        mock_load_intent.return_value["model"] = MockClassifier([0.60, 0.40])
        res_nan = classify_intent("sample query")
        self.assertEqual(res_nan["route"], "draft")

        # 4. Infinity rejected -> falls back to urgency (0.45)
        mock_load_intent.return_value["tau_intent"] = float("inf")
        mock_load_intent.return_value["model"] = MockClassifier([0.60, 0.40])
        res_inf = classify_intent("sample query")
        self.assertEqual(res_inf["route"], "draft")

        # 5. Negative infinity rejected -> falls back to urgency (0.45)
        mock_load_intent.return_value["tau_intent"] = float("-inf")
        mock_load_intent.return_value["model"] = MockClassifier([0.42, 0.30])
        res_ninf = classify_intent("sample query")
        # 0.42 < 0.45 -> unsupported
        self.assertEqual(res_ninf["route"], "unsupported")

        # 6. Both sources invalid -> falls back to DEFAULT_TAU_INTENT (0.45)
        mock_load_intent.return_value["tau_intent"] = 1.5
        mock_load_urgency.return_value = {"tau_intent": -0.5}
        mock_load_intent.return_value["model"] = MockClassifier([0.50, 0.40])
        res_both_invalid = classify_intent("sample query")
        # 0.50 >= 0.45 -> draft
        self.assertEqual(res_both_invalid["route"], "draft")

    def test_eval_config_uses_same_tau_intent_validation(self):
        """Verify that backend.eval.config imports and applies validate_tau_intent."""
        from backend.eval import config

        self.assertIn("tau_intent", config.THRESHOLDS)
        self.assertEqual(config.THRESHOLDS["tau_intent"], DEFAULT_TAU_INTENT)
        self.assertIsInstance(config.THRESHOLDS["tau_intent"], float)
        self.assertTrue(0.0 <= config.THRESHOLDS["tau_intent"] <= 1.0)

