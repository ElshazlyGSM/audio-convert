# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('app_icon.ico', '.'), ('app_icon.png', '.'), ('fonts', 'fonts')]
binaries = [('E:\\Songs\\tools\\ffmpeg-essentials\\ffmpeg-8.1.2-essentials_build\\bin\\ffmpeg.exe', '.'), ('E:\\Songs\\tools\\ffmpeg-essentials\\ffmpeg-8.1.2-essentials_build\\bin\\ffprobe.exe', '.')]
hiddenimports = []
binaries += [('tools/mpv/libmpv-2.dll', '.')]
tmp_ret = collect_all('yt_dlp')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('faster_whisper')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('ctranslate2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('tokenizers')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('huggingface_hub')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
try:
    tmp_ret = collect_all('av')
    datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
except Exception:
    pass

tmp_ret = collect_all('cryptography')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('numpy')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('PIL')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

hiddenimports += [
    'video_studio',
    'video_studio.aspect_ratios',
    'video_studio.branding',
    'video_studio.subtitle_style',
    'video_studio.filter_compositor',
    'video_studio.color_grading',
    'video_studio.arabic_support',
    'video_studio.silence_remover',
    'video_studio.icons_library',
    'video_studio.timeline_engine',
    'video_studio.session_manager',
    'video_studio.license_manager',
    'video_studio.update_manager',
    'video_studio.transitions',
    'video_studio.tooltip',
    'ui_dialogs',
    'ui_dialogs.subtitle_style_dialog',
    'ui_dialogs.video_branding_dialog',
    'ui_dialogs.caption_studio_dialog',
    'ui_dialogs.video_color_dialog',
    'ui_dialogs.video_transition_dialog',
    'ui_dialogs.color_theater_dialog',
    'ui_dialogs.icon_picker_dialog',
    'ui_dialogs.nle_timeline_widget',
    'ui_dialogs.shortcuts_guide_dialog',
    'ui_dialogs.video_theater_dialog',
    'ui_modules',
    'ui_modules.master_export',
    'ui_modules.studio_canvas',
    'ui_modules.studio_inspector',
    'ui_modules.playback_sync',
    'ui_modules.audio_mastering',
    'ui_modules.silence_workflow',
    'ui_modules.subtitles_manager',
    'numpy',
    'numpy._core',
    'numpy._core._multiarray_umath',
    'numpy._core._multiarray_tests',
    'numpy.linalg',
    'numpy.fft',
    'PIL',
    'PIL.Image',
    'PIL.ImageDraw',
    'PIL.ImageFont',
]



a = Analysis(
    ['gui.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ClipCraftStudio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='app_icon.ico',
    version='file_version_info.txt',
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='ClipCraftStudio',
)
