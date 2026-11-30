# Migration types (type layer + If-Let + Null-Live), with repair history: propose + 10 repair rounds, 100 projects

Checker: the type layer plus rules If-Let (null_narrow_vars, null_narrow_fields) and Null-Live (dead_stores); no VCs, value ranges or path facts (`--config types-null-rules --history`; off: relations, value_ranges, path_facts), checker version 09fbd1d9aa0c7bf0. gpt-6.1-sol, pinning on, all cores as feedback. Round 1 replays the proposals of eval/mtypes_types_only from a pooled cache of earlier runs; every repair call is new. Cost of the new calls (repair rounds 1-10): $5.91 (the cost column below also counts the replayed round 1).

![rounds](rounds.png)

| round | projects sent | accepted | rejected | invalid | newly accepted | **accepted so far** | cores (rejected) | cost |
|---|---|---|---|---|---|---|---|---|
| 1 (propose) | 100 | 63 | 14 | 23 | 63 | **63** | 145 | $4.06 |
| 2 (repair 1) | 37 | 18 | 14 | 5 | 18 | **81** | 168 | $1.89 |
| 3 (repair 2) | 19 | 9 | 7 | 3 | 9 | **90** | 60 | $1.17 |
| 4 (repair 3) | 10 | 0 | 9 | 1 | 0 | **90** | 41 | $0.67 |
| 5 (repair 4) | 10 | 3 | 4 | 3 | 3 | **93** | 12 | $0.68 |
| 6 (repair 5) | 7 | 3 | 3 | 1 | 3 | **96** | 7 | $0.47 |
| 7 (repair 6) | 4 | 1 | 3 | 0 | 1 | **97** | 5 | $0.23 |
| 8 (repair 7) | 3 | 0 | 3 | 0 | 0 | **97** | 9 | $0.20 |
| 9 (repair 8) | 3 | 0 | 3 | 0 | 0 | **97** | 10 | $0.21 |
| 10 (repair 9) | 3 | 0 | 2 | 1 | 0 | **97** | 2 | $0.20 |
| 11 (repair 10) | 3 | 2 | 1 | 0 | 2 | **99** | 2 | $0.19 |

Final: 99 accepted. The full checker (every condition on) on the same final proposals: 91 accepted, 7 rejected, 1 error: TypeError.

## Not accepted

| project | verdict per round | cores per round (rejected) | full checker, last round |
|---|---|---|---|
| bostree | rejected → rejected → rejected → rejected → rejected → rejected → rejected → rejected → rejected → rejected → rejected | 45, 5, 5, 1, 1, 2, 1, 2, 2, 1, 2 | rejected |

## Notes

- Repair prompts include the earlier rounds (`--history`): each round's verdict, what the checker said, and what changed.
- The per-round `check.json` files (each report as data: every constraint with its verdict) are not committed; regenerate them from the proposals, with the run's checker configuration: `PYTHONPATH=. python3 eval/mtypes_llm/save_artifacts.py eval/mtypes_types_null_rules_full --jobs 40`. Checked against the run's own: 198 of 199 identical in verdict, summary and every constraint's verdict (one differs in which minimal core z3 reports, not in the verdict).
- The run was made in two steps (rounds 1-6, then resumed for rounds 7-11 with the same options); `run.log` has both.
- "full checker": every condition on, VCs included, on the same final proposals (`status_all_on`), for comparison only; it was never fed back. Its `TypeError` is a crash of the refinement layer on Simple-Config's proposal (refine_logic.py, binop).

![projects](projects.png)

Files: `state.json` (every round's verdict, cores, cost, and `status_all_on`), `summary.json`, `<project>/round<k>.{prompt.txt, reply.txt, json, report.txt}` (and `check.json`, regenerated), `llm_cache/` (not committed).
