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


from filesystem import ImageTree, filesystem, visible
from mount import Drive, driver
import webbrowser

BLUE = '#245bd7'
NAVY = '#142744'
BG = '#eff3fa'
INK = '#182d49'
GRAY = '#526681'


def size_text(n):
    for unit in ('B','KB','MB','GB','TB'):
        if n < 1024 or unit=='TB':
            return (f'{n} B' if unit=='B' else f'{n:.1f} {unit}').replace('.',',')
        n /= 1024


def label(parent,text='',color=INK,font=('Segoe UI',10),**kw):
    return tk.Label(parent,text=text,fg=color,bg=parent['bg'],font=font,**kw)


def button(parent,title,fn,primary=False):
    return tk.Button(parent,text=title,command=fn,bg=BLUE if primary else 'white',
                     fg='white' if primary else BLUE,relief='flat',bd=0,padx=14,pady=8,
                     activebackground='#d7e6ff',activeforeground=INK,
                     cursor='hand2',font=('Segoe UI Semibold',10))


def icon(folder):
    img=tk.PhotoImage(width=22,height=20)
    if folder:
        img.put('#d99124',to=(1,3,10,9))
        img.put('#d99124',to=(1,5,21,17))
        img.put('#ffbf43',to=(1,7,21,18))
    else:
        img.put('#5686dd',to=(4,1,18,19))
        img.put('#e5efff',to=(5,2,17,18))
        for y in (7,10,13):
            img.put('#5686dd',to=(7,y,15,y+1))
    return img


