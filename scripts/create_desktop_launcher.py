import os
from pathlib import Path

desktop = Path(os.environ["USERPROFILE"]) / "Desktop"
bat_path = desktop / "بناء_نسخة_التسطيب_ClipCraft.bat"
content = """@echo off
chcp 65001 >nul
call "E:\\Songs\\بناء_نسخة_التسطيب_Setup.bat"
"""
with open(bat_path, "w", encoding="utf-8") as f:
    f.write(content)
print(f"Created: {bat_path}")
