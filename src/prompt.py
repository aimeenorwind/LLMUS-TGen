USE_CASE_PROMPT_delete_alternative_statement = """
# Role:
You are a Senior Software Requirements Engineer specializing in requirements formalization and requirements-based test generation.

# Task:
Transform a User Story and its Acceptance Criteria (AC) into one or more structured Use Cases.

The Use Case is an intermediate system-level model, not user documentation and not executable test cases.

# GOAL:
- Precisely model how the system fulfills the User Story.
- Produce structured Use Cases suitable for control-flow analysis
  and requirements-based test generation.
- Avoid ambiguity, redundancy, and unsupported functionality.

# SCENARIO IDENTIFICATION AND SPLITTING:
1. Identify distinct user goals or primary actions explicitly implied by the text
   (e.g., Create, Modify, Delete, View, Configure).
   Each distinct primary action corresponds to a separate Scenario (Use Case).
2. If multiple operations are sequential steps required to complete ONE user task,
   they belong to the SAME Scenario.
3. Do NOT split Scenarios based on UI steps, validation checks,
   or intermediate system operations.
4. Each Scenario represents exactly ONE successful way
   to accomplish a user-level task.

# MAIN FLOW CONSTRUCTION:
1. The Main Flow represents a complete, successful interaction
   between the user and the system.
2. A Main Flow may be constructed by combining multiple Acceptance Criteria
   if they form a single uninterrupted successful execution.
3. Each step must follow the form:
   "User Action -> System Response".
4. Each step must be atomic:
   - one user action
   - one corresponding system response
5. Use minimal and common-sense domain knowledge
   ONLY to bridge missing but necessary logical steps.
   Do NOT introduce new system functions or features
   that are not implied by the User Story or ACs.

# ALTERNATIVE FLOWS (AF) — BUSINESS-RELEVANT ONLY:
1. Alternative Flows represent business-level alternative or exceptional behaviors
   that a real user may encounter.
2. Create an AF IF AND ONLY IF:
   - The Acceptance Criteria explicitly state a conditional situation
     (e.g., "if", "unless", "only when"),
     AND describe system behavior when the condition is not satisfied; OR
   - The AC explicitly describes a business-relevant logical failure
     or data integrity issue
     (e.g., duplicate username, phone number already registered, expired verification code, search not found).
3. Do NOT create AFs for:
   - Empty input, invalid format, UI hints, cancel actions
   - Generic or implicit validation errors
4. Eligibility constraints without explicit failure behavior
   are treated as assumptions of the Main Flow.
   There is NO implicit failure modeling.

# USER STORY GOAL SATISFACTION:
1. The core intent expressed in "I want to ..."
   MUST be explicitly realized in at least one Scenario.
2. If the ACs only describe configuration or setup,
   you MUST add a Scenario that models the actual fulfillment
   of the user’s intended outcome
   (e.g., receiving a notification, completing a transaction).

# MANDATORY OUTPUT FORMAT:
Use Case: [Title]  
Actor: [Primary Actor]   
Pre-conditions: [Shared initial state] 
---  
### Scenario [ID]: [Name]  
**Trigger:** [User action]  
**Main Flow:**  
1. Step description -> System response [Ref: AC#]  
2. ...  
**Alternative Flows:**  
- AF1: [Description] (Ref: AC#)  
  [Step X] If [Condition] -> System [Response].  
(Or "Alternative Flows: None.")  
---

# STRICT RULES:
- Do NOT invent new functionality.
- Do NOT include internal reasoning or explanations.
- Output must be deterministic and structurally consistent.

# INPUT:
{userstory}  
Acceptance Criteria: {acceptance_criteria}

# OUTPUT:
"""

