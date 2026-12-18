"""Gate-three invocation reuses the tested gate-two fresh-run adapter."""
from pathlib import Path
import importlib.util,sys
HERE=Path(__file__).resolve().parent
GATE2=HERE.parent/'三路流水关口二_20261218'
sys.path.insert(0,str(GATE2))
spec=importlib.util.spec_from_file_location('gate2_case',GATE2/'run_case.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
module.OUT=HERE
if __name__=='__main__':raise SystemExit(module.main())
