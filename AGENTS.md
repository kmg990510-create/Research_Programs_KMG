# AGENTS.md — Research_Programs_KMG 공통 원칙

이 저장소의 모든 연구실 프로그램이 따르는 UI·개발 원칙이다.
각 프로그램 폴더의 `AGENTS.md`는 그 프로그램만의 규칙을 담고, 이 문서와 충돌하면 이 문서를 먼저 고친 뒤 맞춘다.

원칙의 출처는 두 가지 기존 코드다.

- `MoS2_optical_analysis/` — Raman/PL 피팅, Streamlit GUI, exe·클라우드 배포
- `legacy/FET device analysis/` — FET transfer/output 분석, CustomTkinter GUI (참고용)

## 1. 저장소 구조

```text
Research_Programs_KMG/
  AGENTS.md                 공통 원칙 (이 문서)
  RESEARCH_GUIDE.md         탐색 연구 실행·보고·정리 규범 (Start/Done/Cleanup Gate)
  scripts/
    check_repo_hygiene.py   공개 레포 위생 점검 (pre-commit 훅)
    init_research.py        새 비공개 연구 폴더 생성기
  app.py                    통합 Streamlit 진입점 (Program Hub + 3개 프로그램 전환)
  Run_Lab_GUI.cmd           통합 GUI Windows 실행 스크립트
  Run_Job_Monitor.cmd       장시간 계산 대기열 모니터 (labkit.jobqueue, 터미널 창)
  MoS2_optical_analysis/    Raman/PL 분석
  FET_analysis/             FET 분석 (새로 작성 중, 진행 단계는 FET_analysis/AGENTS.md)
  MoS2_adsorption_sim/      MoS2 흡착 에너지 uMLIP + DFT-D3 시뮬레이션
  labkit/                   공용 코드: Plotly 테마, 사이드바 구획, 계산 작업 대기열 (6장 참고)
  legacy/                   이전 프로그램. 참고용이며 수정하지 않고 코드를 가져오지 않는다
```

- 프로그램 하나는 폴더 하나이고, 그 폴더만으로 실행·테스트·배포가 된다. 통합 실행 시에는 루트 `app.py`(`Run_Lab_GUI.cmd`)가 `Program Hub`에서 세 프로그램을 함께 띄운다.
- 통합 실행 시 `sys.modules` 패키지 충돌이 나지 않도록 각 프로그램의 Streamlit GUI 패키지 이름은 고유하게 둔다 (`mos2_gui`, `fet_gui`, `ads_gui`).
- 프로그램 폴더는 `AGENTS.md`, `README.md`, 기준 설정 `config.yaml`, 합성 `tests/`, `docs/`를 가진다.
- **공개 코드 / 비공개 연구·데이터 분리 원칙 (이 저장소는 공개 레포다):**
  - **공개(git 추적):** 누구에게나 적용되는 공용 분석·시뮬레이션·GUI 코드(`*_core/`, `*_gui/`, `fitting/`, `labkit/`), 프로그램 공통 기준 설정(`config.yaml`), 합성 fixture 기반 단위 테스트(`tests/`), 아키텍처·원리 문서(`docs/`).
  - **비공개(로컬 전용, `data/` 및 `research/` 통째로 git 제외):**
    - `data/`: 측정 원본(`data/raw/`), 정규 GUI/CLI 배치 결과(`data/results/`), 공용 분자(`data/molecules/`), 휴지통(`data/bin/`).
    - `research/<topic>/`: 특정 연구 주제의 스크립트(`scripts/`), 연구 전용 설정 YAML·후보·구조(`configs/`), 연구 전용 모듈·테스트(`engine/`, `tests/`), 계산 결과(`mlip/`, `dft/`), 보고서(`reports/*.md`, `*.pptx`, 발표 PDF), 그림(`figures/`), 실행 로그(`logs/`), 연구 계획(`PLANS.md`), `README.md`, 임시 `scratch/`.
  - **`tests/` vs `research/` 구분:** `tests/`는 공용 프로그램 코드 자체를 합성 입력으로 검증한다. 특정 분자·공정 조건·실험 구조(`.cif`)·연구 가설 관련 코드·설정·테스트는 전부 `research/<topic>/`에 둔다.
  - 탐색 연구를 시작할 때는 `python scripts/init_research.py --program <prog> --topic <topic>`을 실행하고, [RESEARCH_GUIDE.md](RESEARCH_GUIDE.md)의 Start / Done / Cleanup Gate를 따른다.
  - `data/` 아래에는 `.gitkeep`을 두지 않고 코드가 출력 폴더를 `mkdir(parents=True, exist_ok=True)`로 자동 생성한다.
  - git 추적 파일 이름에는 판 번호 접미(`_v2`, `_updated`, `_final`, `_review`)를 붙이지 않는다 (이전 판은 git 이력이 보관). git 밖에 있는 `research/` 보고서는 판 번호(`_vN`, `_vN_M`)를 쓰며 규칙은 [RESEARCH_GUIDE.md](RESEARCH_GUIDE.md) 3장에 있다.
  - `data/`와 `research/`는 지금 이 PC에만 있다 (원격·백업 없음). 삭제·덮어쓰기·대량 이동 전에 사용자에게 확인한다.

