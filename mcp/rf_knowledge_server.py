"""rf-knowledge MCP server: local RAG (BM25) over rf_matcher/knowledge plus component lookups.

Runs over stdio. Never print to stdout (it is the MCP channel).
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

from mcp.server.mcpserver import MCPServer

PROJECT = Path(__file__).resolve().parent.parent
KNOWLEDGE = PROJECT / "knowledge"
_LIB_CANDIDATES = [PROJECT / "data" / "components.json"]
COMPONENT_LIB = next((p for p in _LIB_CANDIDATES if p.exists()), _LIB_CANDIDATES[0])
TEXT_EXT = {".md", ".txt", ".csv", ".json"}
TOUCHSTONE_EXT = {".s1p", ".s2p"}

server = MCPServer(
    "rf-knowledge",
    instructions=(
        "Local RF reference library for the rf_matcher project. Use search_knowledge before "
        "assuming part specs or design rules; cite the returned source file. Use list_components / "
        "get_component for parts in data/components.json and vendor .s1p/.s2p files in "
        "knowledge/parts. Call reindex after files are added."
    ),
)

_TOKEN = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def _read_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader

        return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
    except Exception as exc:  # unreadable PDF: index the error so it is visible
        return f"[could not read PDF: {exc}]"


def _touchstone_summary(path: Path) -> str:
    lines = [f"Touchstone file {path.name}"]
    try:
        import skrf as rf

        ntw = rf.Network(str(path))
        f = ntw.f
        lines.append(f"ports={ntw.nports} points={len(f)} f_min_hz={f.min():.4g} f_max_hz={f.max():.4g}")
    except Exception as exc:
        lines.append(f"[could not parse: {exc}]")
    comments = [ln.strip("! ").strip() for ln in path.read_text(errors="ignore").splitlines() if ln.startswith("!")]
    lines.extend(comments[:20])
    return "\n".join(lines)


def _chunks(text: str, size: int = 120, overlap: int = 30) -> list[str]:
    """Split by paragraphs, then cap chunks at ~size words with overlap."""
    out: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        words = para.split()
        if not words:
            continue
        i = 0
        while i < len(words):
            out.append(" ".join(words[i : i + size]))
            if i + size >= len(words):
                break
            i += size - overlap
    return out


class _Index:
    def __init__(self) -> None:
        self.docs: list[dict] = []
        self.df: Counter = Counter()
        self.avgdl = 0.0

    def build(self) -> dict:
        self.docs, self.df = [], Counter()
        files = 0
        if KNOWLEDGE.exists():
            for path in sorted(KNOWLEDGE.rglob("*")):
                if not path.is_file() or path.name.lower() == "readme.md":
                    continue
                ext = path.suffix.lower()
                if ext in TEXT_EXT:
                    text = path.read_text(errors="ignore")
                elif ext == ".pdf":
                    text = _read_pdf(path)
                elif ext in TOUCHSTONE_EXT:
                    text = _touchstone_summary(path)
                else:
                    continue
                files += 1
                rel = path.relative_to(PROJECT).as_posix()
                for n, chunk in enumerate(_chunks(text)):
                    toks = _tokens(chunk)
                    if not toks:
                        continue
                    self.docs.append({"source": rel, "chunk": n, "text": chunk, "tf": Counter(toks), "len": len(toks)})
                    self.df.update(set(toks))
        self.avgdl = (sum(d["len"] for d in self.docs) / len(self.docs)) if self.docs else 0.0
        return {"files_indexed": files, "chunks": len(self.docs)}

    def search(self, query: str, k: int) -> list[dict]:
        q = _tokens(query)
        n = len(self.docs)
        if not q or not n:
            return []
        k1, b = 1.5, 0.75
        scored = []
        for d in self.docs:
            s = 0.0
            for t in q:
                tf = d["tf"].get(t, 0)
                if not tf:
                    continue
                idf = math.log(1 + (n - self.df[t] + 0.5) / (self.df[t] + 0.5))
                s += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * d["len"] / self.avgdl))
            if s > 0:
                scored.append((s, d))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [{"source": d["source"], "chunk": d["chunk"], "score": round(s, 3), "text": d["text"]} for s, d in scored[:k]]


INDEX = _Index()
INDEX.build()


def _load_components() -> list[dict]:
    global COMPONENT_LIB
    COMPONENT_LIB = next((p for p in _LIB_CANDIDATES if p.exists()), _LIB_CANDIDATES[0])
    if not COMPONENT_LIB.exists():
        return []
    data = json.loads(COMPONENT_LIB.read_text())
    parts: list[dict] = []

    def walk(node, kind_hint=None):
        if isinstance(node, list):
            for item in node:
                walk(item, kind_hint)
        elif isinstance(node, dict):
            if any(key.startswith("value") or key in ("L", "C", "nominal") for key in node) and not any(
                isinstance(v, list) for v in node.values()
            ):
                part = dict(node)
                part.setdefault("kind", node.get("type", kind_hint))
                parts.append(part)
            else:
                for key, val in node.items():
                    walk(val, key if isinstance(val, (list, dict)) else kind_hint)

    walk(data)
    return parts


def _part_id(p: dict) -> str:
    for key in ("id", "name", "part", "part_number"):
        if key in p:
            return str(p[key])
    if "value_nH" in p:
        return f"{p['value_nH']:g}nH"
    if "value_pF" in p:
        return f"{p['value_pF']:g}pF"
    return f"{p.get('kind')}:{p.get('value', p.get('L', p.get('C', p.get('nominal'))))}"


@server.tool()
def search_knowledge(query: str, k: int = 5) -> list[dict]:
    """Search the local knowledge base (notes, datasheet PDFs, Touchstone summaries) with BM25.

    Returns the top-k chunks with their source file so the result can be cited.
    """
    return INDEX.search(query, max(1, min(int(k), 20)))


@server.tool()
def list_components(kind: str = "all") -> dict:
    """List parts from data/components.json and vendor Touchstone files in knowledge/parts.

    kind: 'all', 'capacitor', or 'inductor' (substring match on the part's kind).
    """
    parts = _load_components()
    if kind != "all":
        parts = [p for p in parts if kind.lower().rstrip("s") in str(p.get("kind", "")).lower()]
    vendor = sorted(p.relative_to(PROJECT).as_posix() for p in (KNOWLEDGE / "parts").rglob("*") if p.suffix.lower() in TOUCHSTONE_EXT) if (KNOWLEDGE / "parts").exists() else []
    return {
        "component_lib": COMPONENT_LIB.relative_to(PROJECT).as_posix(),
        "component_lib_exists": COMPONENT_LIB.exists(),
        "count": len(parts),
        "parts": [{"id": _part_id(p), **{k: v for k, v in p.items() if not isinstance(v, (list, dict))}} for p in parts],
        "vendor_touchstone_files": vendor,
    }


@server.tool()
def get_component(part: str) -> dict:
    """Get one part: either an id/name/value from data/components.json, or a vendor Touchstone filename.

    For a 2-port vendor file, also returns the equivalent series impedance at 2.40/2.45/2.50 GHz,
    computed from S21 assuming the part is measured in series between two 50-ohm ports.
    """
    want = part.replace(" ", "").lower()
    for p in _load_components():
        if want in {_part_id(p).replace(" ", "").lower(), str(p.get("value", "")).lower()}:
            return {"source": "component_lib", "id": _part_id(p), "data": p}
    matches = [f for f in KNOWLEDGE.rglob("*") if f.suffix.lower() in TOUCHSTONE_EXT and part.lower() in f.name.lower()] if KNOWLEDGE.exists() else []
    if not matches:
        return {"error": f"no part matching '{part}' in data/components.json or knowledge/ Touchstone files"}
    path = matches[0]
    out = {"source": path.relative_to(PROJECT).as_posix(), "summary": _touchstone_summary(path)}
    try:
        import numpy as np
        import skrf as rf

        ntw = rf.Network(str(path))
        if ntw.nports == 2:
            z0 = 50.0
            res = {}
            for fghz in (2.40, 2.45, 2.50):
                f = fghz * 1e9
                if ntw.f.min() <= f <= ntw.f.max():
                    s21 = complex(np.interp(f, ntw.f, ntw.s[:, 1, 0].real) + 1j * np.interp(f, ntw.f, ntw.s[:, 1, 0].imag))
                    z = 2 * z0 * (1 - s21) / s21
                    res[f"{fghz:.2f}GHz"] = {"R_ohm": round(z.real, 4), "X_ohm": round(z.imag, 4)}
            out["series_impedance"] = res
    except Exception as exc:
        out["parse_error"] = str(exc)
    return out


@server.tool()
def reindex() -> dict:
    """Rebuild the search index after adding or changing files in knowledge/."""
    return INDEX.build()


if __name__ == "__main__":
    server.run("stdio")
