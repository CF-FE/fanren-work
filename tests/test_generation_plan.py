"""Exercise whole-turn generation plans with frozen request fixtures."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audio_pace_policy import plan_generation


STANDARD = dict(unit="han_character", reference_id="C001", reference_units=47,
                reference_effective_frames=262800, reference_sample_rate_hz=24000,
                minimum_ratio_bps=8000, detector=dict(kind="sample_peak", threshold_pcm16="327.68"))
POLICY = dict(minimum_ratio_bps=7500, target_minimum_ratio_bps=9500, target_maximum_ratio_bps=10500)
ANCHOR = dict(character_id="C139", preset="Ryan", seed=960903, language="Chinese",
              model="Qwen-CustomVoice", model_revision="frozen-model-revision",
              spoken_text="昔年黑風閣早已有約。", instruct="請慢讀昔年黑風閣早已有約。",
              generation=dict(do_sample=True, top_p=0.9, max_new_tokens=480, non_streaming_mode=True),
              generation_plan={"role_style": {"tone": "calm", "cadence": "connected"}})


def planned(units=9, text="今日靈乳須按原約交付。", intent="冷靜交代要求", role_style=None,
            reference=None, profile=None, policy=POLICY):
    reference = deepcopy(ANCHOR) if reference is None else reference
    profile = {**ANCHOR, "tokens_per_second": "12.5", "max_new_tokens": 480, **(profile or {})}
    return plan_generation(STANDARD, policy, units, text=text, intent=intent, role_style=role_style,
                           reference=reference, profile=profile)


def test_inherits_only_role_styles_and_protected_generation_parameters():
    text = "今日靈乳須按原約交付。"
    source = deepcopy(ANCHOR)
    expected_source = deepcopy(ANCHOR)
    intent = "冷靜交代要求，慢讀 2.5 秒，「今日靈乳須按原約交付」，昔年黑風閣早已有約"
    result = planned(text=text, intent=intent, role_style={"cadence": "compact"}, reference=source)
    assert result["schema"] == "fanren.audio-generation-plan.v1"
    assert result["status"] == "ready"
    assert result["text_sha256"] == sha256(text.encode("utf-8")).hexdigest()
    assert result["voice"]["seed"] == ANCHOR["seed"]
    assert result["voice"]["preset"] == ANCHOR["preset"]
    assert result["role_style"] == {"tone": "calm", "cadence": "compact"}
    assert "语气沉稳" in result["draft_instruction"]
    assert "气口利落" in result["draft_instruction"]
    assert "冷靜交代要求" in result["draft_instruction"]
    assert "慢讀" not in result["draft_instruction"]
    assert "2.5" not in result["draft_instruction"]
    assert "昔年黑風閣早已有約" not in result["draft_instruction"]
    assert "今日靈乳須按原約交付" not in result["draft_instruction"]
    assert result["maximum_generation_calls"] == 1
    assert result["generation"] == {**ANCHOR["generation"], "max_new_tokens": 128}
    assert source == expected_source


def test_caps_are_dynamic_with_short_line_floor_and_reserved_termination():
    short = planned(units=3, text="且等等。")
    medium = planned(units=45, text="字" * 45)
    long = planned(units=105, text="字" * 105)
    assert short["generation"]["max_new_tokens"] == 128
    assert short["token_budget"]["planned_seconds"] == 10.16
    assert all(item["status"] == "ready" for item in (short, medium, long))
    assert short["generation"]["max_new_tokens"] < medium["generation"]["max_new_tokens"] < long["generation"]["max_new_tokens"]
    assert long["token_budget"]["capacity_seconds"] == 38.32
    assert long["token_budget"]["termination_tokens"] == 1
    infeasible = planned(units=180, text="字" * 180)
    assert infeasible["status"] == "resource_limit"
    assert infeasible["token_budget"]["required_tokens"] > 480 == infeasible["generation"]["max_new_tokens"]
    assert infeasible["maximum_generation_calls"] == 1


@pytest.mark.parametrize("profile,expected", [
    ({"max_new_tokens": 90}, 90), ({"min_new_tokens": 160}, 160),
    ({"min_new_tokens": 50}, 128), ({"tokens_per_second": 30}, 301),
])
def test_host_caps_and_safe_minimum_are_respected(profile, expected):
    plan = planned(text="先等等。", units=3, profile=profile)
    assert plan["generation"]["max_new_tokens"] == expected
    assert plan["status"] == ("resource_limit" if expected < 128 else "ready")


def test_existing_request_cap_is_not_raised_by_profile():
    source = deepcopy(ANCHOR)
    source["generation"]["max_new_tokens"] = 140
    plan = planned(units=60, text="字" * 60, reference=source, profile={"max_new_tokens": 480})
    assert plan["status"] == "resource_limit"
    assert plan["token_budget"]["hard_cap_tokens"] == plan["generation"]["max_new_tokens"] == 140


@pytest.mark.parametrize("profile", [
    {"seed": 960902}, {"seed": "960903"}, {"preset": "Eric"}, {"model_revision": "different"},
    {"tokens_per_second": 0}, {"tokens_per_second": True}, {"tokens_per_second": "NaN"},
    {"max_new_tokens": 1}, {"min_new_tokens": False},
])
def test_managed_identity_and_resource_mismatch_are_rejected(profile):
    with pytest.raises(ValueError):
        planned(profile=profile)


def test_policy_digest_binds_values_and_ignores_field_order():
    observed = planned()["policy_version"]
    reordered = dict(reversed(tuple(POLICY.items())))
    assert planned(policy=reordered)["policy_version"] == observed
    changed = {**POLICY, "minimum_ratio_bps": 8000}
    assert planned(policy=changed)["policy_version"] != observed
    with pytest.raises(ValueError):
        planned(policy={**POLICY, "minimum_ratio_bps": 9800})


def test_unstructured_role_cues_are_rejected():
    with pytest.raises(ValueError):
        planned(role_style={"tone": ANCHOR["instruct"]})
    with pytest.raises(ValueError):
        planned(role_style={"instruct": "say the old line"})
    with pytest.raises(ValueError):
        planned(units=0)


def test_legacy_anchor_without_structured_cues_uses_only_current_intent():
    source = deepcopy(ANCHOR)
    del source["generation_plan"]
    intent = "确认对方来意"
    result = planned(intent=intent, reference=source)
    assert result["role_style"] == {}
    assert result["draft_instruction"].startswith(intent)
    assert source["instruct"] not in result["draft_instruction"]


def test_recoverable_pause_budget_is_separate_from_generation_target():
    plan = planned(units=64, text="字" * 64)
    budget = plan["token_budget"]
    assert plan["status"] == "ready"
    assert "整轮约14.9秒" in plan["draft_instruction"]
    assert budget["required_tokens"] < budget["desired_tokens"] == plan["generation"]["max_new_tokens"]
    assert budget["planned_seconds"] > 25.68
    assert not budget["recovery_reserve_limited"]


def test_capped_recovery_reserve_preserves_a_feasible_whole_turn():
    plan = planned(units=90, text="字" * 90)
    budget = plan["token_budget"]
    assert plan["status"] == "ready"
    assert budget["required_tokens"] < budget["hard_cap_tokens"] == plan["generation"]["max_new_tokens"]
    assert budget["desired_tokens"] > budget["hard_cap_tokens"]
    assert budget["planned_seconds"] == 38.32
    assert budget["recovery_reserve_limited"]
    assert "reserve" in plan["warning"]
