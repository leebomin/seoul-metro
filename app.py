"""엔드유저가 설정을 조립하고 미리 본 뒤 적재하는 화면. 변환 로직은 src/pipeline.py 그대로 쓴다."""
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pandas as pd
import streamlit as st
import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
import pipeline as P  # noqa: E402

st.set_page_config(page_title="지하철 승하차 파이프라인", layout="wide")
# 이모지는 색을 못 바꿔서 직접 그린다. 회색 몸체에 창만 포인트색.
st.markdown(
    """<svg width="76" height="76" viewBox="0 0 48 48" fill="none">
      <path d="M11 38h26l5 7H6z" fill="#C4C4BE"/>
      <rect x="9" y="2" width="30" height="37" rx="9" fill="#DCDCD8"/>
      <rect x="14" y="8" width="20" height="13" rx="3" fill="#1F32A8"/>
      <circle cx="17.5" cy="30" r="2.8" fill="#86867F"/>
      <circle cx="30.5" cy="30" r="2.8" fill="#86867F"/>
    </svg>""",
    unsafe_allow_html=True,
)
st.title("지하철 승하차 파이프라인")

DATABASE = (ROOT / "warehouse.db").as_posix()


def loaded_tables() -> list[str]:
    """밑줄로 시작하는 실행 이력 테이블은 원본으로 고를 일이 없어 뺀다."""
    if not Path(DATABASE).exists():
        return []
    with closing(sqlite3.connect(DATABASE)) as conn:
        return [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '\\_%' ESCAPE '\\'"
                " ORDER BY name"
            )
        ]


csv_files = sorted((ROOT / "data").glob("*.csv"))
tables = loaded_tables()
if not csv_files and not tables:
    st.warning("data/ 폴더에 CSV 파일이 없습니다. 서울 열린데이터광장에서 내려받아 넣어 주세요.")
    st.stop()

st.subheader("저장한 설정 실행")
st.caption("다음 달 파일이 오면 설정과 파일만 고르면 된다. 검사 규칙도 설정 그대로 적용한다.")
configs = sorted((ROOT / "pipelines").glob("*.yaml"))
if configs:
    names = [p.stem for p in configs]
    config_side, file_side = st.columns(2)
    chosen = config_side.selectbox("설정", configs, format_func=lambda p: p.stem,
                                   index=names.index("subway_year") if "subway_year" in names else 0)
    try:
        saved = P.load_pipeline(chosen)
        saved.output.database = DATABASE
        if saved.source.path is not None and csv_files:
            done = P.loaded_files(DATABASE, saved.output.table)
            new = [i for i, p in enumerate(csv_files) if p.name not in done]
            picked_file = file_side.selectbox("원본 파일", csv_files, format_func=lambda p: p.name,
                                              index=new[-1] if new else len(csv_files) - 1,
                                              key=f"run_file_{chosen.stem}")
            saved.source.path = str(picked_file)
        else:
            file_side.text_input("원본", P.source_name(saved), disabled=True)
        if st.button("이 설정으로 적재", type="primary"):
            st.success(f"{P.run(saved)}행을 {saved.output.table} 테이블에 넣었습니다.")
            tables = loaded_tables()
    except Exception as error:  # 손으로 고친 YAML이 깨져 있어도 화면은 살아 있어야 한다
        st.error(f"{chosen.name}: {error}")

st.subheader("원본")
kinds = (["CSV 파일"] if csv_files else []) + (["적재된 테이블"] if tables else [])
kind = st.radio("무엇을 읽을까", kinds, horizontal=True, label_visibility="collapsed")
top_left, top_right = st.columns(2)
if kind == "CSV 파일":
    source = top_left.selectbox("원본 파일", csv_files, format_func=lambda p: p.name)
    reading, saved_as = {"path": str(source)}, {"path": source.relative_to(ROOT).as_posix()}
    default_name, stamp = source.stem.lower(), source.stat().st_mtime
else:
    source = top_left.selectbox("원본 테이블", tables)
    reading = saved_as = {"table": source}
    default_name, stamp = f"{source}_summary", Path(DATABASE).stat().st_mtime


@st.cache_data(show_spinner=False)
def load_source(reading: dict, stamp: float) -> pd.DataFrame:
    """stamp 는 원본이 바뀌면 캐시를 버리게 하려고 받는다."""
    probe = P.Pipeline.model_validate(
        {"name": "probe", "source": reading, "steps": [],
         "output": {"database": DATABASE, "table": "probe"}}
    )
    return P.read_source(probe)


try:
    header = list(load_source(reading, stamp).columns)
except P.PipelineError as error:
    st.error(str(error))
    st.stop()

table = top_right.text_input("테이블 이름", value=default_name)

st.subheader("다듬기")
st.markdown("**남길 컬럼**")
selected = st.pills("원본에 있는 컬럼", header, selection_mode="multi", default=header)

column_side, row_side = st.columns(2)
with column_side:
    st.markdown("**바꿀 타입**")
    cast_targets = st.multiselect("타입을 바꿀 컬럼", selected, placeholder="고르기")
    casts = {
        column: st.selectbox(f"'{column}' 타입", ["int", "float", "date", "str"], key=f"cast_{column}")
        for column in cast_targets
    }
