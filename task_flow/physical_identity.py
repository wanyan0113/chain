"""Explicit equipment identity contract shared by conversion and recovery.

Resource groups and display names are deliberately not identity evidence.
"""
from collections import defaultdict
from copy import deepcopy

from fdna.model import ModelError
from fdna.structure import digest

VERSION = 'physical-identity-1.0'


def require(ok, message):
    if not ok:
        raise ModelError(message)


def identifier(value):
    require(type(value) in (str, int) and not isinstance(value, bool), '物理ID须为文本或整数')
    result = str(value)
    require(bool(result.strip()) and result == result.strip(), '物理ID不能为空或带首尾空白')
    return result


def registry(scene, *, mode='formal'):
    require(mode in ('formal', 'legacy_isolated'), '未知物理身份模式')
    require(isinstance(scene.get('artifacts'), list) and scene['artifacts'], '身份登记需要完整成员场景')
    aliases = {}; members = defaultdict(list); undeclared = []
    for artifact in scene['artifacts']:
        alias = identifier(artifact['id'])
        require(alias not in aliases, '重复或冲突的角色条目：' + alias)
        raw = artifact.get('attributes', {}).get('physical_id')
        if raw is None or raw == '':
            require(mode == 'legacy_isolated', '正式输入缺失物理ID：' + alias)
            owner = 'legacy-isolated:' + alias
            undeclared.append(alias)
        else:
            require(isinstance(raw,str), '物理ID须沿用上游与恢复接口的非空文本格式：'+alias)
            owner = identifier(raw)
            require(not owner.startswith('legacy-isolated:'), '物理ID使用了兼容主体保留前缀')
        aliases[alias] = owner
        members[owner].append(alias)
    result = dict(format_version=VERSION, mode=mode, source_scene_sha256=digest(scene),
                  role_to_physical=dict(sorted(aliases.items())),
                  equipment={p:dict(physical_id=p, role_ids=sorted(rows),
                      declared=not any(a in undeclared for a in rows)) for p,rows in sorted(members.items())},
                  undeclared_roles=sorted(undeclared))
    result['identity_sha256'] = digest(result)
    return result


def validate(value, scene=None):
    require(isinstance(value, dict) and value.get('format_version') == VERSION, '未知物理身份登记版本')
    require(set(value) == {'format_version','mode','source_scene_sha256','role_to_physical','equipment','undeclared_roles','identity_sha256'}, '身份登记字段缺失或未知')
    require(value['identity_sha256'] == digest({k:v for k,v in value.items() if k!='identity_sha256'}), '物理身份登记摘要不一致')
    require(value['mode'] in ('formal','legacy_isolated'), '未知物理身份模式')
    reverse = {}
    for p, row in value['equipment'].items():
        require(identifier(p)==p and row['physical_id']==p and row['role_ids'], '物理装备登记错误')
        require(len(row['role_ids'])==len(set(row['role_ids'])), '角色映射重复')
        for alias in row['role_ids']:
            require(alias not in reverse, '角色绑定多个物理装备')
            reverse[alias] = p
        require(row['declared'] is (not any(a in value['undeclared_roles'] for a in row['role_ids'])), '物理声明状态不一致')
    require(reverse == value['role_to_physical'], '角色映射冲突或悬空')
    require(set(value['undeclared_roles']) <= set(reverse), '未声明角色悬空')
    require(value['mode']!='formal' or not value['undeclared_roles'], '正式身份中存在未声明角色')
    if scene is not None:
        require(value == registry(scene, mode=value['mode']), '身份登记与原始场景不一致')
    return deepcopy(value)


def expand(value, physical_id):
    validate(value)
    p = identifier(physical_id)
    require(p in value['equipment'], '未知物理装备：' + p)
    require(value['equipment'][p]['declared'], '物理关联未声明，禁止整装备干预')
    return list(value['equipment'][p]['role_ids'])
