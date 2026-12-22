from functools import lru_cache
from dissect.ntfs.ntfs import NTFS
from volume import open_volume

SYSTEM = set('''$AttrDef $BadClus $Bitmap $Boot $Extend $LogFile $MFT $MFTMirr
$Secure $UpCase $Volume $RECYCLE.BIN'''.lower().split()) | {'system volume information'}


def visible(name, root=True):
    return name not in ('.','..') and (not root or name.casefold() not in SYSTEM)


def filesystem(path,target):
    vol = open_volume(path,target)
    if vol.read(11)[3:] != b'NTFS    ':
        raise ValueError("Keine lesbare NTFS-Partition")
    vol.seek(0)
    return NTFS(vol).mft.get(5)


class ImageTree:
    """Private NTFS reader for the single-threaded FUSE dispatcher."""
    def __init__(self,path,target):
        self.size = target.output_size
        self.root = filesystem(path,target)
        self.directory = lru_cache(40)(self._directory)
        self.resolve = lru_cache(512)(self._resolve)

    def _directory(self,p):
        rec = self.resolve(p)[0]
        if not rec.is_dir():
            raise KeyError(p)
        return {name.casefold():(name,e) for name,e in rec.listdir(ignore_dos=True).items()
                if visible(name,p=='/') and not any(c in name for c in '/\\:\0')}

    def _resolve(self,p):
        if p=='/':
            return self.root,0
        if not p.startswith('/') or p.count('/')>100:
            raise KeyError(p)
        parent,_,name = p.rpartition('/')
        entry = self.directory(parent or '/')[name.casefold()][1]
        rec = entry.dereference()
        if rec.is_reparse_point():
            raise KeyError(p)
        return rec,int(entry.attribute.last_modification_time.timestamp())

    def names(self,p):
        return [v[0] for v in self.directory(p).values()]

    def stat(self,p):
        r,t = self.resolve(p)
        return r.is_dir(),0 if r.is_dir() else r.size(),t

    def read(self,p,off,n):
        r,_ = self.resolve(p)
        if off < 0 or r.is_dir():
            raise ValueError(p)
        with r.open() as stream:
            stream.seek(off)
            return stream.read(n)
