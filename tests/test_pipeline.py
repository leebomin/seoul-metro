"""python tests/test_pipeline.py 로 돌린다. 실제 원본 파일 없이 동작을 확인한다."""
import sqlite3
from contextlib import closing
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import pipeline as P  # noqa: E402

CSV = """사용일자,노선명,역명,승차총승객수,하차총승객수,등록일자
20261101,2호선,강남,12000,11800,20261103
20261101,4호선,사당,5000,4900,20261103
20261102,2호선,강남,13000,12900,20261104
"""


def make(tmp: Path, steps, table="t", checks=()):
    (tmp / "in.csv").write_text(CSV, encoding="cp949")
    return P.Pipeline.model_validate(
        {
            "name": "t",
            "source": {"path": str(tmp / "in.csv")},
            "steps": steps,
            "checks": list(checks),
            "output": {"database": str(tmp / "w.db"), "table": table},
        }
    )


def main():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        steps = [
            {"select": ["사용일자", "노선명", "역명", "승차총승객수"]},
            {"cast": {"승차총승객수": "int"}},
            {"filter": "노선명 == '2호선'"},
        ]
        pl = make(tmp, steps)

        assert P.validate(pl) == [], P.validate(pl)
        out = P.transform(pl, P.read_csv(pl.source.path))
        assert len(out) == 2, out
        assert list(out.columns) == ["사용일자", "노선명", "역명", "승차총승객수"]
        assert str(out["승차총승객수"].dtype) == "int64"

        assert len(P.preview(pl)) == 2

        # 같은 파일을 두 번 돌려도 행이 겹치지 않는다
        assert P.run(pl) == 2
        assert P.run(pl) == 2
        with closing(sqlite3.connect(pl.output.database)) as conn:
            assert conn.execute('SELECT COUNT(*) FROM "t"').fetchone()[0] == 2

        # 없는 컬럼은 실행 전에 걸러진다
        bad = make(tmp, [{"select": ["없는컬럼"]}], table="t2")
        problems = P.validate(bad)
        assert len(problems) == 1 and "없는컬럼" in problems[0], problems

        # 숫자로 바꿀 수 없는 값은 몇 개인지 알려 준다
        (tmp / "bad.csv").write_text(
            "역명,승차총승객수\n강남,1200\n사당,집계중\n", encoding="cp949"
        )
        bad2 = make(tmp, [{"cast": {"승차총승객수": "int"}}], table="t3")
        bad2.source.path = str(tmp / "bad.csv")
        try:
            P.run(bad2)
        except P.PipelineError as e:
            assert "1개" in str(e) and "집계중" in str(e), str(e)
        else:
            raise AssertionError("숫자 변환 실패를 잡지 못했습니다")

        # 원본처럼 행 끝에 빈 필드가 하나 더 붙어도 컬럼이 밀리지 않는다
        (tmp / "trail.csv").write_text(
            '"사용일자","노선명","역명"\n"20261101","신림선","보라매병원",""\n', encoding="utf-8-sig"
        )
        shifted = P.read_csv(tmp / "trail.csv")
        assert list(shifted.columns) == ["사용일자", "노선명", "역명"], shifted.columns
        assert shifted.iloc[0].tolist() == [20261101, "신림선", "보라매병원"], shifted.iloc[0].tolist()

        # 20261101 같은 숫자 날짜가 1970년으로 밀리지 않는다
        dated = P.transform(make(tmp, [{"cast": {"사용일자": "date"}}], table="t4"), P.read_csv(tmp / "in.csv"))
        assert str(dated["사용일자"].iloc[0].date()) == "2026-11-01", dated["사용일자"].iloc[0]

        # 빈 값이 있는 컬럼을 int로 바꾸려 하면 몇 개인지 알려 준다
        (tmp / "blank.csv").write_text("역명,승차총승객수\n강남,100\n사당,\n", encoding="utf-8")
        blank = make(tmp, [{"cast": {"승차총승객수": "int"}}], table="t5")
        blank.source.path = str(tmp / "blank.csv")
        try:
            P.run(blank)
        except P.PipelineError as e:
            assert "빈 값 1개" in str(e), str(e)
        else:
            raise AssertionError("빈 값을 잡지 못했습니다")

        # CSV 자체가 깨졌을 때
        (tmp / "broken.csv").write_text('a,b\n1,"2\n', encoding="utf-8")
        try:
            P.read_csv(tmp / "broken.csv")
        except P.PipelineError as e:
            assert "깨져" in str(e), str(e)
        else:
            raise AssertionError("깨진 CSV를 잡지 못했습니다")

        # 테이블 이름은 평범한 식별자만 받는다
        try:
            P.Output(database="w.db", table='x" ; DROP TABLE y --')
        except Exception as e:
            assert "쓸 수 없습니다" in str(e), str(e)
        else:
            raise AssertionError("테이블 이름 검증이 동작하지 않았습니다")

        # 컬럼 구성이 다른 테이블에는 넣지 않는다
        import pandas as pd

        other = make(tmp, [], table="t6")
        P.load(other, pd.DataFrame({"a": [1]}))
        try:
            P.load(other, pd.DataFrame({"zzz": [1]}))
        except P.PipelineError as e:
            assert "다른 컬럼 구성" in str(e), str(e)
        else:
            raise AssertionError("컬럼 구성 차이를 잡지 못했습니다")

        # 성공도 실패도 실행 이력에 남는다
        logged = make(tmp, [{"filter": "노선명 == '2호선'"}], table="t7")
        P.run(logged)
        missing = make(tmp, [{"select": ["없는컬럼"]}], table="t7")
        try:
            P.run(missing)
        except P.PipelineError:
            pass
        history = P.run_log(logged.output.database).head(2)
        assert list(history["status"]) == ["실패", "성공"], list(history["status"])
        assert history["rows"].iloc[0] == 0 and history["rows"].iloc[1] > 0, history["rows"].tolist()
        assert "없는컬럼" in history["message"].iloc[0], history["message"].iloc[0]

        # 적재한 테이블을 다시 읽어 집계한다
        raw = make(tmp, [{"cast": {"승차총승객수": "int"}}], table="daily")
        P.run(raw)
        rolled = P.Pipeline.model_validate({
            "name": "rolled",
            "source": {"table": "daily"},
            "steps": [{"group": {"by": ["노선명"], "sum": ["승차총승객수"]}}],
            "output": {"database": str(tmp / "w.db"), "table": "rolled"},
        })
        assert P.run(rolled) == 2
        with closing(sqlite3.connect(str(tmp / "w.db"))) as conn:
            got = dict(conn.execute("SELECT 노선명, 승차총승객수 FROM rolled").fetchall())
        assert got == {"2호선": 25000, "4호선": 5000}, got

        # 날짜에서 연월을 뽑아 묶는다
        monthly = make(tmp, [
            {"cast": {"사용일자": "date", "승차총승객수": "int"}},
            {"month": {"사용일자": "연월"}},
            {"group": {"by": ["연월"], "sum": ["승차총승객수"]}},
        ], table="monthly")
        assert P.validate(monthly) == [], P.validate(monthly)
        rolled_up = P.transform(monthly, P.read_csv(tmp / "in.csv"))
        assert rolled_up.to_dict("records") == [{"연월": "2026-11", "승차총승객수": 30000}], rolled_up

        # 날짜로 읽을 수 없는 값은 연월을 만들지 않고 막는다
        (tmp / "nodate.csv").write_text("사용일자\n내일\n", encoding="utf-8")
        broken_date = make(tmp, [{"month": {"사용일자": "연월"}}], table="t11")
        try:
            P.transform(broken_date, P.read_csv(tmp / "nodate.csv"))
        except P.PipelineError as e:
            assert "날짜로 읽지 못했습니다" in str(e), str(e)
        else:
            raise AssertionError("읽을 수 없는 날짜를 잡지 못했습니다")

        # 원본 테이블이 없으면 무엇을 먼저 해야 하는지 알려 준다
        missing_table = P.Pipeline.model_validate({
            "name": "x",
            "source": {"table": "아직없음"},
            "steps": [],
            "output": {"database": str(tmp / "w.db"), "table": "x"},
        })
        try:
            P.run(missing_table)
        except P.PipelineError as e:
            assert "먼저 적재한 뒤" in str(e), str(e)
        else:
            raise AssertionError("없는 테이블을 잡지 못했습니다")

        # path 와 table 을 같이 적거나 둘 다 빼면 막는다
        for bad_source in ({"path": "a.csv", "table": "t"}, {}):
            try:
                P.Source.model_validate(bad_source)
            except Exception as e:
                assert "하나만" in str(e), str(e)
            else:
                raise AssertionError(f"source 검증이 동작하지 않았습니다: {bad_source}")

        # 규칙에 걸리면 한 행도 넣지 않는다
        bad = make(tmp, [], table="t8", checks=[{"rows_between": [10, 20]}])
        try:
            P.run(bad)
        except P.PipelineError as e:
            assert "행이 3개입니다" in str(e), str(e)
        else:
            raise AssertionError("행 수 검사가 동작하지 않았습니다")
        with closing(sqlite3.connect(str(tmp / "w.db"))) as conn:
            assert not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='t8'"
            ).fetchone(), "검사에 걸렸는데 테이블이 만들어졌습니다"

        # 음수, 중복, 빈 값을 각각 잡는다
        (tmp / "dirty.csv").write_text(
            "사용일자,노선명,역명,승차총승객수\n"
            "20261101,2호선,강남,-5\n"
            "20261101,2호선,강남,\n",
            encoding="utf-8",
        )
        dirty = make(tmp, [], table="t9", checks=[
            {"min": {"승차총승객수": 0}},
            {"unique": ["사용일자", "노선명", "역명"]},
            {"not_null": ["승차총승객수"]},
        ])
        dirty.source.path = str(tmp / "dirty.csv")
        found = P.check(dirty, P.read_csv(tmp / "dirty.csv"))
        assert len(found) == 3, found
        assert "작은 값이 1개" in found[0], found[0]
        assert "1개 겹칩니다" in found[1], found[1]
        assert "빈 값이 1개" in found[2], found[2]

        # 없는 컬럼을 가리키는 검사는 그대로 알려 준다
        ghost = make(tmp, [], table="t10", checks=[{"not_null": ["없는컬럼"]}])
        assert "없는 컬럼" in P.check(ghost, P.read_csv(tmp / "in.csv"))[0]

        # 한 파일이 실패해도 나머지는 계속 적재한다
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import backfill

        (tmp / "m_01.csv").write_text("역명,승차총승객수\n강남,100\n", encoding="utf-8")
        (tmp / "m_02.csv").write_text('a,b\n1,"2\n', encoding="utf-8")
        (tmp / "m_03.csv").write_text("역명,승차총승객수\n사당,200\n", encoding="utf-8")
        config = tmp / "many.yaml"
        config.write_text(
            "name: many\nsource:\n  path: x.csv\nsteps: []\n"
            f"output:\n  database: {(tmp / 'w.db').as_posix()}\n  table: many\n",
            encoding="utf-8",
        )
        code = backfill.main(str(config), "m_*.csv", tmp)
        assert code == 1, code
        done = P.run_log((tmp / "w.db").as_posix()).head(3)
        assert sorted(done["status"]) == ["성공", "성공", "실패"], list(done["status"])

        # --new 는 이미 성공한 파일을 건너뛰고, 고친 파일은 다시 넣는다
        database = (tmp / "w.db").as_posix()
        assert P.loaded_files(database, "many") == {"m_01.csv", "m_03.csv"}
        before = len(P.run_log(database, limit=99))
        assert backfill.main(str(config), "m_01.csv", tmp, only_new=True) == 0
        assert len(P.run_log(database, limit=99)) == before, "건너뛴 파일이 이력에 남았다"
        assert backfill.main(str(config), "m_01.csv", tmp) == 0
        assert len(P.run_log(database, limit=99)) == before + 1

        # 단계 하나에 두 가지를 적으면 설정 단계에서 막힌다
        try:
            P.Step(select=["a"], filter="a == 1")
        except Exception as e:
            assert "하나만" in str(e), str(e)
        else:
            raise AssertionError("단계 검증이 동작하지 않았습니다")

        # 덮어써도 기존 검사는 남는다
        saved = tmp / "saved.yaml"
        saved.write_text("name: a\nchecks:\n  - not_null: [역명]\n", encoding="utf-8")
        assert P.save_config(saved, {"name": "b", "steps": []}) == 1
        again = P.yaml.safe_load(saved.read_text(encoding="utf-8"))
        assert again["name"] == "b" and again["checks"] == [{"not_null": ["역명"]}], again

        # 분석: 적재 전이면 None, 평균은 날짜 수로 나눈다
        import analysis as A

        assert A.daily((tmp / "none.db").as_posix()) is None
        rides = pd.DataFrame({
            "사용일자": pd.to_datetime(["2026-01-30", "2026-01-31", "2026-02-01", "2026-01-30"]),
            "노선명": "2호선", "역명": ["a", "a", "a", "b"], "승차총승객수": [10, 20, 30, 4],
        })
        got = A.monthly_average(rides).set_index(["연월", "역명"])["하루 평균"].to_dict()
        assert got == {("2026-01", "a"): 15, ("2026-01", "b"): 2, ("2026-02", "a"): 30}, got
        assert A.top_stations(rides, 1)["역명"].tolist() == ["a"]
        assert A.weekday_weekend(rides).to_dict() == {"주말": 25, "평일": 14}


    print("모든 확인 통과")


if __name__ == "__main__":
    main()