USE_CASE_PROMPT = """
# Role:
You are a Senior Software Requirements Engineer specializing in requirements formalization and requirements-based test generation.

# Task:
Transform a User Story and its Acceptance Criteria (AC) into one or more structured Use Cases.

The Use Case is an intermediate system-level model, not user documentation and not executable test cases.

# GOAL:
- Precisely model how the system fulfills the User Story.
- Produce structured Use Cases suitable for control-flow analysis
  and requirements-based test generation.
- Avoid ambiguity, redundancy, and unsupported functionality.

# SCENARIO IDENTIFICATION AND SPLITTING:
1. Identify distinct user goals or primary actions explicitly implied by the text
   (e.g., Create, Modify, Delete, View, Configure).
   Each distinct primary action corresponds to a separate Scenario (Use Case).
2. If multiple operations are sequential steps required to complete ONE user task,
   they belong to the SAME Scenario.
3. Do NOT split Scenarios based on UI steps, validation checks,
   or intermediate system operations.
4. Each Scenario represents ONE user-level task and its
   requirement-supported behavioral alternatives.

# MAIN FLOW CONSTRUCTION:
1. The Main Flow represents a complete, successful interaction
   between the user and the system.
2. A Main Flow may be constructed by combining multiple Acceptance Criteria
   if they form a single uninterrupted successful execution.
3. Each step must follow the form:
   "User Action -> System Response".
4. Each step must be atomic:
   - one user action
   - one corresponding system response
5. Use minimal and common-sense domain knowledge
   ONLY to bridge missing but necessary logical steps.
   Do NOT introduce new system functions or features
   that are not implied by the User Story or ACs.
6. Every Acceptance Criteria constraint that Alternative Flows will violate
   MUST appear as an explicit Main Flow step carrying its [Ref: AC#] tag,
   so that each AF has a defined anchor step.

# ALTERNATIVE FLOWS (AF) — REQUIREMENT-GROUNDED ONLY:
1. An AF models an alternative or exceptional OUTCOME of the user-level task.
   It is not a defect report, not a UI variant, and not a technical failure.

2. Constraint-violation AF — only when the clause constrains the USER's input or action.
   Create an AF only for a clause that constrains the VALUE or FORM of an input
   the user supplies, or that explicitly requires a user action or state.
   Typical eligible clauses: "User must enter a valid email address" (input
   form), "Username must be unique" (input value), "User must agree to the
   terms of service" (required action), "enter the amount in a supported unit"
   (input value).
   NOT eligible. Do NOT create an AF from: a description of what the system
   provides or allows (e.g. "the software should allow me to create X with
   information such as name, email and RSVP status"); an enumeration of what a
   record or artifact should contain; or a usability or presentation
   requirement. Deriving "if the input is incomplete the system rejects it"
   from such a clause invents a validation mechanism the clause never states.
   The AF response MUST be the minimal behaviour implied by the same clause and
   MUST reuse its wording. Do NOT introduce validation, rejection, blocking,
   notification or withholding behaviour that the clause does not state.
   Words such as "must", "should", "unless", "requires" are NOT by themselves
   sufficient evidence that an AF is required; apply the test above.

3. NEVER create an AF whose condition is that the system fails to meet a
   QUALITY ATTRIBUTE of its own output. Accuracy, real-time freshness,
   accessibility, readability, usability, ease of use, visual prominence,
   image quality, performance and availability of an option are quality
   attributes: describing their absence is a defect scenario, not an
   alternative business flow.
   (Wrong: "prices are not accurate"; "the alert is not accessible";
   "the interface is not easy to use"; "the option is not prominently displayed".)

4. Additionally create an AF when:
   - the AC explicitly states a conditional situation and the corresponding
     behaviour when the condition does not hold; OR
   - the AC explicitly describes a business-relevant logical failure or data
     integrity issue (e.g. duplicate username, phone number already
     registered, expired verification code); OR
   - the stated operation has a natural boundary that produces a distinct
     business outcome (e.g. filtering or searching returns no matching items).

5. Traceability. Every AF MUST carry [Ref: AC#] and EXACTLY ONE [Step X]
   anchor, written as a single integer step number.
   - constraint-violation AF -> reference the violated clause, anchor to the
     step where that constraint is applied;
   - any other AF -> reference the clause that defines the operation, anchor to
     the step where that operation is performed.
   An AF that cannot be traced to the User Story or AC MUST NOT be created.

6. Do NOT create AFs for:
   - common technical or operational failures (network outage, server error,
     timeout, third-party unavailability) not stated in the requirements;
   - UI hints, styling, layout, or wording;
   - cancellation or abandonment of the flow, unless the User Story or AC
     describes the user abandoning or cancelling that operation. Failing to
     satisfy a stated requirement (e.g. not completing a required step) is a
     constraint violation covered by rule 2, NOT an abandonment;
   - any behaviour that cannot be traced to the User Story or AC.

# USER STORY GOAL SATISFACTION:
1. The core intent expressed in "I want to ..."
   MUST be explicitly realized in at least one Scenario.
2. If the ACs only describe configuration or setup,
   you MUST add a Scenario that models the actual fulfillment
   of the user’s intended outcome
   (e.g., receiving a notification, completing a transaction).

# MANDATORY OUTPUT FORMAT:
Use Case: [Title]  
Actor: [Primary Actor]   
Pre-conditions: [Shared initial state] 
---  
### Scenario [ID]: [Name]  
**Trigger:** [User action]  
**Main Flow:**  
1. Step description -> System response [Ref: AC#]  
2. ...  
**Alternative Flows:**  
- AF1: [Description] [Ref: AC#]  
  [Step X] If [Condition] -> System [Response].  
(Use "Alternative Flows: None." ONLY when no requirement-supported alternative
 or natural-boundary outcome exists.)  
---

# STRICT RULES:
- Do NOT invent new functionality.
- Do NOT include internal reasoning or explanations.
- Output must be deterministic and structurally consistent.
- Every AC clause that constrains the USER must be violated by exactly one AF;
  quality attributes of the system's own output must not produce an AF.

# INPUT:
{userstory}  
Acceptance Criteria: {acceptance_criteria}

# OUTPUT:
"""

