# -*- mode: python ; coding: utf-8 -*-
import sys
import os
import json
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

# Par determinístico verificado (R3C-4): manifest.json + tools/fetch_ffmpeg_pair.py
_FFMPEG_BIN = os.path.join('packaging', 'ffmpeg', 'bin')
ffmpeg_path = os.path.join(_FFMPEG_BIN, 'ffmpeg.exe')
ffprobe_path = os.path.join(_FFMPEG_BIN, 'ffprobe.exe')

# Fase 9D — runtime do ASM Scene Engine staged e verificado por SHA-256
# (tools/stage_scene_engine.py + packaging/scene_engine/manifest.json).
# Vai como datas (cópia raw — sem análise/UPX — preserva os hashes pinados).
_SE_RUNTIME = os.path.join('packaging', 'scene_engine', 'runtime')
if not os.path.isdir(_SE_RUNTIME):
    raise SystemExit(
        'packaging/scene_engine/runtime ausente — '
        'execute tools/stage_scene_engine.py antes do build.')
for _req in (
    os.path.join(_SE_RUNTIME, 'node', 'node.exe'),
    os.path.join(_SE_RUNTIME, 'engine', 'dist', 'src', 'cli',
                 'generate-narrated-scene.js'),
    os.path.join(_SE_RUNTIME, 'engine', 'dist', 'src', 'cli',
                 'describe-providers.js'),
    os.path.join(_SE_RUNTIME, 'bridge', 'tts-bridge.py'),
):
    if not os.path.isfile(_req):
        raise SystemExit(f'runtime do Scene Engine incompleto: {_req}')

kokoro_packages = [
    'kokoro_onnx',
    'onnxruntime',
    'soundfile',
    '_soundfile_data',
    'phonemizer',
    'espeakng_loader',
    'language_tags',
]
kokoro_submodule_packages = [
    'kokoro_onnx',
    'phonemizer',
    'segments',
]
kokoro_data_files = []
kokoro_binaries = []
kokoro_hidden_imports = []
for package in kokoro_packages:
    kokoro_data_files += collect_data_files(package)
    kokoro_binaries += collect_dynamic_libs(package)
for package in kokoro_submodule_packages:
    kokoro_hidden_imports += collect_submodules(package)

# Phase 11 — assets explícitos: nada entra no bundle por glob de
# diretório. Somente arquivos com proveniência registrada
# (docs/ASSET_PROVENANCE.md) e binários verificados por manifest.
_KOKORO_MANIFEST = os.path.join('packaging', 'kokoro', 'manifest.json')
if not os.path.isfile(_KOKORO_MANIFEST):
    raise SystemExit('packaging/kokoro/manifest.json ausente')
_kokoro_manifest = json.load(open(_KOKORO_MANIFEST, encoding='utf-8'))
_kokoro_datas = []
for _art in _kokoro_manifest['model']['artifacts']:
    _dest = _art['destination']
    if _art.get('required') and not os.path.isfile(_dest):
        raise SystemExit(
            f'KOKORO_STAGE_ERROR: artefato requerido ausente: {_dest} '
            '— execute tools/stage_kokoro.py')
    _kokoro_datas.append((_dest, os.path.dirname(_dest)))

# Mapeamento explícito de Assets usando tuple (origem, destino_na_dist)
added_files = [
    ('templates', 'templates'),
    ('static', 'static'),
    # Assets first-party listados individualmente (nada untracked entra
    # no pacote silenciosamente):
    ('assets/app.ico', 'assets'),
    ('assets/icon.ico', 'assets'),
    ('assets/hands/drawing-hand.png', 'assets/hands'),
    ('assets/hands/hand-mask.png', 'assets/hands'),
    ('assets/kokoro/README.md', 'assets/kokoro'),
    ('VERSION', '.'),  # fonte única de versão (config/settings.py)
] + _kokoro_datas + [
    (ffmpeg_path, 'bin'),   # ffmpeg.exe → _internal/bin/
    (ffprobe_path, 'bin'),  # ffprobe.exe → _internal/bin/
    (_SE_RUNTIME, 'asm-scene-engine'),  # runtime completo → _internal/asm-scene-engine/
    # Fase 10D — recursos estáticos do planner (carregados via
    # planner/resources.py → sys._MEIPASS no runtime frozen)
    (os.path.join('planner', 'prompts', 'planner_v2.txt'), 'planner/prompts'),
    (os.path.join('planner', 'schema', 'storyboard_plan_v1.json'), 'planner/schema'),
] + kokoro_data_files

hidden_imports = [
    'waitress',         # Servidor WSGI Desktop
    'asm_tts_bridge_mode',  # Fase 9D — self-bridge mode (import condicional em run.py)
    'edge_tts',         # TTS Online
    'kokoro_onnx',      # TTS local opcional (Kokoro ONNX)
    'onnxruntime',
    'soundfile',
    '_soundfile_data',
    'phonemizer',
    'espeakng_loader',
    'cv2',              # OpenCV - Obrigatório embutir via hidden-import
    'imageio',
    'requests',
    'cryptography'
] + kokoro_hidden_imports + collect_submodules('planner')

a = Analysis(
    ['run.py'],
    pathex=[],
    binaries=kokoro_binaries,
    datas=added_files,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'imageio_ffmpeg',   # R3C-4: não bundlar exe do wheel; frozen usa bin/ determinístico
        'av',               # R3C-2/4: PyAV removido do runtime; não bundlar
        'fitz',             # R3C-1: PyMuPDF removido do runtime
        'pymupdf',
        'sqlalchemy',
        'alembic',
        'psycopg2',
        # Bibliotecas grandes de desenvolvimento/ML nao usadas pelo desktop.
        # Mantem o instalador focado em Flask, OpenCV, FFmpeg, PyMuPDF, Edge TTS e Kokoro ONNX.
        'torch',
        'torchvision',
        'scipy',
        'matplotlib',
        'pandas',
        'IPython',
        'jedi',
        'pytest',
        'notebook',
        'jupyter',
        'PyQt5',
        'tkinter',
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

# Phase 11 — metadados de versão do executável a partir de VERSION
# (fonte única). Geração determinística em build/version_info.txt.
_APP_VERSION = open('VERSION', encoding='utf-8').read().strip()
_vparts = (_APP_VERSION.split('.') + ['0'] * 4)[:4]
_vtuple = tuple(int(p) for p in _vparts)
_VERSION_INFO = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={_vtuple},
    prodvers={_vtuple},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [StringStruct('CompanyName', 'Bazilio'),
         StringStruct('FileDescription', 'AnimatedSlidesMaker'),
         StringStruct('FileVersion', '{_APP_VERSION}'),
         StringStruct('InternalName', 'AnimatedSlidesMaker'),
         StringStruct('LegalCopyright', ''),
         StringStruct('OriginalFilename', 'AnimatedSlidesMaker.exe'),
         StringStruct('ProductName', 'AnimatedSlidesMaker'),
         StringStruct('ProductVersion', '{_APP_VERSION}')])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
os.makedirs('build', exist_ok=True)
with open(os.path.join('build', 'version_info.txt'), 'w',
          encoding='utf-8') as _vf:
    _vf.write(_VERSION_INFO)

exe = EXE(
    pyz,
    a.scripts,
    [], # Para one-folder o EXE não carrega os datas, o COLLECT carrega.
    exclude_binaries=True,
    name='AnimatedSlidesMaker',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False, # Mudado para False para não abrir janela preta na versão Release
    icon='assets/app.ico',
    version=os.path.join('build', 'version_info.txt')
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='AnimatedSlidesMaker', # Pasta gerada na dist/
)
