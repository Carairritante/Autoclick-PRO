"""
build.py — Gera o instalador do AutoClick Pro. Só funciona no Windows.

Uso:   pip install -r requirements-build.txt
       python build.py
Saída: dist/AutoClickPro/            o programa, que já roda sem Python
       dist/AutoClickPro-Setup.exe   o instalador
       dist/AutoClickPro-Leitura.zip a leitura de tela, baixada só por quem quiser (core/screen_reader.py)

Precisa do Inno Setup 6 (jrsoftware.org) e do 7-Zip (7-zip.org).
O GitHub faz tudo isto sozinho: .github/workflows/instalador.yml
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

from core.downloads import RELEASES
from core.screen_reader import PACKAGE
from core.version import VERSION

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, "dist")
APP = os.path.join(DIST, "AutoClickPro")

# (endereço, SHA-256): o build para se o arquivo baixado não for exatamente este
TESSERACT = ("https://github.com/UB-Mannheim/tesseract/releases/download/v5.4.0.20240606/"
             "tesseract-ocr-w64-setup-5.4.0.20240606.exe",
             "c885fff6998e0608ba4bb8ab51436e1c6775c2bafc2559a19b423e18678b60c9")
PORTUGUESE = ("https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/por.traineddata",
              "c4932b937207a9514b7514d518b931a99938c02a28a5a5a553f8599ed58b7deb")
# Usadas só pelas ferramentas de treino do Tesseract, que não vão junto
TESSERACT_UNUSED = ("libbrotli", "libcairo", "libdatrie", "libffi", "libfontconfig", "libfreetype", "libfribidi",
                    "libgio", "libglib", "libgmodule", "libgobject", "libgraphite", "libharfbuzz", "libicu",
                    "libintl", "libpango", "libpcre2", "libpixman", "libthai")

VERSION_INFO = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0),
  kids=[
    StringFileInfo([StringTable("041604B0", [
      StringStruct("CompanyName", "Nicolas (Carairritante)"),
      StringStruct("FileDescription", "AutoClick Pro"),
      StringStruct("FileVersion", "{version}"),
      StringStruct("InternalName", "AutoClickPro"),
      StringStruct("LegalCopyright", "Licença AGPL-3.0"),
      StringStruct("OriginalFilename", "AutoClickPro.exe"),
      StringStruct("ProductName", "AutoClick Pro"),
      StringStruct("ProductVersion", "{version}")])]),
    VarFileInfo([VarStruct("Translation", [0x0416, 1200])])
  ]
)
"""


def find_program(name: str, *folders: str) -> str:
    """Caminho de um programa do PATH ou da pasta em que ele costuma ficar."""
    places = [os.path.join(os.environ.get(base, ""), folder, name)
              for base in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA") for folder in folders]
    found = shutil.which(name) or next((p for p in places if os.path.exists(p)), None)
    if not found:
        sys.exit(f"❌ {name} não encontrado. Veja os requisitos no início do build.py.")
    return found


def download(source: tuple[str, str], path: str) -> None:
    url, digest = source
    urllib.request.urlretrieve(url, path)
    with open(path, "rb") as f:
        found = hashlib.sha256(f.read()).hexdigest()
    if found != digest:
        sys.exit(f"❌ {url} mudou: SHA-256 {found}")


def build_program(work: str) -> None:
    info = os.path.join(work, "versao.txt")
    with open(info, "w", encoding="utf-8") as f:
        numbers = tuple(int(n) for n in VERSION.split(".")) + (0,)
        f.write(VERSION_INFO.format(numbers=numbers, version=VERSION))
    icon = os.path.join(ROOT, "assets", "icon.ico")
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "AutoClickPro.py",
        "--noconfirm", "--clean", "--windowed", "--onedir", "--noupx",
        "--name=AutoClickPro", f"--icon={icon}", f"--version-file={info}",
        f"--distpath={DIST}", f"--workpath={work}", f"--specpath={work}",
        f"--add-data={os.path.join(ROOT, 'assets')}{os.pathsep}assets",
        "--collect-submodules=core", "--collect-submodules=studio", "--collect-submodules=ui",
        "--collect-data=uiautomation",
        # Escolhidos em tempo de execução, então o PyInstaller pode não vê-los
        "--hidden-import=pynput.keyboard._win32", "--hidden-import=pynput.mouse._win32",
        "--hidden-import=pystray._win32",
    ], cwd=ROOT, check=True)
    # Pesados e sem uso: vídeo do OpenCV e desenho 3D do Qt por software
    for folder, _dirs, files in os.walk(APP):
        for name in files:
            if name.startswith("opencv_videoio_ffmpeg") or name == "opengl32sw.dll":
                os.remove(os.path.join(folder, name))


