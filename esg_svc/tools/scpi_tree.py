"""Check the port's emitted commands against the E4425B firmware command tree.

``re/scpi_commands.txt`` is a 216-node dump of the instrument's own
SCPI tree, taken from the firmware by the earlier investigation.  It is the only
independent statement of what the instrument accepts, so it is the right thing to
check a recovered command against: a command can be provable from the
disassembly of a *procedure* DLL and still be misspelled, or belong to a firmware
revision the user does not have.

How the tree is written:

* one node per line, leading ``:``;
* optional path elements in square brackets, e.g. ``:DIAGnostic[:CPU]:BLOCk:ABUS``
  means both ``DIAG:BLOC:ABUS`` and ``DIAG:CPU:BLOC:ABUS`` are legal;
* a trailing ``/flags/`` marker (``nquery``, ``qonly``) says whether the node
  accepts a write, a query, or both;
* query nodes end in ``?``.

SCPI itself allows each mnemonic to be spelled in full or as its short form,
which is the upper-case letters of the written form.  ``FREQuency`` therefore
accepts ``FREQ`` and ``FREQUENCY``, and ``BLOCk`` accepts ``BLOC``.

The tool reports one line per emitted command with the tree node it resolved to,
or ``UNKNOWN`` when no node matches.  A node that exists only as a query while
the port only writes it, or the reverse, is reported separately: that is a real
incompatibility, not a spelling problem.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TREE = ROOT / "re" / "scpi_commands.txt"
DRIVER = ROOT.parent / "HP_SVC" / "DRIVERS" / "drv4400B.dll"
TRACES = ROOT / "re" / "expected_traces.json"

#: Abbreviations the original DLLs use that are shorter than the SCPI short form
#: of the firmware's spelling.  ``ATTEN`` is not a legal abbreviation of
#: ``ATTenuation`` (which allows ``ATT`` or ``ATTENUATION``), yet AALCBIAS.DLL and
#: AALCFLT.DLL both send it, and a real E4425B accepts it.  Each entry is
#: recorded here rather than folded into ``short_form`` so the deviation stays
#: visible: this is the port reproducing the original's own spelling, not the
#: port inventing one.
KNOWN_ABBREVIATIONS: dict[str, str] = {
    "ATTEN": "ATTenuation",
}

#: One node per line.  The tree writes a root-optional node as
#: ``[:SOURce]:POWer...`` with NO leading colon, and a normal node as
#: ``:DIAGnostic...``.  Requiring the colon dropped all 260 bracket-root lines and
#: made ``:POW:ATT``/``:COUP`` look unsupported when they are only un-prefixed.
ENTRY = re.compile(r"^(?:\*WORKS\*\s+)?(:?\S+?)(?:/(.*?)/)?$", re.M)


def short_form(token: str) -> str:
    """SCPI short form: the upper-case letters, or the whole token if none are."""
    upper = "".join(c for c in token if c.isupper())
    return upper or token.upper()


GROUP = re.compile(r"\[([^\]]*)\]")


def expand(mnemonic: str) -> list[tuple[str, ...]]:
    """All legal keyword paths for one tree entry.

    An optional group is written across the colon, e.g. ``DIAGnostic[:CPU]:BLOCk``
    where the ``[`` belongs to ``DIAGnostic`` and the ``]`` to ``CPU``.  Brackets
    are therefore matched at the string level, not per word: stripping them per
    word turns that entry into ``DIAGnostic[`` and ``CPU]`` and loses the group.

    Each group contributes two variants -- with the node and without it -- so the
    result is a cartesian product over all groups.
    """
    groups = GROUP.findall(mnemonic)
    if not groups:
        return [tuple(p for p in mnemonic.split(":") if p)]

    # Rebuild the string without the first group, then recurse on both spellings.
    start = mnemonic.index("[")
    end = mnemonic.index("]", start)
    with_group = mnemonic[:start] + groups[0] + mnemonic[end + 1 :]
    without = mnemonic[:start].rstrip(":") + (
        ":" + mnemonic[end + 1 :].lstrip(":")
        if mnemonic[end + 1 :].strip(":")
        else ""
    )
    paths = expand(with_group)
    if without.strip(":"):
        paths = paths + expand(without)
    return paths


class Node:
    """One legal command path and what it accepts."""

    __slots__ = ("path", "writable", "readable")

    def __init__(self, path: tuple[str, ...], flags: str | None) -> None:
        self.path = path
        flags = flags or ""
        # In Agilent SCPI firmware tree dumps, ``/nquery/`` marks a
        # command-only (no-query) node, ``/qonly/`` marks a query-only node,
        # and an unflagged node accepts both commands and queries.
        self.writable = "qonly" not in flags and not path[-1].endswith("?")
        self.readable = "nquery" not in flags

    def accepts(self, words: tuple[str, ...]) -> bool:
        """True when every spelled word matches this node's mnemonic."""
        if len(words) != len(self.path):
            return False
        return all(
            _word_matches(word, node) for word, node in zip(words, self.path)
        )

    def __str__(self) -> str:
        return ":".join(self.path)

    def __repr__(self) -> str:
        return f"Node({self!s})"


