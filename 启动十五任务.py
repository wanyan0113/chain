# Launch the fifteen-task controller in the clean runtime tree.
from pathlib import Path
import argparse
import json
import subprocess
import sys

project = Path(__file__).resolve().parent
runtime = project / '运行区' / '十五任务'
parser = argparse.ArgumentParser(description=__doc__)
action = parser.add_mutually_exclusive_group()
action.add_argument('--run', action='store_true', help='Prepare equipment and execute all stages')
action.add_argument('--verify', action='store_true', help='Compare files only')
parser.add_argument('--production', action='store_true', help='Reuse one checked structure within each score/audit pair')
parser.add_argument('--production-fast', action='store_true', help='Skip duplicate production verification replays')
args = parser.parse_args()

# Never silently mix a changed development tree with an older run snapshot.
files = json.loads((runtime / 'sources.json').read_bytes())
different = []
for rel in files:
    original = project / rel
    local = runtime / rel
    if not original.is_file() or not local.is_file() or original.read_bytes() != local.read_bytes():
        different.append(rel)
for folder in ('task_flow', 'design', 'adapters', 'fdna'):
    for original in (project / folder).iterdir():
        if original.suffix in ('.py', '.json') and original.relative_to(project).as_posix() not in files:
            different.append(original.relative_to(project).as_posix())
if different:
    raise SystemExit('运行区与开发文件有差异，已停止启动。请核对以下文件：\n' + '\n'.join(sorted(different)))
print(f'已核对 {len(files)} 份项目文件。运行目录：{runtime}', flush=True)
if not args.verify:
    cmd = [sys.executable, '-B', '-X', 'utf8', 'start.py']
    if args.production:
        cmd.append('--production')
    if args.production_fast:
        cmd.append('--production-fast')
    if args.run:
        cmd.append('--run')
    sys.exit(subprocess.run(cmd, cwd=runtime).returncode)
