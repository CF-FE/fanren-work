"""No model, production ledger, or write to a supplied WAV."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import wave

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from audio_pace_policy import plan_direction

POLICY = dict(minimum_ratio_bps=7500, target_minimum_ratio_bps=9500,
              target_maximum_ratio_bps=10500)
STANDARD = dict(unit="han_character", reference_id="fixture", reference_units=10,
                reference_effective_frames=1000, reference_sample_rate_hz=1000,
                minimum_ratio_bps=9000,
                detector=dict(kind="frame_rms", threshold_pcm16="184", window_ms=10))


def clip(tmp_path, parts):
    p = tmp_path / "test.wav"
    with wave.open(str(p), "wb") as w:
        w.setparams((1, 2, 1000, 0, "NONE", "not compressed"))
        for frames, level in parts:
            w.writeframes(level.to_bytes(2, "little") * frames)
    return dict(wav=p, sha256=hashlib.sha256(p.read_bytes()).hexdigest())


@pytest.mark.parametrize("kind", ["frame_rms", "frame_peak", "sample_peak"])
def test_only_internal_long_intervals_count(tmp_path, kind):
    standard = dict(STANDARD, detector=dict(STANDARD["detector"], kind=kind))
    args = clip(tmp_path, [(250, 0), (400, 512), (800, 0), (400, 512), (300, 0)])
    result = plan_direction(standard, POLICY, 10, "沉声反问", **args)
    assert result["strategy"] == "link_phrases"
    assert result["low_intervals_frames"] == [(650, 1450)]
    assert result["simulated_seconds"] == 1
    assert result["measurement"]["effective_frames"] == 1600
    assert result["measurement"]["status"] == "below_minimum"
    assert result["draft_instruction"].startswith("沉声反问。")
    assert result["remaining_to_target_seconds"] == 0
    assert hashlib.sha256(args["wav"].read_bytes()).hexdigest() == args["sha256"]


def test_slow_articulation_and_invalid_inputs(tmp_path):
    args = clip(tmp_path, [(700, 512), (200, 0), (700, 512)])
    result = plan_direction(STANDARD, POLICY, 10, "解释", **args)
    assert result["strategy"] == "tighten_syllables"
    assert result["low_intervals_frames"] == []
    assert result["remaining_to_target_seconds"] > 0
    for opts in (dict(wav=args["wav"]), dict(args, sha256="0"*64), dict(args, retain_ms=0)):
        with pytest.raises(ValueError):
            plan_direction(STANDARD, POLICY, 10, "解释", **opts)


@pytest.mark.parametrize("level, expected", [(0, "check_source"), (512, "review_existing")])
def test_no_renewal_for_silence_or_current_pass(tmp_path, level, expected):
    result = plan_direction(STANDARD, POLICY, 9, "追问", **clip(tmp_path, [(1200, level)]))
    assert result["strategy"] == expected and result["draft_instruction"] is None
    assert STANDARD["minimum_ratio_bps"] == 9000
    if level:
        assert result["measurement"]["adjacent_listening_required"] is True


def test_cli_first_take(tmp_path):
    for name, value in (("policy", POLICY), ("standard", STANDARD)):
        (tmp_path / name).write_text(json.dumps(value))
    result = json.loads(subprocess.check_output([
        sys.executable, "-IB", str(SCRIPTS / "dialogue_pace.py"), "plan",
        "--standard", "standard", "--policy", "policy", "--units", "10",
        "--intent", "恭敬发问"], cwd=tmp_path))
    assert result["strategy"] == "first_take"
    assert result["target_seconds"] == [0.9524, 1.0526]
    assert result["project_max_seconds"] == 1.3333
    assert "1.0秒" in result["draft_instruction"]
