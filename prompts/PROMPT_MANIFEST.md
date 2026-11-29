# Prompt Manifest

This directory provides reviewer-friendly snapshots of the prompts used by
the three test-case generation methods and the RQ1 evaluator.

Snapshot date: 2026-11-29  
Source: the current working-tree source files listed below.

> Important: these files document the current source snapshot. They are not,
> by themselves, proof that this exact snapshot produced every archived
> experimental result. Historical model names and prompt versions may differ.

## Prompt inventory

| Prompt file | Source of truth | Used by | Role |
|---|---|---|---|
| `ours_use_case_prompt.txt` | `src/prompt.py`, `USE_CASE_PROMPT` | Ours requirement stage | US + AC -> structured Use Cases |
| `ours_testcase_prompt.txt` | `src/prompt.py`, `TESTCASE_INSTRUCTION` plus the `user_prompt` in `src/step3_generate_test_cases.py` | Ours test-generation stage | Use Case path -> JSON test cases |
| `autouat_prompt.txt` | `UAT_PROMPT_TEMPLATE` in `src/AutoUAT.py` | AutoUAT baseline | US + AC -> Gherkin acceptance tests |
| `llmdirect_prompt.txt` | `DIRECT_PROMPT_TEMPLATE` in `src/LLM_direct.py` | LLM-Direct baseline | US + AC -> JSON test cases |
| `rq1_judge_prompt.txt` | `EVALUATION_PROMPT_TEMPLATE` in `src/evaluation_v4/evaluation_prompt.py` | RQ1 evaluator | Generated TC -> mapping/support/acceptability judgments |

## Runtime settings in the current source snapshot

| Prompt file | Model configured in current source | Temperature | Max tokens | Notes |
|---|---|---:|---:|---|
| `ours_use_case_prompt.txt` | `claude-opus-4-6` | 0.0 | 4000 | `top_p=1` |
| `ours_testcase_prompt.txt` | `claude-opus-4-6` | 0.0 | 4000 | One call per extracted path |
| `autouat_prompt.txt` | `gpt-5.5` | 0.0 | 4000 | `top_p=1` |
| `llmdirect_prompt.txt` | `gpt-5.5` | 0.0 | 4000 | One direct generation call |
| `rq1_judge_prompt.txt` | `gemini-3.8-flash` | 0.0 | 6000 | Default CLI setting in `llm_evaluator.py` |

The model values above are hard-coded in the current source. They are not
selected automatically by `--tag gpt`, `--tag kimi`, or `--tag claude`.

## Template placeholders

| Prompt file | Placeholders |
|---|---|
| `ours_use_case_prompt.txt` | `{userstory}`, `{acceptance_criteria}` |
| `ours_testcase_prompt.txt` | `{us}`, `{ac}`, `{scenario_name}`, `{path_type}`, `{path_execution_text}` |
| `autouat_prompt.txt` | `{userstory}`, `{acceptance_criteria}` |
| `llmdirect_prompt.txt` | `{userstory}`, `{acceptance_criteria}` |
| `rq1_judge_prompt.txt` | `{userstory}`, `{acceptance_criteria}`, `{reference_test_cases}`, `{generated_test_cases}` |

## Rendering notes

- `ours_use_case_prompt.txt` and `autouat_prompt.txt` are direct templates
  passed through Python `.format()`.
- `ours_testcase_prompt.txt` contains the system instruction followed by the
  user message. At runtime, the two parts are joined with a blank line.
- `llmdirect_prompt.txt` and `rq1_judge_prompt.txt` contain literal JSON
  examples. The Python source escapes those braces as `{{` and `}}`; this
  directory shows the runtime-readable single-brace form.
- Surrounding blank lines added by Python triple-quoted strings are omitted
  here, and trailing spaces at line ends are normalized. These changes do not
  alter the instructions.

## SHA-256

| Prompt file | SHA-256 |
|---|---|
| `ours_use_case_prompt.txt` | `be6667510dfb58b9fa9f38a27418785c7178b82c8d07f2ed61908c4ad99141cc` |
| `ours_testcase_prompt.txt` | `53f758029de4df88ee7f9b4b8b702ab83814d550203056f9d31d4a4299691785` |
| `autouat_prompt.txt` | `22010db6f1bae23270f25b3f8a32a190ee493d093be933730058eba58dd90f40` |
| `llmdirect_prompt.txt` | `266aa4920809e55ec3cc12671db12a770adbc15225ead39327b27506331b2fc3` |
| `rq1_judge_prompt.txt` | `2876f68a3852cb8a27392ec5c5a64f479d6caa0995163377d17a6cd0e5211c09` |

## Retrieval and API notes

- API endpoints, credentials, and tokens are intentionally excluded from
  these files.
- The current source requires an external LLM endpoint. A reviewer can inspect
  every prompt without network access, but executing generation or RQ1 judging
  requires access to an equivalent endpoint and valid credentials.
- Before public release, credentials must be loaded from environment variables
  or a local `.env` file that is excluded from version control.

## Provenance limitations

1. The active prompt is identified by the module/constant currently imported
   by the runtime code. Backup prompt files elsewhere in the repository are
   not part of this manifest.
2. Archived result directories contain historical outputs produced under
   different model configurations. Refer to each run log or result record for
   the actual historical model.
3. This manifest should be updated with a release identifier, prompt hashes,
   model IDs, temperature, token limits, and generation dates when the paper
   artifact is formally frozen.
