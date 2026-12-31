# PyInstaller spec of both apps: the React pages and a small launcher. No model files, no AI libraries.
#   pyinstaller desktop/app.spec -- balsuraksha|karyoai
import sys
from pathlib import Path

REPO = Path(SPECPATH).parent
which = sys.argv[-1]
SERVICE = {"balsuraksha": "malnutrition", "karyoai": "karyotype"}[which]
NAME = {"balsuraksha": "Balsuraksha", "karyoai": "KaryoAI"}[which]
service = REPO / SERVICE
logo = service / "ui" / "public" / "tanuh_logo.png"
datas = [(str(service / "ui" / "dist"), f"{SERVICE}/ui/dist")]
hidden = ["certifi"]
excludes = ["tkinter", "numpy", "PIL", "torch", "IPython", "pytest", "PyQt5", "PyQt6"]
if sys.platform == "linux":
    hidden += ["qtpy", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineCore", "PySide6.QtWebChannel", "webview.platforms.qt"]

icon = None
if sys.platform in ("win32", "darwin"):
    from PIL import Image
    image = Image.open(logo).convert("RGBA")
    side = max(image.size)
    square = Image.new("RGBA", (side, side), (255, 255, 255, 0))
    square.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
    icon = Path(workpath) / ("app.ico" if sys.platform == "win32" else "app.icns")
    icon.parent.mkdir(parents=True, exist_ok=True)
    square.resize((256, 256)).save(icon)
    icon = str(icon)

a = Analysis([str(REPO / "desktop" / f"{which}.py")], pathex=[str(REPO)], datas=datas, hiddenimports=hidden,
             excludes=excludes, noarchive=False)
if sys.platform == "linux":
    # The window needs Qt's browser component, not the QML modules (3D, charts, multimedia) the hook adds with it.
    import re
    keep = re.compile(r"libQt6(Core|Gui|Widgets|Network|DBus|PrintSupport|OpenGL|OpenGLWidgets|Qml|QmlMeta|QmlModels|QmlWorkerScript|"
                      r"Quick|QuickWidgets|Positioning|WebChannel|WebEngineCore|WebEngineWidgets|XcbQpa|WaylandClient|"
                      r"WlShellIntegration|WaylandEglClientHwIntegration|EglFSDeviceIntegration|EglFsKmsSupport|Svg)\.so")
    def wanted(entry):
        path = entry[0].replace("\\", "/")
        return "/Qt/qml/" not in path and ("libQt6" not in path or bool(keep.search(path)))
    a.binaries = [e for e in a.binaries if wanted(e)]
    a.datas = [e for e in a.datas if wanted(e)]
    # PyInstaller leaves out the libraries that belong to the graphics driver. Minimal systems lack some of them: pack
    # spares that launcher.py uses only for what the system does not have.
    import subprocess
    system = {l.split(" ")[0].strip(): l.split("=> ")[1].strip()
              for l in subprocess.check_output(["ldconfig", "-p"], text=True).splitlines() if "x86-64" in l and "=> " in l}
    for lib in ("libGLdispatch.so.0", "libGLX.so.0", "libEGL.so.1", "libGL.so.1", "libdrm.so.2", "libxcb.so.1",
                "libxcb-dri3.so.0", "libwayland-client.so.0", "libwayland-cursor.so.0", "libwayland-server.so.0"):
        a.datas.append((f"spare_libs/{lib}/{lib}", str(Path(system[lib]).resolve()), "DATA"))
if any(Path(e[0]).suffix in (".pt", ".pth", ".onnx", ".safetensors") for e in a.datas + a.binaries):
    raise SystemExit("a model file would be packed: models stay on the server")
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=NAME, console=sys.platform == "linux", upx=False, icon=icon)
folder = COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)
if sys.platform == "darwin":
    app = BUNDLE(folder, name=f"{NAME}.app", icon=icon, bundle_identifier=f"org.tanuh.dpi.{which}", version="1.0.0",
                 info_plist={"NSHighResolutionCapable": True, "LSMinimumSystemVersion": "14.0"})
