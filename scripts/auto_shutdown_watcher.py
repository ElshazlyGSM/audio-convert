import time
import subprocess
import os
import sys
from datetime import datetime

LOG_FILE = os.path.join(os.path.dirname(__file__), "shutdown_watcher.log")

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

def main():
    log("=== Shutdown Watcher Started ===")
    log("Monitoring active video export. When all clips finish, system shutdown will be initiated in 60s.")
    
    last_seen_ffmpeg = time.time() if is_ffmpeg_running() else None
    
    while True:
        running = is_ffmpeg_running()
        now = time.time()
        
        if running:
            last_seen_ffmpeg = now
            time.sleep(5)
        else:
            if last_seen_ffmpeg is not None:
                idle_seconds = now - last_seen_ffmpeg
                log(f"ffmpeg not detected for {int(idle_seconds)}s (waiting 40s to verify batch queue completion)...")
                if idle_seconds >= 40:
                    log("Export completely finished! Initiating Windows shutdown in 60s...")
                    try:
                        subprocess.run([
                            "shutdown", "/s", "/t", "60",
                            "/c", "ClipCraft Studio: تم اكتمال رندرة وتصدير الفيديوهات بنجاح. سيتم إيقاف تشغيل الكمبيوتر خلال 60 ثانية. لإلغاء الإيقاف افتح Run واكتب shutdown /a"
                        ])
                        log("Shutdown command issued successfully.")
                    except Exception as e:
                        log(f"Error triggering shutdown: {e}")
                    break
            else:
                log("Waiting for ffmpeg process...")
            time.sleep(4)

if __name__ == "__main__":
    main()