#### 새 파일 저장 위치 판단표

| 파일 성격 | 저장 위치 | 공개 여부 |
| --- | --- | --- |
| 프로그램 코어·GUI·합성 단위 테스트 | `<Program>/<pkg>_core/`, `<pkg>_gui/`, `tests/` | 공개 |
| 프로그램 공용 기본 설정 YAML | `<Program>/config.yaml` (Raman 그래프는 `raman_graph.yaml`) | 공개 |
| 프로그램 아키텍처·기능 설계 계획·개발 기록 | `<Program>/docs/PLAN.md`, `docs/DEV_LOG.md` (연구 수치·시료 관찰 금지) | 공개 |
| 측정 원본·정규 GUI/CLI 파이프라인 결과 | `<Program>/data/{raw,results,molecules,bin}/` | **비공개** |
| 특정 연구 주제 일체(코드·설정·테스트·결과·보고서·로그·그림·`PLANS.md`) | `<Program>/research/<topic>/` | **비공개** |
| 결과 수치·결론이 하드코딩된 발표/보고서 빌더(`build_*pptx*.py`, `build_deck.py`) | `<Program>/research/<topic>/reports/` (또는 `data/.../reports/`) | **비공개** |

## 2. 개발 원칙

1. **계산과 화면을 분리한다.** 분석 코드는 `streamlit`을 import하지 않는다. CLI와 GUI는 같은 분석 함수를 부르기만 한다.
2. **장비 파일은 표준 내부 모델로 바꾼 뒤 분석한다.** 장비별 형식(시트 이름, 열 이름, 헤더)은 reader와 파싱 프로필 YAML 안에만 둔다. 새 reader는 실제 예시 파일이 생겼을 때만 만든다.
3. **분석과 저장을 분리한다.** 분석은 메모리에서 끝내고, 디스크 쓰기는 사용자가 검토한 뒤 별도 단계에서 한다 (FET의 `pipeline.run_folder` / `report.export.export_run` 방식).
4. **자동 분석 후 사람이 검토한다.** 자동 추출 → 의심 항목 표시 → 수동 수정·제외 → 확정 순서를 따른다. 수동 수정과 제외는 원본을 덮어쓰지 않고 별도 기록으로 남긴다.
5. **데이터를 조용히 버리거나 꾸미지 않는다.**
   - 추출에 실패한 값은 `0`이 아니라 빈 값(`None`/NaN)으로 둔다.
   - 품질 문제는 원인을 이름으로 가진 경고로 남긴다.
   - 점을 제거하는 처리(예: 누설 마스킹)는 기본값이 아니라 명시적으로 고른 모드에서만 한다.
   - 지원하지 않는 경우(예: p-type FET)는 추정하지 않고 표시한 뒤 요약에서 뺀다.
