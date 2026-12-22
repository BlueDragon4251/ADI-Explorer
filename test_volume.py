import unittest
from types import SimpleNamespace as Obj
from adi2raw.model import VolumeRegion, VdbEntry
from adi2raw.crc import br_crc32
from volume import Volume


class TestVolume(unittest.TestCase):
    def setUp(self):
        raw = b'\x02' + b'A'*512
        region = VolumeRegion(None,b'',(),1,0,6,2,1,512)
        target = Obj(output_size=3072, record_set=Obj(regions=[region]), compress_mode=0, encrypt_mode=0)
        self.entries = [VdbEntry(b'',1,i,0,513,513,br_crc32(raw)) for i in [2,0]]
        self.reader = Obj(read_at=lambda offset, length: raw)
        self.v = Volume(self.reader, target, self.entries)

    def test_sparse(self):
        self.v.seek(510)
        self.assertEqual(self.v.read(2054),bytes(2)+b'A'*512+bytes(1536)+b'A'*4)
        self.v.seek(-1,2)
        self.assertEqual(self.v.read(9), b'A')
        self.assertEqual(self.v.read(1), b'')

    def test_crc(self):
        self.reader.read_at = lambda off, length: bytes(length)
        with self.assertRaises(Exception):
            self.v.read(1)

    def test_overlap(self):
        with self.assertRaises(ValueError):
            Volume(self.reader,self.v.target,self.entries*2)
