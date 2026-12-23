# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
from runpy import run_path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

root = Path(SPECPATH)
build_tools = run_path(str(root / 'scripts' / 'build_exe.py'))
native_binaries = build_tools['native_binaries']()
config, model = build_tools['read_build_config'](root)
config_path = Path(workpath) / 'config.ini'
config_path.write_text(build_tools['seed_config'](config, model), encoding='utf-8')
# llama_cpp opens these DLLs from the lib directory beside its Python module.
binaries = collect_dynamic_libs('llama_cpp')
binaries += [(source, '.') for source in native_binaries.values()]
# Transformers discovers its models by reading the installed Python source tree.
transformers_sources = collect_data_files('transformers', include_py_files=True, includes=['**/*.py'])

a = Analysis(
    [str(root / 'main.py')],
    pathex=[str(root)],
    binaries=binaries,
    datas=[(str(config_path), 'configs')] + transformers_sources,
    hiddenimports=['llama_cpp', 'llama_cpp.mtmd_cpp', 'torch', 'transformers.models.bert.configuration_bert',
                   'transformers.models.bert.modeling_bert', 'tokenizers', 'safetensors.torch'],
    module_collection_mode={'transformers': 'py'},
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
# Match the CRT versions used by the model worker and the Qt process.
a.binaries = [
    (dest, native_binaries.get(Path(dest).name.lower(), source), kind)
    for dest, source, kind in a.binaries
]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='pockerAI',
    contents_directory='_internal',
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
    icon=str(root / 'assets' / 'pocker_ai.ico'),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='main',
)
