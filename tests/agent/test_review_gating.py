"""A2.1: the review fork is gated on what the turn contained."""

from agent.background_review import decide_background_review


def test_routine_turn_skips_the_review():
    decision = decide_background_review()

    assert decision.memory is False
    assert decision.skills is False
    assert decision.reasons == ()


def test_user_correction_opens_both_reviews():
    decision = decide_background_review(user_correction=True)

    assert decision.memory is True
    assert decision.skills is True
    assert "user_correction" in decision.reasons


def test_failed_or_interrupted_turn_opens_the_skill_review():
    assert decide_background_review(failed=True).skills is True
    assert decide_background_review(interrupted=True).skills is True


def test_loaded_skill_opens_the_skill_review():
    decision = decide_background_review(loaded_skill_names=("planner",))

    assert decision.skills is True
    assert decision.memory is False
    assert "skill_loaded" in decision.reasons


def test_tool_errors_and_repeated_calls_open_the_skill_review():
    assert decide_background_review(tool_errors=2).skills is True
    assert decide_background_review(repeated_calls=1).skills is True


def test_intervals_open_only_their_own_review():
    memory = decide_background_review(memory_interval_due=True)
    assert memory.memory is True and memory.skills is False

    skills = decide_background_review(skill_interval_due=True)
    assert skills.skills is True and skills.memory is False


def test_high_stakes_flags_corrections_and_failures():
    assert decide_background_review(user_correction=True).high_stakes is True
    assert decide_background_review(failed=True).high_stakes is True
    assert decide_background_review(interrupted=True).high_stakes is True
    # Routine reviews stay on the cheap model.
    assert decide_background_review(loaded_skill_names=("planner",)).high_stakes is False
    assert decide_background_review(memory_interval_due=True).high_stakes is False
    assert decide_background_review().high_stakes is False
