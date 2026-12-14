from datetime import date, datetime
from wattson.schedule import LabSchedule
from wattson.timetable import generate_weekly_timetable


def test_schedule_loads_the_synthetic_timetable():
    df = generate_weekly_timetable()
    schedule = LabSchedule(df)
    assert schedule.timetable.shape[0] == len(df)


def test_sessions_can_be_queried_for_all_weekdays():
    schedule = LabSchedule(generate_weekly_timetable())
    week = [date(2026, 9, d) for d in range(6, 11)]          # Sunday 6 Sep to Thursday 10 Sep
    assert all(any(schedule.sessions_on(lab, d) for lab in ['7419', '7420', '7422', '7424', '7426', '7428'])
               for d in week)
    assert not any(schedule.sessions_on(lab, date(2026, 9, 11)) for lab in ['7419', '7420'])   # Friday


def test_next_session_searches_across_week_boundary():
    schedule = LabSchedule(generate_weekly_timetable())
    friday = datetime(2026, 9, 11, 12, 0)
    result = schedule.next_session_start('7419', friday)
    assert result is not None and result > friday and result.strftime("%A") not in ("Friday", "Saturday")
