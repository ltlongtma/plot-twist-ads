from math import nan

import pytest
from conftest import stats

from plot_twist_ads.dub.plan import (
    Ref,
    cue_start,
    match_ratio,
    norm_text,
    pick,
    score,
    take_key,
    take_name,
    tempo_needed,
)


def test_tempo():
    assert tempo_needed(1.0, 2.0) == 1.0 and tempo_needed(2.0, 1.0) == 1.3 and tempo_needed(1.2, 1.0) == pytest.approx(1.2)


def test_tempo_no_room_needs_max():
    assert tempo_needed(1.0, 0.0) == 1.3 and tempo_needed(1.0, -1.0) == 1.3


def test_cue_start():
    assert cue_start((10.0, 12.0), 0.5, True) == pytest.approx(10.48)
    assert cue_start((10.0, 12.0), 0.01, True) == pytest.approx(10.04)
    assert cue_start((40.0, 42.0), 0.5, False) == pytest.approx(40.04)
    assert cue_start((10.0, 12.0), None, True) == pytest.approx(10.04)


def test_take_key_stable_and_language_sensitive():
    assert take_key("a", "hi", (1.0, 2.0), "en", "p") == take_key("a", "hi", (1.0, 2.0), "en", "p") != take_key("a", "hi", (1.0, 2.0), "de", "p")
    assert len(take_key("a", "hi", (1.0, 2.0), "en", "p")) == 10


def test_take_key_depends_on_prompt_audio():
    assert take_key("a", "Hi", (1.0, 2.0), "en", "p1") != take_key("a", "Hi", (1.0, 2.0), "en", "p2")


def test_take_name():
    assert take_name("abc", 0.55, 2) == "abc_e0.55_s2.wav"


def test_norm_text():
    assert norm_text("Wait, wait! Ça va?") == "waitwaitçava"


def test_match():
    assert match_ratio("Wait, wait!", "wait wait") == 1.0 and match_ratio("Clod", "Claude") < 0.9


def test_pick_prefers_matching_take():
    good = stats(match=0.95, median_st=10, duration=1.0)
    bad = stats(match=0.5, median_st=10.1, duration=1.0)
    c = pick([bad, good], Ref(10, 1, 1.0), 0.0, 2.0)
    assert c.take is good and not c.misheard


def test_pick_all_misheard_flags():
    assert pick([stats(match=0.3)], Ref(10, 1, 1.0), 0, 2).misheard


def test_pick_overflow():
    c = pick([stats(match=1, duration=3.0)], Ref(10, 1, 1.0), 0, 2.0)
    assert c.tempo == 1.3 and c.overflow_s == pytest.approx(3 / 1.3 - 2)


def test_pick_pitch_delta_and_start():
    c = pick([stats(median_st=13.5)], Ref(10, 1, 1.0), 4.0, 6.0)
    assert c.pitch_delta_st == pytest.approx(3.5) and c.start == 4.0 and c.overflow_s == 0.0


def test_score_nan_pitch_ignored():
    assert score(stats(median_st=nan, duration=1.0), Ref(nan, nan, 1.0), 2.0) == 0.0
