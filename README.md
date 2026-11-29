# LLMUS-TGen Artifact

This repository contains the runnable code and curated evaluation inputs for
comparing three requirement-to-test-case generation methods:

- **Ours**: requirement analysis, control-flow path extraction, and test-case
  generation.
- **AutoUAT**: direct User Acceptance Test generation.
- **LLM-Direct**: direct test-case generation from a User Story and Acceptance
  Criteria.

It also contains the RQ1 evaluation pipeline, RQ2 stability implementations, and
the existing RQ3 analysis assets.

## Repository contents

```text
.
├── run_ours.py                  # Run Ours for one story
├── run_autouat.py               # Run AutoUAT for one story
├── run_llmdirect.py             # Run LLM-Direct for one story
├── run_batch.py                 # Batch-run any method on Input_dataset.txt
├── eval_main_agent.py           # RQ2 repeated-run entry for Ours
├── config.py                    # Single-story input
├── Input_dataset.txt            # 60 user stories for batch runs
├── agents/
├── workflow/
├── prompts/                     # Reviewer-facing prompt snapshots
└── src/
    ├── AutoUAT.py
    ├── LLM_direct.py
    ├── step1_structure_use_case.py
    ├── step2_CFG_paths.py
    ├── step3_generate_test_cases.py
    ├── evaluation/              # RQ2 metric and repeated-run code
    └── evaluation_v4/           # RQ1 evaluator and curated input documents
```

The repository excludes historical logs, backup code, caches, temporary files,
and duplicate result workbooks.

## Setup

Python 3.10 or newer is recommended; this snapshot was prepared with Python
3.12.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements.txt
```

No API endpoint or API key is stored in the repository. Configure them in the
shell that will run the program.

PowerShell:

```powershell
$env:LLM_API_URL = "<your-llm-endpoint>"
$env:LLM_API_KEY = "<your-api-key>"
```

Bash:

```bash
export LLM_API_URL="<your-llm-endpoint>"
export LLM_API_KEY="<your-api-key>"
```

## Quick start

Run the no-network pipeline check first:

```bash
python run_ours.py --dry-run
python run_autouat.py --dry-run
python run_llmdirect.py --dry-run
```

Run one story from `config.py` with a real model:

```bash
python run_ours.py
python run_autouat.py
python run_llmdirect.py
```

Run all 60 stories from `Input_dataset.txt`:

```bash
python run_batch.py --method ours --ids 1.1-6.10 --skip-done
python run_batch.py --method autouat --ids 1.1-6.10 --skip-done
python run_batch.py --method llmdirect --ids 1.1-6.10 --skip-done
```

Results are written to `logs/` as text logs, JSONL records, and Excel summaries.

## Evaluation entry points

| Purpose                        | Entry point                                    |
| ------------------------------ | ---------------------------------------------- |
| RQ1 batch evaluation           | `src/evaluation_v4/run_batch_rq1.py`           |
| RQ1 single-document evaluation | `src/evaluation_v4/rq_evaluator.py`            |
| RQ1 statistical tables         | `src/evaluation_v4/tables/rq1_stats_tables.py` |
| RQ1 figures                    | `src/evaluation_v4/tables/rq1_figures.py`      |
| RQ2 Ours repeated run          | `eval_main_agent.py`                           |
| RQ2 AutoUAT repeated run       | `src/evaluation/eval_main_autouat.py`          |
| RQ2 LLM-Direct repeated run    | `src/evaluation/eval_main_llmdirect.py`        |

### RQ1

Run the evaluator separately for each generated model:

```bash
cd src/evaluation_v4

python run_batch_rq1.py --flavor gpt --dataset-dir datasets_gpt --workers 3
python run_batch_rq1.py --flavor kimi --dataset-dir datasets_kimi --workers 3
python run_batch_rq1.py --flavor claude --dataset-dir datasets_claude --workers 3
```

Then rebuild the RQ1 tables and figures:

```bash
cd tables
python rq1_stats_tables.py
python rq1_figures.py
```

### RQ2

Edit `config.py` to select one user story, then run:

```powershell
$env:EVAL_RUNS = "10"
python eval_main_agent.py
python src/evaluation/eval_main_autouat.py
python src/evaluation/eval_main_llmdirect.py
```

The current artifact includes method-level RQ2 execution and metric
implementations. It does not yet include a single command that orchestrates all
30 stories, three generation models, three methods, and the final RQ2 statistical
table.

### RQ3

The existing RQ3 generation-cost workbook and paired-analysis notebook/code are
included under `src/evaluation_v4/`. A one-command pipeline that rebuilds the
final RQ3 workbook from raw JSONL records is not part of this snapshot.

## Prompts

Reviewer-facing prompt snapshots are available in [`prompts/`](prompts/).
The manifest records the source of each prompt, placeholders, current model
settings, and SHA-256 hashes.

## Configuration notes

- API credentials must be supplied through `LLM_API_URL` and `LLM_API_KEY`.
- Model names remain defined in the source files and should be reviewed before a
  new experiment.
- `--tag gpt`, `--tag kimi`, and similar options change output names only; they do
  not switch the model.
- The first RQ2 semantic-stability run downloads `all-MiniLM-L6-v2`.

## Reproduction status

RQ1 has a complete batch evaluation, metric calculation, statistical analysis,
and figure-generation path. RQ2 and RQ3 retain the code and data needed for
analysis, but their full paper-level end-to-end orchestration remains a known
limitation of this snapshot.
