from copy import deepcopy
import gzip
from io import BytesIO
import json
import unittest
from unittest.mock import patch
from zipfile import ZipFile,ZIP_DEFLATED

from fdna.model import ModelError
from fdna.structure import digest
from fdna.recovery_bundle import pack,inspect,verify,encode,checksum


def fixture(format='recovered-plan-fdna-report-1.0'):
    source={'source':'test only'}
    report=dict(format_version=format,status='blocked_pending_review',review={'test':'review'},recovery_sha256=digest(source),weighted_effectiveness=None)
    report['result_sha256']=digest(report)
    return source,report,pack(gzip.compress(encode(source)),report)


def rewrite(raw,change):
    with ZipFile(BytesIO(raw)) as archive:files={n:archive.read(n) for n in archive.namelist()}
    change(files)
    result=BytesIO()
    with ZipFile(result,'w',ZIP_DEFLATED) as archive:
        for n,v in files.items():archive.writestr(n,v)
    return result.getvalue()


def refresh(files):
    manifest=json.loads(files['manifest.json'])
    manifest['files']={n:dict(sha256=checksum(v),bytes=len(v)) for n,v in files.items() if n!='manifest.json'}
    files['manifest.json']=encode(manifest)


class BundleTest(unittest.TestCase):
    def test_lossless_roundtrip(self):
        source,report,raw=fixture()
        snapshot=inspect(raw)
        self.assertEqual(snapshot['recovery'],source);self.assertEqual(snapshot['report'],report)

    def test_changed_bytes_rejected(self):
        _,_,raw=fixture()
        changed=rewrite(raw,lambda f:f.update({'review.json':b'{}'}))
        with self.assertRaises(ModelError):inspect(changed)

    def test_rehashed_review_still_must_match_report(self):
        _,_,raw=fixture()
        def change(files):files['review.json']=b'{}';refresh(files)
        with self.assertRaises(ModelError):inspect(rewrite(raw,change))

    def test_rehashed_source_still_must_match_binding(self):
        _,_,raw=fixture()
        def change(files):files['recovery.json.gz']=gzip.compress(b'{}');refresh(files)
        with self.assertRaises(ModelError):inspect(rewrite(raw,change))

    def test_extra_missing_and_duplicate_names_rejected(self):
        _,_,raw=fixture()
        for mutate in [lambda f:f.update({'../unexpected':b'x'}),lambda f:f.pop('README.txt')]:
            with self.assertRaises(ModelError):inspect(rewrite(raw,mutate))
        with ZipFile(BytesIO(raw)) as original:
            stream=BytesIO()
            with ZipFile(stream,'w') as archive:
                for name in original.namelist():archive.writestr(name,original.read(name))
                with self.assertWarns(UserWarning):archive.writestr('review.json',b'{}')
        with self.assertRaises(ModelError):inspect(stream.getvalue())

    def test_invalid_gzip_and_source_expansion_limit(self):
        _,report,_=fixture()
        with self.assertRaises(ModelError):pack(b'invalid',report)
        with patch('fdna.recovery_bundle.SOURCE_LIMIT',4):
            with self.assertRaises(ModelError):pack(gzip.compress(b'{}      '),report)

    def test_pending_replays_but_is_not_declared_numerically_complete(self):
        source,report,raw=fixture()
        with patch('fdna.recovered_plan_fdna.verify',return_value={'status':'passed'}) as replay:
            audit=verify(raw);replay.assert_called_once_with(source,report)
        self.assertEqual(audit['report_status'],'blocked_pending_review')
        self.assertTrue(audit['implementation_matches'])

    def test_comparison_dispatch_and_semantic_failure(self):
        source,report,raw=fixture('timed-fdna-comparison-report-1.0')
        with patch('fdna.timed_fdna_comparison.verify',return_value={'status':'passed'}) as replay:
            verify(raw);replay.assert_called_once_with(source,report)
        with patch('fdna.timed_fdna_comparison.verify',side_effect=ModelError('replay differs')):
            with self.assertRaises(ModelError):verify(raw)

    def test_pack_rejects_stale_report_digest(self):
        source,report,_=fixture();report['weighted_effectiveness']=1
        with self.assertRaises(ModelError):pack(gzip.compress(encode(source)),report)


if __name__=='__main__':unittest.main()
