# Normal primary network with static standby information

Quality metric: 串行乘积质量指标 (not an actual task success probability).
Adding a factor in [0,1] cannot raise this index; later correction benefits are not modeled.
Status: selected; optimality: candidate_set_optimum
Scope: generated candidate set only; domain validity remains pending.
Selected: ['team-chain-b6c4625975af4c2b07e5361aaf3b404af2d48908f2d0d435f1eeb7d05ddb471b', 'team-chain-dc4c92d4fdbe736022284eb5e3238f67b53c4f31a85e3111e57a7bc48ccdb3c7', 'team-chain-daef88667aa9b72f445e8ecdc6555d3b7a6d9dfedc9f3ab1f23261a0d2b558a9']
Network: {'id': 'joint-web-1', 'chains': ['team-chain-b6c4625975af4c2b07e5361aaf3b404af2d48908f2d0d435f1eeb7d05ddb471b', 'team-chain-dc4c92d4fdbe736022284eb5e3238f67b53c4f31a85e3111e57a7bc48ccdb3c7', 'team-chain-daef88667aa9b72f445e8ecdc6555d3b7a6d9dfedc9f3ab1f23261a0d2b558a9'], 'score': 0.6262585267336361, 'objective': 'mean_of_per_task_normalized_chain_scores', 'relations': [{'kind': 'parallel', 'chains': ['team-chain-b6c4625975af4c2b07e5361aaf3b404af2d48908f2d0d435f1eeb7d05ddb471b', 'team-chain-dc4c92d4fdbe736022284eb5e3238f67b53c4f31a85e3111e57a7bc48ccdb3c7']}, {'kind': 'parallel', 'chains': ['team-chain-b6c4625975af4c2b07e5361aaf3b404af2d48908f2d0d435f1eeb7d05ddb471b', 'team-chain-daef88667aa9b72f445e8ecdc6555d3b7a6d9dfedc9f3ab1f23261a0d2b558a9']}, {'kind': 'parallel', 'chains': ['team-chain-dc4c92d4fdbe736022284eb5e3238f67b53c4f31a85e3111e57a7bc48ccdb3c7', 'team-chain-daef88667aa9b72f445e8ecdc6555d3b7a6d9dfedc9f3ab1f23261a0d2b558a9']}], 'makespan_s': 25.5, 'cost_per_execution': 18.9, 'cost_unit': 'sim-credit/use'}
Blocked: []
Static standby is supplementary only; no failover or simultaneous-failure guarantee.


## Normal primary and static standby

| Task | Stage | Primary | Static standby order | Check status |
|---|---|---|---|---|
| job-T14 | s1 | R95 | R178 | complete |
| job-T14 | s2 | D101 | D56 | complete |
| job-T14 | s3 | A68 | A23 → A99 | complete |
| job-T32 | s1 | R33 | R200 → R178 | complete |
| job-T32 | s2 | D33 | — | complete |
| job-T32 | s3 | A112 | A256 → A23 → A255 | complete |
| job-T36 | s1 | R87 | R178 | complete |
| job-T36 | s2 | D132 | — | complete |
| job-T36 | s3 | A134 | — | complete |

This order describes normal-state static replacement only; it is not a fault switch guarantee.
