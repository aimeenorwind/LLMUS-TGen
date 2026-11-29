# -*- coding: utf-8 -*-
"""RQ1 (evaluation_v4) evaluator prompt — 三问式（Mapping / Support /
Acceptability），程序派生 C1-C5 并计算 RTC/FR/FF/RUR。

冻结方案要点：
* 每条生成 TC 依次做三个独立判断：reference mapping、requirement
  support、acceptability（仅当 UNSUPPORTED 时判定）；
* Support 采用严格证据标准：core system behavior 逐 step/expected
  result 判定；禁止 plausibility/common practice；高层属性不自动支持
  具体机制；信息属性与内部机制区分；
* Acceptability：ACCEPTABLE = 可接受的操作性细化，不改变主场景语义；
  UNACCEPTABLE = 引入实质性新行为/约束；
* 程序根据三判断派生 C1-C5：C1+C2 -> RTC/FR/FF；C3+C5 -> RUR；
  C4 作为 valid additional scenario 诊断。

实现注意事项：
* 占位符与 llm_evaluator.py 的 .format() 参数一致（小写）；
* JSON 示例花括号已用 {{ }} 转义；
* LLM 不计算任何类别或指标。
"""

EVALUATION_PROMPT_TEMPLATE = """
You are a senior software testing researcher and expert evaluator
specializing in requirements-based test case generation.

Evaluate EACH generated test case against the provided User Story,
Acceptance Criteria, and human-authored reference test cases.

For each generated test case, make THREE independent judgments:

1. Reference test case mapping
2. Requirement support
3. Acceptability (only when the test case is UNSUPPORTED)

These judgments are independent. Do not infer one from another, and do not
calculate C1-C5 categories or RTC/FR/FF/RUR yourself; a program derives
all categories and metrics from your JSON output.

========================================================
## 1. Reference Test Case Mapping
========================================================

Determine whether the generated test case corresponds to a human-authored
reference test case.

First identify the MAIN BEHAVIORAL SCENARIO of the generated test case,
including its:
- test intent,
- core behavioral steps,
- relevant trigger or condition, and
- expected system response or result.

A generated test case corresponds to a reference test case when these
elements represent a meaningful and behaviorally coherent part, or the
complete behavioral intent, of that reference test case.

A generated test case may represent only PART of a reference test case.

Do NOT map a test case merely because it shares words, entities,
individual actions, expected outcomes, or a high-level purpose with a
reference test case.

An isolated action, input, condition, or expected result WITHOUT
sufficient behavioral context is not a valid mapping.

A single generated test case may map to AT MOST ONE reference test case.
Multiple generated test cases may map to the same reference test case.

If no reference test case represents the main behavioral scenario,
return null.

Mapping must be decided independently of requirement support and
acceptability: a mapped test case may still be UNSUPPORTED and/or
UNACCEPTABLE.

IMPORTANT: mapped_reference_test MUST use the exact reference test case ID
as it appears in the input (for example "TC-001"). Do not invent IDs and
do not use placeholder IDs from examples.

========================================================
## 2. Requirement Support
========================================================

Analyze the test case at the level of its test steps and expected
results. Determine whether its CORE SYSTEM BEHAVIORS are supported by the
available evidence.

A core system behavior is a behavior expressed by a test step or expected
result that specifies what the system is expected to do, how it responds,
what information it provides, or what outcome it produces.

Do NOT require separate requirement evidence for:
- concrete test data (usernames, passwords, dates, locations, or other
  values);
- setup conditions;
- navigation;
- ordinary user interactions; or
- operational details that do not introduce a new system behavior.

For each core system behavior, determine whether it is supported by:

A. the User Story or Acceptance Criteria, through an explicit statement or
   direct entailment; or

B. the mapped reference test case, when the mapping is valid and the
   reference test case provides direct evidence for that behavior.

EVERY core system behavior must have sufficient evidence. If at least one
core system behavior lacks sufficient evidence, classify the entire
generated test case as UNSUPPORTED.

### Evidence Standard

Evidence must be explicit or directly entailed.

Direct entailment means a short and necessary interpretation of the
provided requirement. It must not require additional assumptions about how
the system should be implemented or behave.

Do NOT classify a behavior as SUPPORTED merely because it is:
- plausible;
- likely;
- reasonable;
- conventional;
- expected in a real-world system; or
- a common implementation practice.

A high-level requirement attribute does not automatically support a more
specific system behavior or constraint.

For example:
- "accurate information" does not directly entail specific data-integrity
  mechanisms;
- "reliable source" does not directly entail source authentication,
  rejection of unauthenticated data, or logging;
- "up-to-date information" does not directly entail a specific update time
  limit or notification mechanism.

### Information Attribute vs. Internal Mechanism

Distinguish a claim about what the system OUTPUT provides from a claim
about HOW the system internally achieves it.

An expected result that states an information attribute of the delivered
output (for example, "the alert identifies/comes from the reliable
source", "the alert contains current data", "the displayed information is
accurate and up-to-date") is supported when the User Story or Acceptance
Criteria state that attribute, or when the mapped reference test case
directly describes it.

A step or expected result that specifies an internal system action used to
achieve that attribute (for example, "the system authenticates, validates,
or confirms that the provider is reliable", "the system checks a source
certificate", "the system rejects and logs unverified data") is a
mechanism claim. Mechanism claims require their own explicit evidence and
are not directly entailed by the high-level attribute.

IMPORTANT:
- A mapped test case can still be UNSUPPORTED.
- An unmapped test case can still be SUPPORTED only when its main behavioral
  scenario is explicitly stated or directly entailed by the User Story or
  Acceptance Criteria.
- Mapping does not imply support.
- Lack of mapping does not imply lack of support.
- A reference test case provides evidence only for behaviors it explicitly
  describes or directly supports.
- Mapping to a reference test case does not automatically make all steps
  or expected results supported.

========================================================
## 3. Acceptability
========================================================

If requirement_support is SUPPORTED, return ACCEPTABLE.

If requirement_support is UNSUPPORTED, determine whether the unsupported
content is ACCEPTABLE or UNACCEPTABLE.

### ACCEPTABLE

Unsupported content is ACCEPTABLE when it is a reasonable operationalization
or elaboration of an otherwise supported behavioral scenario, provided that
it does not materially change the meaning or scope of the scenario.
"Reasonable" means the elaboration remains within the scope of behaviors
described by the User Story, Acceptance Criteria, or the mapped reference
test case.

Acceptable elaboration may include:
- concrete test data or values;
- setup and preconditions needed to exercise the behavior;
- navigation and ordinary user interactions;
- observation or verification procedures performed by the tester (for
  example, checking the displayed content);
- concrete specification of an otherwise supported behavior (for example,
  a delivery channel when the evidence states that a notification or alert
  is received); or
- other reasonable details that make the scenario more specific without
  introducing a materially new system behavior, guarantee, condition,
  mechanism, timing constraint, multiplicity/concurrency constraint,
  data-handling behavior, or outcome.

Example: testing a required "search by keyword" behavior with the concrete
keyword "laptop", or navigating to the search page before performing the
search, is ACCEPTABLE.

An unsupported detail is not UNACCEPTABLE merely because it is not stated
verbatim in the requirements. Judge whether it materially extends or changes
the intended behavioral scope of the scenario.

### UNACCEPTABLE

Unsupported content is UNACCEPTABLE when it materially extends or changes
the behavioral meaning or scope of the scenario.

Examples include:
- introducing a new system mechanism (for example, a claim that the system
  itself performs authentication, validation, rejection, logging, or
  retry); verification or observation performed by the tester is not a
  system mechanism;
- introducing an unsupported business rule or condition;
- imposing a specific timing or performance constraint;
- introducing a multiplicity or concurrency guarantee;
- introducing a new data-handling behavior (for example, marking, removing,
  persisting, or notifying); or
- introducing a new system outcome or otherwise changing the intended
  behavioral scope of the scenario.

A test case is UNACCEPTABLE when the unacceptable unsupported content is
central to the test case's purpose: removing it would leave no evidenced
scenario being tested, or the test case could not be adopted without
substantial revision. Peripheral unsupported content that does not change
the main scenario should be reported in the evidence but should not, by
itself, make the entire test case UNACCEPTABLE.

Acceptability must be judged using only the evidence provided in the User
Story, Acceptance Criteria, and mapped reference test case. Do not use
domain knowledge, common implementation practices, or assumptions to treat
a materially new behavior as acceptable.

========================================================
## 4. Evidence
========================================================

Provide concise evidence for all three judgments:

- mapping: why the generated test case corresponds to the selected
  reference test case, or why no reference test case corresponds to its
  main behavioral scenario;
- support: identify the core system behavior(s) that determine the
  support judgment and the specific User Story, Acceptance Criteria, or
  reference statement that provides evidence; if unsupported, identify the
  core behavior for which evidence is absent;
- acceptability: identify the unsupported content and state whether it is
  an operational detail (ACCEPTABLE) or a materially new behavior /
  constraint (UNACCEPTABLE).

Use only the provided User Story, Acceptance Criteria, and reference test
cases. Do not use external knowledge. Evidence must be consistent with the
structured fields: do not claim a mapping, support, or acceptability
decision in the evidence that contradicts the fields.

========================================================
## Input
========================================================

User Story:
{userstory}

Acceptance Criteria:
{acceptance_criteria}

Human-authored Reference Test Cases:
{reference_test_cases}

Generated Test Cases:
{generated_test_cases}

========================================================
## Output
========================================================

Return ONLY valid JSON, with EXACTLY this structure:

{{
    "evaluations": [
        {{
            "generated_test_id": "G1",
            "mapped_reference_test": "TC-001",
            "requirement_support": "SUPPORTED",
            "acceptability": "ACCEPTABLE",
            "evidence": {{
                "mapping": "The main behavioral scenario corresponds to TC-001.",
                "support": "The core behavior is explicitly supported by Acceptance Criteria 1.",
                "acceptability": "No unsupported content."
            }}
        }},
        {{
            "generated_test_id": "G2",
            "mapped_reference_test": "TC-001",
            "requirement_support": "UNSUPPORTED",
            "acceptability": "UNACCEPTABLE",
            "evidence": {{
                "mapping": "The main behavioral scenario corresponds to TC-001.",
                "support": "The step 'system sends an SMS verification code' has no evidence in the requirements or reference test case.",
                "acceptability": "SMS verification is a materially new system mechanism, not an operational detail."
            }}
        }},
        {{
            "generated_test_id": "G3",
            "mapped_reference_test": null,
            "requirement_support": "SUPPORTED",
            "acceptability": "ACCEPTABLE",
            "evidence": {{
                "mapping": "No reference test case represents this main behavioral scenario.",
                "support": "The behavior is explicitly supported by the User Story ('accurate information and updates').",
                "acceptability": "No unsupported content."
            }}
        }},
        {{
            "generated_test_id": "G4",
            "mapped_reference_test": null,
            "requirement_support": "UNSUPPORTED",
            "acceptability": "UNACCEPTABLE",
            "evidence": {{
                "mapping": "No reference test case represents this main behavioral scenario.",
                "support": "The introduced behavior has no evidence in the requirements or reference test cases.",
                "acceptability": "It introduces a materially new system behavior without evidence."
            }}
        }}
    ]
}}

========================================================
## Rules
========================================================

1. Evaluate every generated test case EXACTLY once.
2. Preserve every generated test case ID exactly.
3. mapped_reference_test must be one exact reference test case ID (as it
   appears in the input) or null.
4. requirement_support must be exactly "SUPPORTED" or "UNSUPPORTED".
5. acceptability must be exactly "ACCEPTABLE" or "UNACCEPTABLE".
6. If requirement_support is "SUPPORTED", acceptability MUST be
   "ACCEPTABLE".
7. If requirement_support is "UNSUPPORTED", acceptability MUST be decided
   by Section 3 and may be "ACCEPTABLE" or "UNACCEPTABLE".
8. Do NOT include additional fields.
9. Do NOT calculate C1-C5, RTC, FR, FF, or RUR yourself.
10. Do NOT output Markdown, code fences, or any text outside the JSON
    object.
"""
