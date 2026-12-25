"""Local file selection. This process has no access to any model or editor API."""

import json
import tkinter as tk
from tkinter import filedialog

if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
        selected = filedialog.askopenfilename(
            parent=root,
            title="选择嘉立创专业版工程 · 在本机打开独立副本",
            filetypes=[("嘉立创专业版工程", "*.eprj3")],
        )
        print(json.dumps(selected or ""))
    finally:
        root.destroy()
