"""설정 파일 하나로 CSV를 정제해 SQLite에 넣는다. 비개발자가 YAML만 고쳐 쓰는 것이 목적."""
from __future__ import annotations

import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Literal

import pandas as pd
import yaml
from pydantic import BaseModel, field_validator, model_validator

CastType = Literal["int", "float", "str", "date"]


KINDS = ("select", "filter", "cast", "month", "group")


class Step(BaseModel):
    select: list[str] | None = None
    filter: str | None = None
    cast: dict[str, CastType] | None = None
    month: dict[str, str] | None = None
    group: Group | None = None

    @model_validator(mode="after")
    def exactly_one(self):
        used = [k for k in KINDS if getattr(self, k) is not None]
        if len(used) != 1:
            raise ValueError(
                f"단계 하나에는 {', '.join(KINDS)} 중 하나만 적습니다. 지금 적힌 것: {used or '없음'}"
            )
        return self

    @property
    def kind(self) -> str:
        return next(k for k in KINDS if getattr(self, k) is not None)

    def columns_used(self) -> list[str]:
        if self.select is not None:
            return list(self.select)
        if self.cast is not None:
            return list(self.cast)
        if self.month is not None:
            return list(self.month)
        if self.group is not None:
            return list(self.group.by) + list(self.group.sum)
        return []


class Group(BaseModel):
    by: list[str]
    sum: list[str]


class Source(BaseModel):
    """CSV 파일이거나 이미 적재된 테이블. 테이블이면 넣을 곳과 같은 데이터베이스에서 읽는다."""

    path: str | None = None
    table: str | None = None

    @model_validator(mode="after")
    def exactly_one(self):
        if (self.path is None) == (self.table is None):
            raise ValueError("source 에는 path 와 table 중 하나만 적습니다.")
        return self


class Output(BaseModel):
    database: str
    table: str

    @field_validator("table")
    @classmethod
    def plain_identifier(cls, value: str) -> str:
        """테이블 이름은 사용자가 직접 적는 값이라 그대로 SQL에 넣지 않는다."""
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
            raise ValueError(
                f"테이블 이름 '{value}'은 쓸 수 없습니다. 영문자나 밑줄로 시작하고 "
                "영문자, 숫자, 밑줄만 쓸 수 있습니다."
            )
        return value


class Check(BaseModel):
    """적재 전에 값이 말이 되는지 보는 규칙. 하나에 한 가지만 적는다."""

    not_null: list[str] | None = None
    unique: list[str] | None = None
    min: dict[str, float] | None = None
    rows_between: list[int] | None = None

    @model_validator(mode="after")
    def exactly_one(self):
        used = [k for k in ("not_null", "unique", "min", "rows_between") if getattr(self, k) is not None]
        if len(used) != 1:
            raise ValueError(
                "검사 하나에는 not_null, unique, min, rows_between 중 하나만 적습니다. "
                f"지금 적힌 것: {used or '없음'}"
            )
        if self.rows_between is not None:
            if len(self.rows_between) != 2 or self.rows_between[0] > self.rows_between[1]:
                raise ValueError("rows_between 은 [최소, 최대] 두 숫자로 적습니다.")
        return self

    def columns_used(self) -> list[str]:
        return list(self.not_null or self.unique or self.min or [])


class Pipeline(BaseModel):
    name: str
    source: Source
    steps: list[Step]
    checks: list[Check] = []
    output: Output


class PipelineError(Exception):
    """엔드유저에게 그대로 보여 줄 수 있는 메시지."""


def load_pipeline(path: str | Path) -> Pipeline:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return Pipeline.model_validate(raw)


def save_config(path: str | Path, config: dict) -> int:
    """설정을 저장한다. 화면에는 검사가 없어서, 덮어쓸 때 기존 checks 는 남긴다. 남긴 개수를 돌려준다."""
    path = Path(path)
    checks = []
    if path.exists():
        checks = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("checks") or []
    if checks:
        config = {**config, "checks": checks}
    path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return len(checks)


