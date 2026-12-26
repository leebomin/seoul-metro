import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import analysis as A  # noqa: E402

st.set_page_config(page_title="지하철 승하차 분석", layout="wide")
st.title("승차 분석")


DATABASE = ROOT / "warehouse.db"


@st.cache_data(show_spinner=False)
def load(stamp: float):
    """stamp 는 데이터베이스가 바뀌면 캐시를 버리게 하려고 받는다."""
    return A.daily(DATABASE.as_posix())


frame = load(DATABASE.stat().st_mtime if DATABASE.exists() else 0)
if frame is None:
    st.warning("적재된 subway_daily 테이블이 없습니다. 적재 화면에서 subway_year 설정을 먼저 실행해 주세요.")
    st.stop()

st.caption(f"{frame['사용일자'].min():%Y-%m-%d} ~ {frame['사용일자'].max():%Y-%m-%d}")

st.subheader("역별 월 하루 평균")
st.caption("승차 인원의 월 합계를 그 달의 데이터 날짜 수로 나눈 값.")
monthly = A.monthly_average(frame)
monthly["역"] = monthly["노선명"] + " " + monthly["역명"]
station = st.selectbox("노선과 역", sorted(monthly["역"].unique()))
st.line_chart(monthly[monthly["역"] == station], x="연월", y="하루 평균")

left, right = st.columns(2)
with left:
    st.subheader("승차 상위 10개 역")
    st.caption("전체 기간의 하루 평균 승차 인원이 많은 순. 환승역은 노선별로 따로 센다.")
    top = A.top_stations(frame)
    top["역"] = top["노선명"] + " " + top["역명"]
    st.bar_chart(top, x="역", y="하루 평균", horizontal=True, sort="-하루 평균", height=420)
with right:
    st.subheader("평일과 주말")
    st.caption("날마다 모든 역의 승차 인원을 합쳐 낸 하루 평균. 평일에 낀 공휴일은 평일로 센다.")
    st.bar_chart(A.weekday_weekend(frame))