with row_side:
    st.markdown("**남길 행**")
    filter_column = st.selectbox("걸러낼 컬럼", ["(전부)"] + header)
    condition = ""
    picked = None
    if filter_column != "(전부)":
        values = load_source(reading, stamp)[filter_column]
        choices = sorted(values.dropna().unique().tolist(), key=str)
        picked = st.selectbox(f"'{filter_column}' 값", choices)
        if pd.api.types.is_numeric_dtype(values):
            condition = f"`{filter_column}` == {picked}"
        else:
            condition = "`{}` == '{}'".format(filter_column, str(picked).replace("'", "\\'"))

def batchim(word: str) -> int:
    """앞말의 받침. 한글이 아니면 없는 것으로 본다. 0 이면 받침 없음, 8 이면 ㄹ."""
    last = word[-1]
    return (ord(last) - 0xAC00) % 28 if "가" <= last <= "힣" else 0


def eul(word: str) -> str:
    return word + ("을" if batchim(word) else "를")


def ro(word: str) -> str:
    """받침이 없거나 ㄹ 이면 '로', 나머지는 '으로'."""
    return word + ("로" if batchim(word) in (0, 8) else "으로")


st.subheader("묶기")
st.caption("고르지 않으면 원본 그대로 넣는다.")
month_side, group_side = st.columns(2)
with month_side:
    st.markdown("**연월 뽑기**")
    month_from = st.selectbox("날짜 컬럼", ["(안 함)"] + selected)
after_month = selected + (["연월"] if month_from != "(안 함)" else [])
with group_side:
    st.markdown("**합치기**")
    group_by = st.multiselect("묶을 기준", after_month, placeholder="고르기")
    group_sum = st.multiselect("합칠 컬럼", [c for c in after_month if c not in group_by],
                               placeholder="고르기", disabled=not group_by)

rows = f"{filter_column} 값이 {picked}인 행" if condition else "모든 행"
columns = "컬럼 전부" if selected == header else "컬럼 " + ", ".join(selected)
changed = f", {', '.join(casts)} 타입을 바꿔" if casts else ""
grouped = f" {ro(', '.join(group_by))} 묶어 {eul(', '.join(group_sum))} 합쳐" if group_by and group_sum else ""
origin = f"{source.name}" if kind == "CSV 파일" else f"{source} 테이블"
st.info(f"{origin}에서 {eul(rows)} 골라 {eul(columns)}{changed},{grouped} {table} 테이블에 넣습니다."
        if grouped else
        f"{origin}에서 {eul(rows)} 골라 {eul(columns)}{changed} {table} 테이블에 넣습니다.")

steps = []
if selected and selected != header:
    steps.append({"select": selected})
if casts:
    steps.append({"cast": casts})
if condition.strip():
    steps.append({"filter": condition.strip()})
if month_from != "(안 함)":
    steps.append({"month": {month_from: "연월"}})
if group_by and group_sum:
    steps.append({"group": {"by": group_by, "sum": group_sum}})

config = {
    "name": table,
    "source": saved_as,
    "steps": steps,
    "output": {"database": "warehouse.db", "table": table},
}

try:
    pipe = P.Pipeline.model_validate({**config, "source": reading,
                                      "output": {"database": DATABASE, "table": table}})
except Exception as error:
    st.error(str(error))
    st.stop()

problems = P.validate(pipe)
for problem in problems:
    st.error(problem)

st.subheader("확인하고 넣기")
buttons = st.container(horizontal=True)
if buttons.button("미리보기", disabled=bool(problems)):
    try:
        result = P.preview(pipe)
        if result.empty:
            st.info("조건에 맞는 행이 없습니다. 조건을 확인해 주세요.")
        else:
            st.dataframe(result, width="stretch", height=420)
    except P.PipelineError as error:
        st.error(str(error))

if buttons.button("적재", type="primary", disabled=bool(problems)):
    try:
        st.success(f"{P.run(pipe)}행을 {pipe.output.table} 테이블에 넣었습니다.")
    except P.PipelineError as error:
        st.error(str(error))

history = P.run_log(pipe.output.database)
if not history.empty:
    st.subheader("실행 이력")
    st.caption("언제 어떤 파일을 몇 행 넣었는지 남는다. 실패도 사유와 함께 남는다.")
    # 테이블 컬럼은 SQL로 다루기 좋게 영문으로 두고 화면에서만 바꾼다.
    labels = {
        "started_at": "시각", "pipeline": "설정", "source_file": "원본 파일",
        "target_table": "테이블", "rows": "행", "seconds": "초",
        "status": "결과", "message": "사유",
    }
    st.dataframe(history.rename(columns=labels), width="stretch", hide_index=True)

st.subheader("설정 파일")
text = yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
st.code(text, language="yaml")
target = ROOT / "pipelines" / f"{table}.yaml"
allowed = not target.exists() or st.checkbox(
    f"{target.name} 이 이미 있습니다. 덮어씁니다. (기존 검사 규칙은 유지)", key=f"overwrite_{table}"
)
if st.button("pipelines/ 에 저장", disabled=not allowed):
    try:
        kept = P.save_config(target, config)
    except (OSError, yaml.YAMLError) as error:
        st.error(f"저장하지 못했습니다: {error}")
    else:
        note = f" 기존 검사 규칙 {kept}개를 유지했습니다." if kept else ""
        st.success(f"pipelines/{table}.yaml 로 저장했습니다.{note}")
