"""Byte-bound publications with explicit payload coverage and ZIP verification.

This is not the capacity canonicalizer or a logical content identity scheme.
Call only on a new, private stage workspace after semantic acceptance.
"""
import hashlib
from pathlib import Path
import zipfile
import zlib

from .formation_source import file_hash, parse, require, within
from .workflow_common import dumps

VERSION = 'formation-byte-publication-1.0'


def inspect_archive(path):
    entries = {}
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        require(len(names) == len(set(names)), 'duplicate archive entries')
        for info in archive.infolist():
            within(Path(path).parent, info.filename)
            require(not info.is_dir(), 'unexpected directory archive entry')
            h = hashlib.sha256()
            crc = 0
            with archive.open(info) as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    h.update(block)
                    crc = zlib.crc32(block, crc)
            # ZipExtFile checks CRC at EOF too. Keep an explicit comparison in
            # this same pass instead of testzip() inflating every entry again.
            require(crc == info.CRC, 'archive CRC failure')
            entries[info.filename] = dict(sha256=h.hexdigest(), bytes=info.file_size, crc32=info.CRC)
    return entries


def publish(directory, required, *, additional=()):
    """Whitelist outputs; never infer validity from every file found in a folder."""
    directory = Path(directory).resolve()
    required = list(required)
    require(required and len(required) == len(set(required)), 'invalid required output list')
    names = sorted(set(required) | set(additional))
    require('publication_manifest.json' not in names, 'self-referencing publication')
    files = {}
    for name in names:
        path = within(directory, name)
        require(path.is_file() and not path.is_symlink(), 'missing publication output: ' + name)
        row = dict(sha256=file_hash(path), bytes=path.stat().st_size)
        if path.suffix.lower() == '.zip':
            row['entries'] = inspect_archive(path)
        files[name] = row
    path = directory / 'publication_manifest.json'
    require(not path.exists(), 'publication already exists')
    path.write_text(dumps(dict(format_version=VERSION, digest_algorithm='file-bytes-sha256',
        required=required, files=files, excludes=['publication_manifest.json'])), encoding='utf-8')
    verify(directory, required)
    return file_hash(path)


def verify(directory, required):
    directory = Path(directory).resolve()
    manifest = parse((directory / 'publication_manifest.json').read_bytes())
    require(manifest.get('format_version') == VERSION, 'unsupported byte publication')
    require(set(required) <= set(manifest['required']) <= set(manifest['files']), 'publication coverage incomplete')
    for name, row in manifest['files'].items():
        require(name != 'publication_manifest.json', 'publication self-reference')
        path = within(directory, name)
        require(path.is_file() and file_hash(path) == row['sha256'] and path.stat().st_size == row['bytes'],
                'publication mismatch: ' + name)
        if path.suffix.lower() == '.zip':
            require(inspect_archive(path) == row['entries'], 'archive entries changed')
    return manifest
