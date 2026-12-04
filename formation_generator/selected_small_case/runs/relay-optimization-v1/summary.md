# Normal primary network with static standby information

Quality metric: 串行乘积质量指标 (not an actual task success probability).
Adding a factor in [0,1] cannot raise this index; later correction benefits are not modeled.
Status: selected; optimality: candidate_set_optimum
Scope: generated candidate set only; domain validity remains pending.
Selected: ['team-chain-29844c35ee5774a4bb03b843e8049850d1658a5de6f392efa67ce8ae42144388', 'team-chain-1355b0f33b9b94a39b72e89d636a4853dd9cf2bc83329ddb00329ca6cb80693a', 'team-chain-ebfe94650e9af896529d045b32f32eb275d37276813bee966716cbd2b346d28b']
Network: {'id': 'joint-web-1', 'chains': ['team-chain-29844c35ee5774a4bb03b843e8049850d1658a5de6f392efa67ce8ae42144388', 'team-chain-1355b0f33b9b94a39b72e89d636a4853dd9cf2bc83329ddb00329ca6cb80693a', 'team-chain-ebfe94650e9af896529d045b32f32eb275d37276813bee966716cbd2b346d28b'], 'score': 0.6418749986956479, 'objective': 'mean_of_per_task_normalized_chain_scores', 'relations': [{'kind': 'parallel', 'chains': ['team-chain-29844c35ee5774a4bb03b843e8049850d1658a5de6f392efa67ce8ae42144388', 'team-chain-1355b0f33b9b94a39b72e89d636a4853dd9cf2bc83329ddb00329ca6cb80693a']}, {'kind': 'resource_sharing', 'chains': ['team-chain-29844c35ee5774a4bb03b843e8049850d1658a5de6f392efa67ce8ae42144388', 'team-chain-1355b0f33b9b94a39b72e89d636a4853dd9cf2bc83329ddb00329ca6cb80693a'], 'artifacts': ['C89']}, {'kind': 'parallel', 'chains': ['team-chain-29844c35ee5774a4bb03b843e8049850d1658a5de6f392efa67ce8ae42144388', 'team-chain-ebfe94650e9af896529d045b32f32eb275d37276813bee966716cbd2b346d28b']}, {'kind': 'parallel', 'chains': ['team-chain-1355b0f33b9b94a39b72e89d636a4853dd9cf2bc83329ddb00329ca6cb80693a', 'team-chain-ebfe94650e9af896529d045b32f32eb275d37276813bee966716cbd2b346d28b']}, {'kind': 'resource_sharing', 'chains': ['team-chain-1355b0f33b9b94a39b72e89d636a4853dd9cf2bc83329ddb00329ca6cb80693a', 'team-chain-ebfe94650e9af896529d045b32f32eb275d37276813bee966716cbd2b346d28b'], 'artifacts': ['C98']}], 'makespan_s': 25.78, 'cost_per_execution': 19.92, 'cost_unit': 'sim-credit/use'}
Blocked: []
Static standby is supplementary only; no failover or simultaneous-failure guarantee.


## Normal primary and static standby

| Task | Stage | Primary | Static standby order | Check status |
|---|---|---|---|---|
| job-T14 | s1 | R33 | R178 | complete |
| job-T14 | s2 | D101 | — | complete |
| job-T14 | s3 | A68 | A23 | complete |
| job-T32 | s1 | R95 | R200 → R178 | complete |
| job-T32 | s2 | D33 | — | complete |
| job-T32 | s3 | A112 | A256 → A23 → A255 | complete |
| job-T36 | s1 | R87 | — | complete |
| job-T36 | s2 | D132 | — | complete |
| job-T36 | s3 | A134 | — | complete |

This order describes normal-state static replacement only; it is not a fault switch guarantee.
