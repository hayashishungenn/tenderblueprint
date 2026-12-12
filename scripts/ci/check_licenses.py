#!/usr/bin/env python3
"""T10/A10 依赖许可离线检查：pyproject 直接依赖 + uv.lock 锁定包须在白名单内。

无网络可跑：只解析本地 pyproject.toml 与 uv.lock，不访问 PyPI。
白名单许可证字段来源（2026-12-10 核实，不随新版本自动更新）：
  - 已安装分发包元数据 License-Expression / License（本机 `uv sync --locked --extra dev`）；
  - shapely 2.2.0 经 PyPI API 的 license_expression；
  - colorama / ezdxf 在 PyPI 无 SPDX 表达式字段，按其已安装元数据的
    License classifier 记录（BSD License / MIT License），下方逐项注明。
发现不在白名单的包即以退出码 1 失败并逐项列出，不做猜测填充。
"""
from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# normalized name -> 已核实许可证标识（字符串照录核实来源）
KNOWN_LICENSES: dict[str, str] = {
    "absl-py": "Apache-2.0",  # 已安装元数据 License-Expression（ortools 依赖）
    "attrs": "MIT",
    "cffi": "MIT-0",  # 已安装元数据 License-Expression: MIT-0（cryptography 传递依赖）
    "charset-normalizer": "MIT",  # 已安装元数据 License-Expression: MIT（pdfminer.six 依赖）
    "colorama": "BSD-3-Clause",  # classifier: License :: OSI Approved :: BSD License
    "coverage": "Apache-2.0",
    "cryptography": "Apache-2.0 OR BSD-3-Clause",  # 已安装元数据 License-Expression（pdfminer.six 依赖）
    "cython": "Apache-2.0",  # python-fcl 构建/运行依赖（Phase 14）
    "deepdiff": "MIT",  # Phase 14 版本差异
    "et-xmlfile": "MIT",
    "ezdxf": "MIT",  # classifier: License :: OSI Approved :: MIT License
    "fonttools": "MIT",
    "immutabledict": "MIT",  # 已安装元数据 License-Expression（ortools 依赖）
    "iniconfig": "MIT",
    "jsonschema": "MIT",
    "jsonschema-specifications": "MIT",
    "jpype1": "Apache-2.0",  # Phase 12 mpp extra 桥接（可选依赖）
    "lxml": "BSD-3-Clause",
    "numpy": "BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0",
    "openpyxl": "MIT",
    "ortools": "Apache-2.0",  # 已安装元数据 License-Expression（extra: solver）
    "packaging": "Apache-2.0 OR BSD-2-Clause",
    "pandas": "BSD-3-Clause",  # 已安装元数据 License-Expression（ortools 依赖）
    "pdfminer-six": "MIT",  # 已安装元数据 License-Expression: MIT（pdfplumber 依赖）
    "pdfplumber": "MIT",  # classifier: License :: OSI Approved :: MIT License（extra: tables）
    "pillow": "MIT-CMU",
    "pluggy": "MIT",
    "protobuf": "BSD-3-Clause",  # 已安装元数据 License: 3-Clause BSD License（ortools 依赖）
    "pycparser": "BSD-3-Clause",  # 已安装元数据 License-Expression: BSD-3-Clause（cffi 依赖）
    "pygments": "BSD-2-Clause",
    "pyparsing": "MIT",
    "pypdf": "BSD-3-Clause",
    # pypdfium2 本体 BSD-3-Clause，内置 PDFium 为 Apache-2.0；字符串照录分发元数据
    "pypdfium2": "BSD-3-Clause, Apache-2.0, dependency licenses",
    "pytest": "MIT",
    "pytest-cov": "MIT",
    "python-dateutil": "BSD-3-Clause",  # 已安装元数据 License-Expression（ortools 依赖）
    "python-docx": "MIT",
    "python-fcl": "BSD-3-Clause",  # Phase 14 FCL 辅检
    "python-pptx": "MIT",
    "referencing": "MIT",
    "rpds-py": "MIT",
    "shapely": "BSD-3-Clause",
    "tenderblueprint": "MIT",  # 本项目自身，pyproject license = MIT
    "typing-extensions": "PSF-2.0",
    "tzdata": "Apache-2.0",  # 已安装元数据 License-Expression（pandas 依赖）
    "xlsxwriter": "BSD-2-Clause",
    # Phase 15 pointcloud extra（open3d/laspy/lazrs）及传递依赖；
    # 2026-12-13 读取已安装 dist-info 的 License-Expression/License/classifier 核实。
    "annotated-types": "MIT",
    "asttokens": "Apache-2.0",
    "blinker": "MIT",
    "certifi": "MPL-2.0",
    "cadquery-ocp-novtk": "Apache-2.0 AND LGPL-2.1",  # wrapper Apache-2.0，内含 OCCT LGPL-2.1
    "cadquery-ocp-proxy": "Apache-2.0",
    "click": "BSD-3-Clause",
    "comm": "BSD-3-Clause",
    "configargparse": "MIT",
    "dash": "MIT",
    "executing": "MIT",
    "fastjsonschema": "BSD-3-Clause",
    "flask": "BSD-3-Clause",
    "idna": "BSD-3-Clause",
    "ifc5d": "LGPL-3.0-or-later",  # Phase 14 bim-coordination extra
    "ifcclash": "LGPL-3.0-or-later",
    "ifcdiff": "LGPL-3.0-or-later",
    "ifcopenshell": "LGPL-3.0-or-later",  # Phase 13 bim extra；仅可选，不随核心分发
    "ifcpatch": "LGPL-3.0-or-later",
    "importlib-metadata": "Apache-2.0",
    "ipython": "BSD-3-Clause",
    "ipython-pygments-lexers": "BSD-3-Clause",
    "ipywidgets": "BSD-3-Clause",
    "isodate": "BSD-3-Clause",
    "itsdangerous": "BSD-3-Clause",
    "janus": "Apache-2.0",
    "jedi": "MIT",
    "jinja2": "BSD-3-Clause",
    "jupyter-core": "BSD-3-Clause",
    "jupyterlab-widgets": "BSD-3-Clause",
    "lark": "MIT",
    "laspy": "BSD-2-Clause",
    "lazrs": "MIT",
    "lazy-importer": "Apache-2.0",
    "markupsafe": "BSD-3-Clause",
    "matplotlib-inline": "BSD-3-Clause",
    "mpxj": "LGPL-2.0-or-later",  # Phase 12 mpp extra；仅可选，不随核心分发
    "narwhals": "MIT",
    "nbformat": "BSD-3-Clause",
    "nest-asyncio": "BSD-3-Clause",
    "open3d": "MIT",
    "orderly-set": "MIT",  # deepdiff 依赖（Phase 14）
    "parso": "MIT",
    "pexpect": "ISC",
    "platformdirs": "MIT",
    "plotly": "MIT",
    "prompt-toolkit": "BSD-3-Clause",
    "psutil": "BSD-3-Clause",
    "ptyprocess": "ISC",
    "pure-eval": "MIT",
    "pydantic": "MIT",
    "pydantic-core": "MIT",
    "requests": "Apache-2.0",
    "retrying": "Apache-2.0",
    "setuptools": "MIT",
    "stack-data": "MIT",
    "traitlets": "BSD-3-Clause",
    "trimesh": "MIT",
    "typing-inspection": "MIT",
    "urllib3": "MIT",
    "wcwidth": "MIT",
    "werkzeug": "BSD-3-Clause",
    "widgetsnbextension": "BSD-3-Clause",
    "zipp": "MIT",
}


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_name(requirement: str) -> str:
    match = re.match(r"\s*([A-Za-z0-9_.-]+)", requirement)
    if not match:
        raise ValueError(f"无法解析依赖项名称：{requirement!r}")
    return normalize(match.group(1))


