"""Protocol interfaces for the reminders module."""

from __future__ import annotations

from typing import Protocol

from .models import ProgramReminder, RemindersConfig


class RemindersRepositoryProtocol(Protocol):
    """Persistence contract for program reminders."""

    def list_all(self) -> list[ProgramReminder]: ...

    def get_by_id(self, reminder_id: int) -> ProgramReminder | None: ...

    def count_all(self) -> int: ...

    def create(self, reminder: ProgramReminder) -> ProgramReminder: ...

    def update(self, reminder: ProgramReminder) -> ProgramReminder: ...

    def delete(self, reminder_id: int) -> bool: ...


class RemindersConfigProviderProtocol(Protocol):
    """Live YAML config provider contract for reminders."""

    def get_config(self) -> RemindersConfig: ...
