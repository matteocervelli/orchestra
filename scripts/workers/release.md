# Worker release

- Input: repository, candidate SHA and version, release scope and required gates.
- Done: the release assessment records the candidate, gate results, pending
  approvals and whether promotion can proceed.
- Verify: run `git show --no-patch <candidate>` and the authorized read-only
  release checks from the task. Record the SHA and gate results in the evidence.
