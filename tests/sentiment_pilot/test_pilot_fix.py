"""Focused checks for the sentiment-pilot fix. No model is trained and no saved
artifact is read or written: predict.py is run against a stand-in model that
simply echoes the text it receives (SYNTHETIC test object)."""
import runpy
import sys
from pathlib import Path

import pytest

PILOT = Path(__file__).resolve().parents[2] / "sentiment_pilot"
sys.path.insert(0, str(PILOT))

import train  # noqa: E402
import train_masked  # noqa: E402


class EchoPipeline:
    def predict(self, texts):
        return texts


def run_predict(monkeypatch, capsys, bundle, *extra):
    import joblib
    monkeypatch.setattr(joblib, "load", lambda path: bundle)
    monkeypatch.setattr(sys, "argv", ["predict.py", "--target", "AAPL",
                                      "--headline", "Apple beats estimates", *extra])
    runpy.run_path(str(PILOT / "predict.py"), run_name="__main__")
    return capsys.readouterr().out.strip()


def test_experiments_have_separate_default_outputs_and_metadata():
    assert train.DEFAULT_OUTPUT == "artifacts"
    assert train_masked.DEFAULT_OUTPUT == "artifacts_masked"
    assert (train.EXPERIMENT, train.PREPROCESSING) == ("original_company_names", "original")
    assert (train_masked.EXPERIMENT, train_masked.PREPROCESSING) == ("company_names_masked", "masked")
    for mod in (train, train_masked):
        src = Path(mod.__file__).read_text()
        assert "default=ROOT / DEFAULT_OUTPUT" in src
        assert "'preprocessing': PREPROCESSING" in src and "'experiment': EXPERIMENT" in src


def test_predict_uses_recorded_masked_preprocessing(monkeypatch, capsys):
    out = run_predict(monkeypatch, capsys, {"pipeline": EchoPipeline(), "preprocessing": "masked"})
    assert out == "Target company: TARGET_COMPANY. Headline: TARGET_COMPANY beats estimates"


def test_predict_uses_original_when_recorded(monkeypatch, capsys):
    out = run_predict(monkeypatch, capsys, {"pipeline": EchoPipeline(), "preprocessing": "original"})
    assert out == "Target company: Apple. Headline: Apple beats estimates"


def test_old_bundle_requires_explicit_choice(monkeypatch, capsys):
    with pytest.raises(SystemExit):
        run_predict(monkeypatch, capsys, {"pipeline": EchoPipeline()})
    out = run_predict(monkeypatch, capsys, {"pipeline": EchoPipeline()}, "--preprocessing", "masked")
    assert "TARGET_COMPANY beats" in out


def test_conflicting_choice_is_refused(monkeypatch, capsys):
    with pytest.raises(SystemExit):
        run_predict(monkeypatch, capsys, {"pipeline": EchoPipeline(), "preprocessing": "masked"},
                    "--preprocessing", "original")


def test_sentiment_module_refuses_wrong_model(tmp_path):
    """The masked model (or any other file) must be rejected by checksum."""
    sys.path.insert(0, str(PILOT.parent / "src"))
    from text_pipeline import sentiment
    fake = tmp_path / "model.joblib"
    fake.write_bytes(b"not the baseline")
    with pytest.raises(SystemExit, match="checksum"):
        sentiment.verify_headline_model(fake)
    masked = PILOT / "artifacts_masked" / "sentiment_baseline.joblib"
    if masked.exists():   # local only; artifacts are git-ignored
        with pytest.raises(SystemExit, match="checksum"):
            sentiment.verify_headline_model(masked)


def test_sentiment_module_accepts_saved_baseline():
    sys.path.insert(0, str(PILOT.parent / "src"))
    from text_pipeline import sentiment
    path = PILOT / "artifacts" / "sentiment_baseline.joblib"
    if not path.exists():
        pytest.skip("saved baseline not present (git-ignored)")
    bundle, info = sentiment.verify_headline_model(path)
    assert info["model_sha256"] == sentiment.EXPECTED_MODEL_SHA256 and info["preprocessing"] == "original"
