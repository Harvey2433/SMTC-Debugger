import asyncio
import threading
import queue
import io
import tkinter as tk
from tkinter import font
from PIL import Image, ImageTk
from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager, \
    GlobalSystemMediaTransportControlsSessionPlaybackStatus
from winrt.windows.storage.streams import DataReader


# --- 后台数据抓取 (SMTCDebugger) 保持逻辑稳定 ---
class SMTCDebugger:
    def __init__(self, data_queue):
        self.manager = None
        self.loop = None
        self.data_queue = data_queue
        self.sessions = {}

    async def start(self):
        self.loop = asyncio.get_running_loop()
        self.manager = await GlobalSystemMediaTransportControlsSessionManager.request_async()
        if not self.manager: return
        self.manager.add_sessions_changed(lambda m, a: self._refresh_sessions())
        self._refresh_sessions()
        await asyncio.Event().wait()

    def _refresh_sessions(self):
        try:
            s_list = self.manager.get_sessions()
            self.sessions.clear()
            for s in s_list:
                aid = s.source_app_user_model_id
                self.sessions[aid] = s
                s.add_media_properties_changed(lambda s, a: self.on_change(s))
                s.add_playback_info_changed(lambda s, a: self.on_change(s))
            asyncio.run_coroutine_threadsafe(self.fetch(), self.loop)
        except:
            pass

    def on_change(self, s):
        asyncio.run_coroutine_threadsafe(self.fetch(), self.loop)

    async def fetch(self):
        all_data = {}
        for aid, s in self.sessions.items():
            try:
                p = await s.try_get_media_properties_async()
                pb = s.get_playback_info()
                thumb = None
                if p.thumbnail:
                    try:
                        stream = await p.thumbnail.open_read_async()
                        reader = DataReader(stream)
                        await reader.load_async(stream.size)
                        buf = bytearray(stream.size)
                        reader.read_bytes(buf)
                        thumb = bytes(buf)
                    except:
                        thumb = None

                all_data[aid] = {
                    "app": aid.split('!')[0].split('.')[0].upper()[:10],
                    "title": p.title or "Unknown Title",
                    "artist": p.artist or "Unknown Artist",
                    "status": pb.playback_status if pb else 0,
                    "thumb": thumb,
                    "ref": s
                }
            except:
                continue
        self.data_queue.put(all_data)