def build_reader(work: str) -> tuple[str, int]:
    """Separa a leitura de tela do app em um pacote à parte. Devolve o SHA-256 e o tamanho."""
    reader = os.path.join(work, "leitura")
    setup, source, target = (os.path.join(work, "tesseract.exe"), os.path.join(work, "tesseract"),
                             os.path.join(reader, "tesseract"))
    download(TESSERACT, setup)
    subprocess.run([find_program("7z.exe", "7-Zip"), "x", "-y", f"-o{source}", setup],
                   check=True, stdout=subprocess.DEVNULL)
    os.makedirs(os.path.join(target, "tessdata"))
    for name in os.listdir(source):
        if name == "tesseract.exe" or (name.endswith(".dll") and not name.startswith(TESSERACT_UNUSED)):
            shutil.copy2(os.path.join(source, name), target)
    for name in ("eng.traineddata", "osd.traineddata"):
        shutil.copy2(os.path.join(source, "tessdata", name), os.path.join(target, "tessdata"))
    download(PORTUGUESE, os.path.join(target, "tessdata", "por.traineddata"))
    shutil.copy2(os.path.join(source, "doc", "LICENSE"), os.path.join(target, "LICENSE.txt"))
    strip = shutil.which("strip")
    if strip:      # tira 90 MB de símbolos de depuração
        subprocess.run([strip, os.path.join(target, "libtesseract-5.dll")], check=True)
    # O PyInstaller precisa ver o OpenCV para incluir no app o que ele usa. Só depois ele sai.
    shutil.move(os.path.join(APP, "_internal", "cv2"), reader)

    path = os.path.join(DIST, PACKAGE)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_LZMA) as package:
        for folder, _dirs, files in os.walk(reader):
            for name in files:
                full = os.path.join(folder, name)
                package.write(full, os.path.relpath(full, reader))
    with open(path, "rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    size = os.path.getsize(path)
    with open(os.path.join(APP, "_internal", "leitura.json"), "w", encoding="utf-8") as f:
        json.dump({"sha256": digest, "size": size}, f)
    return digest, size


def build_installer(digest: str, size: int) -> None:
    subprocess.run([find_program("ISCC.exe", "Inno Setup 6", os.path.join("Programs", "Inno Setup 6")),
                    "/Qp", f"/DVersion={VERSION}", f"/DReaderUrl={RELEASES}v{VERSION}/{PACKAGE}",
                    f"/DReaderHash={digest}", f"/DReaderMB={size / 1e6:.0f}", os.path.join(ROOT, "installer", "setup.iss")], check=True)


def main() -> None:
    if sys.platform != "win32":
        sys.exit("❌ O instalador só pode ser gerado no Windows.")
    shutil.rmtree(DIST, ignore_errors=True)
    with tempfile.TemporaryDirectory() as work:
        build_program(work)
        reader = build_reader(work)
    build_installer(*reader)
    for name in ("AutoClickPro-Setup.exe", PACKAGE):
        path = os.path.join(DIST, name)
        print(f"Pronto: {path} ({os.path.getsize(path) / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