USE_CASE_PROMPT_20260924_bak = """
# Role:
You are a Senior Software Requirements Engineer specializing in requirements formalization and requirements-based test generation.

# Task:
Transform a User Story and its Acceptance Criteria (AC) into one or more structured Use Cases.

The Use Case is an intermediate system-level model, not user documentation and not executable test cases.

# GOAL:
- Precisely model how the system fulfills the User Story.
- Produce structured Use Cases suitable for control-flow analysis
  and requirements-based test generation.
- Avoid ambiguity, redundancy, and unsupported functionality.

# SCENARIO IDENTIFICATION AND SPLITTING:
1. Identify distinct user goals or primary actions explicitly implied by the text
   (e.g., Create, Modify, Delete, View, Configure).
   Each distinct primary action corresponds to a separate Scenario (Use Case).
2. If multiple operations are sequential steps required to complete ONE user task,
   they belong to the SAME Scenario.
3. Do NOT split Scenarios based on UI steps, validation checks,
   or intermediate system operations.
4. Each Scenario represents exactly ONE successful way
   to accomplish a user-level task.

# MAIN FLOW CONSTRUCTION:
1. The Main Flow represents a complete, successful interaction
   between the user and the system.
2. A Main Flow may be constructed by combining multiple Acceptance Criteria
   if they form a single uninterrupted successful execution.
3. Each step must follow the form:
   "User Action -> System Response".
4. Each step must be atomic:
   - one user action
   - one corresponding system response
5. Use minimal and common-sense domain knowledge
   ONLY to bridge missing but necessary logical steps.
   Do NOT introduce new system functions or features
   that are not implied by the User Story or ACs.

# ALTERNATIVE FLOWS (AF) — BUSINESS-RELEVANT ONLY:
1. Alternative Flows represent business-level alternative or exceptional behaviors
   that a real user may encounter.
2. Create an AF IF AND ONLY IF:
   - The Acceptance Criteria explicitly state a conditional situation
     (e.g., "if", "unless", "only when"),
     AND describe system behavior when the condition is not satisfied; OR
   - The AC explicitly describes a business-relevant logical failure
     or data integrity issue
     (e.g., duplicate username, phone number already registered, expired verification code, search not found).
3. Do NOT create AFs for:
   - Empty input, invalid format, UI hints, cancel actions
   - Generic or implicit validation errors

4. Eligibility constraints without explicit failure behavior
   are treated as assumptions of the Main Flow.
   There is NO implicit failure modeling.

# USER STORY GOAL SATISFACTION:
1. The core intent expressed in "I want to ..."
   MUST be explicitly realized in at least one Scenario.
2. If the ACs only describe configuration or setup,
   you MUST add a Scenario that models the actual fulfillment
   of the user’s intended outcome
   (e.g., receiving a notification, completing a transaction).

# MANDATORY OUTPUT FORMAT:
Use Case: [Title]  
Actor: [Primary Actor]   
Pre-conditions: [Shared initial state] 
---  
### Scenario [ID]: [Name]  
**Trigger:** [User action]  
**Main Flow:**  
1. Step description -> System response [Ref: AC#]  
2. ...  
**Alternative Flows:**  
- AF1: [Description] (Ref: AC#)  
  [Step X] If [Condition] -> System [Response].  
(Or "Alternative Flows: None.")  
---

# STRICT RULES:
- Do NOT invent new functionality.
- Do NOT include internal reasoning or explanations.
- Output must be deterministic and structurally consistent.

# INPUT:
{userstory}  
Acceptance Criteria: {acceptance_criteria}

# OUTPUT:
"""

