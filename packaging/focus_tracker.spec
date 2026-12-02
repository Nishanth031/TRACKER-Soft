# PyInstaller spec for the Windows/Linux onedir build. Run through scripts/build_exe.py.
from pathlib import Path

ROOT = Path(SPECPATH).parent

EXCLUDES = [
    "tkinter",
    "unittest",
    "pydoc",
    "test",
    "PySide6.QtNetwork",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.Qt3DCore",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtPdf",
    "PySide6.QtSql",
    "PySide6.QtSvg",
    "PySide6.QtOpenGL",
    "PySide6.QtDBus",
    "PySide6.QtTest",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtPrintSupport",
    "PySide6.QtXml",
    "PySide6.QtConcurrent",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtWebSockets",
    "PySide6.QtWebChannel",
    "mediapipe",
    "torch",
    "torchvision",
    "tensorflow",
    "ultralytics",
    "cv2.gapi",
    # Not on the runtime allowlist; PyInstaller found them through optional imports
    # in the dev environment (final review, M9).
    "yaml",
    "_yaml",
    "charset_normalizer",
    "requests",
    "urllib3",
    "idna",
    "certifi",
    # TLS is never needed at runtime; asyncio is what pulled it in.
    "ssl",
    "_ssl",
    "asyncio",
]

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT / "src")],
    datas=[
        (str(ROOT / "src" / "focus_tracker" / "core" / "defaults.toml"), "focus_tracker/core"),
        (str(ROOT / "models" / "manifest.toml"), "models"),
        (str(ROOT / "models" / "face_landmarks.onnx"), "models"),
        (str(ROOT / "models" / "yolox_nano.onnx"), "models"),
        (str(ROOT / "models" / "yunet_2023mar.onnx"), "models"),
    ],
    hiddenimports=[],
    excludes=EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FocusTracker",
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="FocusTracker", upx=False)
