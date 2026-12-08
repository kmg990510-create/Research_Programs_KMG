# Protocol: 스펙트럼 PCA / target 분석

코드: `fitting/mos2_core/spectral/` · 설정: `config.yaml`의 `spectral` 섹션 · 테스트: `tests/test_spectral_core.py`, `tests/test_spectral_export.py`

## 1. 무엇에 답하는가

같은 축 위의 Raman 또는 PL 스펙트럼 묶음(맵이든 아니든) 안에서

- 스펙트럼끼리 어떤 모양으로 달라지는가 (PCA loading, score, 설명 분산)
- 고른 밴드가 loading에 잡음 대비 몇 σ로 실려 있는가, 그것이 공간 섞기(pixel shuffle) 대비 우연 이상인가
- 고른 밴드·템플릿의 크기가 스펙트럼마다 어떻게 분포하고, 서로 같이 움직이는가 (공변량을 뺀 partial r)
- 여러 시료(그룹)의 값이 기준 시료에서 얼마나 벗어나는가 (robust z)

피크 이름, 물질(유기물, MoS2/WSe2 이종접합 등), 시료를 가정하지 않는다. 무엇을 볼지는 전부 spec으로 넣는다.

## 2. 입력

- 시료 하나 = 입력 하나(`label=path`). path는
  - Raman TXT 스펙트럼 폴더 (`load_raman_txt_directory` 형식, 파일 이름의 점 좌표가 있으면 맵), 또는
  - fit report JSON (`spectra[]` 행마다 `raw_x`/`raw_y`). PL은 report로만 받는다 (eV 축).
- 입력은 엄격히 검사하고 고치지 않는다: 축이 스펙트럼마다 다름, 길이 불일치, 일부만 좌표 있음, 좌표 중복, 빈 칸 있는 격자, NaN은 모두 이유 코드(`axis_mismatch` 등)와 함께 멈춘다. 감소하는 축은 스펙트럼과 함께 뒤집어 증가 순서로 둔다.
- 맵이 필요한 단계(despike, 공간 평활, row reference, 블록 통계, 공간 null, region)는 맵이 아닌 입력이면 `not_a_map`으로 멈춘다.

## 3. spec (분석마다 넣는 값)

run YAML 하나에 쓴다. 모르는 키는 오류다. 창은 모두 닫힌 구간 `[low, high]`이고 단위는 축 단위(Raman cm-1, PL eV).

```yaml
range: [low, high]                 # PCA·템플릿에 쓰는 구간 (없으면 전체 축)
exclude: [[a, b]]                  # 빼는 구간 (강한 피크, 기판 피크 등)
n_components: 5                    # 없으면 config 값
despike: false                     # 맵 공간 스파이크 제거
smoothing_width: 1                 # PCA 전 공간 평균 폭 (픽셀, 없으면 config 값)
row_reference: [[1, 3], [28, 30]]  # 행마다 왼쪽·오른쪽 열 기준 스펙트럼을 빼기 (선택)
bands:                             # 이름: [왼쪽 창, 오른쪽 창, 중심 창]
  bandA: [[l0, l1], [r0, r1], [c0, c1]]
noise_window: [n0, n1]             # loading 잡음을 재는 신호 없는 구간 (bands가 있으면 필수)
pca_null: false                    # pixel-shuffle null (맵 + bands 필요)
pca_sets: false                    # PCA에도 sets 사용: 성분 방향을 우세 세트로, 스펙트럼별 세트 신호 (bands + sets 필요)
templates:                         # Lorentzian 합 (Raman만)
  tA: {centers: [..], fwhms: [..], weights: [..]}
decoy_shifts: [-120]               # 템플릿을 옮긴 대조 템플릿
detectors: [AMF, ACE, OSP]         # matched filter (Raman만)
covariates: ["log:column"]         # 빼는 공변량: 밴드/템플릿 이름 또는 report 열, log: 접두
covariates_after_row_reference: false  # 기본: 공변량·adjust.by·normalize_by는 row reference 빼기 전 스펙트럼에서 읽음
adjust: {targets: [tA], by: [hostBand, substrateBand]}  # 선택: 스펙트럼마다 [1, by]로 회귀해 빼고 평균은 유지
normalize_by: column               # 밴드 면적을 나눌 값 (선택)
sets: {setA: [bandA, bandB]}       # 멤버마다 robust σ 단위로 정규화한 뒤 평균
pairs: [[bandA, tA]]               # partial r을 볼 쌍
regions: {left: {rows: [1, 10], columns: [[1, 5]]}}  # 영역 평균 스펙트럼 (1-based)
reference_group: A                 # 그룹 비교의 기준 label
guides: [x]                        # 그림에 그을 세로 기준선
```

## 4. 실행

- CLI:
  `python -m fitting.mos2_core.spectral.cli --spec run.yaml --input A=<path> --input B=<path> --output-dir data/results/spectral/<run_name>`
  (`--no-pca`, `--no-target`, `--no-figures`, `--modality`)
- GUI: `Compare → Spectral` (`mos2_gui/pages/6_Spectral_Analysis.py`). report를 고르고 spec YAML을 쓰거나 불러온 뒤 Run, 결과를 본 다음 `Write results folder`로 `data/results/spectral/<run_name>/`에 쓴다.
- 시료마다 PCA를 따로 한다. 시료를 합친 PCA는 하지 않는다.

## 5. 방법 정의