def read_csv(path: str | Path, nrows: int | None = None) -> pd.DataFrame:
    """인코딩을 두 가지로 시도한다.

    index_col=False 는 꼭 필요하다. 승하차 원본은 데이터 행 끝에 빈 필드가 하나 더 붙어 있어서,
    그냥 읽으면 pandas가 첫 컬럼을 인덱스로 삼아 값이 한 칸씩 밀린 채로 조용히 들어온다.
    """
    path = Path(path)
    if not path.exists():
        raise PipelineError(f"원본 파일을 찾을 수 없습니다: {path}")
    last = None
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return pd.read_csv(path, encoding=encoding, nrows=nrows, index_col=False)
        except UnicodeDecodeError as exc:
            last = exc
        except pd.errors.ParserError as exc:
            raise PipelineError(
                f"CSV 형식이 깨져 있어 읽지 못했습니다: {path} ({exc})"
            ) from exc
    raise PipelineError(f"파일의 문자 인코딩을 읽지 못했습니다: {path} ({last})")


def read_source(pipeline: Pipeline, nrows: int | None = None) -> pd.DataFrame:
    """CSV든 테이블이든 같은 모양의 표로 돌려준다."""
    if pipeline.source.path is not None:
        return read_csv(pipeline.source.path, nrows=nrows)
    with closing(sqlite3.connect(pipeline.output.database)) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (pipeline.source.table,)
        ).fetchone()
        if not exists:
            raise PipelineError(
                f"'{pipeline.source.table}' 테이블이 아직 없습니다. "
                "원본을 먼저 적재한 뒤에 이 설정을 돌려 주세요."
            )
        limit = "" if nrows is None else f" LIMIT {int(nrows)}"
        return pd.read_sql(f'SELECT * FROM "{pipeline.source.table}"{limit}', conn)


def source_name(pipeline: Pipeline) -> str:
    return Path(pipeline.source.path).name if pipeline.source.path else pipeline.source.table


def validate(pipeline: Pipeline) -> list[str]:
    """실행 전에 설정과 원본을 맞춰 본다. 반환값은 사람이 읽을 문제 목록."""
    problems: list[str] = []
    header = read_source(pipeline, nrows=0)
    available = set(header.columns)
    for i, step in enumerate(pipeline.steps, start=1):
        for column in step.columns_used():
            if column not in available:
                problems.append(
                    f"{i}번 단계({step.kind})가 없는 컬럼 '{column}'을 가리킵니다. "
                    f"원본에 있는 컬럼: {', '.join(header.columns)}"
                )
        if step.select is not None:
            available = set(step.select)
        elif step.month is not None:
            available |= set(step.month.values())
        elif step.group is not None:
            available = set(step.group.by) | set(step.group.sum)
    return problems


def _cast(frame: pd.DataFrame, column: str, to: CastType, step_no: int) -> pd.DataFrame:
    original = frame[column]
    if to == "date":
        # 20261101 같은 숫자를 그냥 넘기면 pandas가 나노초로 읽어 1970년이 된다. 오류 없이 틀린다.
        text = original.astype("string").str.strip()
        known = text.dropna()
        fmt = "%Y%m%d" if len(known) and known.str.fullmatch(r"\d{8}").all() else "mixed"
        converted = pd.to_datetime(text, format=fmt, errors="coerce")
    elif to in ("int", "float"):
        converted = pd.to_numeric(original, errors="coerce")
    else:
        return frame.assign(**{column: original.astype("string")})
    bad = int(converted.isna().sum() - original.isna().sum())
    if bad > 0:
        examples = original[converted.isna() & original.notna()].head(3).tolist()
        raise PipelineError(
            f"{step_no}번 단계에서 '{column}' 컬럼을 {to}로 바꾸지 못했습니다. "
            f"바꿀 수 없는 값 {bad}개, 예: {examples}"
        )
    if to == "int":
        empty = int(converted.isna().sum())
        if empty:
            raise PipelineError(
                f"{step_no}번 단계에서 '{column}' 컬럼을 int로 바꾸지 못했습니다. "
                f"빈 값 {empty}개가 있습니다. float로 바꾸거나 빈 값을 먼저 걸러 주세요."
            )
        converted = converted.astype("int64")
    return frame.assign(**{column: converted})