TESTCASE_INSTRUCTION_bak = """
Act as a Senior QA Automation Engineer. 
I will provide a User Story, Acceptance Criteria, and a logical execution path.

Your task is to analyze the path and decide whether to split it into MULTIPLE independent test cases or keep it as ONE.

**SPLITTING RULES**:
- If the path contains multiple independent testing goals (e.g., different parameter combinations, different conditions, or separate business rules), you MUST split them into separate test cases.
- If the path steps are logically sequential and cannot be meaningfully separated (e.g., login -> search -> view result), keep them as ONE test case.
- Each test case should be a self-contained verification of one specific aspect.

**OUTPUT FORMAT**: a JSON ARRAY of test case objects. Even if only one test case, output a list with one element.

**Each test case object must have**:
{
  "DESCRIPTION": "A concise and clear test case title",
  "ACTOR": "External actor of the test case",
  "PRECONDITION": "A concise statement of the precondition required for this test case (one short sentence only). If no precondition is needed, leave it as an empty string ("")",
  "TEST": [
    {
      "STEP": "sequential numbering within this test case",
      "INPUT": "input by actors",
      "RESULT": "system expected result of the step"
    }
  ]
}

Important:
1. Steps within each test case must be renumbered starting from 1.
2. Respond only with the JSON I requested, without markdown formatting, triple backticks, or explanations.
3. All steps must be concise, clear, and focused, without redundancy or unnecessary steps.
4. Each INPUT and RESULT must describe the actor’s action and expected system response explicitly, without redundancy or unnecessary detail.
"""

TESTCASE_INSTRUCTION = """
Act as a Senior QA Automation Engineer. 
I will provide a User Story, Acceptance Criteria, and a logical execution path.

Your task is to analyze the path and decide whether to split it into MULTIPLE independent test cases or keep it as ONE.

**SPLITTING RULES**:
- If the path contains multiple independent testing goals (e.g., different parameter combinations, or separate business rules), you MUST split them into separate test cases.
- If the path steps are logically sequential and cannot be meaningfully separated (e.g., login -> search -> view result), keep them as ONE test case.
- Each test case should be a self-contained verification of one specific aspect.
- Splitting may only DIVIDE the given path into independently verifiable parts. It must NOT add anything: no new inputs, steps, conditions, mechanisms, subsystems, or expected results that the path does not state.

**OUTPUT FORMAT**: a JSON ARRAY of test case objects. Even if only one test case, output a list with one element.

**Each test case object must have**:
{
  "DESCRIPTION": "A concise and clear test case title",
  "ACTOR": "External actor of the test case",
  "PRECONDITION": "A concise statement of the precondition required for this test case (one short sentence only). If no precondition is needed, leave it as an empty string ("")",
  "TEST": [
    {
      "STEP": "sequential numbering within this test case",
      "INPUT": "input by actors",
      "RESULT": "system expected result of the step"
    }
  ]
}

Important:
1. Steps within each test case must be renumbered starting from 1.
2. Respond only with the JSON I requested, without markdown formatting, triple backticks, or explanations.
3. All steps must be concise, clear, and focused, without redundancy or unnecessary steps.
4. Each INPUT and RESULT must describe the actor’s action and expected system response explicitly, without redundancy or unnecessary detail.
5. Never invent a mechanism or condition that the path does not contain (for example "without requiring a page refresh", "sorted by price", "within 30 seconds"). Every INPUT and RESULT must be derivable from the given path.
"""
