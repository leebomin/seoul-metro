# seoul-metro

서울시 지하철 역별 승하차 인원 파일을 비개발자가 직접 정제·적재할 수 있게 만든 파이프라인 도구.

## 왜 만들었나

서울 열린데이터광장의 승하차 자료는 `CARD_SUBWAY_MONTH_YYYYMM.csv` 형태로 매달 새로 올라온다.
파일마다 인코딩이 cp949이고, 필요한 컬럼만 골라 숫자 타입을 맞춰 넣는 작업이 매달 똑같이 반복된다.
이 작업을 코드가 아니라 설정 파일 하나로 끝내고, 설정을 바꾸는 사람이 개발자가 아니어도 되게 하는 것이 목표다.

## 설정 파일

`pipelines/subway_monthly.yaml`

```yaml
name: subway_monthly
source:
  path: data/CARD_SUBWAY_MONTH_202611.csv
steps:
  - select: [사용일자, 노선명, 역명, 승차총승객수, 하차총승객수]
  - cast:
      승차총승객수: int
      하차총승객수: int
  - filter: "노선명 == '2호선'"
output:
  database: warehouse.db
  table: subway_monthly
```

단계는 세 가지뿐이다. `select`(컬럼 고르기), `cast`(타입 바꾸기), `filter`(조건으로 거르기).
한 단계에는 셋 중 하나만 적는다.

## 실행

```
pip install -r requirements.txt
streamlit run app.py
```

화면에서 원본 파일을 고르면 그 파일의 컬럼이 그대로 나온다. 남길 컬럼을 고르고, 타입을 바꿀 컬럼을 지정하고,
조건을 한 줄 적은 뒤 미리보기로 상위 20행이 어떻게 바뀌는지 확인하고 적재한다.
조립한 설정은 아래 "설정 파일"에 YAML로 그대로 나오고, 버튼 하나로 `pipelines/` 에 저장된다.

설정 파일이 있으면 화면 없이도 돌릴 수 있다.

```
python src/pipeline.py pipelines/subway_monthly.yaml
```

다음 달 파일을 받으면 `source.path`의 연월만 고쳐서 다시 돌린다.
같은 파일을 두 번 돌려도 행이 겹치지 않는다. 적재할 때 `_source_file` 컬럼으로 파일 단위를 구분해 먼저 지우고 넣는다.

## 설정이 틀렸을 때

실행 전에 파일 헤더와 설정을 맞춰 보고, 없는 컬럼을 가리키면 파일에 있는 컬럼 목록과 함께 알려 준다.
타입 변환이 실패하면 바꿀 수 없는 값이 몇 개이고 어떤 값인지 보여 준다.

```
2번 단계에서 '승차총승객수' 컬럼을 int로 바꾸지 못했습니다. 바꿀 수 없는 값 1개, 예: ['집계중']
```

## 확인

```
python tests/test_pipeline.py
```

## 자료

서울 열린데이터광장, 지하철호선별 역별 승하차 인원 정보 (OA-12914).
원본 CSV는 저장소에 넣지 않는다. `data/` 폴더에 직접 내려받아 둔다.