- 밴드 값 = 밴드 면적: 왼쪽·오른쪽 창의 (평균 x, 평균 y) 두 점을 잇는 직선 위로, 중심 창에서 사다리꼴 적분 (counts × 축 단위). 열 이름 `<band>_area_counts_<unit>`.
- PCA: 평균을 뺀 행렬의 SVD. 각 loading은 계산 구간 합이 양수가 되도록 부호를 정한다 (score도 같이 뒤집음).
- loading 밴드 높이: 중심 창 평균 − 옆 창에 맞춘 직선. 잡음: `noise_window`에서 `noise.detrend_order`차 다항식을 뺀 뒤 차분 표준편차/√2. 모든 성분·밴드를 한 번에 계산한다.
- PCA 세트 (`pca_sets: true`, 선택): `sets`의 멤버는 모두 `bands`여야 한다. 성분마다 멤버 loading σ 평균의 절댓값이 가장 큰 세트(같으면 `sets`에 먼저 쓴 것)를 우세 세트로 하고, 그 평균이 음수이면 성분 전체(loading, score, loading 높이·σ)에 −1을 곱한다. 이 run의 loading·score·σ는 이 방향을 쓴다 (`pca_orientation.csv`: component, dominant_set, dominant_mean_sigma, flipped). 세트 신호 = 멤버마다 score × loading 높이(counts, `band_signal`)의 평균 (`pca_set_signal.csv`, 열 `PC<k>_<set>`). 성분을 뒤집으면 score와 높이가 같이 뒤집히므로 세트 신호는 방향과 무관하다. 다른 값으로 나누는 정규화(예: 기판 세기)는 하지 않는다.
- pixel-shuffle null: 픽셀 위치를 섞고 같은 평활·PCA를 반복해 밴드별 최대 |σ| 분포와 비교. 평활이 없으면 섞어도 PCA가 같으므로 경고한다.
- 블록 통계: `spatial.block_width` 크기의 완전한 블록만 평균, 공변량을 회귀로 뺀 잔차의 r, t 검정 자유도 n − 2 − (공변량 수).
- 템플릿 진폭 (Raman만): 스펙트럼과 템플릿에서 폭 `target.raman_highpass_width`의 이동 중앙값을 뺀 뒤 최소제곱 진폭. 이동 중앙값은 비선형이라 기울어진 배경 위에서는 진폭이 정확히 비례하지 않는다. 대조 템플릿은 이 창 밖으로 옮긴다.
- matched filter (Raman만): AMF, ACE(부호 있는 cosine), OSP. 배경 공분산은 Ledoit-Wolf(수축 계수를 메타데이터에 기록) 또는 PPCA. 강한 신호가 공분산에 들어 있으면 AMF/ACE는 그 신호를 배경으로 본다.
- 공변량 출처: row reference는 약한 신호의 행 방향 차이를 빼는 특수 보정이라, 공변량(`covariates`, `adjust.by`, `normalize_by`)은 기본으로 빼기 전 스펙트럼에서 읽는다. `covariates_after_row_reference: true`이면 뺀 뒤 값을 쓴다.
- adjust (선택): `targets`의 각 값을 스펙트럼마다 [1, `by`]에 최소제곱 회귀해 잔차에 평균을 더한다 (호스트 피크·기판 세기에 따른 픽셀 단위 보정). 열 이름 `adjusted_<name>`. 이후 pairs·sets는 보정된 값을 쓴다.
- sets: 멤버마다 (값 − 중앙값) / (`robust.mad_scale` × MAD)로 바꿔 같은 무게로 평균한다. 창이 넓은 밴드가 더 무겁게 들어가지 않는다. `reference_group`이 있으면 모든 그룹이 기준 그룹의 중앙값·MAD를 쓰고(그룹 비교가 같은 척도), 없으면 시료마다 자기 값을 쓴다. 쓴 값은 메타데이터 `target_notes.<label>.set_scales`에 남는다.
- 그룹 비교: 기준 그룹의 중앙값과 MAD×`robust.mad_scale`로 본 중앙값 차이(z), 기준 95% 분위 초과 비율.

## 6. 쓰는 config.yaml 키

`spectral.axis_units`, `pca.n_components`, `noise.detrend_order`, `despike.spatial_width`, `despike.mad_multiplier`, `robust.mad_scale`, `spatial.smoothing_width`, `spatial.block_width`, `null_test.shuffles`, `null_test.seed`, `null_test.min_shift_px`, `null_test.split_quantile`, `target.covariance`, `target.ppca_components`, `target.osp_polynomial_order`, `target.raman_highpass_width`. 빠지거나 범위를 벗어난 키는 이름을 대며 멈춘다.

## 7. 사람이 검토·결정하는 지점

- 계산 구간, 제외 구간, 밴드 창, 잡음 창: 평균 스펙트럼과 loading 그림 위에서 창이 맞는 곳에 있는지 본다.
- 공변량: 무엇을 빼는지에 따라 partial r이 달라진다. 메타데이터에 그대로 남는다.
- 유의성 판단은 p 값 하나가 아니라 null(shuffle, decoy)과 같이 본다.

## 8. 출력

한 run = 새 폴더 하나 (이미 파일이 있으면 멈춤, 덮어쓰지 않음). 파일 목록은 `fitting/mos2_core/spectral/export.py` 머리말과 `AGENTS.md` Output Contracts에 있다. `run_metadata.json`에 실행 시점 git commit(+ 커밋 안 된 변경 여부), spec 전체, 설정 전체, 입력 파일 SHA-256, 경고를 남긴다.

## 9. 결과 확인

- 합성 테스트: 알려진 약한 밴드가 loading σ와 템플릿 진폭에서 잡히고 빈 창에서는 안 잡히는지, Ledoit-Wolf가 scikit-learn과 같은지, 블록 수·자유도가 맞는지 (`pytest tests/test_spectral_core.py tests/test_spectral_export.py`).
- 실제 데이터: 대조 템플릿(decoy)과 빈 밴드가 null 수준인지, shuffle null 꼬리 값을 함께 본다.
