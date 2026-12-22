"""Check both native shell classes against the CLSIDs shipped in the manifest."""
import ctypes as c
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

dll = c.WinDLL(str(Path("commands.dll").resolve()))
getclass = dll.DllGetClassObject
getclass.argtypes = [c.c_void_p]*3
getclass.restype = c.c_long
factory_iid = uuid.UUID("00000001-0000-0000-c000-000000000046").bytes_le
commands = ET.parse("AppxManifest.xml").findall(".//{*}Verb")
assert len(commands) == 2
for verb in commands:
    out = c.c_void_p()
    getclass(uuid.UUID(verb.attrib["Clsid"]).bytes_le, factory_iid, c.byref(out))
    assert out.value
    vtable = c.cast(out, c.POINTER(c.POINTER(c.c_void_p)))[0]
    release = c.WINFUNCTYPE(c.c_ulong, c.c_void_p)(vtable[2])
    release(out)
    print(verb.attrib["Id"], "class factory OK")
