"""Read-only local run-directory and disk reservation checks, not acceptance.

Space is a conservative planning reservation for retained native/score/ZIP/fit
payloads, not an exact upper bound or a reason to clean old evidence automatically.
"""
from pathlib import Path
import shutil

from fdna.formation_source import parse
from .formation_runtime import BlockedError,validate_released_owner

GIB=1024**3


def validate_resources(resources):
    if not isinstance(resources,dict) or set(resources)!={'startup_min_free_bytes','stage_min_free_bytes','basis'}:
        raise ValueError('explicit resource policy requires startup/stage free bytes and basis')
    if any(type(resources[k]) is not int or resources[k]<0 for k in ('startup_min_free_bytes','stage_min_free_bytes')):
        raise ValueError('disk reservations must be nonnegative integer bytes')
    if not isinstance(resources['basis'],str) or not resources['basis'].strip():raise ValueError('resource planning basis missing')


def required_free_bytes(config):
    validate_resources(config['resources'])
    return config['resources']['startup_min_free_bytes']


def disk_record(path,minimum,*,usage=None):
    path=Path(path).resolve();ancestor=path
    while not ancestor.exists():ancestor=ancestor.parent
    measured=(usage or shutil.disk_usage)(ancestor)
    return dict(path=str(path),measured_at=str(ancestor),free_bytes=measured.free,total_bytes=measured.total,
        minimum_free_bytes=minimum,status='passed' if measured.free>=minimum else 'blocked',
        interpretation='Configured disk floor only, not RAM allocation or a measured peak-size estimate',
        adequacy='not_established_by_threshold_check')


def enforce_disk_reserve(path,minimum):
    result=disk_record(path,minimum)
    if result['status']!='passed':
        raise BlockedError(f"Insufficient disk space: {result['free_bytes']} free bytes, {minimum} reserved bytes required")
    return result


def launch_readiness(config,run,*,resume=False,usage=None):
    run=Path(run).resolve();blockers=[]
    if resume:
        if not run.is_dir():blockers.append('resume_directory_missing')
    elif run.exists():blockers.append('fresh_output_directory_already_exists')
    owner_path=run/'lock_owner.json';owner=None
    if resume and run.is_dir() and any(run.iterdir()) and not owner_path.exists():
        blockers.append('missing_writer_identity_for_existing_run')
    if owner_path.exists():
        try:
            owner=parse(owner_path.read_bytes())
            if not isinstance(owner,dict) or owner.get('state')!='released':blockers.append('writer_or_child_process_state_uncertain')
            else:validate_released_owner(owner)
        except (ValueError,OSError):blockers.append('unreadable_lock_owner')
    uncertain_children=[]
    for path in (run/'stages').rglob('*.process.json'):
        try:
            child=parse(path.read_bytes())
            if not isinstance(child,dict) or child.get('state')!='quiescent' or child.get('active_processes')!=0:
                uncertain_children.append(str(path))
        except (ValueError,OSError):uncertain_children.append(str(path))
    if uncertain_children:blockers.append('unresolved_child_process_journal')
    disk=disk_record(run,required_free_bytes(config),usage=usage)
    if disk['status']!='passed':blockers.append('insufficient_disk_reservation')
    return dict(format_version='formation-launch-readiness-1.0',status='blocked' if blockers else 'ready_under_declared_checks',
        run_directory=str(run),output_exists=run.exists(),attempt='resume' if resume else 'fresh',disk=disk,
        resource_policy=dict(config['resources']),
        blockers=blockers,lock_owner=owner,uncertain_child_journals=uncertain_children,
        writer_exclusion='Read-only snapshot; OS run lock and supervised child job checked again on execution',
        input_protection='Per-invocation frozen byte hashes checked at each consuming stage and final publication',
        automatic_cleanup='not_implemented_not_scheduled_by_controller',
        external_sync_or_cleanup='not_os_isolated_not_claimed_absent; external changes fail input/output binding checks')
