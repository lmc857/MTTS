"""验证 docs/API.md 里的代码示例可以直接照抄运行。

用法：.venv/bin/python tests/test_docs.py [base_url]
需要：服务在运行；python 侧 requests / openai；node（可选，缺省跳过 JS 示例）
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "API.md"
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8399"

FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        FAILS.append(name)


def blocks(lang: str | None = None) -> list[str]:
    text = DOC.read_text(encoding="utf-8")
    found = re.findall(r"```([\w+-]*)\n(.*?)```", text, re.S)
    return [code for tag, code in found if lang is None or tag == lang]


def find(marker: str, lang: str = "python") -> str:
    for code in blocks(lang):
        if marker in code:
            return code
    raise AssertionError(f"文档里找不到包含 {marker!r} 的 {lang} 代码块")


def run_py(code: str, cwd: Path, base: str = BASE) -> dict:
    ns: dict = {"__name__": "__doc_test__"}
    old = os.getcwd()
    os.chdir(cwd)
    try:
        exec(compile(code, "<doc>", "exec"), ns)  # noqa: S102 - 文档示例，受控
    finally:
        os.chdir(old)
    return ns


# ---------------------------------------------------------------- 1. 主示例
def test_requests_example(tmp: Path) -> None:
    code = find('def tts(text: str')
    code = code.replace('BASE = "http://127.0.0.1:8399"', f'BASE = "{BASE}"')
    run_py(code, tmp)
    out = tmp / "hello.mp3"
    check("8.1 requests 示例", out.exists() and out.stat().st_size > 2000,
          f"{out.stat().st_size if out.exists() else 0}B")


# ---------------------------------------------------------------- 2. OpenAI SDK
def test_openai_example(tmp: Path) -> None:
    code = find("from openai import OpenAI")
    code = code.replace("http://127.0.0.1:8399", BASE)
    try:
        run_py(code, tmp)
    except ModuleNotFoundError:
        print("SKIP  8.2 OpenAI SDK 示例（未安装 openai 包）")
        return
    except Exception as e:  # noqa: BLE001
        check("8.2 OpenAI SDK 示例", False, f"{type(e).__name__}: {e}")
        return
    out = tmp / "hello.mp3"
    check("8.2 OpenAI SDK 示例", out.exists() and out.stat().st_size > 2000,
          f"{out.stat().st_size if out.exists() else 0}B")


# ---------------------------------------------------------------- 3. 分句函数
def test_split_text() -> None:
    code = find("def split_text(")
    ns = run_py(code, ROOT)
    split_text = ns["split_text"]
    text = "第一句。第二句比较长一点点！" + "第三句" * 3 + "？"
    parts = split_text(text, limit=12)
    check("9.2 分句函数", len(parts) >= 2 and all(len(p) <= 12 for p in parts),
          f"{len(parts)} 段")


# ---------------------------------------------------------------- 4. 完整客户端
def test_client_class(tmp: Path) -> None:
    code = find("class MTTSClient")
    ns = run_py(code, tmp)
    Client = ns["MTTSClient"]
    c = Client(BASE)
    health = c.wait_ready(timeout=30)
    check("附录 客户端 wait_ready", health.get("ready") is True, health.get("device", ""))
    data = c.synth("客户端示例：你好，世界。")
    check("附录 客户端 synth", data[:2] == b"\xff\xfb" or data[:3] == b"ID3" or len(data) > 2000,
          f"{len(data)}B")
    path = c.say_to_file("客户端示例：写入文件。", str(tmp / "client.mp3"))
    check("附录 客户端 say_to_file", Path(path).stat().st_size > 2000)
    pieces = list(c.synth_long("第一句。第二句。第三句。"))
    check("附录 客户端 synth_long", len(pieces) == 3, f"{len(pieces)} 段")
    voice = c.pick_voice("你好")
    check("附录 客户端 pick_voice", voice.startswith(("z", "af")), voice)


# ---------------------------------------------------------------- 5. Node 示例
def test_node_example(tmp: Path) -> None:
    if not subprocess.run(["node", "--version"], capture_output=True).returncode == 0:
        print("SKIP  8.3 Node 示例（未安装 node）")
        return
    code = find("await fetch(", lang="js").replace("http://127.0.0.1:8399", BASE)
    f = tmp / "mtts_doc_test.mjs"
    f.write_text(code, encoding="utf-8")
    proc = subprocess.run(["node", str(f)], cwd=tmp, capture_output=True, text=True, timeout=180)
    out = tmp / "hello.mp3"
    check("8.3 Node 示例", proc.returncode == 0 and out.exists() and out.stat().st_size > 2000,
          (proc.stderr or "")[:120])


# ---------------------------------------------------------------- 6. 端点文档
def test_documented_endpoints() -> None:
    import urllib.request

    for path in ("/health", "/info", "/v1/voices", "/v1/models",
                 "/api/languages", "/api/detect?text=hi", "/openapi.json"):
        try:
            with urllib.request.urlopen(BASE + path, timeout=10) as r:
                ok = r.status == 200
        except Exception as e:  # noqa: BLE001
            ok = False
            detail = str(e)
        check(f"端点存在 {path}", ok)


def main() -> int:
    print(f"验证 {DOC.relative_to(ROOT)}  （服务 {BASE}）\n")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        test_requests_example(tmp)
        test_openai_example(tmp)
        test_split_text()
        test_client_class(tmp)
        test_node_example(tmp)
    test_documented_endpoints()
    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：{', '.join(FAILS)}")
        return 1
    print("文档示例全部可用")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
