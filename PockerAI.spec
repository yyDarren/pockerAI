# -*- mode: python ; coding: utf-8 -*-
"""Build a directory with application code, config and native libraries."""
import json
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_data_files

plan = json.loads(Path(os.environ['POCKER_AI_BUILD_PLAN']).read_text(encoding='utf-8'))
root, stage = Path(plan['root']), Path(plan['stage'])
datas = [(str(root / 'assets'), 'assets'), (str(stage / 'default_config.ini'), 'configs')]
datas += collect_data_files('certifi')
# Transformers discovers its models by reading the installed Python source tree.
datas += collect_data_files('transformers', include_py_files=True, includes=['**/*.py'])
binaries = collect_dynamic_libs('llama_cpp')
binaries += [(source, '.') for source in plan['native_binaries'].values()]
a = Analysis(
    [str(root / 'main.py')], pathex=[str(root)], binaries=binaries, datas=datas,
    hiddenimports=['win32crypt', 'PyQt5.QtSvg', 'PIL.Image', 'PIL.PngImagePlugin',
                   'PIL.JpegImagePlugin', 'PIL.WebPImagePlugin', 'PIL.GifImagePlugin',
                   'pypdf', 'docx', 'openpyxl', 'httpx', 'numpy', 'llama_cpp', 'llama_cpp.mtmd_cpp',
                   'torch', 'transformers', 'transformers.models.bert.configuration_bert',
                   'transformers.models.bert.modeling_bert',
                   'tokenizers', 'safetensors.torch'],
    module_collection_mode={'transformers': 'py'},
    excludes=['torchvision', 'torchaudio', 'tensorflow', 'keras',
              'sentencepiece', 'IPython', 'jupyter', 'notebook', 'matplotlib', 'pandas',
              'scipy', 'sklearn', 'cv2', 'PyQt6', 'PySide2', 'PySide6', 'tkinter'],
    noarchive=False,
)
# Every copy of a CRT library must use the same recent version, including the
# copies collected by the PyQt5 hook. The model subprocess starts before Qt.
a.binaries = [(dest, plan['native_binaries'].get(Path(dest).name.lower(), source), kind)
              for dest, source, kind in a.binaries]
pyz = PYZ(a.pure)
options = dict(name=plan['name'], debug=False, strip=False, upx=False, console=False,
               contents_directory='_internal',
               icon=str(root / 'assets' / 'pocker_ai.ico'),
               version=str(root / 'assets' / 'version_info.txt'))
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **options)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=plan['name'])
