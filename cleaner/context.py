from dataclasses import dataclass
from datetime import datetime

from audit import AuditWriter
from config import Settings
from llm import RatingImputer
from messaging import PipelinePublisher
from state import PipelineState


@dataclass
class CleanerContext:
    settings: Settings
    db: object
    state: PipelineState
    audit: AuditWriter
    publisher: PipelinePublisher
    llm: RatingImputer
    run_started_at: datetime
