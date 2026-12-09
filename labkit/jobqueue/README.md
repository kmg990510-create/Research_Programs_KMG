# labkit.jobqueue — 장시간 계산 대기열

이 PC에서 몇 시간씩 걸리는 계산(Docker 컨테이너 또는 로컬 명령)을 대기열로 돌린다.
상주 관리자(daemon) 하나가 모든 대기열을 맡고, 코어·메모리 예산 안에서 여러 작업을 동시에 실행한다.
계산 방법에 대한 지식은 없다. 무엇을 실행하고 진행을 어떻게 읽는지는 대기열 파일이 정한다.

## 처음 한 번

```powershell
python -m labkit.jobqueue install          # 작업 스케줄러 등록(로그온 시 시작, 5분마다 살아 있는지 확인) + 시작
python -m labkit.jobqueue config --cores 5 # 코어 예산 (기본: 물리 코어 - 1). --memory-gb 로 메모리 예산
```

- 관리자는 `pythonw`로 창 없이 돈다. 같은 사용자에게 하나만 뜬다.
- 계산은 관리자와 분리해서 실행한다. docker 작업은 `docker run -d`, 로컬 작업은 독립 프로세스다.
  관리자가 죽거나 Claude·터미널 창을 닫아도 계산은 계속되고, 다시 뜬 관리자가 이어서 따라간다.
- 작업이 도는 동안 PC가 절전에 들어가지 않게 한다. 화면은 꺼질 수 있다.
- 상태는 저장소 밖 `~/.labkit/jobqueue/`에 둔다: `state.sqlite`, `daemon.log`, `settings.json`.
  `%LOCALAPPDATA%`를 쓰지 않는 이유가 있다. 패키지 앱(Claude 데스크톱 등)이 띄운 명령은 그 폴더의 앱 전용 사본을 보므로, 관리자와 서로 다른 DB를 읽게 된다.

## 명령

| 명령 | 하는 일 |
| --- | --- |
| `submit FILE [--prefix P] [--only a,b] [--dry-run] [--no-monitor]` | 검사 후 대기열에 넣고, 모니터 창이 없으면 띄운다. 같은 prefix로 다시 넣으면 새 작업만 추가된다 (돌아가는 중에도 가능) |
| `top` | 이 창에서 실시간 모니터 (2초 갱신, DB만 읽음) |
| `monitor` | 모니터를 새 cmd 창으로 연다. 저장소 루트의 `Run_Job_Monitor.cmd`와 같다 |
| `status [--prefix P]` | 한 번 출력한다. `--prefix`를 주면 그 대기열의 작업별 상태도 출력한다 |
| `stop --prefix P [--now] [--job J]` | 대기 작업을 취소한다. `--now`는 실행 중인 작업도 멈춘다. `--job`은 작업 하나만 대상으로 한다 |
| `pause / resume --prefix P` | 대기 작업의 시작을 보류하거나 다시 허용한다 |
| `config [--cores N] [--memory-gb G]` | 예산을 보거나 바꾼다. 0을 주면 기본값으로 돌아간다 |
| `install / uninstall` | 작업 스케줄러 등록을 하거나 지운다. 실행 중인 작업에는 영향이 없다 |

`submit`은 다음 경우에 아무것도 넣지 않는다.
- 설정 파일, 입력 파일, 마운트 경로가 없을 때
- 예산보다 큰 작업이 있을 때
- 결과 폴더가 이미 있을 때 (덮어쓰지 않으므로 새 prefix를 쓴다)

이전 제출에서 `done`으로 끝난 폴더는 건너뛴다.

## 대기열 파일 (YAML)

```yaml
extends: base.yaml               # 선택: 작업 목록 외의 설정을 가져온다 (이 파일이 우선)
name: wp0_spin                   # prefix 기본값
root: ../..                      # 상대 경로의 기준 (이 파일 기준)
run_dir: dft/{prefix}_{job}      # 작업마다 결과 폴더 (root 기준)
priority: 0                      # 여러 대기열 사이에서 큰 값이 먼저
python_path: [../..]             # 진행 해석기 import 경로 (root 기준)
vars: {config: pilot.yaml}       # 치환 변수 기본값 (작업마다 vars로 바꿀 수 있음)
defaults:                        # 모든 작업에 적용 → 작업 → templates → 단계 순으로 덮어씀
  kind: docker                   # docker | local
  image: dft-gpaw:24.04
  cores: 5                       # 예산에서 차지하는 코어 수, docker --cpus 값, {cores}
  memory_gb: 9                   # 예산 계산용 (제한은 memory_limit_gb)
  timeout_minutes: 240           # 작업 전체 시간 제한 (단계에 쓰면 그 단계만)
  mounts: [{src: ".", dst: /topic, readonly: true}, {src: "{run_dir}", dst: /run_data}]
  env: {STAGE: "{step}"}
  command: [mpirun, --allow-run-as-root, -np, "{cores}", python, /topic/worker.py]
  inputs: [worker.py]            # SHA-256을 _jobqueue/metadata.json에 기록
  progress: {parser: "ads_core.job_progress:gpaw_ase", args: {fmax_target: 0.03}}
  eta_key: gpaw_3x3_k3           # 같은 키의 과거 소요 시간으로 남은 시간 추정
templates:                       # 이름이 같은 단계에 채워지는 틀
  prepare: {kind: local, command: ["{python}", prepare.py, "{run_dir}"]}
jobs:
  - name: molecular
    steps: [prepare, molecular]  # 단계는 차례로 실행, 하나라도 실패하면 작업 실패
  - name: neb
    after: [molecular]           # 앞 작업이 done이어야 시작. 실패하면 이 작업은 skipped
    cores: 3
    vars: {config: pilot_neb.yaml}
```

