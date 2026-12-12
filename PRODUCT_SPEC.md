# PRODUCT_SPEC

Loop answers: what happened during an agent execution, with which model/tools,
where did it fail, can it be reproduced, did a change regress it, and should
CI block the change?

Workflow: Record → Inspect → Reproduce → Evaluate → Compare → Gate.

Personas: AI engineers, platform teams, eng managers reviewing gate evidence.

Core objects: Organization, User, Project, Environment, Agent(+version),
Execution, Span, Event, Dataset(+version), TestCase, EvaluationRun/Result,
ReplayRun, Comparison, QualityGate, ApiCredential, AuditLog.

Non-goals: Loop is NOT an agent builder, chatbot, or general observability
clone. It does not execute recorded tool calls against real systems.

Success criteria = Definition of Done in the task spec §18, classified in
REPORT.md as VERIFIED / PARTIALLY VERIFIED / NOT VERIFIED / BLOCKED.
