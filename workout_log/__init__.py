"""The workout log format (PROJECT.md §5.2) shared by the annotator, the agents and the scorer.

`workout_log.convert` has no dependencies (the annotator imports it); `workout_log.validate` needs jsonschema.
"""

from .convert import BAR_LOADED, LABELS, annotation_to_log, as_log, is_annotation

__all__ = ["BAR_LOADED", "LABELS", "annotation_to_log", "as_log", "is_annotation"]
