"""Run the full controller with or without process-local preparation reuse."""
import argparse
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from task_flow import incremental_resources
from workflow_tools import run_formation_analysis as controller
from workflow_tools.joint_resource_preparation_experiment import make_state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--no-preparation-reuse', action='store_true',
                        help='run the same incremental checker and statistics profile without a cache')
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8-sig'))
    if config.get('joint_resource_check') != 'incremental_v1' or 'interactive_query' in config:
        raise ValueError('requires explicit incremental_v1 and full dependency scan')
    if args.evidence.exists():
        raise ValueError('evidence already exists')

    reuse = not args.no_preparation_reuse

    class ObservedState(make_state(preparation=reuse)):
        def __init__(self, *values, **options):
            super().__init__(*values, **options)
            self.hits = 0
            self.misses = 0

        def _prepared_candidate(self, candidate):
            if id(candidate) in self._preparation_cache:
                self.hits += 1
            else:
                self.misses += 1
            return super()._prepared_candidate(candidate)

        def close(self):
            super().close()
            with args.evidence.open('x', encoding='utf-8') as handle:
                json.dump(dict(mode='incremental_v1', preparation_reuse=reuse,
                               hits=self.hits, misses=self.misses,
                               cached_candidates=len(getattr(self, '_preparation_cache', {}))), handle, indent=2)
            print(f'Preparation reuse enabled={reuse}, hits={self.hits}, misses={self.misses}', flush=True)

    sys.argv = [sys.argv[0], '--config', str(args.config)]
    with patch.object(incremental_resources, 'PrefixResourceState', ObservedState):
        status = controller.main()
    if status == 0 and not args.evidence.exists():
        raise RuntimeError('run completed without evidence of the experimental checker')
    return status


if __name__ == '__main__':
    raise SystemExit(main())