def transform(pipeline: Pipeline, frame: pd.DataFrame) -> pd.DataFrame:
    for i, step in enumerate(pipeline.steps, start=1):
        if step.select is not None:
            missing = [c for c in step.select if c not in frame.columns]
            if missing:
                raise PipelineError(f"{i}번 단계에 없는 컬럼이 있습니다: {', '.join(missing)}")
            frame = frame[step.select]
        elif step.cast is not None:
            for column, to in step.cast.items():
                frame = _cast(frame, column, to, i)
        elif step.month is not None:
            for column, name in step.month.items():
                parsed = pd.to_datetime(frame[column], errors="coerce")
                unreadable = int(parsed.isna().sum() - frame[column].isna().sum())
                if unreadable > 0:
                    examples = frame[column][parsed.isna() & frame[column].notna()].head(3).tolist()
                    raise PipelineError(
                        f"{i}번 단계에서 '{column}' 컬럼을 날짜로 읽지 못했습니다. "
                        f"읽을 수 없는 값 {unreadable}개, 예: {examples}"
                    )
                frame = frame.assign(**{name: parsed.dt.strftime("%Y-%m")})
        elif step.group is not None:
            missing = [c for c in step.group.by + step.group.sum if c not in frame.columns]
            if missing:
                raise PipelineError(f"{i}번 단계에 없는 컬럼이 있습니다: {', '.join(missing)}")
            frame = (
                frame.groupby(step.group.by, dropna=False)[step.group.sum].sum().reset_index()
            )
        else:
            try:
                frame = frame.query(step.filter)
            except Exception as exc:
                raise PipelineError(
                    f"{i}번 단계의 조건 '{step.filter}'을 이해하지 못했습니다. "
                    f"컬럼 이름과 따옴표를 확인해 주세요. ({exc})"
                ) from exc
    return frame


def check(pipeline: Pipeline, frame: pd.DataFrame) -> list[str]:
    """변환이 끝난 표가 규칙에 맞는지 본다. 반환값은 사람이 읽을 위반 목록."""
    broken: list[str] = []
    for rule in pipeline.checks:
        missing = [c for c in rule.columns_used() if c not in frame.columns]
        if missing:
            broken.append(f"검사가 없는 컬럼을 가리킵니다: {', '.join(missing)}")
            continue
        if rule.rows_between is not None:
            low, high = rule.rows_between
            if not low <= len(frame) <= high:
                broken.append(f"행이 {len(frame)}개입니다. {low}개에서 {high}개 사이를 기대했습니다.")
        elif rule.not_null is not None:
            for column in rule.not_null:
                empty = int(frame[column].isna().sum())
                if empty:
                    broken.append(f"'{column}' 컬럼에 빈 값이 {empty}개 있습니다.")
        elif rule.unique is not None:
            duplicated = int(frame.duplicated(rule.unique).sum())
            if duplicated:
                example = frame[frame.duplicated(rule.unique, keep=False)].head(1)
                broken.append(
                    f"{', '.join(rule.unique)} 조합이 {duplicated}개 겹칩니다. "
                    f"예: {example[rule.unique].to_dict('records')[0]}"
                )
        else:
            for column, floor in rule.min.items():
                below = frame[pd.to_numeric(frame[column], errors="coerce") < floor]
                if len(below):
                    broken.append(
                        f"'{column}' 컬럼에 {floor}보다 작은 값이 {len(below)}개 있습니다. "
                        f"예: {below[column].head(3).tolist()}"
                    )
    return broken


def preview(pipeline: Pipeline, rows: int = 20) -> pd.DataFrame:
    """변환 결과의 앞부분만 보여 준다. 적재는 하지 않는다.

    파일 앞부분만 읽으면 조건에 맞는 행이 한 줄도 없을 수 있다. 승하차 원본은 노선 순서로 정렬돼
    있어서 앞 200행에 2호선이 없다. 사용자는 조건이 틀렸다고 오해하게 된다. 그래서 전체를 읽는다.
    shortcut: 월별 파일이 1MB 남짓이라 전체를 읽어도 빠르다, 파일이 수백 MB로 커지면 표본 추출로 바꾼다.
    """
    # 조건을 걸면 원본 행 번호가 남아 561 부터 시작한다. 보는 사람에게는 1 부터가 맞다.
    return transform(pipeline, read_source(pipeline)).head(rows).reset_index(drop=True)


