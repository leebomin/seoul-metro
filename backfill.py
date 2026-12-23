"""설정 하나로 data/ 의 월별 파일을 차례로 적재한다. 한 달이 실패해도 나머지는 계속 간다."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
import pipeline as P  # noqa: E402


def main(config_path: str, pattern: str = "CARD_SUBWAY_MONTH_*.csv", folder: Path = ROOT / "data",
         only_new: bool = False) -> int:
    pipeline = P.load_pipeline(config_path)
    files = sorted(Path(folder).glob(pattern))
    if not files:
        raise SystemExit(f"{folder} 에 {pattern} 에 맞는 파일이 없습니다.")

    skipped = []
    if only_new:
        # 실행 이력에 성공으로 남은 파일은 건너뛴다. 고친 파일을 다시 넣으려면 이 옵션을 빼고 돌린다.
        done = P.loaded_files(pipeline.output.database, pipeline.output.table)
        skipped = [path for path in files if path.name in done]
        files = [path for path in files if path.name not in done]
        if skipped:
            print(f"이미 들어간 {len(skipped)}개 파일을 건너뜁니다: {', '.join(p.name for p in skipped)}")
        if not files:
            print("새로 넣을 파일이 없습니다.")
            return 0

    total, failed = 0, []
    for path in files:
        # 같은 설정을 파일만 바꿔 가며 돌린다. 파일 단위로 지우고 넣기 때문에 다시 돌려도 안전하다.
        pipeline.source.path = str(path)
        try:
            rows = P.run(pipeline)
        except P.PipelineError as error:
            failed.append(path.name)
            print(f"{path.name} 실패: {str(error).splitlines()[0]}")
            continue
        total += rows
        print(f"{path.name} {rows}행")

    print(f"\n{len(files) - len(failed)}개 파일, {total}행을 {pipeline.output.table} 에 넣었습니다.")
    if failed:
        print(f"실패한 파일 {len(failed)}개: {', '.join(failed)}")
        print("원인을 고친 뒤 같은 명령을 다시 돌리면 된다. 성공한 파일은 중복되지 않는다.")
    return 1 if failed else 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--new"]
    if len(args) not in (1, 2):
        raise SystemExit("사용법: python backfill.py pipelines/subway_year.yaml [파일패턴] [--new]")
    raise SystemExit(main(*args, only_new="--new" in sys.argv))
