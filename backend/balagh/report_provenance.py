# Recover the original citizen input method from durable submission provenance where available.
from dataclasses import dataclass
from typing import Literal, TypeGuard

from sqlalchemy import select
from sqlalchemy.orm import Session

from balagh.models import Draft, Report

InputMethod = Literal["text", "voice"]
INPUT_METHODS = ("text", "voice")


@dataclass(frozen=True)
class InputProvenance:
    method: InputMethod | None = None
    from_submitted_draft: bool = False


def known_input_method(value: str | None) -> TypeGuard[InputMethod]:
    return value in INPUT_METHODS


def report_input_provenance(session: Session, report: Report) -> InputProvenance:
    if known_input_method(report.input_method):
        return InputProvenance(report.input_method)
    if report.input_method is not None or report.citizen_id is None:
        return InputProvenance()
    method = session.scalar(select(Draft.input_method).where(
        Draft.id == report.draft_id,
        Draft.state == "submitted",
        Draft.chat_id == report.citizen_id,
        Draft.description == report.description,
        Draft.input_method.in_(INPUT_METHODS),
    ))
    if known_input_method(method):
        return InputProvenance(method, from_submitted_draft=True)
    return InputProvenance()
