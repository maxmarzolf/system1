"""Verify that scoring retains the actual model output for the Evolve UI."""

import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import types
import unittest
from unittest.mock import patch

import openevolve.evaluation_result  # Load OpenEvolve before temporary sys.modules patches.
import evaluator


class EvaluatorPreviewTests(unittest.TestCase):
    def test_answer_history_keeps_every_answered_question(self):
        reviews = [
            {"kind": "answer", "previous_response": json.dumps({"drills": [{"question": f"Question {index}"}]}),
             "previous_probe": f"Probe {index}", "correct": True}
            for index in range(5)
        ]
        self.assertEqual(
            [item["question"] for item in evaluator.answer_history(reviews)],
            [f"Question {index}" for index in range(5)],
        )

    def test_evaluation_uses_three_histories_without_a_fixed_skill_or_tags(self):
        drill = {
            "id": "slide-1", "title": "Window decision", "pattern": "Sliding Window",
            "skill": "Recognize a fixed-size window",
            "difficulty": "Med.", "question": "Which window approach fits this contiguous-range task?",
            "choices": [
                {"id": "A", "text": "Use a fixed-size window"},
                {"id": "B", "text": "Use a variable-size window"},
                {"id": "C", "text": "Use a prefix-sum lookup"},
                {"id": "D", "text": "Use a subsequence search"},
            ],
            "correctChoiceId": "A",
            "explanation": "The requested range has a prescribed width, so use a fixed-size window.",
        }
        requests = []
        models = []
        probes = ["Recognize a fixed-size window.", "Count valid window starts.",
                  "Identify when signed sums break two pointers."]

        def create(**kwargs):
            models.append(kwargs["model"])
            requests.append(json.loads(kwargs["messages"][1]["content"]))
            index = len(requests) - 1
            output = {**drill, "skill": probes[index],
                      "question": f"Which Sliding Window decision fits case {index + 1}?"}
            return types.SimpleNamespace(choices=[types.SimpleNamespace(
                message=types.SimpleNamespace(content=json.dumps({"nextProbe": probes[index], "drills": [output]})))])

        fake_openai = types.SimpleNamespace(OpenAI=lambda **_kwargs: types.SimpleNamespace(
            chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create))))
        with TemporaryDirectory() as directory:
            prompt = Path(directory) / "prompt.txt"
            prompt.write_text("Generate an MCQ")
            with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}), patch.dict(sys.modules, {"openai": fake_openai}):
                result = evaluator.evaluate(str(prompt))

        previews = json.loads(result.artifacts["mcq_previews"])
        self.assertEqual(len(previews), 3)
        self.assertEqual(len(requests), 3)
        self.assertEqual(models, ["gpt-5.4"] * 3)
        self.assertEqual(requests[0]["pattern"], "Sliding Window")
        self.assertNotIn("skillMap", requests[0])
        self.assertEqual(requests[0]["answerHistory"], [])
        self.assertTrue(requests[1]["answerHistory"][0]["correct"])
        self.assertFalse(requests[2]["answerHistory"][0]["correct"])
        self.assertEqual([item["nextProbe"] for item in previews], probes)
        self.assertTrue(all("tags" not in item["drill"] for item in previews))
        self.assertEqual(result.metrics["diversity_score"], 1.0)
        self.assertEqual(result.metrics["combined_score"], 1.0)

    def test_invalid_single_response_scores_zero(self):
        response = types.SimpleNamespace(choices=[types.SimpleNamespace(
            message=types.SimpleNamespace(content="not JSON"))])
        fake_openai = types.SimpleNamespace(OpenAI=lambda **_kwargs: types.SimpleNamespace(
            chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=lambda **_kwargs: response))))
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key", "TYPESAFE_API_KEY": "", "EVOLVE_FEEDBACK_PATH": ""}), \
                patch.dict(sys.modules, {"openai": fake_openai}):
            result = evaluator.evaluate_prompt("Generate a Sliding Window MCQ")
        previews = json.loads(result.artifacts["mcq_previews"])
        self.assertEqual(len(previews), 3)
        self.assertTrue(all(item["raw"] == "not JSON" and item["drill"] is None for item in previews))
        self.assertEqual(result.metrics["combined_score"], 0.0)

    def test_jev_score_is_part_of_openevolve_metric(self):
        response_text = json.dumps({"nextProbe": "Decide which boundary moves next.", "drills": [{
            "id": "one", "title": "Check the boundary", "pattern": "Sliding Window",
            "skill": "Choose which boundary moves next",
            "difficulty": "Med.", "question": "Which window boundary should move?",
            "choices": [{"id": key, "text": value} for key, value in zip("ABCD", (
                "Shrink left", "Expand right", "Reset both", "Stop now"))],
            "correctChoiceId": "A", "explanation": "Shrink from the left when the sum is too large.",
        }]})
        response = types.SimpleNamespace(choices=[types.SimpleNamespace(
            message=types.SimpleNamespace(content=response_text))])
        requests = []
        def create(**kwargs):
            requests.append(json.loads(kwargs["messages"][1]["content"]))
            return response
        fake_openai = types.SimpleNamespace(OpenAI=lambda **_kwargs: types.SimpleNamespace(
            chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create))))
        jev_result = {"model": "jev-latest", "score": 0.8, "scores": {"grounded": 0.8}}
        with TemporaryDirectory() as directory:
            prompt = Path(directory) / "prompt.txt"
            prompt.write_text("Generate an MCQ")
            review_path = Path(directory) / "reviews.json"
            review_path.write_text(json.dumps([{"pattern": "Sliding Window", "rating": "needs_work",
                                                "note": "Make distractors more plausible",
                                                "previous_prompt": "Generate an MCQ",
                                                "previous_response": "The old question",
                                                "review_jev": {"score": 0.4, "scores": {"distractors": 0.2}}},
                                               {"kind": "answer", "pattern": "Sliding Window",
                                                "choice_text": "Move right", "correct_choice_id": "A",
                                                "correct": False, "previous_probe": "Move left",
                                                "previous_response": response_text}]))
            with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key", "TYPESAFE_API_KEY": "test-jev-key",
                                              "EVOLVE_FEEDBACK_PATH": str(review_path)}), \
                    patch.dict(sys.modules, {"openai": fake_openai}), \
                    patch("jev_evaluator.judge_mcq", return_value=jev_result) as judge:
                result = evaluator.evaluate(str(prompt))

        self.assertEqual(judge.call_count, 3)
        self.assertEqual(result.metrics["jev_score"], 0.8)
        self.assertAlmostEqual(result.metrics["combined_score"],
                               round(0.35 * result.metrics["format_score"] + 0.55 * 0.8
                                     + 0.1 * result.metrics["diversity_score"], 4), places=4)
        self.assertIn("evaluation_notes", result.artifacts)
        notes = json.loads(result.artifacts["evaluation_notes"])
        self.assertEqual(notes["human_reviews"][0]["review_jev"]["scores"]["distractors"], 0.2)
        self.assertEqual(notes["human_reviews"][0]["previous_response"], "The old question")
        self.assertEqual(requests[0]["answerHistory"][0]["question"], "Which window boundary should move?")
        self.assertEqual(requests[0]["answerHistory"][0]["selectedChoice"], "Move right")
        self.assertEqual(judge.call_args_list[0].kwargs["prior_questions"], requests[0]["answerHistory"])
        self.assertEqual(judge.call_args_list[1].kwargs["prior_questions"], requests[1]["answerHistory"])

    def test_weak_history_fit_caps_variety_even_for_different_probe_text(self):
        calls = []

        def create(**_kwargs):
            index = len(calls)
            calls.append(index)
            drill = {
                "id": f"case-{index}", "title": "Window decision", "pattern": "Sliding Window",
                "skill": f"Decision {index}", "difficulty": "Med.",
                "question": f"Which window decision is correct in case {index}?",
                "choices": [{"id": key, "text": text} for key, text in zip("ABCD", ("First", "Second", "Third", "Fourth"))],
                "correctChoiceId": "A", "explanation": "The first choice follows the stated window condition.",
            }
            content = json.dumps({"nextProbe": f"Test window decision {index}.", "drills": [drill]})
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(content=content))])

        fake_openai = types.SimpleNamespace(OpenAI=lambda **_kwargs: types.SimpleNamespace(
            chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create))))

        def judge(_prompt, case, _raw, _reviews, *, prior_questions):
            score = 0.4 if case["caseLabel"] == "After a shortest-window miss" else 0.9
            return {"model": "jev-test", "score": 0.8,
                    "scores": {"novelty": score} if prior_questions else {"grounded": 0.8}}

        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key", "TYPESAFE_API_KEY": "test-key",
                                          "EVOLVE_FEEDBACK_PATH": ""}), \
                patch.dict(sys.modules, {"openai": fake_openai}), \
                patch("jev_evaluator.judge_mcq", side_effect=judge):
            result = evaluator.evaluate_prompt("Generate Sliding Window MCQs")

        self.assertEqual(result.metrics["diversity_score"], 0.4)


if __name__ == "__main__":
    unittest.main()
