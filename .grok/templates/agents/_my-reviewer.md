---
name: _my-reviewer
description: Reviews one task's diff for correctness, regressions, test coverage, and clean code. Dispatch with the task requirements, owned paths, and the path to a diff file — it has no other context.
tools: read_file, grep, list_dir, todo_write
disallowedTools: search_tool, use_tool
mcpInheritance: none
---
