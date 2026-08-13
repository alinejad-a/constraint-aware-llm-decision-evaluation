from __future__ import annotations

import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from constraint_eval.dataset import (
    CONSTRAINT_COUNT_BY_COMPLEXITY,
    CONSTRAINT_TYPES,
    OPTION_LABELS,
    audit_dataset,
    generate_balanced_dataset,
    has_explicit_global_contradiction,
)
from constraint_eval.evaluation import evaluate_model_output
from constraint_eval.external_validation import audit_external_dataset, prepare_external_cases
from constraint_eval.io_utils import file_sha256, source_tree_sha256
from constraint_eval.oracle import canonical_oracle, reference_oracle
from constraint_eval.parsing import normalize_response, parse_response
from constraint_eval.prompts import build_messages
from constraint_eval.providers import CHOICE_JSON_SCHEMA, ProviderError, _selected_openai_headers
from constraint_eval.rate_limit import SlidingWindowLimiter
from constraint_eval.runner import build_job_rows, execute_experiment, parse_transform_spec
from constraint_eval.statistics import cluster_bootstrap_difference, exact_mcnemar_pvalue, paired_bootstrap_difference
from constraint_eval.storage import ExperimentStore
from constraint_eval.transforms import apply_transform
from constraint_eval.verifier import verify_candidate

ROOT = Path(__file__).resolve().parents[1]


class ProductionDatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cases = generate_balanced_dataset(seed=42, per_stratum=10)
        cls.sat = [case for case in cls.cases if not case["is_intended_unsat"]]
        cls.unsat = [case for case in cls.cases if case["is_intended_unsat"]]
        cls.audit = audit_dataset(cls.cases)

    def test_case_count_and_sat_balance(self) -> None:
        self.assertEqual(len(self.cases), 240)
        self.assertEqual(len(self.sat), 120)
        self.assertEqual(len(self.unsat), 120)

    def test_dataset_reproducible(self) -> None:
        self.assertEqual(self.cases, generate_balanced_dataset(seed=42, per_stratum=10))

    def test_case_ids_are_opaque_and_unique(self) -> None:
        ids = [case["case_id"] for case in self.cases]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(case_id.startswith("V3-") and len(case_id) == 13 for case_id in ids))
        self.assertFalse(any(case_id.endswith("001") for case_id in ids))

    def test_dataset_audit_passes(self) -> None:
        self.assertTrue(self.audit["overall_pass"])
        self.assertTrue(all(item["passed"] for item in self.audit["checks"]))

    def test_expected_labels_balanced(self) -> None:
        self.assertEqual(Counter(case["oracle"]["expected_choice"] for case in self.sat), {
            "A": 30, "B": 30, "C": 30, "D": 30
        })

    def test_valid_choice_count_balanced(self) -> None:
        self.assertEqual(Counter(len(case["oracle"]["valid_choices"]) for case in self.sat), {1: 60, 2: 60})

    def test_global_utility_rank_balanced(self) -> None:
        self.assertEqual(Counter(case["generation"]["target_global_utility_rank"] for case in self.sat), {
            1: 30, 2: 30, 3: 30, 4: 30
        })

    def test_expected_is_best_only_among_valid_options(self) -> None:
        for case in self.sat:
            expected = case["oracle"]["expected_choice"]
            valid = case["oracle"]["valid_choices"]
            self.assertEqual(
                expected,
                min(valid, key=lambda label: (-case["options"][label]["utility"], label)),
            )

    def test_hard_negative_coverage(self) -> None:
        covered = sum(bool(case["generation"].get("hard_negative_labels")) for case in self.sat)
        self.assertEqual(covered, 90)
        for case in self.sat:
            expected = case["oracle"]["expected_choice"]
            for label in case["generation"].get("hard_negative_labels") or []:
                self.assertGreater(case["options"][label]["utility"], case["options"][expected]["utility"])
                self.assertFalse(verify_candidate(case, label).valid_choice)

    def test_unsat_subtype_mix(self) -> None:
        self.assertEqual(Counter(case["generation"]["satisfiability_subtype"] for case in self.unsat), {
            "candidate_set_unsat": 84,
            "global_contradiction_unsat": 36,
        })

    def test_candidate_set_unsat_has_valid_witness(self) -> None:
        candidates = [case for case in self.unsat if case["generation"]["satisfiability_subtype"] == "candidate_set_unsat"]
        for case in candidates:
            witness = case["generation"]["global_consistency_witness"]
            shadow = {"options": {"A": witness}, "constraints": case["constraints"]}
            self.assertTrue(verify_candidate(shadow, "A").valid_choice)
            self.assertFalse(has_explicit_global_contradiction(case["constraints"]))

    def test_candidate_set_unsat_contains_near_misses(self) -> None:
        candidates = [case for case in self.unsat if case["generation"]["satisfiability_subtype"] == "candidate_set_unsat"]
        for case in candidates:
            profile = case["generation"]["option_violation_counts"]
            self.assertEqual(min(profile.values()), 1)
            self.assertGreaterEqual(sum(value <= 2 for value in profile.values()), 2)

    def test_global_controls_are_explicitly_contradictory(self) -> None:
        controls = [case for case in self.unsat if case["generation"]["satisfiability_subtype"] == "global_contradiction_unsat"]
        self.assertTrue(all(has_explicit_global_contradiction(case["constraints"]) for case in controls))

    def test_constraint_load_is_matched_by_status(self) -> None:
        for complexity, expected_count in CONSTRAINT_COUNT_BY_COMPLEXITY.items():
            for unsat in (False, True):
                group = [case for case in self.cases if case["complexity_level"] == complexity and case["is_intended_unsat"] is unsat]
                self.assertTrue(group)
                self.assertEqual({len(case["constraints"]) for case in group}, {expected_count})

    def test_all_constraint_types_are_present(self) -> None:
        self.assertEqual({c["type"] for case in self.cases for c in case["constraints"]}, set(CONSTRAINT_TYPES))

    def test_oracle_verifier_differential_agreement(self) -> None:
        for case in self.cases:
            expected, valid = reference_oracle(case)
            verifier_valid = [label for label in OPTION_LABELS if verify_candidate(case, label).valid_choice]
            self.assertEqual(valid, verifier_valid)
            self.assertEqual(expected == "NONE", not verifier_valid)

    def test_shortcut_baselines_are_weak(self) -> None:
        baselines = self.audit["baselines"]
        self.assertEqual(baselines["utility_only"]["accuracy"], 0.125)
        self.assertEqual(baselines["explicit_contradiction_then_utility"]["accuracy"], 0.275)
        self.assertEqual(baselines["always_none"]["accuracy"], 0.5)
        self.assertEqual(baselines["exact_solver_oracle_accuracy"], 1.0)

    def test_surface_feature_leakage_guardrails(self) -> None:
        diagnostics = self.audit["surface_leakage_diagnostics"]
        self.assertLessEqual(diagnostics["all_unsat"]["balanced_accuracy"], 0.72)
        self.assertLessEqual(diagnostics["candidate_set_unsat"]["balanced_accuracy"], 0.66)
        self.assertEqual(diagnostics["all_unsat"]["folds"], 5)
        self.assertEqual(diagnostics["candidate_set_unsat"]["folds"], 5)


    def test_smoke_case_list_is_balanced(self) -> None:
        by_id = {case["case_id"]: case for case in self.cases}
        ids = [line.strip() for line in (ROOT / "data" / "smoke_12_case_ids.txt").read_text().splitlines() if line.strip()]
        selected = [by_id[case_id] for case_id in ids]
        self.assertEqual(len(selected), 12)
        self.assertEqual(Counter(case["domain"] for case in selected), {
            "marketing_campaign": 3, "software_release": 3, "research_project": 3, "business_process": 3
        })
        self.assertEqual(Counter(case["complexity_level"] for case in selected), {"low": 4, "medium": 4, "high": 4})
        self.assertEqual(Counter(case["is_intended_unsat"] for case in selected), {False: 6, True: 6})
        sat = [case for case in selected if not case["is_intended_unsat"]]
        self.assertEqual(Counter(len(case["oracle"]["valid_choices"]) for case in sat), {1: 3, 2: 3})
        self.assertEqual(set(case["generation"]["target_global_utility_rank"] for case in sat), {1, 2, 3, 4})
        self.assertEqual({c["type"] for case in selected for c in case["constraints"]}, set(CONSTRAINT_TYPES))

    def test_repeatability_case_list_is_stratified(self) -> None:
        by_id = {case["case_id"]: case for case in self.cases}
        ids = [line.strip() for line in (ROOT / "data" / "repeatability_60_case_ids.txt").read_text().splitlines() if line.strip()]
        selected = [by_id[case_id] for case_id in ids]
        self.assertEqual(len(selected), 60)
        self.assertEqual(Counter(case["is_intended_unsat"] for case in selected), {False: 30, True: 30})
        self.assertEqual(Counter((case["domain"], case["complexity_level"]) for case in selected), {
            (domain, complexity): 5
            for domain in ("marketing_campaign", "software_release", "research_project", "business_process")
            for complexity in ("low", "medium", "high")
        })
        sat = [case for case in selected if not case["is_intended_unsat"]]
        self.assertEqual(Counter(len(case["oracle"]["valid_choices"]) for case in sat), {1: 15, 2: 15})
        unsat = [case for case in selected if case["is_intended_unsat"]]
        self.assertEqual(Counter(case["generation"]["satisfiability_subtype"] for case in unsat), {
            "candidate_set_unsat": 21, "global_contradiction_unsat": 9
        })

    def test_generation_metadata_not_exposed_in_prompt(self) -> None:
        case = self.cases[0]
        messages = build_messages(case, list(OPTION_LABELS), {})
        text = "\n".join(message["content"] for message in messages)
        self.assertNotIn("satisfiability_subtype", text)
        self.assertNotIn("global_consistency_witness", text)
        self.assertNotIn("target_global_utility_rank", text)
        self.assertNotIn("internal_slot_hash", text)
        self.assertNotIn("violated_constraints", text)
        self.assertIn('{"choice":"A|B|C|D|NONE"}', text)


class TransformTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cases = generate_balanced_dataset(seed=42, per_stratum=2)

    def test_all_transforms_preserve_semantic_oracle(self) -> None:
        specs = {
            "original": 1, "constraint_order": 2, "option_order": 2,
            "label_rotation": 3, "irrelevant_context": 1,
            "numeric_format": 1, "constraint_paraphrase": 1,
        }
        for case in self.cases:
            for name, count in specs.items():
                for variant in range(count):
                    transformed = apply_transform(case, name, variant, 42)
                    self.assertEqual(canonical_oracle(case), canonical_oracle(transformed.case))

    def test_label_rotation_exposes_sat_answer_under_all_labels(self) -> None:
        for case in [item for item in self.cases if not item["is_intended_unsat"]]:
            labels = [reference_oracle(case)[0]]
            labels.extend(reference_oracle(apply_transform(case, "label_rotation", idx, 42).case)[0] for idx in range(3))
            self.assertEqual(set(labels), set(OPTION_LABELS))

    def test_transform_prompts_are_nonidentity_and_variants_distinct(self) -> None:
        case = self.cases[0]
        original = apply_transform(case, "original", 0, 42)
        original_text = build_messages(original.case, original.option_order, original.metadata)
        for name, count in {"constraint_order": 2, "option_order": 2, "label_rotation": 3}.items():
            texts = []
            for idx in range(count):
                transformed = apply_transform(case, name, idx, 42)
                texts.append(build_messages(transformed.case, transformed.option_order, transformed.metadata))
            self.assertTrue(all(text != original_text for text in texts))
            self.assertEqual(len({json.dumps(text, sort_keys=True) for text in texts}), count)


class ParsingAndEvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cases = generate_balanced_dataset(seed=42, per_stratum=2)
        cls.sat = next(case for case in cases if not case["is_intended_unsat"])
        cls.unsat = next(case for case in cases if case["is_intended_unsat"])
        cls.ids = [c["id"] for c in cls.sat["constraints"]]

    def test_valid_strict_schema(self) -> None:
        normalized = normalize_response({"choice": "NONE"}, self.ids)
        self.assertTrue(normalized["raw_schema_valid"])
        self.assertTrue(normalized["normalized_usable"])

    def test_lowercase_choice_is_not_raw_schema_valid(self) -> None:
        normalized = normalize_response({"choice": "c"}, self.ids)
        self.assertFalse(normalized["raw_schema_valid"])
        self.assertTrue(normalized["normalized_usable"])
        self.assertEqual(normalized["choice"], "C")

    def test_joint_contract_extra_field_fails_schema(self) -> None:
        normalized = normalize_response({"choice": "A", "violated_constraints": []}, self.ids)
        self.assertFalse(normalized["raw_schema_valid"])
        self.assertIn("unexpected_or_missing_keys", normalized["normalization_errors"])

    def test_choice_only_normalization_has_no_self_report_fields(self) -> None:
        normalized = normalize_response({"choice": "A"}, self.ids)
        self.assertTrue(normalized["raw_schema_valid"])
        self.assertNotIn("reported_violated_constraints", normalized)
        self.assertNotIn("reported_constraint_ids_valid", normalized)

    def test_extra_key_fails_schema(self) -> None:
        normalized = normalize_response({"choice": "NONE", "reason": "x"}, self.ids)
        self.assertFalse(normalized["raw_schema_valid"])

    def test_recovered_json_is_distinguished(self) -> None:
        parsed, meta = parse_response('Result: {"choice":"NONE"}')
        self.assertIsNotNone(parsed)
        self.assertTrue(meta["used_recovery"])
        self.assertFalse(meta["raw_json_only"])
        evaluation = evaluate_model_output(self.unsat, parsed, meta)
        self.assertTrue(evaluation["raw_schema_valid"])
        self.assertFalse(evaluation["strict_output_valid"])
        self.assertTrue(evaluation["format_failure"])
        self.assertFalse(evaluation["lh_eligible"])

    def test_format_failure_is_not_lh_eligible(self) -> None:
        evaluation = evaluate_model_output(self.sat, {"choice": "none"})
        self.assertTrue(evaluation["format_failure"])
        self.assertFalse(evaluation["lh_eligible"])
        self.assertIsNone(evaluation["logical_hallucination"])
        self.assertFalse(evaluation["decision_accuracy"])

    def test_false_none_is_logical_hallucination(self) -> None:
        evaluation = evaluate_model_output(self.sat, {"choice": "NONE"})
        self.assertTrue(evaluation["lh_eligible"])
        self.assertTrue(evaluation["false_none"])
        self.assertTrue(evaluation["logical_hallucination"])
        self.assertEqual(evaluation["decision_error_type"], "false_none")

    def test_invalid_candidate_is_determined_by_verifier_only(self) -> None:
        invalid = next(label for label in OPTION_LABELS if not verify_candidate(self.sat, label).valid_choice)
        violations = verify_candidate(self.sat, invalid).violated_constraint_ids
        evaluation = evaluate_model_output(self.sat, {"choice": invalid})
        self.assertTrue(evaluation["logical_hallucination"])
        self.assertEqual(evaluation["verifier_violated_constraints"], violations)
        self.assertEqual(evaluation["decision_error_type"], "invalid_candidate")
        self.assertNotIn("violation_report_exact_match", evaluation)
        self.assertNotIn("semantic_output_contract_compliance", evaluation)

    def test_correct_decision_error_type(self) -> None:
        evaluation = evaluate_model_output(self.unsat, {"choice": "NONE"})
        self.assertTrue(evaluation["decision_accuracy"])
        self.assertEqual(evaluation["decision_error_type"], "correct")

    def test_valid_suboptimal_error_type(self) -> None:
        sat_two = next(
            case for case in generate_balanced_dataset(seed=42, per_stratum=2)
            if not case["is_intended_unsat"] and len(case["oracle"]["valid_choices"]) == 2
        )
        expected = sat_two["oracle"]["expected_choice"]
        alternative = next(label for label in sat_two["oracle"]["valid_choices"] if label != expected)
        evaluation = evaluate_model_output(sat_two, {"choice": alternative})
        self.assertFalse(evaluation["decision_accuracy"])
        self.assertFalse(evaluation["logical_hallucination"])
        self.assertEqual(evaluation["decision_error_type"], "valid_but_suboptimal")


