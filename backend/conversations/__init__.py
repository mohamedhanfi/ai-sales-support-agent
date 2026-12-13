"""Conversation backend layer (SID 4, 4.4).

Handles conversation state transitions, the ai_jobs queue, deduplication,
handoff events, and auto-resolve jobs.
"""

from backend.conversations.auto_resolve import (
    auto_resolve_once,
    resolve_inactive,
    run_auto_resolve_loop,
)
from backend.conversations.dedupe import external_message_key, is_duplicate
from backend.conversations.delivery import (
    fail_interrupted_queued_messages,
    stored_message_status,
)
from backend.conversations.handoff import (
    HandoffDecision,
    build_handoff_event,
    priority_for_reason,
)
from backend.conversations.jobs import (
    JobBatch,
    complete_jobs,
    fail_jobs,
    mark_jobs_completed,
    mark_jobs_failed,
    recover_stuck_jobs,
    take_next_job,
    utcnow,
)
from backend.conversations.runtime import (
    WorkerReadiness,
    check_worker_readiness,
    missing_worker_settings,
    startup_maintenance,
)
from backend.conversations.state_machine import (
    Action,
    Event,
    REASON_PRIORITY,
    State,
    STATES,
    TransitionResult,
    transition,
)
from backend.conversations.worker import (
    WorkerOutcome,
    process_batch,
    run_once,
    run_worker_loop,
)

__all__ = [
    "Action",
    "Event",
    "HandoffDecision",
    "JobBatch",
    "REASON_PRIORITY",
    "State",
    "STATES",
    "TransitionResult",
    "WorkerOutcome",
    "WorkerReadiness",
    "build_handoff_event",
    "check_worker_readiness",
    "complete_jobs",
    "auto_resolve_once",
    "external_message_key",
    "fail_interrupted_queued_messages",
    "fail_jobs",
    "is_duplicate",
    "mark_jobs_completed",
    "mark_jobs_failed",
    "missing_worker_settings",
    "priority_for_reason",
    "process_batch",
    "recover_stuck_jobs",
    "resolve_inactive",
    "run_auto_resolve_loop",
    "run_once",
    "run_worker_loop",
    "startup_maintenance",
    "stored_message_status",
    "take_next_job",
    "transition",
    "utcnow",
]
