"""Terminal observations, distinct from confirmed inbox delivery."""

from enum import StrEnum


class MailOutcome(StrEnum):
    ACCEPTED = "Email accepted"
    REJECTED = "Email rejected"
    UNKNOWN = "Email outcome unknown"
    CAPTURED = "Captured locally"
