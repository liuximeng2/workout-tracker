"""The workout log format (PROJECT.md §5.2) shared by the annotator, the agents and the scorer.

`schema.convert` has no dependencies (the annotator imports it); `schema.validate` needs jsonschema.
The JSON Schema of the log is workout_log.schema.json, next to this file.
"""

from .convert import BAR_LOADED, LABELS, annotation_to_log, as_log, is_annotation

__all__ = ["BAR_LOADED", "LABELS", "annotation_to_log", "as_log", "is_annotation"]
