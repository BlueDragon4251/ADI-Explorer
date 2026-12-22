"""Start exactly one viewer per invocation."""
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path


def arguments(args):
    mode = args[0] if args and args[0] in ('--gui','--mount','--ask') else '--ask'
    if args and args[0] == mode:
        args=args[1:]
    if len(args)>1 or (args and Path(args[0]).suffix.lower()!='.adi'):
        raise ValueError('Bitte eine einzelne ADI-Datei auswählen.')
    return mode,args[0] if args else None


def choose(root,title,choices):
    dialog=tk.Toplevel(root,bg='#eff3fa')
    dialog.title('ADI Explorer')
    dialog.resizable(False,False)
    value=[]
    def select(v):
        value.append(v)
        dialog.destroy()
    tk.Label(dialog,text=title,bg='#142744',fg='white',font=('Segoe UI Semibold',14),
             padx=22,pady=16).pack(fill='x',pady=(0,8))
    pane=tk.Frame(dialog,bg='#eff3fa')
    pane.pack(padx=16,pady=10)
    for i,(text,v) in enumerate(choices):
        tk.Button(pane,text=text,bg='#245bd7' if not i else 'white',fg='white' if not i else '#245bd7',
                  font=('Segoe UI Semibold',11),width=42,relief='flat',pady=10,
                  command=lambda v=v:select(v)).pack(pady=4)
    dialog.bind('<Escape>',lambda e:dialog.destroy())
    dialog.update_idletasks()
    dialog.geometry('+%d+%d'%((dialog.winfo_screenwidth()-dialog.winfo_width())//2,
                              max(0,(dialog.winfo_screenheight()-dialog.winfo_height())//2)))
    root.wait_window(dialog)
    return value[0] if value else None


def tray(drive,title,test=False):
    import pystray
    from PIL import Image,ImageDraw
    im=Image.new('RGB',(64,64),'#245bd7')
    pen=ImageDraw.Draw(im)
    pen.rounded_rectangle((7,13,57,51),6,fill='white')
    pen.rectangle((13,32,51,43),fill='#142744')
    pen.ellipse((41,34,47,40),fill='#62d7ab')
    def show(icon,item):
        os.startfile(drive.root)
    def stop(icon,item):
        icon.stop()
    menu=pystray.Menu(pystray.MenuItem('Im Explorer öffnen',show,default=True),
                      pystray.MenuItem('Laufwerk trennen',stop))
    icon=pystray.Icon('ADI'+drive.letter[0],im,('ADI Explorer · '+drive.letter+' · '+title)[:60],menu)
    if test:
        return icon
    try:
        os.startfile(drive.root)
        icon.run()
    finally:
        drive.stop()


def start(root,browser,args):
    from volume import adi
    from filesystem import ImageTree
    from mount import Drive,driver
    root.withdraw()
    try:
        mode,path=arguments(args)
        if mode=='--ask':
            mode=choose(root,'Wie möchtest du das Backup öffnen?',[
                ('Als Laufwerk im Explorer','--mount'),('Im ADI-Dateibrowser','--gui')])
        if mode=='--gui':
            root.deiconify()
            app=browser(root)
            if path:
                app.load(path)
            root.mainloop()
            return
        if mode!='--mount':
            return
        if not path:
            path=filedialog.askopenfilename(filetypes=[('AOMEI Backup','*.adi')])
        if not path:
            return
        try:
            if not driver().is_file():
                raise FileNotFoundError()
        except OSError:
            raise RuntimeError('WinFsp fehlt. Bitte das Setup erneut ausführen.')
        targets=adi.discover_conversion_targets(path)
        if not targets:
            raise ValueError('Keine lesbare Partition')
        target=targets[0] if len(targets)==1 else choose(root,'Partition wählen',[
            (f'{t.index+1}   {t.label or "Partition"}   ·   {t.output_size/2**30:.2f} GB',t) for t in targets])
        if not target:
            return
        drive=Drive(ImageTree(path,target))
        drive.start()
        tray(drive,Path(path).name)
    except Exception as exc:
        messagebox.showerror('ADI Explorer',str(exc) or repr(exc))
