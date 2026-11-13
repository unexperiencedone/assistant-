"""Questions a job needs answered, asked once and answered by voice, click or key (service.py)."""

from .question import Answer, Option, Question, interpret, spoken
from .service import ClarifyService

__all__ = ["Answer", "ClarifyService", "Option", "Question", "interpret", "spoken"]
