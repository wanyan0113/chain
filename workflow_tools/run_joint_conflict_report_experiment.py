"""Start a fresh full controller run in one of two isolated report modes."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from task_flow import incremental_resources
from workflow_tools import run_formation_analysis as controller
from workflow_tools.benchmark_joint_conflict_early_rejection import early_state
from workflow_tools.joint_resource_preparation_experiment import make_state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--report-mode', choices=('full_conflict_report', 'first_cause_report'), required=True)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8-sig'))
    if config.get('joint_resource_check') != 'incremental_v1' or 'interactive_query' in config:
        parser.error('requires incremental_v1 and full dependency scan')
    if args.evidence.exists():
        parser.error('evidence output already exists')
    comparable = {key: value for key, value in config.items() if key not in ('experiment_id', 'run_directory')}
    comparable_json = json.dumps(comparable, sort_keys=True, ensure_ascii=False).encode('utf-8')
    base = make_state()
    counters = Counter()
    parent = early_state(base, counters) if args.report_mode == 'first_cause_report' else base

    class ObservedState(parent):
        def close(self):
            super().close()
            with args.evidence.open('x', encoding='utf-8') as handle:
                json.dump(dict(report_mode=args.report_mode, counters=counters,
                               comparable_config_sha256=hashlib.sha256(comparable_json).hexdigest(),
                               experimental_statistics_disabled=True), handle, indent=2)

    with patch.object(incremental_resources, 'PrefixResourceState', ObservedState):
        with patch.object(sys, 'argv', [sys.argv[0], '--config', str(args.config)]):
            status = controller.main()
    if status == 0 and not args.evidence.exists():
        raise RuntimeError('controller finished without using the configured experimental state')
    return status


if __name__ == '__main__':
    raise SystemExit(main())
