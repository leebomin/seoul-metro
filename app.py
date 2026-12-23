"""엔드유저가 설정을 조립하고 미리 본 뒤 적재하는 화면. 변환 로직은 src/pipeline.py 그대로 쓴다."""
import sys
from pathlib import Path

import streamlit as st
import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
import pipeline as P  # noqa: E402

st.set_page_config(page_title="지하철 승하차 파이프라인", layout="wide")
st.title("지하철 승하차 파이프라인")

csv_files = sorted((ROOT / "data").glob("*.csv"))
if not csv_files:
    st.warning("data/ 폴더에 CSV 파일이 없습니다. 서울 열린데이터광장에서 내려받아 넣어 주세요.")
    st.stop()

source = st.selectbox("원본 파일", csv_files, format_func=lambda p: p.name)

try:
    header = list(P.read_csv(source, nrows=0).columns)
except P.PipelineError as error:
    st.error(str(error))
    st.stop()

st.caption("파일에 있는 컬럼: " + ", ".join(header))

selected = st.multiselect("남길 컬럼", header, default=header)
cast_targets = st.multiselect("타입을 바꿀 컬럼", selected, placeholder="고르기")
casts = {
    column: st.selectbox(f"'{column}' 타입", ["int", "float", "date", "str"], key=f"cast_{column}")
    for column in cast_targets
}
condition = st.text_input("조건 (비워 두면 전부)", placeholder="노선명 == '2호선'")
table = st.text_input("테이블 이름", value=source.stem.lower())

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

left, right = st.columns(2)
if left.button("미리보기", disabled=bool(problems)):
    try:
        result = P.preview(pipe)
        if result.empty:
            st.info("조건에 맞는 행이 없습니다. 조건을 확인해 주세요.")
        else:
            st.dataframe(result, width="stretch")
    except P.PipelineError as error:
        st.error(str(error))

if right.button("적재", type="primary", disabled=bool(problems)):
    try:
        st.success(f"{P.run(pipe)}행을 {pipe.output.table} 테이블에 넣었습니다.")
    except P.PipelineError as error:
        st.error(str(error))

st.subheader("설정 파일")
text = yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
st.code(text, language="yaml")
if st.button("pipelines/ 에 저장"):
    (ROOT / "pipelines" / f"{table}.yaml").write_text(text, encoding="utf-8")
    st.success(f"pipelines/{table}.yaml 로 저장했습니다. 다음 달에는 이 파일을 그대로 다시 쓰면 됩니다.")
