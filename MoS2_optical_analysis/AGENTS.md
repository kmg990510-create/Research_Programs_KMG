# AGENTS.md (MoS2 Fit Workspace)

This guide defines safe working conventions for the migrated workspace.

## Active Structure

- `fitting/mos2_core`: shared pipeline modules
- `fitting/mos2_raman`: Raman entrypoints and config
- `fitting/mos2_pl`: PL entrypoints and config
- `mos2_gui`: Streamlit UI
- `research/<topic>`: local-only, git-ignored per-topic research workspace (scripts, configs, logs, figures, reports, slides, README.md, scratch; created via `python ../scripts/init_research.py`)
- `data/`: local-only, git-ignored (`data/raw`, `data/bin/results`, `data/results/<modality>/`)

## Required References

- Before starting implementation, read `docs/ARCHITECTURE.md` and `docs/DEV_LOG.md` (task history).
- Use them as the source of truth for current structure, task boundaries, and validation scope.
- If code behavior and docs differ, update docs and code together in the same change.

## Fast Commands

Run from workspace root (`MoS2_optical_analysis`):

```powershell
# Raman
.\.venv\Scripts\python.exe -m fitting.mos2_raman.run_dummy_pipeline
.\.venv\Scripts\python.exe -m fitting.mos2_raman.run_raw_pipeline --raw-dir data/raw/raman/... --run-id my_raman
.\.venv\Scripts\python.exe -m fitting.mos2_raman.run_raw_pipeline --raw-dir data/raw/raman/... --batch-subdirs
.\.venv\Scripts\python.exe -m fitting.mos2_raman.run_raw_pipeline --raw-dir data/raw/raman/... --run-id my_raman_mp --workers 4

# Raman mapping CSV (one spectrum per row) -> per-point Y###-X###.txt folder
.\.venv\Scripts\python.exe -m fitting.mos2_raman.split_mapping_csv data/raw/raman/.../map_spectrum.CSV

# PL
.\.venv\Scripts\python.exe -m fitting.mos2_pl.run_dummy_pipeline
.\.venv\Scripts\python.exe -m fitting.mos2_pl.run_raw_pipeline --raw-dir data/raw/pl/... --run-id my_pl
.\.venv\Scripts\python.exe -m fitting.mos2_pl.run_raw_pipeline --raw-dir data/raw/pl/... --batch-subdirs
.\.venv\Scripts\python.exe -m fitting.mos2_pl.run_raw_pipeline --raw-dir data/raw/pl/... --run-id my_pl_mp --workers 4

# GUI (standalone) or unified hub (..\Run_Lab_GUI.cmd / streamlit run ../app.py)
.\.venv\Scripts\python.exe -m streamlit run mos2_gui/Main.py

# Desktop editor (manual refit)
.\.venv\Scripts\python.exe -m mos2_gui.desktop_editor.app --request <request.json> --output <response.json>
```

## Run Analysis UI Rules

- `Run type = single`: runs selected folder with `--run-id`.
- `Run type = batch_subdirs`: treats selected folder as parent and runs immediate subfolders that match `--pattern`.
- In batch mode, each subfolder name is used as run-id.
- Raman advanced runtime toggles in Run Analysis:
  - `peak_n_mode`
  - `distance_outlier`
  - `delta_outlier`
  - `si_calibration`
  - `fit_workers` (spectrum-level multiprocessing; `1` keeps sequential mode)
- Live status UI shows `fit/select/review` stage cards and keeps raw logs in the advanced expander.
- Data delete workflow is soft-delete first: move selected result files to `data/bin/results/{modality}`.
- In `A) Move Result Files to Bin`, selectable result items are JSON only:
  - `reports/*_fit_report.json`
  - `manual_refits/*_manual_overrides.json`