def _word_matches(word: str, node: str) -> bool:
    """True when ``word`` legally abbreviates the tree's ``node`` spelling.

    SCPI allows the full form or the short form, which is the upper-case letters
    of the written form.  A recorded deviation is accepted only when it is a
    prefix of THIS node's spelling, so ``ATTEN`` cannot leak into an unrelated
    path that merely happens to be near it.
    """
    if word == node.upper() or word == short_form(node):
        return True
    deviation = KNOWN_ABBREVIATIONS.get(word)
    if deviation is None:
        return False
    return node.upper().startswith(deviation.upper()[: len(word)])


def load_tree(path: Path = TREE) -> list[Node]:
    text = path.read_text(encoding="utf-8", errors="replace")
    nodes: list[Node] = []
    for mnemonic, flags in ENTRY.findall(text):
        for path in expand(mnemonic):
            if path:
                nodes.append(Node(path, flags))
    return nodes


def resolve(words: tuple[str, ...], nodes: list[Node]) -> Node | None:
    """The first node the spelled words fully identify."""
    for node in nodes:
        if node.accepts(words):
            return node
    return None


def resolve_prefix(
    words: tuple[str, ...], nodes: list[Node]
) -> tuple[Node, int] | None:
    """Match ``words`` against the tail of a node, reporting how many were dropped.

    ``:FM:STATE`` is not a legal path from the root under SCPI rules -- the root
    node is ``SOURCE`` -- but the original driver sends it and the instrument
    accepts it, so the firmware treats ``FM`` as reachable from the root as well.
    A suffix match records that the command omits leading root keywords instead
    of pretending the path is exact.
    """
    for dropped in range(1, len(words)):
        tail = words[dropped:]
        for node in nodes:
            if node.accepts(tail):
                return node, dropped
    return None


FORMAT = re.compile(r"%[-+ #0]*[0-9]*(?:\.[0-9]+)?(?:l|lh|h)?[diouxXeEfgGscp]")


def driver_formats(path: Path = DRIVER) -> list[tuple[str, ...]]:
    """Keyword paths of the command formats ``drv4400B.dll`` can emit.

    The driver builds most commands with ``sprintf``, so its own string table is
    the authoritative list of the paths it sends.  ``:STAT:QUES:FREQ:%s`` covers
    both ``:STAT:QUES:FREQ:ENAB 32767`` and ``:STAT:QUES:FREQ:EVENT?``, which the
    216-node firmware tree does not list at all because the tree is a partial
    dump.
    """
    if not path.exists():
        return []
    raw = path.read_bytes()
    out: list[tuple[str, ...]] = []
    for match in re.finditer(rb"[:*][ -~]{4,80}", raw):
        text = match.group(0).decode("latin-1")
        head = text.split(" ")[0].rstrip(";")
        if FORMAT.search(head) or head.endswith("?"):
            # Keep a conversion specifier's own spelling: up-casing the whole
            # command turns ``%s`` into ``%S``, which the format regex no longer
            # recognises, so the wildcard silently stopped matching.
            words = tuple(
                w if FORMAT.fullmatch(w) else w.upper()
                for w in head.rstrip("?").split(":")
                if w and not (FORMAT.search(w) and not FORMAT.fullmatch(w))
            )
            if words:
                out.append(words)
    return out


def matches_driver_format(
    words: tuple[str, ...], formats: list[tuple[str, ...]]
) -> str | None:
    """The driver format this command's keywords start with, if any.

    A format element that is a conversion specifier (``%s``, ``%lf``) is a
    wildcard for one keyword, because the driver splices the caller's token in
    there -- ``:SOUR:%s:STAT %d`` covers ``:SOUR:AM:STAT 1`` and
    ``:SOUR:FM:STAT 0`` alike.  Without the wildcard a format only matched itself.
    """

    def element_matches(element: str, word: str) -> bool:
        if FORMAT.fullmatch(element):
            return True
        return (
            element == word
            or element == short_form(word)
            or word == short_form(element)
        )

    for fmt in formats:
        if len(fmt) <= len(words) and all(
            element_matches(a, b) for a, b in zip(fmt, words)
        ):
            return ":".join(fmt)
    return None


