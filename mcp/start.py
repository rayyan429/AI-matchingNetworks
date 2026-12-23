"""Start an MCP server with a Python that has the packages it needs.

Usage (from .mcp.json): python mcp/start.py ltspice_server.py
Programs such as Hermes put their own Python first, which lacks our packages. This looks for one
that has them, so .mcp.json needs no computer-specific path. Set RF_MATCHER_PYTHON to force one.
"""
import glob
import os
import shutil
import subprocess
import sys

NEEDS = ("mcp", "spicelib", "skrf", "numpy", "matplotlib", "pypdf")
CHECK = "import sys,importlib.util as u; sys.exit(any(u.find_spec(m) is None for m in %r))" % (NEEDS,)
HERE = os.path.dirname(os.path.abspath(__file__))


def candidates():
    yield os.environ.get("RF_MATCHER_PYTHON")
    yield sys.executable
    for root in (os.path.join(os.path.dirname(HERE), ".venv", "Scripts"),
                 *os.environ.get("PATH", "").split(os.pathsep)):
        if "WindowsApps" not in root:                   # Microsoft Store placeholder, not a real Python
            yield shutil.which("python", path=root) if root else None
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", "")):
        for sub in ("Programs/Python/Python3*", "Python3*"):
            yield from sorted(glob.glob(os.path.join(base, sub, "python.exe")), reverse=True) if base else ()


def main():
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV")}
    seen = set()
    for exe in candidates():
        key = os.path.normcase(os.path.abspath(exe)) if exe else None
        if not key or key in seen or not os.path.isfile(exe):
            continue
        seen.add(key)
        try:
            ok = subprocess.run([exe, "-c", CHECK], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=15).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ok = False
        if ok:
            sys.exit(subprocess.call([exe, os.path.join(HERE, sys.argv[1])], env=env))
    sys.exit("No Python with the required packages was found. In the project folder, run: "
             "python -m pip install -r requirements.txt")


if __name__ == "__main__":
    main()
