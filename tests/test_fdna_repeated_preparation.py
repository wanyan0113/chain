"""Fixed graph preparation and single-pass archives preserve numerical evidence."""
from copy import deepcopy
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile
import zlib

from fdna.formation_publication import inspect_archive
from fdna.model import ModelError
from fdna.network_workflow import recursive, _recursive_layout, _recursive_values


class ArchivePassTests(unittest.TestCase):
    def test_full_entry_vectors_unicode_empty_and_multiple_blocks(self):
        entries={'empty':b'', 'nested/中文.json':'完整证据'.encode('utf-8'),
                 'large.bin':bytes(range(256))*12000}
        with tempfile.TemporaryDirectory() as tmp:
            for compression in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED):
                path=Path(tmp)/str(compression)
                with zipfile.ZipFile(path,'w',compression=compression) as archive:
                    for name,data in entries.items():archive.writestr(name,data)
                with patch('zipfile.ZipFile.testzip',side_effect=AssertionError('second decompression pass')):
                    result=inspect_archive(path)
                self.assertEqual(result,{n:dict(sha256=hashlib.sha256(v).hexdigest(),bytes=len(v),
                    crc32=zlib.crc32(v)) for n,v in entries.items()})

    def test_corruption_rejected_with_builtin_and_explicit_crc(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'bad.zip'
            with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_STORED) as archive:
                archive.writestr('record.bin',b'original evidence payload')
                offset=archive.getinfo('record.bin').header_offset+30+len('record.bin')
            raw=bytearray(path.read_bytes());raw[offset]^=1;path.write_bytes(raw)
            with self.assertRaises(zipfile.BadZipFile):inspect_archive(path)
            # Even if the library's implicit check is disabled, our pass checks CRC.
            with patch('zipfile.ZipExtFile._update_crc',return_value=None):
                with self.assertRaisesRegex(ValueError,'archive CRC failure'):inspect_archive(path)

    def test_duplicate_directory_and_traversal_still_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            for i,names in enumerate([['same','same'],['directory/'],['../outside']]):
                path=Path(tmp)/str(i)
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore',UserWarning)
                    with zipfile.ZipFile(path,'w') as archive:
                        for name in names:archive.writestr(name,b'x')
                with self.assertRaises(ValueError):inspect_archive(path)
            path=Path(tmp)/'empty.zip'
            with zipfile.ZipFile(path,'w'):pass
            self.assertEqual(inspect_archive(path),{})


class RecursivePreparationTests(unittest.TestCase):
    def fixture(self):
        network=dict(id='renamed-dag',nodes=['B','A','Q','T'],edges=[
            dict(feeder='T',receiver='Q'),dict(feeder='B',receiver='T'),dict(feeder='A',receiver='T')])
        fits=dict(T=dict(status='fitted',parameters=[dict(feeder='A',alpha=.4,beta=20),
            dict(feeder='B',alpha=.6,beta=10)],delta=-4),
            Q=dict(status='fitted',parameters=[dict(feeder='T',alpha=.6,beta=5)],delta=0))
        return network,fits

    def test_all_outputs_statuses_missing_fits_and_interventions_match(self):
        network,fits=self.fixture();layout=_recursive_layout(network)
        for root in (dict(A=30,B=55),dict(A=0,B=0),dict(A=None,B=70),dict(A=100)):
            for forced in (None,{'A':0},{'T':0},{'Q':100}):
                for unavailable in (False,True):
                    local=deepcopy(fits)
                    if unavailable:local['T']['status']='insufficient_samples'
                    self.assertEqual(_recursive_values(layout,local,root,forced),recursive(network,local,root,forced))
        for forced in ({'unknown':0},{'T':-1},{'T':True},{'A':float('nan')}):
            with self.assertRaises(ModelError) as ordinary:recursive(network,fits,{},forced)
            with self.assertRaises(ModelError) as prepared:_recursive_values(layout,fits,{},forced)
            self.assertEqual(str(ordinary.exception),str(prepared.exception))

    def test_graph_is_detached_read_only_but_parameters_are_not_cached(self):
        network,fits=self.fixture();original=deepcopy(network);layout=_recursive_layout(network)
        root=dict(A=30,B=55);first=_recursive_values(layout,fits,root)
        network['edges'].clear();network['nodes'].clear()
        self.assertEqual(first,_recursive_values(layout,fits,root))
        with self.assertRaises(TypeError):layout[2]['T']=('unknown',)
        fits['T']['parameters'][0]['beta']=0
        second=_recursive_values(layout,fits,root)
        self.assertNotEqual(first,second)
        self.assertEqual(second,recursive(original,fits,root))

    def test_schema_preparation_is_once_for_many_predictions_and_invalid_graph_rejected(self):
        from fdna.workflow_common import make_model
        network,fits=self.fixture()
        with patch('fdna.network_workflow.make_model',wraps=make_model) as create:
            layout=_recursive_layout(network)
            for i in range(100):_recursive_values(layout,fits,dict(A=i,B=100-i))
            self.assertEqual(create.call_count,1)
        network['edges'].append(dict(feeder='Q',receiver='A'))
        with self.assertRaises(ModelError):_recursive_layout(network)


if __name__=='__main__':unittest.main()
