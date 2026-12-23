"""Build a Windows app using the existing nlp_env, without changing its packages."""
from __future__ import annotations

import argparse
import configparser
import importlib.util
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_RESERVE = 768 * 1024 * 1024


class BuildError(ValueError):
    pass


def read_build_config(root, override=None):
    parser = configparser.ConfigParser(interpolation=None)
    seed = root / "configs" / "config.ini"
    if not seed.is_file():
        raise BuildError(f"配置文件不存在：{seed}")
    parser.read(seed, encoding="utf-8-sig")
    value = override or parser.get("model", "path", fallback="")
    if not value:
        raise BuildError("请在 configs/config.ini 的 [model] 中填写 path。")
    selected = Path(value)
    if selected.suffix.lower() != ".gguf":
        raise BuildError(f"本地模型配置需指定 GGUF 文件名：{selected}")
    return parser, selected


def seed_config(parser, selected):
    """Ship local model/chat settings, without any configured remote services."""
    shipped = configparser.ConfigParser(interpolation=None)
    if parser.has_option("ui", "title"):
        shipped["ui"] = {"title": parser.get("ui", "title")}
    for section in ("model", "chat"):
        shipped[section] = dict(parser[section]) if parser.has_section(section) else {}
    shipped.set("model", "path", "weights/" + selected.name)
    projector = shipped.get("model", "mmproj_path", fallback="").strip()
    if projector:
        shipped.set("model", "mmproj_path", "weights/" + Path(projector).name)
    shipped.set("chat", "selected_provider", "local")
    shipped.set("chat", "selected_model", "")
    shipped.set("chat", "selected_skills", "[]")
    policy = parser["license"] if parser.has_section("license") else {}
    shipped["license"] = {"validity_months": policy.get("validity_months", "3"),
                          "warning_days": policy.get("warning_days", "7"), "token": ""}
    stream = io.StringIO()
    shipped.write(stream)
    return stream.getvalue()


def check_dependencies():
    modules = {"PyInstaller": "PyInstaller", "PyQt5": "PyQt5", "llama_cpp": "llama-cpp-python",
               "PIL": "Pillow", "httpx": "httpx", "pypdf": "pypdf", "docx": "python-docx",
               "openpyxl": "openpyxl", "win32crypt": "pywin32", "pefile": "pefile",
               "torch": "torch", "transformers": "transformers", "tokenizers": "tokenizers",
               "safetensors": "safetensors"}
    missing = [package for module, package in modules.items() if importlib.util.find_spec(module) is None]
    if missing:
        raise BuildError("nlp_env 缺少依赖：" + ", ".join(missing) +
                         "。运行该环境的 python -m pip install -r requirements-build.txt；运行依赖参见 requirements.txt。")
    if struct.calcsize("P") != 8:
        raise BuildError("需要 64 位 Python 环境。")