class SMTCUI:
    def __init__(self, root):
        self.root = root
        self.root.title("SMTC Dashboard Pro")
        self.root.geometry("1000x650")
        self.root.configure(bg="#0A0A0A")  # 更纯粹的黑色
        self.data_queue = queue.Queue()
        self.cards = {}

        # 字体
        self.f_btn = font.Font(family="Segoe MDL2 Assets", size=11)
        self.f_main = font.Font(family="Microsoft YaHei UI", size=10, weight="bold")
        self.f_sub = font.Font(family="Microsoft YaHei UI", size=9)

        # 布局
        self.canvas = tk.Canvas(root, bg="#0A0A0A", highlightthickness=0)
        self.scrollbar = tk.Scrollbar(root, orient="vertical", command=self.canvas.yview)
        self.scroll_frame = tk.Frame(self.canvas, bg="#0A0A0A")

        self.canvas.create_window((0, 0), window=self.scroll_frame, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        threading.Thread(target=self.run_bg, daemon=True).start()
        self.root.after(100, self.update_ui)

    def run_bg(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.debugger = SMTCDebugger(self.data_queue)
        loop.run_until_complete(self.debugger.start())

    def send(self, s, cmd):
        funcs = {"p": s.try_toggle_play_pause_async, "n": s.try_skip_next_async, "b": s.try_skip_previous_async}
        asyncio.run_coroutine_threadsafe(funcs[cmd](), self.debugger.loop)

    def update_ui(self):
        try:
            while True:
                data = self.data_queue.get_nowait()
                self.render(data)
        except queue.Empty:
            pass
        self.root.after(200, self.update_ui)

    def render(self, data):
        current_ids = set(data.keys())
        for aid in list(self.cards.keys()):
            if aid not in current_ids:
                self.cards[aid]['f'].destroy()
                del self.cards[aid]

        # 宽度自适应 (每张磁贴固定 320 宽)
        cols = max(1, self.root.winfo_width() // 330)

        for i, (aid, info) in enumerate(data.items()):
            if aid not in self.cards:
                # --- 卡片主框架 ---
                f = tk.Frame(self.scroll_frame, bg="#1A1A1A", width=310, height=85, padx=5, pady=5)
                f.pack_propagate(False)  # 绝对禁止收缩！

                # --- 左侧：封面图 (固定位置) ---
                img_f = tk.Frame(f, bg="#252525", width=65, height=65)
                img_f.pack_propagate(False)
                img_f.pack(side="left", padx=5, pady=5)
                img_l = tk.Label(img_f, bg="#252525", fg="#444", text="🎵", font=("Arial", 18))
                img_l.pack(expand=True, fill="both")

                # --- 右侧：文字与控制区 ---
                right = tk.Frame(f, bg="#1A1A1A")
                right.pack(side="left", fill="both", expand=True, padx=(5, 0))

                # 第一行：APP + 按钮
                top = tk.Frame(right, bg="#1A1A1A")
                top.pack(fill="x")
                app_l = tk.Label(top, text=info['app'], fg="#1DB954", bg="#1A1A1A", font=("Consolas", 8, "bold"))
                app_l.pack(side="left")

                # 按钮组
                btn_cfg = {"bg": "#1A1A1A", "fg": "#AAA", "bd": 0, "font": self.f_btn, "activebackground": "#333"}
                tk.Button(top, text="", **btn_cfg, command=lambda s=info['ref']: self.send(s, "n")).pack(side="right")
                pp_btn = tk.Button(top, text="", **btn_cfg, command=lambda s=info['ref']: self.send(s, "p"))
                pp_btn.pack(side="right", padx=5)
                tk.Button(top, text="", **btn_cfg, command=lambda s=info['ref']: self.send(s, "b")).pack(side="right")

                # 文字行 (强制靠左)
                t_l = tk.Label(right, fg="#FFFFFF", bg="#1A1A1A", font=self.f_main, anchor="w")
                t_l.pack(fill="x", pady=(2, 0))
                a_l = tk.Label(right, fg="#999999", bg="#1A1A1A", font=self.f_sub, anchor="w")
                a_l.pack(fill="x")

                self.cards[aid] = {"f": f, "img": img_l, "t": t_l, "a": a_l, "pp": pp_btn, "tk": None}

            # 刷新位置
            c = self.cards[aid]
            c['f'].grid(row=i // cols, column=i % cols, padx=8, pady=8)

            # 更新内容
            c['t'].config(text=info['title'][:16] + ".." if len(info['title']) > 17 else info['title'])
            c['a'].config(text=info['artist'][:18] + ".." if len(info['artist']) > 19 else info['artist'])
            is_p = info['status'] == GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING
            c['pp'].config(text="" if is_p else "", fg="#1DB954" if is_p else "#AAA")

            # 封面刷新
            if info['thumb']:
                try:
                    raw = Image.open(io.BytesIO(info['thumb'])).convert("RGB").resize((65, 65))
                    tk_i = ImageTk.PhotoImage(raw)
                    c['img'].config(image=tk_i, text="")
                    c['tk'] = tk_i
                except:
                    pass
            else:
                c['img'].config(image="", text="🎵")

        # 强制通知 Tkinter 重新计算布局
        self.scroll_frame.update_idletasks()
        self.canvas.config(scrollregion=self.canvas.bbox("all"))


if __name__ == "__main__":
    root = tk.Tk()
    app = SMTCUI(root)
    root.mainloop()