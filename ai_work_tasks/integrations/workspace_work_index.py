"""Compatibility import for the work-index application use case.

New code imports ai_work_tasks.application.work_index or the pure domain module.
"""
from ai_work_tasks.application.work_index import assigned_work, MAX_PROJECT_LOOKUPS

__all__ = ['assigned_work', 'MAX_PROJECT_LOOKUPS']
