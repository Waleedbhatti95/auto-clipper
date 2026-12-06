# PyInstaller spec for Clipper.exe  (build with:  pyinstaller packaging/clipper.spec)
import os

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

datas = [(os.path.join(ROOT, "web"), "web")]
datas += collect_data_files("faster_whisper")          # Silero VAD model
datas += collect_data_files("onnxruntime")
binaries = collect_dynamic_libs("ctranslate2") + collect_dynamic_libs("onnxruntime")
hiddenimports = (
    collect_submodules("uvicorn")
    + collect_submodules("src")
    + ["multipart", "python_multipart"]
)

a = Analysis(
    [os.path.join(ROOT, "server.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=[
        "torch", "torchvision", "torchaudio", "whisper", "whisperx", "librosa", "cv2",
        "streamlit", "matplotlib", "pandas", "scipy", "tkinter", "IPython", "pytest",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Clipper",
    icon=os.path.join(SPECPATH, "clipper.ico"),
    console=True,          # the console window shows the URL and closing it quits the app
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Clipper", upx=False)
