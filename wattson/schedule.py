"""Read-only schedule queries over the processed, expanded face-to-face timetable."""
from datetime import date, datetime, timedelta
from pathlib import Path
import pandas as pd
from wattson import config
from wattson.timetable import load_and_process_timetables, validate_timetable
WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
class LabSchedule:
    def __init__(self, timetable: pd.DataFrame):
        validate_timetable(timetable)
        self.timetable=timetable.copy()
        self._weekly={}
        for r in timetable.to_dict("records"):
            key=(str(r["lab_id"]),str(r["day"]))
            self._weekly.setdefault(key,[]).append((int(r["start_minute"]),int(r["end_minute"]),int(r["registered_students"]),str(r.get("course_code","")),str(r.get("section","")),str(r.get("activity",""))))
        for key in self._weekly: self._weekly[key].sort(key=lambda x:x[0])
    @classmethod
    def from_csv(cls,path:Path=config.TIMETABLE_CSV):
        path=Path(path)
        if not path.exists(): load_and_process_timetables()
        return cls(pd.read_csv(path))
    def sessions_on(self,lab_id:str,day:date):
        return [(s,e) for s,e,*_ in self._weekly.get((str(lab_id),WEEKDAY_NAMES[day.weekday()]),[])]
    def session_details_on(self,lab_id:str,day:date):
        return list(self._weekly.get((str(lab_id),WEEKDAY_NAMES[day.weekday()]),[]))
    def active_sessions(self,lab_id:str,when:datetime):
        m=when.hour*60+when.minute
        return [x for x in self.session_details_on(lab_id,when.date()) if x[0] <= m < x[1]]
    def session_active(self,lab_id:str,when:datetime)->bool: return bool(self.active_sessions(lab_id,when))
    def next_session_start(self,lab_id:str,when:datetime):
        for offset in range(8):
            day=when.date()+timedelta(days=offset)
            for start,*_ in self.session_details_on(lab_id,day):
                candidate=datetime(day.year,day.month,day.day)+timedelta(minutes=start)
                if candidate>when:return candidate
        return None