6. **방법 선택을 드러낸다.** 방법에 따라 값이 달라지는 항목(Vth 방법, 이동도 영역, sweep 방향, 피팅 모델)은 설정에 이름으로 있고 결과에도 기록된다.
7. **과학적 수치는 YAML에만 둔다.** 피크 위치, 윈도우, 임계값, 소자 치수 같은 값을 Python 리터럴로 쓰지 않는다. 프로그램마다 기준 설정 파일은 하나다 (MoS2 `config.yaml`, FET `config.yaml`). 화면 표시용 값(보여 주는 범위, 선 색)은 MoS2에서 `raman_graph.yaml`에 두며, 이것도 Python 리터럴로 쓰지 않는다. 설정 키에는 한국어 주석을 단다.
8. **결과는 재현 가능해야 한다.** 결과마다 프로그램 버전과 git commit, 사용한 설정 전체, 입력 파일 목록(가능하면 SHA-256), GUI에서 한 수정 내역을 함께 저장한다.
9. **단위를 명시한다.** 변수·열 이름에 단위를 붙이고(`W_um`, `t_ox_nm`), 단위 변환은 코드에 드러나게 쓴다.
10. **라이브러리 코드는 `print` 대신 `logging`을 쓴다.** 로그 설정은 CLI와 GUI 진입점에서만 한다.
11. **의존성은 실제로 필요할 때만 추가한다.**

### 기능 단위와 protocol

프로그램은 기능의 묶음으로 보고, 기능 하나를 protocol 하나로 정리한다. 이미 있는 기능과 연구에서 승격된 방법이 같은 틀을 쓴다. protocol은 다른 사람이 같은 분석을 같은 방식으로 하기 위한 단위다.

- **protocol 하나의 크기:** 혼자 실행할 수 있고 자기 출력 계약(파일, 열 이름)을 가진 단위다 (예: Raman 피팅, PL 피팅, transfer 추출부터 내보내기까지, 포즈 스크리닝, 1D 결합 곡선). 보정 여부나 추출 방법처럼 그 안에서 고르는 것은 protocol이 아니라 그 protocol의 옵션이다.
- **protocol의 범위는 방법까지다.** 방법은 공개, 데이터는 비공개다. 다른 데이터에도 그대로 쓸 수 있는 절차만 protocol이 되고, 그 방법으로 특정 연구에서 무엇을 찾았는지는 `research/<topic>/`에 남는다.
- **protocol 문서가 답하는 것:** 무엇에 답하는가, 입력(형식과 폴더 규칙), 실행 방법(GUI 경로와 CLI 명령), 쓰는 `config.yaml` 키, 사람이 검토·결정하는 지점, 출력 파일, 결과가 맞는지 확인하는 법.
- **승격은 사용자가 결정한다.** 연구 코드를 공용 영역으로 먼저 옮기거나 일반화하지 않고, 후보가 보이면 알리기만 한다. 승격 전 확인 사항은 [RESEARCH_GUIDE.md](RESEARCH_GUIDE.md) 7장에 있다.
- **기존 기능을 protocol로 정리하다 드러나는 빈칸**(내보내기 없음, 즉시 저장이 아님 등)은 그 자리에서 고치지 않고 9장 목록에 적는다. 고치는 것은 별도 작업이다.

## 3. UI 원칙

### 페이지 순서

모든 프로그램이 같은 흐름을 쓴다. 해당 없는 단계는 생략하되 순서는 바꾸지 않는다.
검토할 항목이 수십 개 수준이면 Review와 Viewer를 한 페이지로 합친다: 목록과 선택한 항목의 그래프·결정을 나란히 둔다 (FET `Devices`).

| 단계 | 하는 일 | MoS2 | FET |
| --- | --- | --- | --- |
| Run | 데이터 선택, 설정, 분석 실행 | `1_Run_Analysis` | 파일 불러오기, 치수·분석 설정 |
| Review | 의심 항목 확인, 수정·제외 | `2_Flagged_Spectra` | `Devices` (목록 + 그래프 + 결정) |
| Viewer | 개별 항목 상세 | `3_All_Spectra_Viewer`, `4_Map_Viewer` | `Devices` 안의 Detail / Gallery 보기 |
| Compare | 그룹·시료 비교, 스펙트럼 PCA·밴드 분석 | `5_Model_Comparison`, `6_Spectral_Analysis`, `7_Sample_Comparison` | 그룹 overlay, boxplot |
| Finalize | 확정, 내보내기 | `8_Finalize` | export |