class Browser:
    def __init__(self,root):
        self.root=root
        root.title('ADI Explorer')
        root.configure(bg=BG)
        root.geometry('960x625')
        root.minsize(800,490)
        root.protocol('WM_DELETE_WINDOW',self.close)
        self.pool=ThreadPoolExecutor(1)
        self.busy=False
        self.drive=None
        self.stack=[]
        self.icons=[icon(False),icon(True)]
        top=tk.Frame(root,bg=NAVY,padx=24,pady=18)
        top.pack(fill='x')
        label(top,'ADI Explorer','white',('Segoe UI Semibold',17)).pack(side='left')
        label(top,'  /   Schreibgeschützt','#adcaef').pack(side='left')
        button(top,'Backup öffnen',self.choose,True).pack(side='right')
        button(top,'Doppelklick einrichten',self.associate).pack(side='right',padx=10)
        body=tk.Frame(root,bg=BG,padx=24,pady=18)
        body.pack(fill='both',expand=True)
        nav=tk.Frame(body,bg=BG)
        nav.pack(fill='x',pady=(0,14))
        button(nav,'↑',self.up).pack(side='left')
        self.mountbtn=button(nav,'Als Laufwerk öffnen',self.toggle,True)
        self.mountbtn.pack(side='right')
        self.location=tk.StringVar(value='Meine Sicherungen')
        label(nav,textvariable=self.location,font=('Segoe UI Semibold',12),anchor='w').pack(side='left',fill='x',expand=True,padx=10)
        tools=tk.Frame(body,bg='white',padx=14,pady=10)
        tools.pack(fill='x')
        self.query=tk.StringVar()
        label(tools,'Suchen',GRAY).pack(side='left')
        tk.Entry(tools,textvariable=self.query,bg=BG,fg=INK,relief='flat',font=('Segoe UI',11)).pack(side='left',ipady=4,padx=10)
        self.system=tk.BooleanVar()
        tk.Checkbutton(tools,text='Systemeinträge anzeigen',variable=self.system,command=self.show,
                       bg='white',activebackground='white',fg=GRAY,font=('Segoe UI',10)).pack(side='right')
        self.note=tk.StringVar(value='Öffne eine .adi-Datei oder ziehe sie auf die EXE.')
        footer=tk.Frame(body,bg=BG)
        footer.pack(side='bottom',fill='x',pady=(12,0))
        button(footer,'Öffnen / Speichern …',self.enter).pack(side='right')
        label(footer,textvariable=self.note,color=GRAY,anchor='w').pack(side='left',fill='x',expand=True)
        style=ttk.Style()
        style.theme_use('clam')
        style.configure('Treeview',background='white',fieldbackground='white',foreground=INK,
                        borderwidth=0,rowheight=38,font=('Segoe UI',10))
        style.configure('Treeview.Heading',background='#e1e9f6',foreground=GRAY,
                        font=('Segoe UI Semibold',10),padding=8,relief='flat')
        style.map('Treeview',background=[('selected','#d7e7ff')],foreground=[('selected',INK)])
        scroll=ttk.Scrollbar(body)
        scroll.pack(side='right',fill='y')
        self.tree=ttk.Treeview(body,columns=('kind','size'),selectmode='browse',yscrollcommand=scroll.set)
        scroll.configure(command=self.tree.yview)
        for k,title,width in [('#0','Name',420),('kind','Typ',145),('size','Größe',120)]:
            self.tree.heading(k,text=title,anchor='w')
            self.tree.column(k,width=width)
        self.tree.pack(fill='both',expand=True)
        self.tree.bind('<Double-1>',self.enter)
        self.tree.bind('<Return>',self.enter)
        self.tree.bind('<BackSpace>',self.up)
        self.query.trace_add('write',lambda *_:self.show())
        self.empty=tk.Frame(self.tree,bg='white')
        label(self.empty,'Backup durchsuchen',font=('Segoe UI Semibold',16)).pack()
        label(self.empty,'Unverschlüsselte NTFS-Vollsicherung auswählen',GRAY).pack(pady=8)
        button(self.empty,'Datei auswählen …',self.choose,True).pack(pady=6)
        self.empty.place(relx=.5,rely=.55,anchor='center')
        if len(sys.argv)>1:
            self.load(sys.argv[-1],True)

    def associate(self):
        if not getattr(sys,'frozen',False):
            return messagebox.showinfo('Doppelklick','Bitte die fertige EXE verwenden.')
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,r'Software\Classes\ADIExplorer.Image\shell\open\command') as k:
            winreg.SetValueEx(k,'',0,winreg.REG_SZ,f'"{sys.executable}" "%1"')
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,r'Software\Classes\.adi\OpenWithProgids') as k:
            winreg.SetValueEx(k,'ADIExplorer.Image',0,winreg.REG_NONE,b'')
        messagebox.showinfo('Standard-App wählen','Rechtsklick auf eine .adi → Öffnen mit → Andere App auswählen → ADI-Explorer.exe → Immer. Die EXE danach am selben Ort lassen.')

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
        if self.busy:
            return
        if self.drive:
            return messagebox.showinfo('Laufwerk aktiv','Bitte zuerst das Laufwerk trennen.')
        path=filedialog.askopenfilename(filetypes=[('AOMEI Backup','*.adi')])
        if path:
            self.load(path)

    def load(self,path,auto=False):
        def loaded(targets):
            if not targets:
                raise ValueError('Keine unterstützten Partitionen gefunden')
            self.path=path
            self.auto=auto
            self.empty.place_forget()
            self.stack=[(Path(path).name,{f'{t.index+1}   {t.label or "Partition"}':t for t in targets})]
            self.query.set('')
            if len(targets)==1:
                self.partition(targets[0])
            elif auto:
                self.note.set('Partition per Doppelklick zum Einbinden auswählen.')
        self.run(lambda:adi.discover_conversion_targets(path),loaded)

    def partition(self,target):
        def ready(result):
            self.target=target
            self.stack.append(result)
            self.query.set('')
            if self.auto:
                self.auto=False
                self.toggle()
        def read():
            rec=filesystem(self.path,target)
            return rec.ntfs.volume_name or 'NTFS',listing(rec)
        self.run(read,ready)

    def show(self):
        if not self.stack:
            return
        self.tree.delete(*self.tree.get_children())
        self.location.set('   ›   '.join(x[0] for x in self.stack))
        parts=len(self.stack)==1
        rows=self.stack[-1][1]
        q=self.query.get().casefold()
        self.rows=[name for name in rows if q in name.casefold() and name not in ('.','..')
                   and (self.system.get() or visible(name,len(self.stack)==2))]
        self.rows.sort(key=lambda n:(not parts and not rows[n].attribute.is_dir(),n.casefold()))
        for i,name in enumerate(self.rows):
            item=rows[name]
            folder=parts or item.attribute.is_dir()
            kind='Partition' if parts else 'Ordner' if folder else (Path(name).suffix[1:].upper() or 'Datei')
            size=size_text(item.output_size) if parts else '' if folder else size_text(item.attribute.file_size)
            self.tree.insert('','end',iid=str(i),text='  '+name,image=self.icons[int(folder)],values=(kind,size))
        self.note.set(f'{len(self.rows)} Einträge' + (f'    •    {self.drive.root} verbunden' if self.drive else ''))

    def up(self,*_):
        if not self.busy and len(self.stack)>(2 if self.drive else 1):
            self.stack.pop()
            self.query.set('')

    def enter(self,*_):
        if self.busy or not self.tree.selection():
            return
        name=self.rows[int(self.tree.selection()[0])]
        item=self.stack[-1][1][name]
        if len(self.stack)==1:
            return self.partition(item)
        def read():
            rec=item.dereference()
            if rec.is_reparse_point():
                raise ValueError('Verknüpfungen werden nicht verfolgt')
            return listing(rec) if rec.is_dir() else rec
        def display(result):
            if isinstance(result,dict):
                self.stack.append((name,result))
                self.query.set('')
            else:
                safe=name if not any(c in name for c in '/\\:') else 'export.bin'
                dest=filedialog.asksaveasfilename(initialfile=safe)
                if dest:
                    if os.path.lexists(dest):
                        raise FileExistsError('Bitte einen neuen Dateinamen wählen')
                    self.run(lambda:export(result,dest),lambda p:self.note.set('Gespeichert in '+p))
        self.run(read,display)

    def toggle(self):
        if self.busy:
            return
        if self.drive:
            def stopped(_):
                self.drive=None
                self.mountbtn.configure(text='Als Laufwerk öffnen')
                self.show()
            return self.run(self.drive.stop,stopped)
        if not self.stack:
            self.auto=True
            path=filedialog.askopenfilename(filetypes=[('AOMEI Backup','*.adi')])
            if path:
                self.load(path,True)
            return
        if len(self.stack)==1:
            self.auto=True
            if self.tree.selection():
                self.enter()
            else:
                self.note.set('Bitte eine NTFS-Partition doppelklicken.')
            return
        try:
            if not driver().is_file():
                raise FileNotFoundError()
        except OSError:
            if messagebox.askyesno('WinFsp fehlt','Für virtuelle Laufwerke wird WinFsp benötigt. Offizielle Downloadseite öffnen? Danach die App neu starten.'):
                webbrowser.open('https://winfsp.dev/rel/')
            return
        def mount():
            d=Drive(ImageTree(self.path,self.target))
            d.start()
            return d
        def mounted(d):
            self.drive=d
            self.mountbtn.configure(text=f'{d.letter} trennen')
            self.show()
            os.startfile(d.root)
        self.run(mount,mounted)

    def close(self):
        if self.busy:
            return
        if self.drive:
            self.run(self.drive.stop,lambda _:self.root.destroy())
        else:
            self.root.destroy()


if __name__=='__main__':
    if '--drive-test' in sys.argv:
        from test_drive import check
        check()
    else:
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
        root=tk.Tk()
        if '--smoke' in sys.argv:
            sys.argv=sys.argv[:1]
            app=Browser(root)
            from types import SimpleNamespace
            app.empty.place_forget()
            entry=SimpleNamespace(attribute=SimpleNamespace(is_dir=lambda:False,file_size=42))
            app.stack=[("Test.adi",{}),("NTFS",{"$MFT":entry,"Hallo.txt":entry,".":entry})]
            app.show()
            assert app.rows==["Hallo.txt"]
            app.query.set("missing")
            assert not app.rows
            root.update()
            root.destroy()
        else:
            Browser(root)
            root.mainloop()
