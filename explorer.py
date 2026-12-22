import os
import sys
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from dissect.ntfs.ntfs import NTFS
from volume import adi, open_volume


def export(record, filename):
    size = record.size()
    with record.open() as src, open(filename, "xb") as dest:
        try:
            while size:
                data = src.read(min(size, 1024*1024))
                if not data:
                    raise IOError("Unerwartetes Dateiende")
                dest.write(data)
                size -= len(data)
            dest.flush()
        except Exception:
            dest.close()
            os.unlink(filename)
            raise
    return filename


def listing(record):
    return record.listdir(ignore_dos=True)


class Browser:
    def __init__(self, root):
        self.root = root
        root.title("ADI Explorer  •  Vorschau")
        root.geometry("860x560")
        self.pool = ThreadPoolExecutor(1)
        self.busy = False
        bar = ttk.Frame(root, padding=12)
        bar.pack(fill="x")
        for label, fn in [("Backup öffnen …", self.choose), ("↑ Zurück", self.up),
                          ("Ordner öffnen / Datei speichern …", self.enter)]:
            ttk.Button(bar, text=label, command=fn).pack(side="left", padx=4)
        self.location = tk.StringVar(value="Einzelnes, unverschlüsseltes NTFS-Vollbackup auswählen")
        ttk.Label(root, textvariable=self.location, padding=10).pack(fill="x")
        self.note = tk.StringVar(value="Schreibgeschützt  •  Nur eigene, vertrauenswürdige Images öffnen")
        ttk.Label(root, textvariable=self.note, padding=10).pack(side="bottom",fill="x")
        scroll = ttk.Scrollbar(root)
        scroll.pack(side="right",fill="y")
        self.tree = ttk.Treeview(root, columns=("name","type"), show="headings",
                                 selectmode="browse", yscrollcommand=scroll.set)
        scroll.config(command=self.tree.yview)
        for key, title, width in [('name','Name',560),('type','Typ / Größe',210)]:
            self.tree.heading(key,text=title,anchor="w")
            self.tree.column(key,width=width)
        self.tree.pack(fill="both",expand=True,padx=12)
        self.tree.bind("<Double-1>", self.enter)
        self.tree.bind("<Return>", self.enter)
        self.tree.bind("<BackSpace>", self.up)
        self.stack = []
        if len(sys.argv)>1:
            self.load(sys.argv[1])

    def run(self, fn, done):
        if self.busy:
            return
        self.busy = True
        self.note.set("Lese Daten …")
        job = self.pool.submit(fn)
        def poll():
            if not job.done():
                self.root.after(70,poll)
                return
            self.busy = False
            self.note.set("Bereit")
            try:
                done(job.result())
            except Exception as exc:
                self.note.set("Vorgang fehlgeschlagen")
                messagebox.showerror("ADI Explorer",str(exc) or repr(exc))
        poll()

    def choose(self):
        if not self.busy:
            path = filedialog.askopenfilename(filetypes=[("AOMEI Backup","*.adi")])
            if path:
                self.load(path)

    def load(self,path):
        def loaded(targets):
            if not targets:
                raise ValueError("Keine unterstützten Partitionen gefunden")
            self.path = path
            self.stack = [(Path(path).name, {f"#{t.index}  {t.label or 'Partition'}":t for t in targets})]
            self.show()
        self.run(lambda:adi.discover_conversion_targets(path),loaded)

    def show(self):
        self.tree.delete(*self.tree.get_children())
        self.location.set("   /   ".join(row[0] for row in self.stack))
        self.rows = self.stack[-1][1]
        for i,name in enumerate(sorted(self.rows,key=str.casefold)):
            item = self.rows[name]
            kind = (f"{item.output_size/1048576:.1f} MiB" if len(self.stack)==1
                    else "Ordner" if item.attribute.is_dir() else "Datei")
            self.tree.insert("", "end",iid=str(i),values=(name,kind))
        self.note.set(f"{len(self.rows)} Einträge  •  Schreibgeschützt")

    def up(self,*_):
        if not self.busy and len(self.stack)>1:
            self.stack.pop()
            self.show()

    def enter(self,*_):
        if self.busy or not self.tree.selection():
            return
        name = sorted(self.rows,key=str.casefold)[int(self.tree.selection()[0])]
        item = self.rows[name]
        def read():
            if len(self.stack)==1:
                vol = open_volume(self.path,item)
                if vol.read(11)[3:] != b'NTFS    ':
                    raise ValueError("Keine lesbare NTFS-Partition")
                vol.seek(0)
                return listing(NTFS(vol).mft.get(5))
            rec = item.dereference()
            if rec.is_reparse_point():
                raise ValueError("Verknüpfungen werden nicht verfolgt")
            return listing(rec) if rec.is_dir() else rec
        def display(result):
            if isinstance(result,dict):
                self.stack.append((name,result))
                self.show()
            else:
                safe = name if not any(c in name for c in '/\\:') else 'export.bin'
                dest = filedialog.asksaveasfilename(initialfile=safe)
                if dest:
                    if os.path.lexists(dest):
                        raise FileExistsError("Bitte einen neuen Dateinamen wählen")
                    self.run(lambda:export(result,dest),lambda p:self.note.set("Gespeichert in "+p))
        self.run(read,display)


if __name__ == "__main__":
    root = tk.Tk()
    if "--smoke" in sys.argv:
        sys.argv = sys.argv[:1]
        Browser(root)
        root.update()
        root.destroy()
    else:
        Browser(root)
        root.mainloop()
