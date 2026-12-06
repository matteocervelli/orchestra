# Worker impl

- Input: repository, base SHA, requested behavior, allowed scope and focused checks.
- Done: the scoped change is locally inspectable and the checks for the requested
  behavior passed. Record the resulting SHA or diff and the check output.
- Verify: run the focused check named in the task and `git diff --check <base>`.