### 화면 규칙

- 모든 화면은 고정 전체 폭 상단 헤더(`#14273b`, 48 px, `labkit/chrome.py`)와 밝은 슬레이트 UI 테마(`.streamlit/config.toml`: `#f2f6fa` 바탕, `#e7eef5` 사이드바, `#067674` 강조, `#14273b` 글자, `#ccd9e5` 테두리)를 공유한다. UI 강조색은 데이터 의미별 색상 규칙을 덮어쓰지 않는다.
- 사이드바에는 여러 단계에서 유지되는 작업 대상(통합 실행의 `1) Program`, 그다음 활성 `Batch` 또는 `Report`)만 기본 펼침으로 둔다. 번호 붙은 접이식 구획 규칙(`labkit.sidebar.sidebar_section`)은 사이드바 항목에만 적용한다.
- 본문은 `프로그램 제목 + 단계 이동(segmented_control)` → `공통 필터 한 줄` → `단계 제목` → `하위 보기(segmented_control) + 오른쪽 설정/관리 popover` → `테두리 카드(st.container(border=True)) 결과` 계층을 따른다. 본문 입력은 각 업무 영역(Run 입력, 필터, Figure settings, 판정/관리 popover)에 둔다.
- 필터 선택은 페이지를 옮겨도 유지되며, 활성 필터 범위와 표시 개수를 결과 가까이 보여 준다.
- 판단(승인·제외)은 근거가 되는 그래프와 같은 화면에서 한다. 넓은 화면에서는 목록–그래프–판정을 나란히 두고, 좁은 창에서는 곡선과 판정이 자연스럽게 아래로 재배치되도록 반응형 레이아웃을 쓴다.
- 다시 계산할 필요가 없는 수정(결정, 메모, 그룹 이름)은 즉시 저장한다. 다시 계산해야 하는 입력만 `Apply` 버튼을 쓴다.
- 효과가 없는 입력란은 숨기지 않고 비활성화한다.
- 기본값만으로 분석이 실행되어야 한다. 자주 안 쓰는 설정은 `Advanced` expander 또는 설정 popover에 넣는다.
- 분석 결과에 영향을 주는 입력(FET의 `W`, `L`, `t_ox`, `eps_r` 등)은 Run 단계에서 항상 보이고 결과에 기록된다.
- 화면 라벨과 그래프 축은 영어, 사용 매뉴얼과 설정 주석은 한국어로 쓴다.
- 축 라벨에는 항상 단위를 쓴다.
- 삭제는 휴지통 이동(soft-delete)이 먼저고, 영구 삭제는 명시적 확인을 받는다.
- 오래 걸리는 작업은 진행 상태를 보여 주고, 원본 로그는 `Advanced`에 둔다.

### 그래프

- 화면의 대화형 그래프는 Plotly, 내보내는 그림 파일은 matplotlib로 그린다.
- 모든 프로그램의 모든 그래프가 하나의 모양을 쓴다: `labkit/plot_theme.py`의 논문 스타일 (Arial 14, 흰 바탕, 사방 테두리 축, 눈금 안쪽). 프로그램이나 페이지가 자기 테마를 따로 만들지 않는다.
- 그래프 코드는 색·선 굵기·점 크기 숫자를 직접 쓰지 않고 `labkit.plot_theme`의 이름을 쓴다.
  - 색 역할: `DATA`(측정 곡선), `AUX`(보조·기준선·제외된 것), `FIT`(fit·접선), `MARK`(추출한 값), `STATUS_COLORS`(valid/attention/invalid), `CATEGORICAL`(그룹·샘플)
  - 색상표: `SEQUENTIAL`(순서 있는 값), `DIVERGING`(0 같은 중심이 있는 값)
  - 선 굵기: `LINE_DATA`, `LINE_AUX`, `LINE_FIT`. 점 크기: `MARKER_ON_LINE`, `MARKER_RAW`, `MARKER_CENTER`, `MARKER_MAP`
  - 점 테두리: `OUTLINE`, `OUTLINE_THIN`. 오차막대: `ERRORBAR_WIDTH`, `ERRORBAR_CAP`