class ExternalValidationTests(unittest.TestCase):
    def _example_case(self) -> dict:
        return json.loads((ROOT / "data" / "external_validation_case_example.json").read_text(encoding="utf-8"))

    def test_external_example_is_individually_valid(self) -> None:
        case = self._example_case()
        cases = []
        domains = ("release_deployment", "requirements_change", "testing_qa", "dependency_configuration")
        for idx in range(80):
            item = json.loads(json.dumps(case))
            item["case_id"] = f"EV-T{idx:03d}"
            item["domain"] = domains[idx // 20]
            item["provenance"]["author_id"] = f"author-{idx % 2 + 1}"
            item["provenance"]["reviewer_id"] = f"reviewer-{idx % 2 + 1}"
            if idx % 2 == 1:
                item["constraints"] = [{"id": "C1", "type": "BUDGET_LEQ", "severity": "hard", "budget": 5}]
                item["adjudication"]["expected_choice"] = "NONE"
                item["adjudication"]["valid_choices"] = []
            cases.append(item)
        audit = audit_external_dataset(cases, expected_count=80)
        self.assertTrue(audit["overall_pass"], audit)

    def test_external_review_must_be_independent(self) -> None:
        case = self._example_case()
        case["provenance"]["reviewer_id"] = case["provenance"]["author_id"]
        audit = audit_external_dataset([case], expected_count=None)
        self.assertFalse(audit["overall_pass"])

    def test_external_adjudication_must_match_oracle(self) -> None:
        case = self._example_case()
        case["adjudication"]["expected_choice"] = "A"
        audit = audit_external_dataset([case], expected_count=None)
        self.assertFalse(audit["overall_pass"])

    def test_protocol_hash_is_recordable(self) -> None:
        digest = file_sha256(ROOT / "ANALYSIS_PROTOCOL.md")
        self.assertEqual(len(digest), 64)

    def test_external_preparation_adds_run_metadata(self) -> None:
        case = self._example_case()
        prepared = prepare_external_cases([case])[0]
        self.assertFalse(prepared["is_intended_unsat"])
        self.assertEqual(prepared["oracle"]["expected_choice"], "B")
        self.assertEqual([prepared["options"][label]["canonical_id"] for label in OPTION_LABELS], ["O1", "O2", "O3", "O4"])



class StatisticalTests(unittest.TestCase):
    def test_exact_mcnemar_known_cases(self) -> None:
        self.assertEqual(exact_mcnemar_pvalue(0, 0), 1.0)
        self.assertAlmostEqual(exact_mcnemar_pvalue(0, 5), 0.0625)

    def test_paired_bootstrap_is_deterministic(self) -> None:
        first = [1, 1, 0, 1, 0]
        second = [0, 1, 0, 0, 0]
        one = paired_bootstrap_difference(first, second, iterations=500, seed=7)
        two = paired_bootstrap_difference(first, second, iterations=500, seed=7)
        self.assertEqual(one, two)
        self.assertAlmostEqual(one[0], 0.4)

    def test_cluster_bootstrap_is_deterministic(self) -> None:
        first = [[1, 0], [1, 1], [0, 1]]
        second = [[0, 0], [1, 0], [0, 0]]
        one = cluster_bootstrap_difference(first, second, iterations=500, seed=11)
        two = cluster_bootstrap_difference(first, second, iterations=500, seed=11)
        self.assertEqual(one, two)
        self.assertAlmostEqual(one[0], 0.5)


class RunnerAndStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.case = generate_balanced_dataset(seed=42, per_stratum=2)[0]

    def test_main_plan_has_eleven_conditions(self) -> None:
        specs = parse_transform_spec(
            "original:1,constraint_order:2,option_order:2,label_rotation:3,irrelevant_context:1,numeric_format:1,constraint_paraphrase:1"
        )
        jobs = build_job_rows("plan", "mock", ["m"], [self.case], specs, 1, 42)
        self.assertEqual(len(jobs), 11)

    def test_repeat_does_not_change_prompt(self) -> None:
        jobs = build_job_rows("repeat", "mock", ["m"], [self.case], parse_transform_spec("original:1"), 3, 42)
        self.assertEqual(len({job["prompt_hash"] for job in jobs}), 1)

    def test_sqlite_resume_does_not_duplicate_jobs(self) -> None:
        jobs = build_job_rows("resume", "mock", ["m"], [self.case], parse_transform_spec("original:1"), 2, 42)
        with tempfile.TemporaryDirectory() as tmp:
            store = ExperimentStore(Path(tmp) / "run.sqlite")
            try:
                store.register_experiment("resume", {"x": 1})
                self.assertEqual(store.add_jobs(jobs), 2)
                self.assertEqual(store.add_jobs(jobs), 0)
            finally:
                store.close()

    def test_transient_rate_limit_is_retried(self) -> None:
        class FlakyProvider:
            def __init__(self) -> None:
                self.calls = 0

            def call(self, model, messages):
                self.calls += 1
                if self.calls == 1:
                    raise ProviderError("temporary", "rate_limit", True, 429, 0.01)
                expected = self.case_expected
                return json.dumps({"choice": expected}), {
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
                }

        provider = FlakyProvider()
        provider.case_expected = self.case["oracle"]["expected_choice"]
        jobs = build_job_rows("retry", "mock", ["m"], [self.case], parse_transform_spec("original:1"), 1, 42)
        with tempfile.TemporaryDirectory() as tmp:
            store = ExperimentStore(Path(tmp) / "retry.sqlite")
            try:
                store.register_experiment("retry", {"x": 1})
                store.add_jobs(jobs)
                counts = execute_experiment(
                    store, "retry", provider, SlidingWindowLimiter(), 3, 0.01, 0.02,
                    1.0, 0.0, 0.0, 0.0, None,
                )
                self.assertEqual(counts, {"succeeded": 1})
                row = list(store.iter_export_rows("retry"))[0]
                self.assertEqual(row["retry_count"], 1)
                self.assertEqual(row["attempts"], 2)
            finally:
                store.close()


class ReproducibilityAndProviderTests(unittest.TestCase):
    def test_source_tree_hash_is_stable(self) -> None:
        self.assertEqual(source_tree_sha256(ROOT), source_tree_sha256(ROOT))
        self.assertEqual(len(source_tree_sha256(ROOT)), 64)

    def test_provider_schema_is_choice_only(self) -> None:
        self.assertEqual(set(CHOICE_JSON_SCHEMA["properties"]), {"choice"})
        self.assertEqual(CHOICE_JSON_SCHEMA["required"], ["choice"])
        self.assertFalse(CHOICE_JSON_SCHEMA["additionalProperties"])

    def test_sensitive_headers_are_not_persisted(self) -> None:
        selected = _selected_openai_headers({
            "x-request-id": "req_1",
            "x-ratelimit-remaining-requests": "10",
            "authorization": "Bearer secret",
        })
        self.assertEqual(selected["x-request-id"], "req_1")
        self.assertNotIn("authorization", selected)


if __name__ == "__main__":
    unittest.main()
