"""다운로드 폴더 청소기 화면. 실제 정리는 cleaner.py가 한다."""
import ctypes
import queue
import sys
import threading
import tkinter as tk
from collections import defaultdict
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import cleaner

BG, CARD, INK, SOFT, LINE = "#eef2ee", "#ffffff", "#17231c", "#5b6a61", "#dfe6e0"
GREEN, GREEN_DARK, PICK = "#1b7f45", "#14653a", "#e3f1e7"
COLORS = {
    "사진": "#e08a1e", "영상": "#d1495b", "음악": "#8a5cc2", "문서": "#2f73c9", "압축파일": "#8b6b4a",
    "설치파일": "#20908f", "코드": "#4a5a9a", "기타": "#87928b", "중복": "#c2408a",
}
FONT = "맑은 고딕"


class Button(tk.Label):
    """기본 버튼은 색을 바꿀 수 없어서 라벨로 만든 버튼. 키보드(Tab, Enter)로도 눌린다."""

    def __init__(self, parent, text, command, main=False):
        self.main, self.command, self.on = main, command, True
        super().__init__(parent, text=text, font=(FONT, 11 if main else 10, "bold" if main else "normal"),
                         padx=20 if main else 14, pady=10 if main else 7, takefocus=1,
                         highlightthickness=2, highlightbackground=parent["bg"], highlightcolor=INK)
        for event in ("<ButtonRelease-1>", "<Return>", "<space>"):
            self.bind(event, lambda _: self.on and self.command())
        self.bind("<Enter>", lambda _: self.paint(True))
        self.bind("<Leave>", lambda _: self.paint())
        self.paint()

    def paint(self, hover=False):
        if not self.on:
            colors = ("#d5ddd7", "#6d7a72")
        elif self.main:
            colors = (GREEN_DARK if hover else GREEN, "white")
        else:
            colors = ("#d3ddd5" if hover else "#e0e8e1", INK)
        self.configure(bg=colors[0], fg=colors[1], cursor="hand2" if self.on else "arrow")

    def set(self, on, text=None):
        self.on = on
        if text:
            self.configure(text=text)
        self.paint()