- When a report JSON is moved/restored/purged, paired CSV + matching override JSON are linked and processed together.
- Bin entries can be restored or permanently deleted later with explicit confirmation.
- Web/cloud upload expander in Step 2 stages `.txt`, `.asc`, Raman mapping `.csv` (auto-split via `split_mapping_csv`), or `.zip` archives into `data/raw/{modality}/{folder_name}` via `stage_uploaded_raw_files` in `mos2_gui/components/report_loader.py`.
- Environment auto-detection (`fitting/mos2_core/core/runtime_paths.py::is_cloud_runtime()`): checks `MOS2_CLOUD_MODE` override or standard cloud environment markers (`STREAMLIT_SHARING_MODE`, `SPACE_ID`, `/mount/src`, `/home/user/app`). When in cloud mode, upload/export expanders open automatically, desktop-only UI (`Custom raw folder path`, `Open Manual Editor (Desktop)`) is hidden, and `Run Analysis` defaults `fit_workers=1` (max `2`) and `progress_every=5` with throttled UI updates to prevent 1 GB container OOM kills.
- Sidebar report loader includes `Upload Report JSON / CSV` (`save_uploaded_report_files`) and `Export / Save Intermediate State` (`build_projected_report_json_bytes`, `build_projected_csv_bytes`) so external reports and override JSONs can be loaded and saved mid-review in cloud sessions.
- UI layout follows root `AGENTS.md` §3 (`labkit.chrome` fixed header, `Overview / Run / Review / Viewer / Compare / Finalize` stage navigation, `Viewer` sub-nav `Spectra / Map`, `Compare` sub-nav `Models / Spectral / Samples`, main-body filter rows, and result-area `Figure settings` / analysis popovers, while keeping only `Report` in the sidebar).
- Flagged Spectra `Manual Decision Editor` includes `Apply Edits to Active Report` (`apply_table_edits_to_report` -> `upsert_manual_override`), persisting `review_decision` and table parameter edits into `{run_id}_manual_overrides.json`.

## Manual Refit UI Rules

- Desktop editor `Edit` mode handle ownership:
  - left handle adjusts `fraction` (`eta`, Gaussian<->Lorentzian mix)
  - top handle adjusts `center` + `height`
  - right handle adjusts `FWHM`
- Mode switching is exposed as top icon buttons (`Move`, `Zoom`, `Edit`).
- Peak table includes editable `fraction` with full fix flags: `Fix F`, `Fix C`, `Fix H`, `Fix W`.
- Toggling any fix flag must preserve current zoom/view state.
- All Spectra Viewer also provides an in-browser `Web Manual Refit` expander (`st.data_editor` + `ManualEditorController` live preview + `SingleSpectrumRefitAPI` `submit_refit` / `submit_auto_refit`) for web/cloud hosts where `PySide6` windows cannot be opened.

## Output Contracts

- Raman reports: `data/results/raman/reports/*_fit_report.json` (each row in `spectra[]` embeds `raw_x` and `raw_y` for standalone web viewing/refit without requiring original raw files on disk; `raw_x`/`raw_y` are excluded from CSV exports)
- PL reports: `data/results/pl/reports/*_fit_report.json`
- Spectral PCA / target runs: `data/results/spectral/<run_name>/`, one new folder per run (an existing non-empty folder is refused). Files: `run_metadata.json`, `group_comparison.csv`, `<label>/pca_*.csv`, `<label>/target_*.csv`, `<label>/region_spectra.csv`, `figures/`; layout in `fitting/mos2_core/spectral/export.py`, procedure in `protocols/spectral_pca_target.md`. This adds a contract and changes none of the existing ones, so no research topic is affected.
- CSV pairs: `*_fit_parameters.csv`
- Manual override records: `data/results/{raman,pl}/manual_refits/{run_id}_manual_overrides.json`
- `fit_status` domain: `valid | attention | invalid`
- Modality separation: `pl_position/pl_fwhm/pl_area/pl_height` exist only in PL reports; Raman rows carry only `lo/e2g/a1g/zo/la` peaks, and review/refit/viewer code selects peaks by `modality`.
- Raman `post_selection_qc.delta_outlier` defaults (in `config.yaml`): `absolute_range` 15-27, `sigma_k` 6.0, `fallback_abs` 3.0.

## Shared Results and Layout Changes

- Reports under `data/results/{raman,pl}/` are shared inputs: several `research/<topic>/` workspaces read the same files. To re-fit with a different model or settings, use a new `--run-id` (for example a model suffix) instead of overwriting a report. If an existing report must be replaced, find the topics that read it and tell the user first.
- Changing the package layout (`fitting/...` import paths), config file locations, or the output contract below affects three things at once: released exe builds, existing result files under `data/results/`, and research scripts that read those paths. Do it only as a dedicated task, ship a compatibility reader or a migration script in the same change, and list the affected research topics to the user before starting.
- Promotion of research code into `fitting/` or `mos2_gui/` is the user's decision (`../RESEARCH_GUIDE.md` section 7). Only the method is promoted; sample IDs, measured numbers, and study-specific constants stay in `research/<topic>/`.

## Editing Rules