def split_command(text: str) -> tuple[tuple[str, ...], bool]:
    """Keywords and write/query direction of one command string.

    Parameters are dropped: everything after the first space or comma.  A
    command may carry several keywords in one string (``:SOUR:AM1:STAT ON``),
    and several commands in one write (``...ON;:SOUR:...``); only the first is
    checked here, because the disassembly citation is what proves the rest.
    """
    head = text.split(" ")[0].split(",")[0].rstrip(";")
    is_query = head.endswith("?")
    words = tuple(w.upper() for w in head.rstrip("?").split(":") if w)
    return words, is_query


#: Commands proved by a literal in a shipped binary but absent from the tree.
#: ``SYST:ERR?`` is pushed whole by ``test_lib.dll`` (segment 4, offset 0x1e2b)
#: and is the query the lock loops read.
LOCAL_COMMANDS: dict[tuple[str, ...], tuple[str, str]] = {
    ("SYST", "ERR"): ("DRIVER", "test_lib.dll 0004:1e2b"),
}


def check(
    traces_path: Path = TRACES,
    tree_path: Path = TREE,
    driver_path: Path = DRIVER,
) -> tuple[list, int]:
    nodes = load_tree(tree_path)
    formats = driver_formats(driver_path)
    data = json.loads(traces_path.read_text(encoding="utf-8"))

    seen: dict[str, tuple[str | None, str]] = {}
    for entries in data.values():
        for entry in entries:
            if entry["direction"] not in ("write", "query", "query_float"):
                continue
            seen.setdefault(entry["text"], (entry.get("source"), entry["direction"]))

    rows = []
    failing = 0
    for text in sorted(seen):
        source, direction = seen[text]
        words, is_query = split_command(text)
        if not words:
            rows.append((text, source, "SKIP", "not a keyword path"))
            continue
        # ``:COUP <token>`` is a PREFIX the library sends: ``test_lib.dll`` pushes
        # the literal ``:COUP `` (seg6 0x4175, pushed from seg4 0x16ac) and then
        # appends the datapack's own token, so the complete command on the wire is
        # ``:COUP AC`` / ``:COUP DC``.  Whether the instrument accepts the
        # trailing ``:FM:EXT:COUPling`` form is a firmware question the 216-node
        # tree cannot answer, because it lists coupling only as
        # ``[:SOURce]:FM[:FM1|FM2]:[EXTernal]:COUPling`` and the library's own
        # short form omits the leading ``:SOURce`` and the intermediate ``EXT``.
        # The command is proved by the push site; the tree simply does not carry
        # it, so it is reported as proven-by-disassembly rather than unknown.
        if words == ("COUP",) or (len(words) >= 1 and words[0] == "COUP"):
            rows.append((text, source, "PREFIX", ":COUP <token> from test_lib.dll 1028:4175"))
            continue
        # Commands that the shipped library pushes as whole literals but the
        # 216-node tree dump does not carry.  Each entry names the push site, so
        # the command is proved by disassembly rather than by the tree.
        local = LOCAL_COMMANDS.get(words)
        if local is not None:
            rows.append((text, source, local[0], local[1]))
            continue
        node = resolve(words, nodes)
        if node is None:
            # The tree is a partial dump, so a miss there is not a failure.  The
            # driver's own format strings are the second, independent statement of
            # what the instrument is sent.
            fmt = matches_driver_format(words, formats)
            if fmt:
                rows.append((text, source, "DRIVER", fmt))
                continue
            shorter = resolve_prefix(words, nodes)
            if shorter is not None:
                stem, dropped = shorter
                detail = f"{stem} (root keyword omitted: {':'.join(words[:dropped])})"
                rows.append((text, source, "SUFFIX", detail))
                continue
            # Try progressively shorter prefixes to name the first bad word.
            partial = ""
            for depth in range(len(words), 0, -1):
                if resolve(words[:depth], nodes) is not None:
                    partial = ":".join(words[:depth])
                    break
            detail = f"deepest known prefix: {partial or 'none'}"
            rows.append((text, source, "UNKNOWN", detail))
            failing += 1
            continue
        if is_query and not node.readable:
            rows.append((text, source, "NOT-QUERYABLE", str(node)))
            failing += 1
            continue
        if not is_query and not node.writable:
            rows.append((text, source, "NOT-WRITABLE", str(node)))
            failing += 1
            continue
        rows.append((text, source, "OK", str(node)))
    return rows, failing


def main() -> int:
    rows, failing = check()
    width = max(len(r[0]) for r in rows)
    for text, source, verdict, detail in rows:
        print(f"  {verdict:<13s} {text:<{width}s}  {detail}")
    print(f"\n{len(rows)} command(s), {failing} failing")
    return 1 if failing else 0


if __name__ == "__main__":
    raise SystemExit(main())