def native_binaries():
    """Choose current MSVC DLLs, rather than the old copies shipped by Qt."""
    import pefile
    lib = Path(importlib.util.find_spec("llama_cpp").origin).parent / "lib"
    names = {entry.name.lower() for entry in lib.glob("*.dll")}
    if "llama.dll" not in names:
        raise BuildError(f"llama.cpp 原生 DLL 缺失：{lib}")
    search = [Path(os.environ["WINDIR"]) / "System32", Path(sys.base_prefix), Path(sys.executable).parent,
              Path(importlib.util.find_spec("PyQt5").origin).parent / "Qt5" / "bin"]
    required = {"vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "vcomp140.dll"}
    if "ggml-vulkan.dll" in names:
        required.add("vulkan-1.dll")
    chosen = {}
    for name in sorted(required):
        candidates = [directory / name for directory in search if (directory / name).is_file()]
        if not candidates:
            raise BuildError(f"找不到必需运行库 {name}，请先安装对应的 Microsoft VC++ x64/Vulkan 运行库。")
        def version(path):
            with pefile.PE(str(path), fast_load=True) as pe:
                pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
                info = getattr(pe, "VS_FIXEDFILEINFO", [])
                if not info:
                    return (0, 0)
                return (info[0].FileVersionMS, info[0].FileVersionLS)
        chosen[name] = str(max(candidates, key=version))
    return chosen


def main(argv=None):
    parser = argparse.ArgumentParser(description="PockerAI Windows packaging (nlp_env)")
    parser.add_argument("--onedir", action="store_true", help="Build a folder (the default and only mode)")
    parser.add_argument("--model", help="Choose the external GGUF filename written to the default config")
    parser.add_argument("--check", action="store_true", help="Preflight only, without building")
    parser.add_argument("--target-root", type=Path, default=ROOT, help="Directory for build/ and dist/")
    parser.add_argument("--name", default="PockerAI")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", args.name):
        parser.error("--name must contain only ASCII letters, digits, '_' or '-'")
    try:
        if sys.platform != "win32":
            raise BuildError("请在 Windows 的 nlp_env 中打包。")
        config, selected = read_build_config(ROOT, args.model)
        check_dependencies()
        natives = native_binaries()
        torch_lib = Path(importlib.util.find_spec("torch").origin).parent / "lib"
        needed = 2 * (RUNTIME_RESERVE + sum(path.stat().st_size for path in torch_lib.glob("*.dll")))
        target_root = args.target_root.expanduser().resolve()
        disk = next((path for path in (target_root, *target_root.parents) if path.is_dir()), None)
        if disk is None:
            raise BuildError(f"目标盘符不可用：{target_root}")
        free = shutil.disk_usage(disk).free
        if free < needed:
            raise BuildError(f"目标磁盘空间不足：建议至少 {needed / 1e9:.1f} GB，可用 {free / 1e9:.1f} GB。"
                             " 可用 --target-root 指定空间充足的目录。")
        print("Python:", sys.executable, flush=True)
        print("Mode: onedir", flush=True)
        print("Target root:", target_root, flush=True)
        print(f"External model: _internal/weights/{selected.name}", flush=True)
        print("Native runtimes:", ", ".join(natives), flush=True)
        if args.check:
            print("Preflight passed. No files were changed.", flush=True)
            return 0
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        stage = target_root / "build" / stamp
        stage.mkdir(parents=True)
        (stage / "default_config.ini").write_text(seed_config(config, selected), encoding="utf-8")
        # Folder builds receive a new output directory; existing releases are never removed.
        output = target_root / "dist" / stamp
        plan = {"root": str(ROOT), "stage": str(stage), "name": args.name, "native_binaries": natives}
        plan_path = stage / "plan.json"
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "make_icon.py")],
                       cwd=ROOT, check=True)
        env = dict(os.environ, POCKER_AI_BUILD_PLAN=str(plan_path), PYTHONUTF8="1",
                   TEMP=str(stage), TMP=str(stage))
        command = [sys.executable, "-X", "utf8", "-m", "PyInstaller", "--noconfirm",
                   "--distpath", str(output), "--workpath", str(stage / "pyinstaller"), str(ROOT / "PockerAI.spec")]
        with (stage / "build.log").open("w", encoding="utf-8") as log:
            print("Build log:", log.name, flush=True)
            result = subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        if result.returncode:
            raise BuildError(f"PyInstaller 失败，退出码 {result.returncode}。查看：{stage / 'build.log'}")
        executable = output / args.name / (args.name + ".exe")
        if not executable.is_file():
            raise BuildError(f"未找到预期的打包结果：{executable}")
        print("SUCCESS:", executable, flush=True)
        print("Config: _internal/configs/config.ini; runtime data and logs: data/ and logs/ beside the EXE", flush=True)
        return 0
    except (BuildError, OSError, subprocess.CalledProcessError) as exc:
        print("ERROR:", exc, file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    sys.exit(main())
