"""GitHub Pages 데모(index.html)의 시작점. 브라우저 안 파일 시스템에 가상 데이터를 만들고 앱 화면을 그대로 띄운다."""
import calendar
import random
import sys
from datetime import date
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
import pipeline as P  # noqa: E402

HEADER = '"사용일자","노선명","역명","승차총승객수","하차총승객수","등록일자"\n'


def make_data(folder: Path) -> list[Path]:
    """원본과 같은 형식(행 끝 빈 필드 포함)의 가상 파일 6개. 역 60개라 브라우저에서도 바로 끝난다."""
    folder.mkdir(exist_ok=True)
    rng = random.Random(42)
    stations = [(f"{i % 4 + 1}호선", f"가상{i + 1:03d}", int(rng.lognormvariate(8.8, 0.7))) for i in range(60)]
    files = []
    for month in range(6, 12):
        season = rng.uniform(0.9, 1.1)
        rows = [HEADER]
        for day in range(1, calendar.monthrange(2026, month)[1] + 1):
            weekend = 0.62 if date(2026, month, day).weekday() >= 5 else 1.0
            for line, name, base in stations:
                on = int(base * season * weekend * rng.uniform(0.85, 1.15))
                off = int(on * rng.uniform(0.93, 1.07))
                stamp = f"2026{month:02d}{day:02d}"
                rows.append(f'"{stamp}","{line}","{name}","{on}","{off}","{stamp}",""\n')
        path = folder / f"CARD_SUBWAY_MONTH_2026{month:02d}.csv"
        path.write_text("".join(rows), encoding="utf-8-sig")
        files.append(path)
    return files


@st.cache_resource(show_spinner=False)
def seed() -> None:
    """최신 달은 방문자가 넣어 보게 남긴다. 행 수 검사는 데모 크기에 맞춰 바꾼다."""
    config = ROOT / "pipelines" / "subway_year.yaml"
    text = config.read_text(encoding="utf-8")
    config.write_text(text.replace("[15000, 20000]", "[1500, 2000]"), encoding="utf-8")
    pipeline = P.load_pipeline(config)
    pipeline.output.database = (ROOT / "warehouse.db").as_posix()
    for path in make_data(ROOT / "data")[:-1]:
        pipeline.source.path = str(path)
        P.run(pipeline)


seed()
page = st.navigation([st.Page("app.py", title="적재", default=True), st.Page("pages/분석.py", title="분석")])
st.info("데모입니다. 역 이름과 수치는 지어낸 가상 데이터이고, 모두 이 브라우저 안에서만 돌아 새로고침하면 처음으로 돌아갑니다. "
        "6~10월 자료는 미리 넣어 두었습니다. 11월은 적재 화면에서 '이 설정으로 적재'를 눌러 직접 넣어 보세요.")
page.run()
