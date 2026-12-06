# Worker stato

- Input: work items, authoritative read-only sources and the required cutoff time.
- Done: each item has a sourced state, owner or explicit unknown, and next step
  or recorded closure. Record the cutoff and sources in the evidence.
- Verify: query the sources named in the task and reconcile each reported state
  against its cited observation.
