"""One WinFsp session per process. Load only an installed driver library."""
import ctypes as C
import os
import string
import sys
import threading
import time
from pathlib import Path

P, S, I, L = C.c_void_p, C.c_char_p, C.c_int, C.c_int64
FILL = C.CFUNCTYPE(I,P,S,P,L)
STAT = C.CFUNCTYPE(I,S,C.POINTER(L),C.POINTER(L))
READ = C.CFUNCTYPE(I,S,P,C.c_size_t,L)
LIST = C.CFUNCTYPE(I,S,P,FILL)


def driver():
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WinFsp", 0,
                        winreg.KEY_READ | winreg.KEY_WOW64_32KEY) as key:
        return Path(winreg.QueryValueEx(key,"InstallDir")[0]) / "bin" / "winfsp-x64.dll"


class Drive:
    def __init__(self, tree):
        self.tree = tree
        self.runtime = C.WinDLL(str(driver()))
        self.lib = C.CDLL(str(Path(__file__).with_name("bridge.dll").absolute()))
        self.lib.serve.argtypes = [S,STAT,READ,LIST,L]
        self.lib.detach.restype = None
        self.code = None
        mask = C.windll.kernel32.GetLogicalDrives()
        self.letter = next((letter+":" for letter in string.ascii_uppercase[:2:-1]
                            if not mask & (1 << (ord(letter)-65))),None)
        if not self.letter:
            raise OSError("Kein Laufwerksbuchstabe frei")
        self.root = self.letter + "\\"

    def serve(self):
        @STAT
        def stat(p, size, stamp):
            try:
                directory, size[0], stamp[0] = self.tree.stat(p.decode())
                return int(directory)
            except (KeyError, FileNotFoundError):
                return -2
            except Exception:
                return -5

        @READ
        def read(p, buf, count, offset):
            try:
                data = self.tree.read(p.decode(),offset,count)
                if len(data)>count:
                    return -5
                C.memmove(buf,data,len(data))
                return len(data)
            except Exception:
                return -5

        @LIST
        def ls(p, buf, fill):
            try:
                for name in (".","..",*self.tree.names(p.decode())):
                    if fill(buf,name.encode(),None,0):
                        break
                return 0
            except Exception:
                return -5
        self.code = self.lib.serve(self.letter.encode(),stat,read,ls,self.tree.size)

    def start(self):
        self.thread = threading.Thread(target=self.serve,daemon=True)
        self.thread.start()
        for _ in range(120):
            if not self.thread.is_alive():
                break
            if C.windll.kernel32.GetDriveTypeW(self.root) > 1 and os.path.isdir(self.root):
                return self.root
            time.sleep(.1)
        self.stop()
        raise OSError(f"WinFsp konnte {self.letter} nicht einbinden ({self.code})")

    def stop(self):
        self.lib.detach()
        self.thread.join(8)
        if self.thread.is_alive():
            raise OSError("Laufwerk noch in Verwendung")
