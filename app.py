"""엔드유저가 설정을 조립하고 미리 본 뒤 적재하는 화면. 변환 로직은 src/pipeline.py 그대로 쓴다."""
import sys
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

csv_files = sorted((ROOT / "data").glob("*.csv"))
if not csv_files:
    st.warning("data/ 폴더에 CSV 파일이 없습니다. 서울 열린데이터광장에서 내려받아 넣어 주세요.")
    st.stop()

st.subheader("원본")
top_left, top_right = st.columns(2)
source = top_left.selectbox("원본 파일", csv_files, format_func=lambda p: p.name)

@st.cache_data(show_spinner=False)
def load_source(path: str, mtime: float) -> pd.DataFrame:
    """mtime 은 파일이 바뀌면 캐시를 버리게 하려고 받는다."""
    return P.read_csv(path)


try:
    header = list(P.read_csv(source, nrows=0).columns)
except P.PipelineError as error:
    st.error(str(error))
    st.stop()

table = top_right.text_input("테이블 이름", value=source.stem.lower())

st.subheader("다듬기")
st.markdown("**남길 컬럼**")
selected = st.pills("파일에 있는 컬럼", header, selection_mode="multi", default=header)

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
        values = load_source(str(source), source.stat().st_mtime)[filter_column]
        choices = sorted(values.dropna().unique().tolist(), key=str)
        picked = st.selectbox(f"'{filter_column}' 값", choices)
        if pd.api.types.is_numeric_dtype(values):
            condition = f"`{filter_column}` == {picked}"
        else:
            condition = "`{}` == '{}'".format(filter_column, str(picked).replace("'", "\\'"))

def eul(word: str) -> str:
    """앞말 받침에 따라 '을'과 '를'이 갈린다. 한글이 아니면 받침 없는 것으로 본다."""
    last = word[-1]
    batchim = "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28
    return word + ("을" if batchim else "를")


rows = f"{filter_column} 값이 {picked}인 행" if condition else "모든 행"
columns = "컬럼 전부" if selected == header else "컬럼 " + ", ".join(selected)
changed = f", {', '.join(casts)} 타입을 바꿔" if casts else ""
st.info(f"{source.name} 에서 {eul(rows)} 골라 {eul(columns)}{changed} {table} 테이블에 넣습니다.")

steps = []
if selected and selected != header:
    steps.append({"select": selected})
if casts:
    steps.append({"cast": casts})
if condition.strip():
    steps.append({"filter": condition.strip()})

config = {
    "name": table,
    "source": {"path": source.relative_to(ROOT).as_posix()},
    "steps": steps,
    "output": {"database": "warehouse.db", "table": table},
}

try:
    pipe = P.Pipeline.model_validate(config)
except Exception as error:
    st.error(str(error))
    st.stop()
pipe.source.path = str(source)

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
if st.button("pipelines/ 에 저장"):
    (ROOT / "pipelines" / f"{table}.yaml").write_text(text, encoding="utf-8")
    st.success(f"pipelines/{table}.yaml 로 저장했습니다. 다음 달에는 이 파일을 그대로 다시 쓰면 됩니다.")