- 그리기 직전에 `finish_figure`가 모든 그래프에 같은 마무리를 한다: 위첨자 표기(`cm^-1` → `cm⁻¹`), 10의 거듭제곱 표기, 격자, 범례 위치, colorbar 모양. 축 제목은 `이름 (단위)` 형식으로 쓴다 (`axis_label`).
- 격자는 기본으로 없다. 사용자가 결과 영역 `Figure settings` popover의 `Grid`로 켜며, 모든 그래프에 같이 적용된다. 같은 popover의 `Image format`(png/svg)도 모든 그래프에 적용되며, 전역 옵션임을 popover 안에 함께 명시한다.
- 그래프마다 달라도 되는 것은 근거가 있는 것뿐이다.
  - 축 스케일: 값이 여러 자릿수에 걸치면 log
  - 가로세로 1:1: x와 y가 같은 물리량(위치)인 맵
  - 범례 위치: 선·점 그래프는 안쪽 좌상단(`LEGEND_INSIDE`), 면을 채우는 그래프(맵·막대·히스토그램·box)와 항목이 많은 그래프는 오른쪽 바깥(`LEGEND_RIGHT`). colorbar가 오른쪽에 있는 맵은 위쪽
  - 글씨 크기: 패널이 작은 그래프만 작게 (FET/Adsorption Gallery)
  - 의미가 고정된 색: 피크 종류별 색(MoS2 Spectrum, `raman_graph.yaml`)
- 그리는 코드는 추출·피팅 함수 안에 넣지 않는다.
- 모든 그래프는 사용자가 가로·세로 크기(px)를 정할 수 있다. 입력은 결과 영역의 `Figure settings` popover에 두고, 가로 기본값은 페이지 폭에 맞춤이다. 카메라 버튼으로 저장한 그림도 같은 크기이고 해상도는 3배다. 그리는 쪽은 파일 이름만 넘긴다 (`labkit/figure_size.py`).

### 페이지 코드

- 페이지 파일은 화면 배치만 한다. 로직은 각 GUI 패키지의 `components/` (`mos2_gui/components/`, `fet_gui/components/`, `ads_gui/components/`) 또는 분석 패키지에 둔다.
- 두 페이지 이상이 쓰는 계산은 component 한 곳에만 둔다 (MoS2: strain·doping은 `derived_parameters.py`, 스펙트럼 축 변환과 처음 보여 주는 범위는 `spectrum_view.py`).
- 페이지 파일이 400줄을 넘으면 component로 나눈다.
- `st.session_state` 키는 `페이지이름_용도` 형태로 붙인다.

## 4. 출력 계약

- 표준 형식은 요약 CSV와 메타데이터 JSON이다. CSV는 Origin에 바로 불러올 수 있는 형태(첫 행이 열 이름, 열마다 단위 표기)로 쓴다.
- 출력 파일 이름, 열 이름, 상태 값은 각 프로그램 `AGENTS.md`의 "Output Contracts"에 적고, 바꿀 때는 코드와 문서를 같은 커밋에서 바꾼다.
- 항목 상태는 3단계로 표시한다: `valid` / `attention` / `invalid`. 세부 원인은 별도 열이나 경고 코드로 남긴다 (FET의 `reasons`, `warnings.csv`).
- 요약 통계에 넣을지 여부는 한 함수에서만 판단한다 (FET `counts_in_summary`, 사람의 결정까지 반영한 값은 `pipeline.results_frame`의 `included`). GUI, 저장, 통계 그림이 같은 판단을 쓴다.
- `data/results/`의 결과는 여러 연구 주제가 함께 읽는 입력이다. 다른 설정으로 다시 분석할 때는 새 run(배치) 이름으로 쓰고 기존 결과를 덮어쓰지 않는다 ([RESEARCH_GUIDE.md](RESEARCH_GUIDE.md) 6장).
- 출력 계약이나 폴더 배치(패키지 경로, 설정 파일 위치, 결과 폴더 모양)를 바꾸면 이미 만든 결과 파일, 배포한 exe, 그 경로를 읽는 `research/` 스크립트가 함께 영향을 받는다. 별도 작업으로 하고, 옛 배치를 읽는 호환 처리나 변환 스크립트를 같은 작업에 넣으며, 바꾸기 전에 영향을 받는 연구 주제를 사용자에게 알린다.

