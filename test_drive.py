from pathlib import Path
from mount import Drive


class Fixture:
    size = 256 << 20
    def names(self,p):
        return {'/':['Test'], '/Test':['Grüße.txt']}[p]
    def stat(self,p):
        if p in ('/', '/Test'):
            return True,0,1700000000
        if p == '/Test/Grüße.txt':
            return False,5,1700000000
        raise KeyError(p)
    def read(self,p,off,n):
        return b'hello'[off:off+n]


def check():
    drive = Drive(Fixture())
    root = Path(drive.start())
    try:
        assert 'Test' in [p.name for p in root.iterdir()]
        p = root/'Test'/'Grüße.txt'
        assert p.read_bytes()==b'hello'
        try:
            p.write_bytes(b'wrong')
        except OSError:
            pass
        else:
            raise AssertionError('Write succeeded')
    finally:
        drive.stop()
    assert not root.exists()


if __name__ == '__main__':
    check()
