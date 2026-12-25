"""subway_daily 테이블에서 분석 화면에 그릴 표를 만든다."""
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd

VALUE = "승차총승객수"


def daily(database: str) -> pd.DataFrame | None:
    """아직 적재 전이면 None."""
    if not Path(database).exists():
        return None
    with closing(sqlite3.connect(database)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='subway_daily'").fetchone():
            return None
        frame = pd.read_sql(f"SELECT 사용일자, 노선명, 역명, {VALUE} FROM subway_daily", conn)
    return frame.assign(사용일자=pd.to_datetime(frame["사용일자"])) if len(frame) else None


def monthly_average(frame: pd.DataFrame) -> pd.DataFrame:
    """노선·역별 월 하루 평균. 그 달에 데이터가 있는 날짜 수로 나눈다."""
    month = frame["사용일자"].dt.strftime("%Y-%m").rename("연월")
    days = frame.groupby(month)["사용일자"].nunique()
    total = frame.groupby([month, "노선명", "역명"])[VALUE].sum()
    return total.div(days, level="연월").rename("하루 평균").reset_index()


def top_stations(frame: pd.DataFrame, n: int = 10) -> pd.DataFrame:
    total = frame.groupby(["노선명", "역명"])[VALUE].sum() / frame["사용일자"].nunique()
    return total.nlargest(n).rename("하루 평균").reset_index()


def weekday_weekend(frame: pd.DataFrame) -> pd.Series:
    """날짜별로 전체를 합친 뒤 평일과 주말의 하루 평균을 낸다."""
    per_day = frame.groupby("사용일자")[VALUE].sum()
    kind = per_day.index.dayofweek.map(lambda d: "주말" if d >= 5 else "평일")
    return per_day.groupby(kind).mean().rename("하루 평균")
