# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.hooks import collect_submodules

datas = [('config\\\\config.example.yaml', 'config')]
hiddenimports = ['fitz', 'onnxruntime', 'xlrd', 'win32com', 'win32com.client', 'pythoncom', 'pywintypes', 'win32crypt', 'PIL', 'PIL.Image', 'PIL.ImageGrab']
datas += collect_data_files('playwright')
datas += collect_data_files('rapidocr_onnxruntime')
datas += collect_data_files('pypinyin')
hiddenimports += collect_submodules('playwright')
hiddenimports += collect_submodules('rapidocr_onnxruntime')
hiddenimports += collect_submodules('pypinyin')


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['torch', 'matplotlib', 'pandas', 'numba', 'tkinter', 'jedi', 'IPython', 'scipy', 'PyQt5', 'PyQt6'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='TBTool_V3.01-000',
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
    icon=['icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='TBTool_V3.01-000',
)