def load(pipeline: Pipeline, frame: pd.DataFrame) -> int:
    """같은 파일로 다시 돌려도 행이 겹치지 않도록 먼저 지우고 넣는다."""
    source = source_name(pipeline)
    frame = frame.assign(_source_file=source)
    with closing(sqlite3.connect(pipeline.output.database)) as conn, conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (pipeline.output.table,)
        ).fetchone()
        if exists:
            already = [
                row[1]
                for row in conn.execute(f'PRAGMA table_info("{pipeline.output.table}")')
            ]
            if set(already) != set(frame.columns):
                raise PipelineError(
                    f"'{pipeline.output.table}' 테이블은 이미 다른 컬럼 구성으로 만들어져 있습니다.\n"
                    f"기존: {', '.join(already)}\n"
                    f"지금: {', '.join(frame.columns)}\n"
                    "테이블 이름을 바꾸거나 남길 컬럼을 기존과 맞춰 주세요."
                )
            conn.execute(
                f'DELETE FROM "{pipeline.output.table}" WHERE _source_file = ?', (source,)
            )
        frame.to_sql(pipeline.output.table, conn, if_exists="append", index=False)
    return len(frame)


RUN_LOG = "_run_log"


def _record(pipeline: Pipeline, started: float, rows: int, status: str, message: str = "") -> None:
    """적재와 같은 데이터베이스에 남긴다. 이력이 안 써져도 적재 자체는 끝난 것으로 둔다."""
    try:
        with closing(sqlite3.connect(pipeline.output.database)) as conn, conn:
            conn.execute(
                f'CREATE TABLE IF NOT EXISTS "{RUN_LOG}" ('
                "started_at TEXT, pipeline TEXT, source_file TEXT, target_table TEXT, "
                "rows INTEGER, seconds REAL, status TEXT, message TEXT)"
            )
            conn.execute(
                f'INSERT INTO "{RUN_LOG}" VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (
                    datetime.fromtimestamp(started).isoformat(timespec="seconds"),
                    pipeline.name,
                    source_name(pipeline),
                    pipeline.output.table,
                    rows,
                    round(time.time() - started, 3),
                    status,
                    message,
                ),
            )
    except sqlite3.Error:
        pass


def run_log(database: str, limit: int = 10) -> pd.DataFrame:
    """최근 실행 이력, 최신 순. 같은 초에 여러 번 돌 수 있어 시각이 아니라 입력 순서로 정렬한다."""
    with closing(sqlite3.connect(database)) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (RUN_LOG,)
        ).fetchone()
        if not exists:
            return pd.DataFrame()
        return pd.read_sql(
            f'SELECT * FROM "{RUN_LOG}" ORDER BY rowid DESC LIMIT {int(limit)}', conn
        )


def loaded_files(database: str, table: str) -> set[str]:
    """그 테이블에 성공적으로 들어간 원본 파일 이름. 이력이 없으면 빈 집합."""
    if not Path(database).exists():
        return set()
    with closing(sqlite3.connect(database)) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (RUN_LOG,)
        ).fetchone()
        if not exists:
            return set()
        rows = conn.execute(
            f'SELECT source_file FROM "{RUN_LOG}" WHERE target_table = ? AND status = ?',
            (table, "성공"),
        )
        return {row[0] for row in rows}


def run(pipeline: Pipeline) -> int:
    started = time.time()
    try:
        problems = validate(pipeline)
        if problems:
            raise PipelineError("\n".join(problems))
        frame = transform(pipeline, read_source(pipeline))
        broken = check(pipeline, frame)
        if broken:
            raise PipelineError("검사에 걸려 넣지 않았습니다.\n" + "\n".join(broken))
        rows = load(pipeline, frame)
    except PipelineError as error:
        _record(pipeline, started, 0, "실패", str(error))
        raise
    _record(pipeline, started, rows, "성공")
    return rows


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        raise SystemExit("사용법: python src/pipeline.py pipelines/subway_monthly.yaml")
    config = load_pipeline(sys.argv[1])
    try:
        print(f"{run(config)}행을 {config.output.table} 테이블에 넣었습니다.")
    except PipelineError as error:
        raise SystemExit(str(error))
