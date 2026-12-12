"""ODIS desktop review. The UI never starts inference."""
import argparse
import os
import contextlib
import io
import json
import sqlite3
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

import odis


class Review:
    def __init__(self, root, home):
        self.home = home
        root.title('OpenData Systems · ODIS')
        root.geometry('960x620')
        root.minsize(740, 440)
        root.configure(bg='#101b2b')
        tk.Label(root, text='ODIS    /    Research notebook', font=('TkDefaultFont', 16, 'bold'),
                 bg='#101b2b', fg='white', padx=20, pady=16).pack(anchor='w')
        panel = ttk.Frame(root, padding=16)
        panel.pack(fill='both', expand=True)
        panel.columnconfigure(0, weight=2)
        panel.columnconfigure(1, weight=3)
        panel.rowconfigure(1, weight=1)
        bar = ttk.Frame(panel)
        bar.grid(row=0, columnspan=2, sticky='ew', pady=(0, 12))
        for label, callback in [('Import file', self.pick), ('Preview PNG', self.image),
                                ('Refresh', self.refresh),
                                ('History', self.history)]:
            ttk.Button(bar, text=label, command=callback).pack(side='left', padx=3)
        ttk.Label(bar, text='Local review only · No model requests').pack(side='right')
        self.notes = tk.Listbox(panel, selectmode='multiple', exportselection=False,
                                width=32, relief='flat', selectbackground='#1163bb')
        self.notes.grid(row=1, column=0, sticky='nsew', padx=(0, 12))
        self.output = ScrolledText(panel, wrap='word', width=42, padx=12, pady=12,
                                   relief='flat', bg='#152237', fg='#e3efff')
        self.output.grid(row=1, column=1, sticky='nsew')
        controls = ttk.Frame(panel)
        controls.grid(row=2, columnspan=2, sticky='ew', pady=(14, 0))
        self.task = ttk.Combobox(controls, state='readonly', values=list(odis.plans.TASKS), width=12)
        self.task.current(0)
        self.task.pack(side='left')
        ttk.Label(controls, text='Model').pack(side='left', padx=10)
        self.model = ttk.Entry(controls)
        self.model.pack(side='left', fill='x', expand=True)
        ttk.Button(controls, text='Save plan & preview', command=self.preview).pack(side='right', padx=6)
        self.refresh()

    def show(self, text):
        self.thumbnail = None
        self.output.configure(state='normal')
        self.output.delete('1.0', 'end')
        self.output.insert('1.0', text)
        self.output.configure(state='disabled')

    def command(self, *args):
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                status = odis.main(['--home', str(self.home), *args])
            if status:
                raise ValueError(buf.getvalue().strip())
            return buf.getvalue().strip()
        except (ValueError, OSError, sqlite3.Error) as exc:
            messagebox.showerror('ODIS', str(exc))
            return None

    def refresh(self):
        if self.command('history') is None:
            return
        with contextlib.closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            rows = db.execute('SELECT id,substr(body,1,64) FROM notes ORDER BY id DESC')
            self.notes.delete(0, 'end')
            self.ids = []
            for key, text in rows:
                self.ids.append(key)
                self.notes.insert('end', f'  {key}   {" ".join(text.split())}')
        self.show('Select notes, choose summary or compare, then enter a model name.'
                  if self.ids else 'Import a UTF-8 .txt or .md document to begin.')

    def pick(self):
        path = filedialog.askopenfilename(filetypes=[('Text and Markdown', '*.txt *.md')])
        if path and self.command('import', path) is not None:
            self.refresh()

    def image(self):
        path = filedialog.askopenfilename(filetypes=[('PNG', '*.png')])
        if not path:
            return
        try:
            snapshot = odis.images.load(Path(path))
            photo = tk.PhotoImage(master=self.output, data=snapshot.data, format='png')
            scale = (max(snapshot.width, snapshot.height) + 319) // 320
            self.show(json.dumps(snapshot.describe(), indent=2) + '\n')
            self.thumbnail = photo.subsample(scale)
            self.output.configure(state='normal')
            self.output.image_create('end', image=self.thumbnail)
            self.output.configure(state='disabled')
        except (OSError, ValueError, tk.TclError):
            self.show('Cannot preview this PNG. Check size and format.')

    def history(self):
        data = self.command('history')
        if data is not None:
            self.show(data if data != '[]' else 'No recorded runs.')

    def preview(self):
        ids = [str(self.ids[i]) for i in self.notes.curselection()]
        model = self.model.get().strip()
        if not ids or not model:
            self.show('Select notes and enter a model name.')
            return
        self.show('Preparing plan…')
        data = self.command('plan', self.task.get(), *ids, '--model=' + model)
        if data:
            plan = json.loads(data)
            self.show(f"Plan {plan['plan']} · {plan['model']}\n\n{plan['prompt']}\n\nSHA-256\n{plan['sha256']}")
        else:
            self.show('No new plan was saved.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--home', type=Path, default=Path(os.getenv('ODIS_HOME', '~/.odis')).expanduser())
    args = parser.parse_args()
    window = tk.Tk()
    Review(window, args.home)
    window.mainloop()