- **치환 변수:** `{root} {prefix} {job} {run_dir} {cores} {queue} {python} {step} {step_names}`와 `vars`. 중괄호 자체를 쓰려면 `{{ }}`.
- **병합 규칙:** dict는 키 단위로 합치고, 리스트와 값은 통째로 바꾼다.
- **시작 순서:** 우선순위, 제출 시각, 파일 안 순서를 따른다.
  - 순서상 다음 작업이 예산에 안 들어가면 그 뒤 작업도 기다린다. 작은 작업이 큰 작업을 계속 앞지르지 못하게 하기 위해서다.
  - 앞 작업에 걸려 기다리는 작업은 이유를 `behind <작업>`으로 표시한다.
- **docker 단계:**
  - 컨테이너 이름은 `ljq-<작업번호>-<단계번호>`, 라벨은 `labkit.jobqueue=1`이다.
  - 출력은 컨테이너가 직접 `_jobqueue/stdout.log`에 덧붙인다.
  - `--cpus`로 코어 수를 제한하고, 이미지에 `sh`가 있어야 한다.
- **모든 단계가 받는 환경변수:** `JOBQUEUE_JOB`, `JOBQUEUE_CORES`, `JOBQUEUE_DEADLINE_UNIX`(시간 제한이 있을 때).
  worker가 이 값으로 스스로 일찍 정리하고 끝낼 수 있다.

## 작업 폴더에 남는 것 (`<run_dir>/_jobqueue/`)

| 파일 | 내용 |
| --- | --- |
| `job.json` | 치환이 끝난 작업 정의 (실제로 실행한 명령) |
| `metadata.json` | 시작 시각, 호스트, 코어, git commit·dirty, docker 이미지 ID, 입력 SHA-256 |
| `stdout.log` | 모든 단계의 출력, 단계 시작과 작업 종료 기록 |
| `result.json` | `state`(done / failed / timeout / stopped), 사유, 종료 코드, 마지막 단계, 소요 시간 |

## 진행 상황

모니터는 작업마다 진행 메시지와 남은 시간을 보여 준다. 진행은 두 방법 중 하나로 얻는다.

1. **worker가 직접 기록:** `<run_dir>/progress.json`을 쓴다 (`labkit.jobqueue.progress.write_progress`와 같은 형식).
   `{"stage", "done", "total", "unit", "message", "metrics", "updated"}`
2. **로그 해석기:** 대기열 파일의 `progress.parser`(`패키지.모듈:함수`)가 `함수(run_dir, **args)`로 불려 같은 형식을 돌려준다.
   - 해석기는 계산 프로그램 쪽 패키지에 둔다.
   - 예: `ads_core.job_progress:gpaw_ase`는 GPAW SCF 반복과 밀도 변화, ASE optimizer 스텝과 최대 힘을 읽는다.

**남은 시간**
- **est:**
  - `done/total`이 있으면 진행률을 외삽한다.
  - 없으면 같은 `eta_key`로 끝난 과거 작업의 중앙값에서 경과 시간을 뺀다.
  - SCF나 구조 최적화처럼 끝을 모르는 계산에는 퍼센트를 만들지 않는다.
- **max:** 시간 제한까지 남은 시간이다.
- **대기열과 전체 합계:** 남은 코어·시간을 예산에 채워 넣은 근사값이다. 순서 조건 때문에 실제로는 더 길어질 수 있다.

**자원 표시**
- 작업별 CPU는 쓰고 있는 코어 수, 메모리는 GB로 보여 준다. docker 작업은 `docker stats`, 로컬 작업은 프로세스 트리 합계로 잰다.
- Windows에서는 모든 컨테이너가 호스트에서 `vmmem` 하나로 보인다. 그래서 프로그램 목록에서는 `Docker/WSL VM (all containers)`로 묶어 표시한다.
- 관리자는 5초마다 자원을 기록하고 24시간치를 남긴다.

## 테스트

`MoS2_adsorption_sim/tests/test_jobqueue.py`는 docker 없이 로컬 합성 작업으로 다음을 확인한다.
- 대기열 파일 해석과 오류 검출
- 코어 예산 안 동시 실행과 순서 조건
- 실패, 의존 작업 건너뜀, 시간 초과
- 재제출과 취소
- 모니터 출력

`test_job_progress.py`는 합성 GPAW·ASE 로그로 해석기를 확인한다.