## 5. 실행 환경

- 로컬(소스 실행, Windows exe)과 클라우드(Streamlit Cloud, Docker)를 모두 지원한다.
- 환경 구분은 한 함수에서만 한다 (MoS2 `runtime_paths.is_cloud_runtime()`).
- 클라우드에서는 업로드로 받고 다운로드로 내보낸다. 로컬 폴더 경로나 데스크톱 창이 필요한 기능은 숨긴다.
- 클라우드 컨테이너는 메모리가 1 GB 수준이라고 가정하고, 병렬 worker 수와 화면 갱신 빈도의 기본값을 낮게 둔다.

## 6. 공용 코드 (`labkit`)

- 두 번째 프로그램에서 실제로 같은 코드가 필요해졌을 때만 `labkit/`으로 옮긴다. 미리 만들지 않는다.
- 후보: Plotly 테마, 사이드바 구획, 클라우드 감지, 업로드/압축 해제, zip 내보내기, 휴지통, 빌드 정보, 재현성 메타데이터 작성.
- 지금 들어 있는 것: `labkit/plot_theme.py`(논문 스타일 Plotly 모양), `labkit/sidebar.py`(번호 붙은 사이드바 구획), `labkit/figure_size.py`(그래프 크기·격자·이미지 형식 입력·`Figure settings` popover와 그리기), `labkit/chrome.py`(고정 상단 헤더, 프로그램/단계 탐색 bar, 카드 제목, 반응형 레이아웃 CSS). 세 프로그램이 모두 쓴다.
- `labkit/jobqueue/`: 이 PC에서 오래 걸리는 계산(Docker 컨테이너, 로컬 명령)을 대기열로 돌리는 상주 관리자. 물리 코어 기준 코어·메모리 예산 안에서 여러 작업을 동시에 돌리고, 작업 순서 조건·시간 제한·재개·중지와 작업 폴더의 `_jobqueue/`(실행 명령, 입력 해시, 결과, 로그) 기록을 맡는다. 상태는 저장소 밖 `~/.labkit/jobqueue/`(SQLite)에 두고, 진행 상황은 터미널 모니터(`python -m labkit.jobqueue top`, `Run_Job_Monitor.cmd`)로 본다. 계산 방법에 대한 지식은 없고, 진행 해석기는 대기열 파일이 이름으로 가리킨다 (예: `ads_core.job_progress`). 대기열 파일과 결과는 각 `research/<topic>/`에 둔다. 사용법은 [labkit/jobqueue/README.md](labkit/jobqueue/README.md).
- 프로그램은 저장소 루트를 `sys.path`에 넣어 `labkit`을 찾는다 (FET: 페이지 맨 위, MoS2: `mos2_gui/__init__.py`, Adsorption: 페이지 맨 위, 통합 실행: 루트 `app.py`).
- 배포물에는 `labkit`과 루트 `.streamlit/`을 프로그램 안에 넣는다: Docker는 `COPY labkit/ $HOME/app/labkit/` 및 `COPY .streamlit/ $HOME/app/.streamlit/`, PyInstaller spec은 `pathex`와 `hiddenimports`에 추가한다.
- 그림을 그리는 코드는 `st.plotly_chart`를 직접 부르지 않고 `labkit.figure_size.show_figure`(또는 프로그램의 얇은 래퍼)를 쓴다.
- `labkit`에는 특정 측정 방법(Raman, FET)에 대한 지식을 넣지 않는다.

## 7. 테스트와 Git

