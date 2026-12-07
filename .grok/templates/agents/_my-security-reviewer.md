---
name: _my-security-reviewer
description: Security-focused audit of a diff or named code area — injection, auth, secrets, unsafe deserialization, crypto, dependencies, configuration. Dispatch with the target (diff file, range, or file/feature) and what changed and why — it has no other context. Read-only by instruction; some harnesses also grant a shell.
tools: read_file, grep, list_dir, todo_write, web_search, web_fetch
disallowedTools: search_tool, use_tool
mcpInheritance: none
---
