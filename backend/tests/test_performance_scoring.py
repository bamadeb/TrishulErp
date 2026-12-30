from trishul_api.modules.hr.performance.scoring import goal_assignment_status, goal_score, next_stage, rating_name, weighted_score


def test_goal_score_uses_actual_against_target() -> None:
    score = goal_score([{"targetValue": 100, "actualValue": 100, "weightage": 100, "selfRating": 1}])
    assert score == 5


def test_weights_total_the_configured_mix() -> None:
    score = weighted_score(
        {"GOAL": 5, "QUALITY": 5, "PRODUCTIVITY": 5, "BEHAVIOUR": 5, "ATTENDANCE": 5},
        {"GOAL": 50, "QUALITY": 20, "PRODUCTIVITY": 15, "BEHAVIOUR": 10, "ATTENDANCE": 5},
    )
    assert score == 5


def test_rating_band_and_stage_order() -> None:
    bands = [{"name": "Outstanding", "minScore": 4.5, "maxScore": 5}, {"name": "Meets Expectations", "minScore": 2.5, "maxScore": 3.49}]
    assert rating_name(4.5, bands) == "Outstanding"
    assert next_stage("SELF") == "MANAGER"
    assert next_stage("CLOSED") is None
    assert goal_assignment_status("GOAL") == "Draft"
    assert goal_assignment_status("CONFIRM") == "Pending Confirmation"
    assert goal_assignment_status("SELF") == "Confirmed"
    assert goal_assignment_status("GOAL", last_decision="Change Requested") == "Revision Requested"
    assert goal_assignment_status("GOAL", stored="Pending Confirmation") == "Pending Confirmation"
