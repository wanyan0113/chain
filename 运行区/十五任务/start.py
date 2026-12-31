from pathlib import Path
import argparse
import datetime
import json
import subprocess
import sys
import time

root = Path(__file__).resolve().parent
config = json.loads((root/'case.json').read_bytes())
parser = argparse.ArgumentParser()
parser.add_argument('--run', action='store_true', help='Execute all stages after preparing equipment')
parser.add_argument('--production', action='store_true', help='Use the generic production scoring policy')
parser.add_argument('--production-fast', action='store_true', help='Skip duplicate production verification replays')
args = parser.parse_args()
name = 'clean15-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
output = root/'generated'/name
run = Path(config['results'])/name
if output.exists() or run.exists():
    raise FileExistsError(name)
cmd = [sys.executable, '-B', '-X', 'utf8', '-m']
prep = cmd + ['workflow_tools.prepare_equipment_end_to_end',
    '--source', config['source'], '--case', config['case'],
    '--baseline', config['baseline'], '--output', str(output),
    '--run-directory', run.as_posix(), '--input-scope', name,
    '--basis', config['basis']]
controller = cmd + ['workflow_tools.run_formation_analysis', '--config', str(output/'controller.json')]
if not args.run:
    controller.append('--check')
print('Output:', output, flush=True)
start = time.perf_counter()
subprocess.run(prep, cwd=root, check=True)
if args.production or args.production_fast:
    settings = output/'controller.json'
    cfg = json.loads(settings.read_bytes())
    cfg['mode'] = 'production_fast' if args.production_fast else 'production'
    settings.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf8')
prepared = time.perf_counter()
subprocess.run(controller, cwd=root, check=True)
finish = time.perf_counter()
result = dict(mode='full' if args.run else 'preflight', equipment=prepared-start,
              controller=finish-prepared, total=finish-start, run_directory=str(run))
(output/'elapsed.json').write_text(json.dumps(result, indent=2), encoding='utf8')
print(json.dumps(result), flush=True)
