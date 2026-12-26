"""Графический интерфейс торрент-клиента. Запуск: двойной щелчок по start.pyw"""
import argparse
import asyncio
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import client
import create
import torrent
import tracker
from storage import Storage


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.messages = queue.Queue()   # из фонового потока в окно
        self.thread = None
        self.loop = self.task = self.storage = None
        self.total = 0
        self.stopping = threading.Event()

        root.title("Торрент-клиент")
        root.minsize(620, 420)
        frame = ttk.Frame(root, padding=10)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)

        self.torrent_path = tk.StringVar()
        self.folder = tk.StringVar(value=str(Path(__file__).parent / "downloads"))
        self.port = tk.StringVar(value=str(tracker.PORT))
        self.peer = tk.StringVar()
        self.seed = tk.BooleanVar(value=True)

        rows = [("Торрент-файл", self.torrent_path, self.choose_torrent),
                ("Папка", self.folder, self.choose_folder),
                ("Порт", self.port, None),
                ("Пир IP:порт (без трекера)", self.peer, None)]
        for row, (title, variable, command) in enumerate(rows):
            ttk.Label(frame, text=title).grid(row=row, column=0, sticky="w", pady=3)
            ttk.Entry(frame, textvariable=variable).grid(
                row=row, column=1, sticky="ew", padx=6)
            if command:
                ttk.Button(frame, text="Выбрать…", command=command).grid(row=row, column=2)

        ttk.Checkbutton(frame, text="Раздавать после загрузки",
                        variable=self.seed).grid(row=4, column=1, sticky="w", padx=6)

        buttons = ttk.Frame(frame)
        buttons.grid(row=5, column=0, columnspan=3, sticky="w", pady=8)
        self.start_button = ttk.Button(buttons, text="Старт", command=self.start)
        self.stop_button = ttk.Button(buttons, text="Стоп", command=self.stop,
                                      state="disabled")
        self.create_button = ttk.Button(buttons, text="Создать торрент…",
                                        command=self.create_torrent)
        for button in (self.start_button, self.stop_button, self.create_button):
            button.pack(side="left", padx=(0, 6))

        self.progress = ttk.Progressbar(frame, maximum=100)
        self.progress.grid(row=6, column=0, columnspan=3, sticky="ew")
        self.status = ttk.Label(frame, text="Выберите торрент-файл")
        self.status.grid(row=7, column=0, columnspan=3, sticky="w", pady=3)

        self.output = ScrolledText(frame, height=12, state="disabled")
        self.output.grid(row=8, column=0, columnspan=3, sticky="nsew")
        frame.rowconfigure(8, weight=1)

        root.protocol("WM_DELETE_WINDOW", self.close)
        self.poll()

    def choose_torrent(self):
        path = filedialog.askopenfilename(
            filetypes=[("Торрент", "*.torrent"), ("Все файлы", "*.*")])
        if path:
            self.torrent_path.set(path)

    def choose_folder(self):
        path = filedialog.askdirectory()
        if path:
            self.folder.set(path)

    def log(self, text):                # можно вызывать из любого потока
        self.messages.put(str(text))

    def create_torrent(self):
        source = filedialog.askopenfilename(title="Какой файл раздавать?")
        if not source:
            return
        try:
            result = create.create(source, folder=str(Path(source).parent))
        except (OSError, ValueError) as error:
            messagebox.showerror("Ошибка", str(error))
            return
        self.torrent_path.set(str(result))
        self.folder.set(str(Path(source).parent))
        self.peer.set(f"127.0.0.1:{self.port.get()}")
        self.seed.set(True)
        self.log(f"Создан {result}. Нажмите «Старт», чтобы раздавать")

    def start(self):
        try:
            if not self.torrent_path.get():
                raise ValueError("не выбран торрент-файл")
            port = int(self.port.get())
            if not 0 < port < 65536:
                raise ValueError("порт должен быть от 1 до 65535")
            manual = self.peer.get().strip()
            args = argparse.Namespace(
                torrent=self.torrent_path.get(), folder=self.folder.get(), port=port,
                seed=self.seed.get(),
                peer=[client.address(manual)] if manual else None)
        except (ValueError, argparse.ArgumentTypeError) as error:
            messagebox.showerror("Ошибка", str(error))
            return
        self.storage = None
        self.stopping.clear()
        self.progress["value"] = 0
        self.set_running(True)
        self.status["text"] = "Проверяю файлы на диске…"
        self.thread = threading.Thread(target=self.work, args=(args,), daemon=True)
        self.thread.start()

    def work(self, args):               # выполняется в фоновом потоке
        try:
            tracker.PORT = args.port
            meta = torrent.load(args.torrent)
            storage = Storage(meta, args.folder)
            self.total = len(meta.piece_hashes)
            self.storage = storage
            asyncio.run(self.session(args, meta, storage))
        except asyncio.CancelledError:
            self.log("Остановлено")
        except Exception as error:      # любую ошибку показываем в окне
            self.log(f"Ошибка: {error}")

    async def session(self, args, meta, storage):
        self.loop, self.task = asyncio.get_running_loop(), asyncio.current_task()
        if self.stopping.is_set():      # «Стоп» нажали, пока проверялись файлы
            raise asyncio.CancelledError
        await client.session(args, meta, storage, tracker.make_peer_id(), self.log)

    def stop(self):
        self.stopping.set()
        self.status["text"] = "Останавливаю…"
        if self.loop and not self.loop.is_closed():
            try:
                self.loop.call_soon_threadsafe(self.task.cancel)
            except RuntimeError:        # поток успел завершиться сам
                pass

    def set_running(self, running: bool):
        self.start_button["state"] = "disabled" if running else "normal"
        self.create_button["state"] = "disabled" if running else "normal"
        self.stop_button["state"] = "normal" if running else "disabled"

    def poll(self):
        """Пять раз в секунду переносим сообщения и прогресс в окно."""
        while not self.messages.empty():
            self.output["state"] = "normal"
            self.output.insert("end", self.messages.get() + "\n")
            self.output.see("end")
            self.output["state"] = "disabled"
        if self.storage and self.total:
            done = len(self.storage.have)
            self.progress["value"] = 100 * done / self.total
            self.status["text"] = f"Частей: {done}/{self.total}"
        if self.thread and not self.thread.is_alive():
            self.thread = self.loop = self.task = None
            self.set_running(False)
        self.root.after(200, self.poll)

    def close(self):
        self.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
