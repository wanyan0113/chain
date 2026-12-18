"""Same observational authority-write timing for both frozen schedulers."""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from time import perf_counter
import json
from workflow_tools import formation_runtime as module

@contextmanager
def authority_observer(run):
    run=Path(run).resolve();original=module.atomic_json;rows=[];previous={}
    if (run/'commit.json').is_file():previous=json.loads((run/'commit.json').read_text(encoding='utf-8')).get('stages',{})
    def timed(path,value):
        nonlocal previous
        if Path(path).resolve()!=run/'commit.json':return original(path,value)
        begin=perf_counter();status='failed'
        try:
            result=original(path,value);status='completed';return result
        finally:
            current=value.get('stages',{})
            changed=[s for s in current if current[s]!=previous.get(s)]
            removed=[s for s in previous if s not in current]
            rows.append(dict(seconds=perf_counter()-begin,status=status,changed_stages=changed,removed_stages=removed,final_pointer=bool(value.get('final'))))
            if status=='completed':previous=deepcopy(current)
    module.atomic_json=timed
    try:yield rows
    finally:module.atomic_json=original
