"""Private, call-local handoff of freshly replayed physical capability facts.

This carries no metric/communication/resource approval. Serialized reports and
standalone consumers must still run their ordinary independent verification.
"""
from copy import deepcopy
import hashlib
from pathlib import Path

from fdna.structure import digest
from .contracts import require

ROOT=Path(__file__).resolve().parents[1]


def _hash(path):return hashlib.sha256(path.read_bytes()).hexdigest()


class _CapabilityReplay:
    def __init__(self):
        from . import physical_candidates
        from design import knowledge,owl_scene,capability_identity
        self._verifier=physical_candidates.verify
        self._pending=None
        self._code=tuple((Path(m.__file__),_hash(Path(m.__file__))) for m in
                         (physical_candidates,knowledge,owl_scene,capability_identity))
        self._code+=tuple((Path(__file__).with_name(name+'.py'),_hash(Path(__file__).with_name(name+'.py'))) for name in
            ('task_scoped_input','flat_native_input','equipment_activity_metrics','equipment_activity_metrics_verify','equipment_communication_verify',
             'equipment_resources','transport_services'))
        self._active=False;self._signature=None;self._files=();self._audit=None
        self._compiled_signature=None;self._compiled_audit=None

    def __enter__(self):
        require(not self._active,'intake replay is already active')
        self._active=True;return self

    def __exit__(self,*exc):
        self._active=False;self._signature=None;self._files=();self._audit=None
        self._compiled_signature=None;self._compiled_audit=None
        self._pending=None

    def start_reasoning(self, executor, snapshot):
        from .physical_candidates import _independent_reasoning
        require(self._active and self._pending is None and self._signature is None,
                'reasoning must start once before the first verification')
        self._pending=executor.submit(_independent_reasoning,deepcopy(snapshot))

    def _unchanged(self,files):
        try:return all(path.is_file() and _hash(path)==expected for path,expected in (*self._code,*files))
        except OSError:return False

    def check(self,evidence):
        require(self._active,'intake replay is outside its owning call')
        if self._signature is not None:
            try:same=digest(evidence)==self._signature
            except Exception:
                self._verifier(evidence)
                raise
            if same and self._unchanged(self._files):
                return deepcopy(self._audit)
            # Preserve ordinary verifier errors for changed/tampered facts.
            self._verifier(evidence)
            require(False,'intake evidence changed within the current operation')
        if self._pending is None:
            audit=self._verifier(evidence)
        else:
            from .physical_candidates import _verify
            pending,self._pending=self._pending,None
            audit=_verify(evidence,replay=pending)
        require(isinstance(audit,dict) and audit.get('status')=='passed','fresh intake capability replay failed')
        files=[]
        for row in evidence['knowledge']['files']:
            if row['path'].startswith('inline:'):continue
            path=(ROOT/row['path']).resolve()
            require(path.is_relative_to(ROOT),'intake knowledge path escapes workspace')
            files.append((path,row['sha256']))
        require(files and self._unchanged(files),'intake knowledge or verifier changed during replay')
        self._signature=digest(evidence);self._files=tuple(files);self._audit=deepcopy(audit)
        return deepcopy(audit)

    def compilation(self,*args):
        """One independent business reconstruction, then exact bound handoffs."""
        require(self._active,'intake replay is outside its owning call')
        from .task_scoped_input import _verify_compilation
        if self._compiled_signature is not None:
            try:signature=digest(args)
            except Exception:
                _verify_compilation(*args,capability_check=self.check)
                raise
            if signature==self._compiled_signature:
                self.check(args[1])
                return deepcopy(self._compiled_audit)
            _verify_compilation(*args,capability_check=self.check)
            require(False,'intake compilation changed within the current operation')
        audit=_verify_compilation(*args,capability_check=self.check)
        self._compiled_signature=digest(args);self._compiled_audit=deepcopy(audit)
        return deepcopy(audit)
