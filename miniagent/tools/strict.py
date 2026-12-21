"""Positive tool list for a fresh, file-only task. OS isolation is external."""

from ..tool_errors import ToolError
from .registry import ToolRegistry


# Keep the file descriptions seen by the original 0.5.3 experiment.
_DESCRIPTIONS = {
    "read_file": "Read numbered UTF-8 workspace text. Continue with next_offset/next_column.",
    "create_file": ("Create a UTF-8 file without overwriting. Shows a diff before approval. "
                    "Creates missing parent directories."),
}


class StrictToolRegistry(ToolRegistry):
    workspace_tools = frozenset({
        "list_directory", "find_files", "search_text", "read_file", "list_symbols",
        "create_file", "replace_text", "apply_patch",
    })

    def permitted(self, name):
        return name in self.workspace_tools and super().permitted(name)

    @property
    def schemas(self):
        items = super().schemas
        for index, item in enumerate(items):
            description = _DESCRIPTIONS.get(item["function"]["name"])
            if description is not None:
                items[index] = {**item, "function": {**item["function"], "description": description}}
        return items

    def _creation_path(self, value):
        # Newer FileTools uses a separate, more permissive hook for creation.
        return self._path(value)

    def _rg_context(self):
        # Strict search must read through _read to enforce the hard-link check.
        return None

    def _read(self, path):
        if path.exists() and path.stat().st_nlink > 1:
            raise ToolError("Strict mode disallows hard-linked files.", "PATH_DENIED")
        return super()._read(path)

    def _virtual_compact_log(self, read_only):
        raise ToolError("External workspace logs are disabled in strict mode.", "PATH_DENIED")
