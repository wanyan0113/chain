"""Trusted isolated replay worker. Only the native report is supplied on stdin."""
import sys
from pathlib import Path

if __name__ == '__main__':
    if not sys.flags.isolated:
        raise SystemExit('isolated interpreter required')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from fdna.formation_source import parse
    from fdna.workflow_common import dumps
    from task_flow.team_evaluation import scaffold, raw_metrics, freeze_and_score
    from task_flow.joint_identity import sha

    source = parse(sys.stdin.buffer.read())
    registry = scaffold(source)
    raw, missing = raw_metrics(source, registry)
    if missing:
        raise ValueError('incomplete replay inputs')
    evaluation = freeze_and_score(source, raw, source['input_snapshot']['scene']['weights'])
    evaluation['registry_hash'] = sha(registry)
    evaluation['evaluation_context_hash'] = sha({
        k: v for k, v in evaluation.items() if k not in ('evaluation_context_hash', 'candidates')
    })
    sys.stdout.buffer.write(dumps(dict(registry=registry, raw_metrics=raw,
                                       evaluation=evaluation), compact=True).encode('utf-8'))
