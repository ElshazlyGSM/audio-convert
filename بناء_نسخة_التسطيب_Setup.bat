@echo off
chcp 65001 >nul
title بناء النسخة النهائية - ClipCraft Studio Setup Installer
cd /d "%~dp0"
color 0b

echo ================================================================
echo       ClipCraft Studio - أداة بناء برنامج التسطيب النهائي
echo ================================================================
echo.

echo [1/3] فحص وتجهيز مكتبات المشغل (MPV)...
py -3.12 scripts\setup_mpv.py
if errorlevel 1 (
    color 0c
    echo [خطأ] فشل في تجهيز مكتبات MPV!
    pause
    exit /b 1
)

echo.
echo [2/3] تجميع التطبيق عبر PyInstaller...
py -3.12 -m PyInstaller --noconfirm ClipCraftStudio.spec
if errorlevel 1 (
    color 0c
    echo [خطأ] فشل تجميع PyInstaller! راجع السجل أعلاه.
    pause
    exit /b 1
)

echo.
echo [3/3] إنشاء ملف التسطيب النهائي (Inno Setup)...
set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"

if not exist "%ISCC%" (
    color 0c
    echo [خطأ] لم يتم العثور على Inno Setup 6 في المسار الافتراضي!
    pause
    exit /b 1
)

"%ISCC%" installer_setup.iss
if errorlevel 1 (
    color 0c
    echo [خطأ] فشل في إنشاء ملف التسطيب النهائي!
    pause
    exit /b 1
)

color 0a
echo.
echo ================================================================
echo   🎉 تم بناء برنامج التسطيب النهائي بنجاح!
echo   📁 المسار: setup_output\ClipCraft_Studio_Setup_v1.0.exe
echo ================================================================
echo.

explorer.exe setup_output
pause
