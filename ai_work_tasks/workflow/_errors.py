"""Exceptions shared across the workflow package."""


class WorkflowError(ValueError):
    """Invalid request: missing fields, unknown ids, inconsistent targets."""


class Conflict(FileExistsError):
    """Version conflict: the record changed since the caller read it."""


class Forbidden(PermissionError):
    """The actor may not act on this task or record."""
