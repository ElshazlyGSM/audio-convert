"""Install the pinned 64-bit Windows preview runtime into this project.

Build linked by https://mpv.io/installation/; archive SHA256 is verified before
extraction. No system installation, PATH changes, or elevated rights required.
"""
import hashlib
from pathlib import Path
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
URL = "https://github.com/shinchiro/mpv-winbuild-cmake/releases/download/20261111/mpv-dev-x86_64-20261111-git-bcde6b93cc.7z"
SHA256 = "273c079b11ea5575822f972756f4c9a71149a5c10130353abeb8586738938452"


def main():
    dest = ROOT / "tools" / "mpv"
    dest.mkdir(parents=True, exist_ok=True)
    archive = dest / "runtime.7z"
    if not archive.exists():
        request = urllib.request.Request(URL, headers={"User-Agent": "ClipCraft-runtime-setup"})
        with urllib.request.urlopen(request, timeout=120) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise RuntimeError("Runtime checksum mismatch")
        archive.write_bytes(data)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise RuntimeError("Runtime checksum mismatch; remove tools/mpv/runtime.7z and retry")
    if not (dest / "libmpv-2.dll").exists():
        subprocess.run(["tar", "-xf", str(archive), "-C", str(dest)], check=True)
    print(f"Preview runtime ready: {dest / 'libmpv-2.dll'}")


if __name__ == "__main__":
    main()