class App(tk.Tk):
    def __init__(self, folder):
        super().__init__()
        self.folder, self.plan, self.groups, self.picked = folder, [], {}, None
        self.results, self.busy = queue.Queue(), False
        self.title("다운로드 청소기")
        self.configure(bg=BG)
        k = self.winfo_fpixels("1i") / 96
        self.px = lambda n: round(n * k)
        self.geometry(f"{self.px(780)}x{self.px(600)}")
        self.minsize(self.px(660), self.px(600))
        self.layout()
        self.after(50, self.poll)
        self.scan()

    def layout(self):
        px = self.px
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=px(24), pady=(px(20), px(12)))
        self.change = Button(top, "폴더 바꾸기", self.choose)
        self.change.pack(side="right")
        self.title_ = tk.Label(top, bg=BG, fg=INK, font=(FONT, 18, "bold"), anchor="w")
        self.title_.pack(fill="x")
        self.path = tk.Label(top, bg=BG, fg=SOFT, font=(FONT, 9), anchor="w")
        self.path.pack(fill="x")

        # 아래쪽을 먼저 붙여야 창을 줄여도 버튼이 남는다
        bottom = tk.Frame(self, bg=BG)
        bottom.pack(side="bottom", fill="x", padx=px(24), pady=(px(12), px(20)))
        self.go = Button(bottom, "정리하기", self.clean, main=True)
        self.go.pack(side="right")
        self.back = Button(bottom, "되돌리기", self.undo)
        self.back.pack(side="right", padx=px(8))
        self.note = tk.Label(bottom, bg=BG, fg=SOFT, font=(FONT, 9), anchor="w", justify="left", wraplength=px(400))
        self.note.pack(side="left", fill="x", expand=True)

        body = tk.Frame(self, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        body.pack(fill="both", expand=True, padx=px(24))
        self.rows = tk.Frame(body, bg=CARD, width=px(290))
        self.rows.pack(side="left", fill="y", padx=px(8), pady=px(8))
        self.rows.pack_propagate(False)
        tk.Frame(body, bg=LINE, width=1).pack(side="left", fill="y")
        right = tk.Frame(body, bg=CARD)
        right.pack(side="left", fill="both", expand=True, padx=(px(14), px(4)), pady=px(12))
        self.head = tk.Label(right, bg=CARD, fg=INK, font=(FONT, 11, "bold"), anchor="w")
        self.head.pack(fill="x", pady=(0, px(6)))
        bar = ttk.Scrollbar(right)
        bar.pack(side="right", fill="y")
        self.files = tk.Listbox(right, bg=CARD, fg=INK, font=(FONT, 10), bd=0, highlightthickness=0,
                                activestyle="none", selectbackground=PICK, selectforeground=INK, yscrollcommand=bar.set)
        self.files.pack(fill="both", expand=True)
        bar.configure(command=self.files.yview)

    # ---- 오래 걸리는 일은 뒤에서 돌리고 결과만 화면으로 가져온다
    def work(self, text, job, done):
        self.busy = True
        self.title_.configure(text=text)
        for b in (self.go, self.back, self.change):
            b.set(False)

        def target():
            try:
                self.results.put((done, job(), None))
            except Exception as e:  # 창 프로그램이라 콘솔이 없으니 화면에 알린다
                self.results.put((done, None, e))
        threading.Thread(target=target).start()

    def poll(self):
        try:
            done, value, error = self.results.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            self.change.set(True)
            if error:
                self.title_.configure(text="문제가 생겼어요")
                self.note.configure(text=str(error))
                self.back.set(cleaner.has_history(self.folder))
            else:
                done(value)
        self.after(50, self.poll)

    def scan(self, note=None):
        self.path.configure(text=str(self.folder))
        self.message = note or "삭제하지 않고 폴더로 나눠 담기만 해요. 언제든 되돌릴 수 있어요."
        self.work("파일을 살펴보는 중이에요", lambda: cleaner.make_plan(self.folder), self.show)

    def show(self, plan):
        self.plan, self.groups = plan, defaultdict(list)
        for item in plan:
            self.groups[item[1].parent.name].append(item)
        n = len(plan)
        self.title_.configure(text=f"정리할 파일이 {n:,}개 있어요" if n else "깨끗해요, 정리할 파일이 없어요")
        self.note.configure(text=self.message)
        self.go.set(n > 0, f"{n:,}개 정리하기" if n else "정리하기")
        self.back.set(cleaner.has_history(self.folder))
        kinds = [k for k in [*cleaner.FOLDERS, cleaner.DUP] if self.groups.get(k)]
        self.pick(kinds[0] if kinds else None)

    def pick(self, kind, focus=False):
        self.picked = kind
        for w in self.rows.winfo_children():
            w.destroy()
        kinds = [k for k in [*cleaner.FOLDERS, cleaner.DUP] if self.groups.get(k)]
        most = max((len(self.groups[k]) for k in kinds), default=1)
        for k in kinds:
            row = self.row(k, len(self.groups[k]) / most)
            if focus and k == kind:
                row.focus_set()
        self.files.delete(0, "end")
        if kind is None:
            self.head.configure(text="")
            return
        self.head.configure(text="내용이 똑같은 파일이에요" if kind == cleaner.DUP else f"{kind} 폴더로 갈 파일")
        for src, _, size, original in self.groups[kind]:
            self.files.insert("end", src.name + (f"   (원본: {original.name})" if original else f"   {cleaner.human(size)}"))

    def row(self, kind, share):
        px, items, bg = self.px, self.groups[kind], PICK if kind == self.picked else CARD
        c = tk.Canvas(self.rows, height=px(44), bg=bg, highlightthickness=1, highlightbackground=bg,
                      highlightcolor=INK, cursor="hand2", takefocus=1)
        c.pack(fill="x")

        def draw(e):
            c.delete("all")
            w = e.width
            c.create_text(px(12), px(16), text=kind, anchor="w", fill=INK, font=(FONT, 11, "bold"))
            c.create_text(w - px(12), px(16), anchor="e", fill=SOFT, font=(FONT, 9),
                          text=f"{len(items):,}개, {cleaner.human(sum(i[2] for i in items))}")
            c.create_rectangle(px(12), px(33), w - px(12), px(37), fill=LINE, width=0)
            c.create_rectangle(px(12), px(33), px(12) + max(px(4), (w - px(24)) * share), px(37), fill=COLORS[kind], width=0)
        c.bind("<Configure>", draw)
        c.bind("<Button-1>", lambda _: self.busy or self.pick(kind))
        for key in ("<Return>", "<space>"):
            c.bind(key, lambda _: self.busy or self.pick(kind, True))
        return c

    def choose(self):
        chosen = filedialog.askdirectory(parent=self, initialdir=self.folder, title="정리할 폴더 고르기")
        if not chosen:
            return
        folder = Path(chosen).resolve()
        if problem := cleaner.folder_problem(folder):
            messagebox.showwarning("이 폴더는 안 돼요", problem, parent=self)
            return
        self.folder = folder
        self.scan()

    def finish(self, text, failed):
        if failed:
            text += f" {len(failed)}개는 못 옮겨서 그대로 뒀어요."
            lines = [f"{name}\n  {why}" for name, why in failed[:10]]
            if len(failed) > 10:
                lines.append(f"... 외 {len(failed) - 10}개")
            messagebox.showinfo("그대로 둔 파일", "\n".join(lines), parent=self)
        self.scan(text)

    def clean(self):
        plan = self.plan
        self.work("정리하는 중이에요", lambda: cleaner.run(self.folder, plan),
                  lambda r: self.finish(f"{r[0]:,}개를 정리했어요.", r[1]))

    def undo(self):
        self.work("되돌리는 중이에요", lambda: cleaner.undo(self.folder) or (0, []),
                  lambda r: self.finish(f"{r[0]:,}개를 원래 자리로 돌려놨어요.", r[1]))


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # 글자가 흐려지지 않게
    except (AttributeError, OSError):
        pass
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else cleaner.downloads_folder()).resolve()
    if problem := cleaner.folder_problem(folder):
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("다운로드 청소기", problem)
        return
    App(folder).mainloop()


if __name__ == "__main__":
    main()
