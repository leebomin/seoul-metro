"""도구 실행 시간을 재고, 직접 잰 수작업 시간과 비교한다.

수작업 시간은 사람이 스톱워치로 재야 하는 값이라 코드로 대신할 수 없다.
한 달치 파일을 엑셀이나 즉석 스크립트로 정제해 넣어 보고, 걸린 시간을 분 단위로 --manual 에 넣는다.

    python bench.py pipelines/subway_monthly.yaml
    python bench.py pipelines/subway_monthly.yaml --manual 25
"""
import argparse
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
import pipeline as P  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("config")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--manual", type=float, help="수작업에 걸린 시간(분). 직접 잰 값만 넣는다.")
    args = parser.parse_args()

    config = P.load_pipeline(args.config)
    rows, times = 0, []
    for _ in range(args.runs):
        start = time.perf_counter()
        rows = P.run(config)
        times.append(time.perf_counter() - start)

    source = Path(config.source.path)
    total = len(P.read_csv(source))
    median = statistics.median(times)
    print(f"원본 {source.name}: {total:,}행")
    print(f"적재 {rows:,}행, {args.runs}회 중앙값 {median:.2f}초 (최소 {min(times):.2f}, 최대 {max(times):.2f})")

    if args.manual is None:
        print("\n수작업 시간을 재서 --manual 에 분 단위로 넣으면 비교값이 나온다.")
        return
    print(f"\n수작업 {args.manual:g}분 → 도구 {median:.2f}초")
    print(f"이력서 문구: 매달 {args.manual:g}분 걸리던 정제·적재를 설정 한 줄 수정과 {median:.1f}초로 단축")


if __name__ == "__main__":
    main()