def collect_packages(pyproject_path: Path, lockfile_path: Path) -> tuple[set[str], set[str], str]:
    with pyproject_path.open("rb") as fh:
        pyproject = tomllib.load(fh)
    project = pyproject.get("project", {})
    direct: set[str] = {requirement_name(dep) for dep in project.get("dependencies", [])}
    for extras in project.get("optional-dependencies", {}).values():
        direct.update(requirement_name(dep) for dep in extras)

    with lockfile_path.open("rb") as fh:
        lock = tomllib.load(fh)
    locked = {normalize(pkg["name"]) for pkg in lock.get("package", [])}
    license_field = project.get("license", {})
    license_text = license_field.get("text") or license_field.get("file") or "(未声明)"
    return direct, locked, str(license_text)


def installed_license(name: str) -> str | None:
    try:
        from importlib.metadata import distribution

        meta = distribution(name).metadata
    except Exception:
        return None
    return meta.get("License-Expression") or meta.get("License") or None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="离线检查依赖许可白名单")
    parser.add_argument("--pyproject", type=Path, default=ROOT / "pyproject.toml")
    parser.add_argument("--lockfile", type=Path, default=ROOT / "uv.lock")
    args = parser.parse_args(argv)

    direct, locked, project_license = collect_packages(args.pyproject, args.lockfile)
    checked = sorted(direct | locked)
    unknown = [name for name in checked if name not in KNOWN_LICENSES]

    print(f"project license (pyproject): {project_license}")
    print(f"checked packages: {len(checked)} (direct={len(direct)}, locked={len(locked)})")
    for name in checked:
        known = KNOWN_LICENSES.get(name, "(不在白名单)")
        installed = installed_license(name)
        suffix = f" | installed metadata: {installed}" if installed else ""
        print(f"- {name}: {known}{suffix}")

    if unknown:
        print("FAIL: 以下包不在已知许可白名单中，需人工核实许可证后再加入白名单：", file=sys.stderr)
        for name in unknown:
            print(f"- {name}", file=sys.stderr)
        return 1
    print("OK: 全部包均在已知许可白名单中")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
