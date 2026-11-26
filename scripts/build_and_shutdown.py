import os
import sys
import time
import subprocess
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
LOG_FILE = ROOT_DIR / "scripts" / "build_and_shutdown.log"
ISCC_PATH = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe"
SETUP_EXE = ROOT_DIR / "setup_output" / "ClipCraft_Studio_Setup_v1.0.exe"

def log(msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

def is_ffmpeg_running():
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq ffmpeg.exe", "/NH"],
            stderr=subprocess.DEVNULL,
            text=True
        )
        return "ffmpeg.exe" in out.lower()
    except Exception:
        return False

def build_installer():
    log("==================================================")
    log("🚀 Starting ClipCraft Studio Installer Build...")
    log("==================================================")

    # 1. Setup MPV if needed
    log("Step 1/3: Checking MPV binaries...")
    try:
        subprocess.run(
            ["py", "-3.12", "scripts/setup_mpv.py"],
            cwd=str(ROOT_DIR),
            check=True
        )
    except Exception as e:
        log(f"Warning on setup_mpv: {e}")

    # 2. PyInstaller Build
    log("Step 2/3: Compiling application with PyInstaller (ClipCraftStudio.spec)...")
    t0 = time.time()
    try:
        p_res = subprocess.run(
            ["py", "-3.12", "-m", "PyInstaller", "--noconfirm", "ClipCraftStudio.spec"],
            cwd=str(ROOT_DIR),
            check=True
        )
        log(f"✅ PyInstaller compiled successfully in {int(time.time() - t0)}s.")
    except Exception as exc:
        log(f"❌ PyInstaller build failed: {exc}")
        return False

    # 3. Inno Setup Compiler
    log("Step 3/3: Packaging with Inno Setup Compiler...")
    if not ISCC_PATH.exists():
        log(f"❌ ISCC.exe not found at {ISCC_PATH}")
        return False

    t1 = time.time()
    try:
        i_res = subprocess.run(
            [str(ISCC_PATH), "installer_setup.iss"],
            cwd=str(ROOT_DIR),
            check=True
        )
        log(f"✅ Inno Setup compiled installer in {int(time.time() - t1)}s.")
    except Exception as exc:
        log(f"❌ Inno Setup build failed: {exc}")
        return False

    if SETUP_EXE.exists():
        sz_mb = SETUP_EXE.stat().st_size / (1024 * 1024)
        log(f"🎉 FINAL INSTALLER CREATED: {SETUP_EXE.name} ({sz_mb:.2f} MB)")
        return True
    else:
        log("❌ Installer file was not found in setup_output.")
        return False

def wait_for_render_to_finish():
    log("==================================================")
    log("⏳ Monitoring active video render queue...")
    log("==================================================")
    last_seen_ffmpeg = time.time() if is_ffmpeg_running() else None

    while True:
        running = is_ffmpeg_running()
        now = time.time()

        if running:
            last_seen_ffmpeg = now
            time.sleep(6)
        else:
            if last_seen_ffmpeg is not None:
                idle = now - last_seen_ffmpeg
                log(f"ffmpeg not detected for {int(idle)}s (waiting 40s to verify all batch clips complete)...")
                if idle >= 40:
                    log("✅ All video rendering and export tasks have finished completely!")
                    return True
            else:
                log("No active ffmpeg detected. Waiting 15s to confirm...")
                time.sleep(15)
                if not is_ffmpeg_running():
                    log("✅ Video render confirmed complete.")
                    return True
            time.sleep(5)

def main():
    log("=== Master Build & Auto-Shutdown Sequence Initialized ===")
    
    # Run Build
    build_success = build_installer()
    if not build_success:
        log("⚠️ Build encountered errors. Aborting auto-shutdown to prevent turning off with failed build.")
        return

    # Wait for render queue to finish
    wait_for_render_to_finish()

    # Both are finished! Initiate shutdown
    log("==================================================")
    log("🔌 Both Build and Render Completed Successfully!")
    log("🔌 Initiating Windows Shutdown in 60 seconds...")
    log("==================================================")
    try:
        subprocess.run([
            "shutdown", "/s", "/t", "60",
            "/c", "ClipCraft Studio: تم بناء برنامج التسطيب بنجاح واكتملت الرندرة بالكامل. سيتم إيقاف تشغيل الكمبيوتر خلال 60 ثانية. لإلغاء الإيقاف افتح Run واكتب shutdown /a"
        ])
        log("Shutdown command issued successfully.")
    except Exception as e:
        log(f"Error issuing shutdown: {e}")

if __name__ == "__main__":
    main()