- 테스트는 `data/`와 `research/` 아래 어떤 파일에도 의존하지 않는다. 합성 입력·fixture만 만들어 쓰고, 실제 파일이 필요한 테스트는 파일이 없으면 skip한다.
- 추출·피팅 방법을 바꾸면 기존 결과와의 차이를 수치로 확인한 뒤 기본값을 바꾼다 (MoS2 TASK-021 방식).
- 작업마다 브랜치를 만든다 (`feat/...`, `fix/...`, `chore/...`, `exp/...`). 커밋은 작게, 동작이 바뀌면 문서도 같은 커밋에 넣는다.
- 커밋 전 `python scripts/check_repo_hygiene.py` (`.git/hooks/pre-commit` 자동 실행)로 비공개 경로·바이너리·판 번호 파일 혼입을 차단한다. 새 클론에서는 `python scripts/check_repo_hygiene.py --install-hook`으로 훅을 등록한다.
- exe 빌드·패키징은 사용자가 요청했을 때만 실행한다.
- 릴리스 태그는 프로그램별 접두어를 쓴다 (`mos2-v<version>`, `fet-v<version>`).

## 8. FET 구현 방침

`legacy/FET device analysis/`는 참고 자료다. 설계 의도와 정책은 가져오고, 코드는 가져오지 않는다.

- `FET_analysis/`의 코드는 새로 쓴다. legacy 파일을 복사하거나 옮겨 적지 않는다.
- legacy에서 가져오는 것은 정책이다: 표준 내부 모델, 장비별 reader 분리, 분석과 저장의 분리, 누설 전류 정책(점을 지우지 않고 평가만), off 전류 정책(고정 점 개수가 아니라 안정 구간), 실패 값은 빈 값, 원인 이름이 붙은 경고, 재현성 메타데이터.
- legacy의 출력은 검증용 기준값으로 쓴다. 같은 입력에서 값이 다르면 원인을 설명할 수 있어야 한다. 일치시키는 것이 목표는 아니다.
- 화면은 3장의 페이지 순서와 사이드바 규칙을 따르는 Streamlit으로 만든다.

## 9. 현재 코드가 원칙과 다른 부분

고칠 때는 별도 작업으로 한다.

- MoS2 페이지 파일이 크다: `7_Sample_Comparison.py` 1560줄, `1_Run_Analysis.py` 939줄, `3_All_Spectra_Viewer.py` 867줄.
- MoS2 페이지마다 `sys.path` 부트스트랩 코드가 복사되어 있다.
- GitHub Actions 워크플로(`.github/workflows/build-mos2-optical-analysis.yml`)는 MoS2 exe 빌드만 다룬다 (루트 `requirements.txt`와 `Dockerfile`은 통합 `app.py` 기준으로 세 프로그램을 함께 포함한다).
- 상태 열 이름이 다르다: MoS2는 `fit_status`, FET는 `status`. 값은 둘 다 `valid` / `attention` / `invalid`다.
- 그림 파일을 내보내는 기능은 두 프로그램 모두 없다. 화면의 그림을 카메라 버튼으로 저장한다.
- `legacy/FET device analysis/`는 자체 `.git`을 가진 별도 저장소다. 이 저장소에 그대로 `git add` 하지 않는다.
- 글씨 크기·눈금 방향 같은 세부 스타일 입력은 아직 공용이 아니다: Sample Comparison(`5) Figure`)과 Map Viewer(Figure style 탭)에만 있다.
- MoS2 Spectrum의 선 색·굵기는 `raman_graph.yaml` 값을 그대로 쓰며 `labkit`의 역할 이름을 쓰지 않는다.
- MoS2는 결정·메모를 즉시 저장하지 않고 버튼으로 저장한다: Flagged Spectra의 `Apply Edits to Active Report`, Map Viewer의 `Apply to N point(s)`.
- MoS2 데스크톱 편집기(`mos2_gui/desktop_editor/plot_widget.py`)는 처음 보여 주는 범위를 자체 코드와 기본값으로 정한다 (`spectrum_view.py`를 쓰지 않는다).
- MoS2의 명령줄 진입 모듈(`run_raw_pipeline.py` 등)은 요약을 `print`로 낸다. 단계 진행 상황만 `mos2.progress` 로거를 쓴다.
- 기능별 protocol 문서와 그 틀이 아직 없다 (예정 위치 `<Program>/protocols/`). 사람이 따라 하는 절차 문서는 MoS2 사용 매뉴얼 pptx 하나뿐이다.
- 공개 코드가 비공개 연구 폴더의 배치를 안다: `ads_gui/pages/4_Coverage_Dimer.py`가 `research/*/mlip`을 탐색하고, `ads_core/config.py`의 `infer_project_root`가 `research/<topic>/configs/` 경로를 가정한다. 연구 폴더 모양을 바꾸면 함께 고쳐야 한다.
- "허용된 색만 쓴다"를 확인하는 테스트는 없다.
- `labkit`을 넣은 뒤 Docker 이미지와 exe를 다시 빌드해 확인하지 않았다.

