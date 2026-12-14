import json
import re

import pandas as pd
import pytest

from wattson import config
from wattson.timetable import (DATA_LABEL, find_issues, generate_weekly_timetable,
                               load_and_process_timetables, summarize_timetable, validate_timetable)


@pytest.fixture
def processed(tmp_path):
    return load_and_process_timetables(output_dir=tmp_path), tmp_path


def test_weekly_hours_match_the_phase_1_observation():
    hours = summarize_timetable(generate_weekly_timetable()).set_index("lab_id").scheduled_hours
    assert hours.to_dict() == {lab: float(h) for lab, h in config.SCHEDULED_HOURS_PER_WEEK.items()}
    assert hours.sum() == 51.5


def test_sessions_are_inside_opening_days_and_hours_and_never_overlap():
    df = generate_weekly_timetable()
    assert set(df.day) <= set(config.OPEN_DAYS)
    assert (df.start_minute >= config.OPEN_HOUR * 60).all()
    assert (df.end_minute <= config.CLOSE_HOUR * 60).all()
    assert find_issues(df) == []


def test_overlap_and_hour_checks_catch_a_broken_timetable():
    df = generate_weekly_timetable()
    broken = pd.concat([df, df.iloc[[0]]], ignore_index=True)        # duplicate one session
    kinds = {i["issue"] for i in find_issues(broken)}
    assert {"overlapping_sessions", "weekly_hours_mismatch"} <= kinds


def test_same_seed_same_timetable_and_other_seed_differs():
    pd.testing.assert_frame_equal(generate_weekly_timetable(7), generate_weekly_timetable(7))
    assert not generate_weekly_timetable(7).equals(generate_weekly_timetable(8))


def test_every_seed_keeps_the_observed_hours():
    for seed in range(20):
        df = generate_weekly_timetable(seed)
        assert find_issues(df) == []


def test_all_six_labs_and_both_activities_are_present():
    df = generate_weekly_timetable()
    assert set(df.lab_id) == set(config.LAB_IDS)
    assert set(df.activity) == {"Theoretical", "Practical"}


def test_students_fit_the_student_pc_inventory():
    df = generate_weekly_timetable()
    pcs = df.lab_id.map(lambda x: config.LABS[x]["student_pcs"])
    assert (df.required_student_pcs <= pcs).all()
    assert (df.required_student_pcs == df.registered_students.clip(upper=pcs)).all()


def test_no_personal_or_real_course_data():
    df = generate_weekly_timetable()
    assert not {"instructor_name", "course_name", "building", "department"} & set(df.columns)
    assert df.course_code.str.startswith("SYN-").all()
    assert DATA_LABEL == "synthetic" and (df.data_label == DATA_LABEL).all()


def test_processed_outputs_are_written_labelled_and_english_only(processed):
    (df, summary), out = processed
    validate_timetable(df)
    assert (out / "weekly_timetable.csv").exists()
    saved = json.loads((out / "timetable_summary.json").read_text(encoding="utf-8"))
    assert saved["data_label"] == "synthetic" and saved["scheduled_hours_total"] == 51.5
    assert saved["no_class_percent_total"] == pytest.approx(78.54, abs=0.01)
    for path in out.glob("*"):
        assert not re.search(r"[؀-ۿ]", path.read_text(encoding="utf-8"))


def test_shipped_processed_timetable_is_the_default_synthetic_one():
    shipped = pd.read_csv(config.TIMETABLE_CSV, dtype={"lab_id": str, "section": str})
    expected = generate_weekly_timetable()
    pd.testing.assert_frame_equal(shipped, expected, check_dtype=False)
