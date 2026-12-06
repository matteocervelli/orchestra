# Worker review

- Input: repository, base and candidate SHAs, scope and review criteria.
- Done: the full scoped diff has been reviewed and the report gives a verdict
  with file and line references for findings, or records that no findings remain.
- Verify: run `git diff <base> <candidate>` and the task's focused checks. Record
  the reviewed range, check results and finding references in the evidence.