- Prefer editing shared behavior in `fitting/mos2_core`.
- Keep modality-specific behavior in `fitting/mos2_raman` or `fitting/mos2_pl`.
- Keep GUI path logic in `mos2_gui/components/report_loader.py`.
- Logic used by more than one page lives in one component, not in the pages:
  - `mos2_gui/components/derived_parameters.py`: strain / doping separation, map-level derived columns
  - `mos2_gui/components/spectrum_view.py`: plotted x axis (calibration offset, PL wavelength -> energy) and the range shown first
- Display values (view ranges, line colours and widths of the spectrum figure) live in
  `fitting/mos2_raman/config/raman_graph.yaml` and are read without code-side defaults: a missing key raises `KeyError` naming it.
- Pipeline stages report progress with the `mos2.progress` logger (`fitting/mos2_core/core/progress_log.py`), not `print`.
  Only command-line entry points call `configure_cli_logging()`; the Run Analysis page reads the lines from the subprocess output.

## Git Workflow Rules

- Default workflow for Codex:
  1. create a task-scoped branch before edits (`chore/...`, `feat/...`, `fix/...`, `exp/...`)
  2. apply code/docs updates
  3. commit changes with a concise scoped message
- Keep docs and code in the same commit when behavior changes.
- Keep commits small and reversible; avoid mixing unrelated changes.
- If user explicitly requests no commit/branch for a task, follow user request.
- All topic-specific `research/<topic>/` files (scripts, logs, figures, reports, summary write-ups, slides, and result-hardcoded deck builders) stay local and git-ignored (`../RESEARCH_GUIDE.md`).
- Do not record unpublished sample IDs, correlation numbers, or experimental conclusions in `docs/DEV_LOG.md`.

## Raman Config Rules

- Keep `fit.two_stage_anchor` in nested form only (`enabled`, `window`).
- Keep optional `fit.auto_refine` in nested form (`enabled`, `min_rmse_improvement`).
- Every scientifically meaningful value (peak positions/bounds/widths, windows, model lists, thresholds, QC limits,
  coefficients) lives only in the root `config.yaml`, deep-merged over the section YAMLs by `load_pipeline_config`.
  Do not re-add those keys to `fitting/*/config/*.yaml`, and do not hardcode new scientific constants in code:
  add a `config.yaml` key (with a Korean comment) and read it strictly with `fitting.mos2_core.io.config_access`
  (`cfgx.number(...)` etc.). No code-side default: a missing key must raise `ConfigKeyError` naming the key.
  `tests/test_config_dependency.py` fails if a config.yaml key is never read or is read with `.get(key, default)`.
- In anchor mode docs/code, describe center coupling as anchor-centric:
  - `LO = E2g - d_lo_from_e2g`
  - `ZO = A1g + d_zo_from_a1g`
  - `LA = A1g + d_la_from_a1g`

## TASK-021 Fitting Guardrail Rules

- Production fitting remains lmfit-based unless a later task explicitly promotes least-squares.
- `fitting/mos2_core/fitting/least_squares_hotpath.py` is experimental guardrail code only.
- `fitting.mos2_raman.compare_lsq_guardrail` may be used to compare lmfit and least-squares candidates, but normal `run_raw_pipeline` behavior must not change without a dedicated promotion task.
- Current guardrail result interpretation:
  - least-squares is faster in Raman n-peak candidate tests.
  - selected-model agreement is not yet high enough for a default replacement.
  - common model-selection drift is `peak_4_model -> peak_5_model`.
  - lower RMSE/AIC alone is not sufficient proof of scientific accuracy; inspect whether extra `peak_5_model`/LA components are physically meaningful.

## Build/Packaging Policy

- Do not run packaging/build commands (for example, `PyInstaller`) unless the user explicitly asks for a build in the current request.
- If packaging-related files are edited but no explicit build request is given, stop at code/doc updates and report what changed without building.
- Standard packaging layout:
  - distributable folder: `dist/mos2-analysis`
  - temporary work folder: `dist/build`

## Minimal Validation Required

After changes, run at least:

1. Raman dummy pipeline
2. PL dummy pipeline
3. Raman raw single-folder run (`run_raw_pipeline --raw-dir ... --run-id ...`)
4. Raman or PL batch run (`run_raw_pipeline --raw-dir ... --batch-subdirs`)
5. GUI launch (`streamlit run mos2_gui/Main.py`) and HTTP reachability check
6. All Spectra Viewer smoke check with a filter resulting in exactly one row
7. Manual refit API smoke (`SingleSpectrumRefitAPI`) with one report row