## 10. AI 에이전트 작업 방식

이 저장소에서 작업하는 AI(Claude, Codex 등)가 따르는 사용자 합의다. 위 규칙과 [RESEARCH_GUIDE.md](RESEARCH_GUIDE.md)에 더해 적용한다.

- **결과물은 로컬에 둔다.** 설명·보고·발표 자료는 대화 답변이나 작업 폴더의 파일(`.md`, `.pptx` 등)로 낸다. 사용자가 요청하지 않으면 외부 게시(Artifact, 웹 공유 페이지, 클라우드 문서)를 만들지 않는다. 동료에게 보낼 자료여도 같다.
- **임시 스크립트도 저장소 안에 둔다.** 탐색용 코드는 시스템 임시 폴더가 아니라 `research/<topic>/scratch/`에 만들고, 결과가 보고서·README에 쓰이면 `scripts/`로 옮기고 `logs/`에 기록을 남긴다. git이 무시하는 `data/results/` 아래에는 코드를 두지 않는다.
- **장시간 계산(DFT 등)은 `labkit.jobqueue`로 돌린다.** 사용자가 "실행해줘" 정도로만 말해도 대기열 파일(`research/<topic>/configs/queues/*.yaml`)을 만들고 `--dry-run`으로 확인한 뒤 `python -m labkit.jobqueue submit <파일> --prefix <run_접두어>`로 넣는다. `submit`이 모니터 창을 자동으로 띄우므로 사용자가 따로 켤 필요가 없다 (끄는 옵션 `--no-monitor`는 요청받을 때만). 임의의 `docker run`이나 별도 PowerShell 대기열로 돌리지 않는다. 코어 예산은 5코어(`python -m labkit.jobqueue config`)이고, 사용법은 [labkit/jobqueue/README.md](labkit/jobqueue/README.md).
- **Windows 실행 환경 주의:**
  - 데스크톱 앱(Claude 등 패키지 앱) 안에서 실행한 명령은 `%LOCALAPPDATA%`/`%APPDATA%`의 앱 전용 사본을 본다. 작업 스케줄러 프로세스와 공유할 상태는 이 폴더에 두지 않는다 (`labkit.jobqueue`는 `~/.labkit/`).
  - 앱 세션이 끝나면 그 세션이 띄운 자식 프로세스도 함께 끝날 수 있다. 오래 도는 일은 작업 스케줄러로 띄운 프로세스나 분리 실행한 컨테이너에 맡긴다.
  - Windows PowerShell 5.1: 네이티브 명령의 stderr가 오류 레코드로 바뀌므로(`$ErrorActionPreference='Stop'`이면 중단) 필요한 곳만 `Continue`로 감싼다. `Tee-Object`·`>`는 UTF-16, `Set-Content`는 ANSI로 쓰므로 로그와 설정은 UTF-8로 명시해 쓴다. `Get-Content -Raw`보다 `[System.IO.File]::ReadAllText(path, UTF8)`을 쓴다.
  - Python 콘솔 출력은 cp949로 깨질 수 있으므로 CLI 진입점에서 `sys.stdout.reconfigure(encoding="utf-8")`를 쓴다.
- **사용자가 정할 일은 멈추고 묻는다:** 공용 코드로의 승격(RESEARCH_GUIDE 7장), `data/`·`research/`의 삭제·덮어쓰기·대량 이동, 외부 게시, 커밋되지 않은 사용자 수정이 섞인 파일의 커밋. 사용자의 미커밋 수정은 자기 커밋에 섞지 않는다.
