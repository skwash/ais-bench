"""Library groups. A library names its group in `libraries/<run>.toml` (key `group`).

Libraries in one group offer the same kind of API surface, so the site compares them with each other first.
"""

from __future__ import annotations

PYTHON_GROUP = "Python"
JAVASCRIPT_GROUP = "JavaScript"
RUBY_GROUP = "Ruby"
# Runs that call a C++ or Rust library directly, with no language binding. Rename the group here only.
COMPILED_GROUP = "Compiled"

GROUP_ORDER = (PYTHON_GROUP, JAVASCRIPT_GROUP, RUBY_GROUP, COMPILED_GROUP)

GROUP_EXPLANATIONS = {
    PYTHON_GROUP: "Python libraries, called through their Python API.",
    JAVASCRIPT_GROUP: "JavaScript and TypeScript libraries, run on Node.js.",
    RUBY_GROUP: "Ruby libraries, called through their Ruby API.",
    COMPILED_GROUP: (
        "C++ and Rust libraries, called directly with no language binding. "
        "These runs show what each library does without interpreter overhead or binding code."
    ),
}

GROUPS_SENTENCE = (
    "Libraries in one group use the same kind of API surface, so compare within a group first. "
    f"The {COMPILED_GROUP} group shows what each library does without interpreter overhead or binding code."
)


def group_of(meta: dict) -> str:
    return meta.get("group", "")


def group_rank(meta: dict) -> int:
    """Position of the group in `GROUP_ORDER`. A library with an unknown group comes last."""
    group = group_of(meta)
    return GROUP_ORDER.index(group) if group in GROUP_ORDER else len(GROUP_ORDER)
