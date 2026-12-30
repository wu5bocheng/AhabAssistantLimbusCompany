# -*- mode: python ; coding: utf-8 -*-
import sys
import tempfile
from hashlib import file_digest
from pathlib import Path

import rapidocr
import yaml

IS_WINDOWS = sys.platform == "win32"
sys.modules['FixTk'] = None

block_cipher = None

# Bundle both the tested v6 recognizer and the v4 detector/recognizer fallback.
# Keep the base config readable by older RapidOCR hosts until they are migrated.
ocr_config = Path(SPECPATH) / "assets/config/default_rapidocr.yaml"
rapidocr.download_models(ocr_config)
with tempfile.TemporaryDirectory() as temp_dir:
    v6_config = yaml.safe_load(ocr_config.read_text(encoding="utf-8"))
    v6_config["Rec"].update(lang_type="en", model_type="small", ocr_version="PP-OCRv6")
    v6_path = Path(temp_dir) / "rapidocr-v6.yaml"
    v6_path.write_text(yaml.safe_dump(v6_config), encoding="utf-8")
    rapidocr.download_models(v6_path)
install_dir = Path(rapidocr.__file__).resolve().parent
model_hashes = {
    "ch_PP-OCRv4_det_mobile.onnx": "d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9",
    "ch_PP-OCRv4_rec_mobile.onnx": "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b",
    "PP-OCRv6_rec_small.onnx": "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884",
}
add_data = [(str(install_dir / "*.yaml"), "rapidocr")]
for filename, checksum in model_hashes.items():
    model = install_dir / "models" / filename
    with model.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != checksum:
            raise ValueError(f"OCR 模型校验失败，停止打包：{model}")
    add_data.append((str(model), "rapidocr/models"))

# uv 提供的 Python 可能把 Tcl/Tk 放在非标准路径，mouseinfo 运行时需要它们。
tk_binaries = []
if not IS_WINDOWS:
    import sysconfig

    lib_dir = Path(sysconfig.get_config_var("LIBDIR") or "")
    tk_binaries = [(str(path), ".") for pattern in ("libtcl*.so*", "libtk*.so*") for path in lib_dir.glob(pattern)]

    # Python < 3.14 的 py7zr 动态导入 backports.zstd；namespace 包需按目录收集。
    if sys.version_info < (3, 14):
        import importlib.util

        spec = importlib.util.find_spec("backports.zstd")
        if spec is not None and spec.submodule_search_locations:
            add_data.append((str(Path(next(iter(spec.submodule_search_locations))).resolve()), "backports/zstd"))

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=tk_binaries,
    datas=add_data,
    # 3.10.1 通过 __getattr__ 按需导入 RapidOCR。
    hiddenimports=["rapidocr.main"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Windows 下排除 tk 系列减小体积；Linux 上 mouseinfo(pyautogui 依赖)强制要求
    # tkinter，缺失会直接 sys.exit 导致打包产物静默退出，因此不能排除。
    excludes=['FixTk', 'tcl', 'tk', '_tkinter', 'tkinter', 'Tkinter'] if IS_WINDOWS else [],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AALC",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    uac_admin=IS_WINDOWS,
    icon="./assets/logo/my_icon_256X256.ico" if IS_WINDOWS else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AALC",
)
