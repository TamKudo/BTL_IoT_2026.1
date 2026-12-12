"""ML-07 checks use independent synthetic event fixtures, never local exports."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import joblib
import numpy as np
from jsonschema import Draft202012Validator

from ml.train import (
    CLASSES,
    FEATURE_NAMES,
    MODEL_VERSION,
    ROOT,
    feature_matrix,
    load_dataset,
    main,
    metrics,
    predict_snapshot,
    train,
    write_run,
)


class MLTrainTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / "input"
        self.directory.mkdir()
        self.output = self.directory.parent / "run"
        self.rows, events = [], []
        split = {
            f"{part}_{suffix}": []
            for part in ("train", "test")
            for suffix in ("event_ids", "label_ids")
        }
        split.update(
            method="local_day",
            timezone="Asia/Ho_Chi_Minh",
            train_groups=["2026-12-02"],
            test_groups=["2026-12-03"],
        )
        for part, repeats, day in [("train", 2, "02"), ("test", 1, "03")]:
            for index, label in enumerate(CLASSES):
                for repeat in range(repeats):
                    key = f"E_{part}_{index}_{repeat}"
                    label_ids = [f"L_{part}_{index}_{repeat}"]
                    end = f"2026-12-{day}T01:{index:02d}:50.000Z"
                    snapshot = {
                        "as_of": end,
                        "values": dict.fromkeys(FEATURE_NAMES, None),
                    }
                    snapshot["values"].update(
                        pm25_peak=20.0 + index * 50 + repeat,
                        pm25_delta=10.0,
                        duration_s=50.0,
                        valid_sample_ratio=1.0,
                    )
                    event = {
                        "event_key": key,
                        "home_id": "H01",
                        "room_id": "R01",
                        "node_id": "N01",
                        "start_at": f"2026-12-{day}T01:{index:02d}:00.000Z",
                        "detected_at": f"2026-12-{day}T01:{index:02d}:02.000Z",
                        "end_at": end,
                        "trigger": "pm25",
                        "baseline_pm25": 10.0,
                        "source_label": label,
                        "split": part,
                        "eligible": True,
                        "label_ids": label_ids,
                    }
                    events.append(event)
                    self.rows.append(
                        {
                            **{
                                field: event[field]
                                for field in (
                                    "event_key",
                                    "home_id",
                                    "room_id",
                                    "node_id",
                                    "label_ids",
                                    "source_label",
                                    "split",
                                )
                            },
                            "feature_version": "features_v1",
                            "features": snapshot,
                            "window_s": None,
                            "as_of": end,
                            "status": "available",
                        }
                    )
                    split[f"{part}_event_ids"].append(key)
                    split[f"{part}_label_ids"].extend(label_ids)
        self.metadata = {
            "preparation_version": "ml06-v1",
            "feature_version": "features_v1",
            "dataset_version": "synthetic-unit-v1",
            "dataset_kind": "synthetic",
            "ready_for_training": True,
            "code_sha256": {
                name: sha256((ROOT / name).read_bytes()).hexdigest()
                for name in (
                    "ml/dataset.py",
                    "ml/features.py",
                    "ml/detector.py",
                    "ml/readings.py",
                    "contracts/v1.schema.json",
                )
            },
            "events": events,
            "split": split,
            "warnings": ["Synthetic unit data."],
            "source_files": {},
        }
        self.save()

    def save(self):
        data = "".join(json.dumps(row) + "\n" for row in self.rows).encode()
        (self.directory / "samples.jsonl").write_bytes(data)
        self.metadata["samples_file"] = {
            "path": "samples.jsonl",
            "count": len(self.rows),
            "sha256": sha256(data).hexdigest(),
        }
        (self.directory / "dataset.json").write_text(
            json.dumps(self.metadata), encoding="utf-8"
        )

    def test_train_reproducible_contract_outputs_and_reload(self):
        original = deepcopy(self.rows)
        model, report, predictions = train(self.directory)
        self.assertEqual(self.rows, original)
        self.assertEqual(report["counts"]["train"], dict.fromkeys(CLASSES, 2))
        self.assertEqual(report["counts"]["test"], dict.fromkeys(CLASSES, 1))
        self.assertEqual(report["model_version"], MODEL_VERSION)
        self.assertEqual(model["feature_names"], list(FEATURE_NAMES))
        self.assertEqual(len(report["metrics"]["rule"]["confusion_matrix"]), 7)
        self.assertEqual(len(report["metrics"]["rule"]["confusion_matrix"][0]), 8)
        schema = json.loads((ROOT / "contracts/v1.schema.json").read_bytes())
        validator = Draft202012Validator({**schema, "$ref": "#/$defs/predictionCreate"})
        for row in predictions:
            for method in ("rule", "rf"):
                validator.validate(row[method])
                self.assertIsNone(row[method]["confidence"])
                self.assertEqual(row[method]["decision_status"], "uncertain")
                self.assertIsNone(row[method]["window_s"])
        write_run(self.output, model, report, predictions)
        restored = joblib.load(self.output / "model.joblib")
        for row in predictions:
            self.assertEqual(
                predict_snapshot(restored, row["rf"]["features"]),
                row["rf"]["source_label"],
            )
        second_model, second_report, second_predictions = train(self.directory)
        self.assertEqual(report, second_report)
        self.assertEqual(predictions, second_predictions)
        write_run(self.output, second_model, second_report, second_predictions)
        saved = json.loads((self.output / "report.json").read_bytes())
        for name, digest in saved["artifacts"].items():
            self.assertEqual(
                sha256((self.output / name).read_bytes()).hexdigest(), digest
            )

    def test_medians_and_active_features_fit_only_on_train(self):
        # Train-only missing values must be imputed from train; test extremes
        # and a feature first appearing at test time cannot alter the estimator.
        self.rows[0]["features"]["values"]["pm25_peak"] = None
        self.save()
        model, _, _ = train(self.directory)
        before = model["pipeline"]["imputer"].statistics_.copy()
        expected = np.median(
            [
                row["features"]["values"]["pm25_peak"]
                for row in self.rows
                if row["split"] == "train"
                and row["features"]["values"]["pm25_peak"] is not None
            ]
        )
        self.assertEqual(before[0], expected)
        for row in self.rows:
            if row["split"] == "test":
                row["features"]["values"].update(pm25_peak=1e12, co2_delta=1234.0)
        self.save()
        changed, _, _ = train(self.directory)
        np.testing.assert_array_equal(
            changed["pipeline"]["imputer"].statistics_, before
        )
        self.assertNotIn("co2_delta", changed["active_features"])
        self.assertIn("co2_delta", changed["feature_names"])
        self.assertEqual(
            changed["pipeline"]["imputer"].indicator_.features_.tolist(), [0]
        )

    def test_unknown_counts_as_error_and_matrix_keeps_it(self):
        result = metrics(CLASSES, [CLASSES[0]] + ["unknown"] * 6)
        self.assertAlmostEqual(result["macro_f1"], 1 / 7)
        self.assertEqual(sum(row[-1] for row in result["confusion_matrix"]), 6)
        self.assertEqual(result["unknown_count"], 6)

    def test_nulls_and_zero_are_distinct_and_all_missing_inference_abstains(self):
        model, _, _ = train(self.directory)
        snapshot = deepcopy(self.rows[0]["features"])
        snapshot["values"] = dict.fromkeys(FEATURE_NAMES, None)
        self.assertEqual(predict_snapshot(model, snapshot), "unknown")
        snapshot["values"]["pm25_peak"] = 0.0
        matrix = feature_matrix([snapshot])
        self.assertEqual(matrix[0, 0], 0.0)
        self.assertTrue(np.isnan(matrix[0, 1]))
        for value in (float("nan"), float("inf"), True, "1"):
            snapshot["values"]["pm25_peak"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                feature_matrix([snapshot])

    def test_reject_corrupt_hash_count_and_stale_feature_code(self):
        original = deepcopy(self.metadata)
        for mutation in ("hash", "count", "code", "version", "ready"):
            self.metadata = deepcopy(original)
            if mutation == "hash":
                self.metadata["samples_file"]["sha256"] = "bad"
            elif mutation == "count":
                self.metadata["samples_file"]["count"] += 1
            elif mutation == "code":
                self.metadata["code_sha256"]["ml/features.py"] = "bad"
            elif mutation == "version":
                self.metadata["feature_version"] = "features_v2"
            else:
                self.metadata["ready_for_training"] = False
            (self.directory / "dataset.json").write_text(
                json.dumps(self.metadata), encoding="utf-8"
            )
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                load_dataset(self.directory)

    def test_reject_event_and_label_leakage(self):
        original = deepcopy(self.metadata)
        for suffix in ("event_ids", "label_ids", "groups"):
            self.metadata = deepcopy(original)
            self.metadata["split"][f"test_{suffix}"].append(
                self.metadata["split"][f"train_{suffix}"][0]
            )
            self.save()
            with (
                self.subTest(suffix=suffix),
                self.assertRaisesRegex(ValueError, "overlap"),
            ):
                load_dataset(self.directory)

    def test_reject_bad_samples_and_missing_final(self):
        original = deepcopy(self.rows)
        for mutation in (
            "split",
            "label",
            "duplicate",
            "missing",
            "as_of",
            "unavailable",
            "extra_feature",
        ):
            self.rows = deepcopy(original)
            row = self.rows[0]
            if mutation == "split":
                row["split"] = "test"
            elif mutation == "label":
                row["source_label"] = CLASSES[-1]
            elif mutation == "duplicate":
                self.rows.append(deepcopy(row))
            elif mutation == "missing":
                self.rows.pop(0)
            elif mutation == "as_of":
                row["features"]["as_of"] = "2026-12-02T00:00:00.000Z"
            elif mutation == "unavailable":
                row.update(status="not_detected", features=None)
            else:
                row["features"]["values"]["source_label"] = row["source_label"]
            self.save()
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                load_dataset(self.directory)

    def test_no_training_features_or_empty_split_fails(self):
        original = deepcopy(self.rows)
        for row in self.rows:
            row["features"]["values"] = dict.fromkeys(FEATURE_NAMES, None)
        self.save()
        with self.assertRaisesRegex(ValueError, "No observed"):
            train(self.directory)
        self.rows = original
        self.metadata["split"]["train_event_ids"] = []
        self.save()
        with self.assertRaises(ValueError):
            train(self.directory)

    def test_cli_and_refusal_to_overwrite(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(
                main(["--input", str(self.directory), "--out", str(self.output)]), 0
            )
        self.assertEqual(json.loads(output.getvalue())["dataset_kind"], "synthetic")
        model, report, predictions = train(self.directory)
        before = (self.output / "report.json").read_bytes()
        report["dataset_version"] = "different-version"
        with self.assertRaises(FileExistsError):
            write_run(self.output, model, report, predictions)
        self.assertEqual((self.output / "report.json").read_bytes(), before)
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            main(["--input", str(self.directory), "--out", str(self.directory)])


if __name__ == "__main__":
    unittest.main()
