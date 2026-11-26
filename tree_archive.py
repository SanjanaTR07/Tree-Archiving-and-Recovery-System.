#!/usr/bin/env python3
"""
Museum Tree Archiving & Recovery System
=======================================

Saves a binary tree of labeled nodes to text and rebuilds the *identical* tree
from that text alone, including which child slots are empty.

MTREE v1 SERIALIZATION FORMAT
-----------------------------
Plain UTF-8 text, one record per line, '\n' line endings:

    MTREE 1                 <- magic + version
    nodes <N>               <- number of labeled nodes (0..2000)
    N <len>:<label>         <- a node, in PREORDER (node, left subtree, right subtree)
    -                       <- an ABSENT child slot (explicit empty marker)
    ...
    end <crc32 hex, 8 chars>

Rules
  * Every node is followed by exactly two subtrees (left, then right); an absent
    subtree is written as '-'. A tree with N nodes therefore has
    exactly N 'N' lines and N+1 '-' lines. This is what makes left-only and
    right-only children unambiguous (the old format dropped these markers).
  * Labels are length-prefixed, so they may contain spaces, ':', '-', '#', etc.
    Labels must be 1..80 chars and contain no newline characters.
  * CRC32 covers every line between the 'nodes' line and 'end' line (joined by
    '\n'), so silent edits of a label are caught as well as structural damage.
  * An empty tree is: header, 'nodes 0', a single '-', and the end line.

Nested input notation (for creating trees on the command line)
    A(B(#,D),C)    node(left,right); '#' = absent; a bare label is a leaf.
    Labels in this notation cannot contain  ( ) , #  or leading/trailing spaces.
"""
import argparse
import sys
import zlib

MAX_NODES = 2000
MAX_LABEL = 80
MAGIC = "MTREE 1"


class Node:
    __slots__ = ("label", "left", "right")

    def __init__(self, label, left=None, right=None):
        self.label, self.left, self.right = label, left, right


class FormatError(ValueError):
    """Raised for malformed, incomplete or corrupted export text."""


# ----------------------------------------------------------------- traversal
def preorder(root):
    out, stack = [], [root]
    while stack:
        n = stack.pop()
        if n:
            out.append(n.label)
            stack.append(n.right)
            stack.append(n.left)
    return out


def inorder(root):
    out, stack, n = [], [], root
    while stack or n:
        while n:
            stack.append(n)
            n = n.left
        n = stack.pop()
        out.append(n.label)
        n = n.right
    return out


def count_nodes(root):
    return len(preorder(root))


def same_shape(a, b):
    """Exact structural + label equality (iterative, safe for deep trees)."""
    stack = [(a, b)]
    while stack:
        x, y = stack.pop()
        if x is None and y is None:
            continue
        if x is None or y is None or x.label != y.label:
            return False
        stack.append((x.left, y.left))
        stack.append((x.right, y.right))
    return True


# ------------------------------------------------------------------- display
def render(root):
    """Indented view. +-L / +-R show the slot; (empty) marks an absent child of
    a node that has at least one child (a leaf's two empties are implied)."""
    if root is None:
        return "(empty tree)"
    lines, stack = [], [(root, 0, "")]
    while stack:
        n, depth, tag = stack.pop()
        if n == "EMPTY":
            lines.append("    " * depth + tag + " (empty)")
            continue
        lines.append(n.label if not tag else "    " * depth + tag + " " + n.label)
        if n.left or n.right:
            stack.append((n.right or "EMPTY", depth + 1, "+-R:"))
            stack.append((n.left or "EMPTY", depth + 1, "+-L:"))
    return "\n".join(lines)


def report(title, root):
    return (f"--- {title} ---\n{render(root)}\n"
            f"preorder : {preorder(root)}\ninorder  : {inorder(root)}\n"
            f"nodes    : {count_nodes(root)}")


# ------------------------------------------------------------- construction
def parse_nested(text):
    """Build a tree from 'A(B(#,D),C)' notation."""
    s, pos = text.strip(), 0
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 10000))

    def err(msg):
        raise ValueError(f"nested notation error at position {pos}: {msg}")

    def node():
        nonlocal pos
        while pos < len(s) and s[pos] == " ":
            pos += 1
        if pos < len(s) and s[pos] == "#":
            pos += 1
            return None
        start = pos
        while pos < len(s) and s[pos] not in "(),#":
            pos += 1
        label = s[start:pos].strip()
        if not label:
            err("expected a label")
        n = Node(label)
        if pos < len(s) and s[pos] == "(":
            pos += 1
            n.left = node()
            if pos >= len(s) or s[pos] != ",":
                err("expected ','")
            pos += 1
            n.right = node()
            if pos >= len(s) or s[pos] != ")":
                err("expected ')'")
            pos += 1
        return n

    if not s:
        return None
    root = node()
    if pos != len(s):
        err("unexpected trailing text")
    if count_nodes(root) > MAX_NODES:
        raise ValueError(f"tree exceeds {MAX_NODES} nodes")
    return root


# ------------------------------------------------------------ serialization
def serialize(root):
    n = count_nodes(root)
    if n > MAX_NODES:
        raise ValueError(f"tree has {n} nodes; limit is {MAX_NODES}")
    body, stack = [], [root]
    while stack:
        x = stack.pop()
        if x is None:
            body.append("-")
            continue
        if not (1 <= len(x.label) <= MAX_LABEL) or "\n" in x.label or "\r" in x.label:
            raise ValueError(f"invalid label {x.label!r} (1-{MAX_LABEL} chars, no newlines)")
        body.append(f"N {len(x.label)}:{x.label}")
        stack.append(x.right)
        stack.append(x.left)
    crc = zlib.crc32("\n".join([f"nodes {n}"] + body).encode("utf-8")) & 0xFFFFFFFF
    return "\n".join([MAGIC, f"nodes {n}"] + body + [f"end {crc:08x}"]) + "\n"


def deserialize(text):
    """Rebuild a tree from MTREE v1 text; raises FormatError with an explanation."""
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines:
        raise FormatError("empty input")
    if lines[0] != MAGIC:
        raise FormatError(f"line 1: expected header '{MAGIC}', found {lines[0][:40]!r}")
    if len(lines) < 2 or not lines[1].startswith("nodes "):
        raise FormatError("line 2: missing 'nodes <count>' line (truncated export?)")
    try:
        declared = int(lines[1][6:])
    except ValueError:
        raise FormatError(f"line 2: node count is not a number: {lines[1][6:]!r}")
    if not 0 <= declared <= MAX_NODES:
        raise FormatError(f"line 2: node count {declared} outside 0..{MAX_NODES}")

    root, stack, nodes, done, i = None, [], 0, False, 2
    # stack frames are [node, next_slot] where next_slot 0=left, 1=right
    while i < len(lines):
        ln, line = i + 1, lines[i]
        if line.startswith("end "):
            break
        if done:
            raise FormatError(f"line {ln}: extra data after the tree is complete "
                              f"(expected 'end' line, found {line[:30]!r})")
        if line == "-":
            child = None
        elif line.startswith("N "):
            head, sep, rest = line[2:].partition(":")
            if not sep or not head.isdigit():
                raise FormatError(f"line {ln}: node record must look like 'N <len>:<label>'")
            size = int(head)
            if size < 1 or size > MAX_LABEL:
                raise FormatError(f"line {ln}: label length {size} outside 1..{MAX_LABEL}")
            if len(rest) != size:
                raise FormatError(f"line {ln}: label length is {len(rest)} but record says {size}")
            nodes += 1
            if nodes > declared:
                raise FormatError(f"line {ln}: more nodes than the declared {declared}")
            child = Node(rest)
        else:
            raise FormatError(f"line {ln}: unrecognised record {line[:30]!r}")

        if root is None and not stack:
            root = child
            if child is None:
                done = True
        else:
            frame = stack[-1]
            if frame[1] == 0:
                frame[0].left = child
            else:
                frame[0].right = child
            frame[1] += 1
        if child is not None:
            stack.append([child, 0])
        while stack and stack[-1][1] == 2:
            stack.pop()
        if root is not None or child is None:
            if not stack:
                done = True
        i += 1

    if i >= len(lines):
        raise FormatError("missing 'end' line: export is truncated")
    if not done:
        raise FormatError(f"line {i + 1}: tree is incomplete - {len(stack)} node(s) still "
                          f"missing child slots (truncated or records deleted)")
    if nodes != declared:
        raise FormatError(f"declared {declared} nodes but found {nodes}")
    if i != len(lines) - 1:
        raise FormatError(f"line {i + 2}: unexpected data after 'end' line")
    try:
        want = int(lines[i][4:], 16)
    except ValueError:
        raise FormatError(f"line {i + 1}: checksum is not valid hex")
    got = zlib.crc32("\n".join(lines[1:i]).encode("utf-8")) & 0xFFFFFFFF
    if want != got:
        raise FormatError(f"checksum mismatch (file says {want:08x}, content gives {got:08x}): "
                          f"data was altered or corrupted")
    return root


# ---------------------------------------------------------------------- CLI
def cmd_demo(_):
    spec = "Curator(Archivist(#,Registrar(Guide,#)),Director(#,Trustee))"
    print("=== DEMO 1: the statement's example ===")
    run_roundtrip(parse_nested("A(B(#,D),C)"))
    print("\n=== DEMO 2: unseen tree:", spec, "===")
    run_roundtrip(parse_nested(spec))
    print("\n=== DEMO 3: damaged exports are rejected ===")
    good = serialize(parse_nested(spec))
    lines = good.split("\n")
    damages = {
        "truncated (last 4 lines cut)": "\n".join(lines[:-5]) + "\n",
        "an empty marker '-' deleted": "\n".join(lines[:5] + lines[6:]),
        "label silently edited": good.replace("Guide", "Guyde"),
        "wrong header": good.replace("MTREE 1", "MTREE 9"),
    }
    for name, bad in damages.items():
        try:
            deserialize(bad)
            print(f"[!] {name}: ACCEPTED (should not happen)")
        except FormatError as e:
            print(f"[rejected] {name}\n           reason: {e}")



def link_table(root):
    """Every node's links, by preorder number: (no, label, left no or '-', right no or '-')."""
    order, stack = {}, [root]
    nodes = []
    while stack:
        n = stack.pop()
        if n:
            order[id(n)] = len(nodes)
            nodes.append(n)
            stack.append(n.right)
            stack.append(n.left)
    ref = lambda c: order[id(c)] if c else "-"
    return [(order[id(n)], n.label, ref(n.left), ref(n.right)) for n in nodes]


def show_links(table):
    out = ["  no  label        left  right"]
    for no, label, l, r in table:
        out.append(f"  {no:<3} {label:<12} {str(l):<5} {str(r)}")
    return "\n".join(out)


def cmd_roundtrip(a):
    text_in = a.tree if a.tree else input("Enter a tree, e.g. A(B(#,D),C)  (# = no child): ")
    try:
        root = parse_nested(text_in)
    except ValueError as e:
        print("Could not read that tree:", e)
        return 1
    print("STEP 1 - ORIGINAL TREE (in memory)")
    print(report("ORIGINAL", root))
    before = link_table(root)
    print("\nLinks of the original:\n" + show_links(before))
    text = serialize(root)
    print("\nSTEP 2 - EXPORTED TEXT (this is all that is saved)\n" + text, end="")
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print(f"(also written to {a.out})")
    root = None  # clear the in-memory tree
    print("\nSTEP 3 - IN-MEMORY TREE CLEARED. Rebuilding from the text only...")
    try:
        restored = deserialize(text)
    except FormatError as e:
        print("REJECTED:", e)
        return 1
    print("\nSTEP 4 - RESTORED TREE")
    print(report("RESTORED", restored))
    after = link_table(restored)
    print("\nLinks of the restored tree:\n" + show_links(after))
    print("\nSTEP 5 - VERIFY")
    print("  same shape and links as original :", before == after)
    print("  missing branches preserved       :", before == after)
    return 0 if before == after else 1


def run_roundtrip(root):
    print(report("ORIGINAL", root))
    text = serialize(root)
    print("\n--- EXPORTED TEXT ---\n" + text, end="")
    del root  # clear the in-memory object; only the text survives
    restored = deserialize(text)
    print("\n" + report("RESTORED (from text only)", restored))
    again = serialize(restored)
    print("\nre-export identical to export:", again == text)
    return restored


def main(argv=None):
    p = argparse.ArgumentParser(description="Museum tree archive/restore tool")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="run the full demonstration").set_defaults(fn=cmd_demo)
    rt = sub.add_parser("roundtrip", help="give a tree: export, clear memory, restore, verify")
    rt.add_argument("tree", nargs="?", help="e.g. 'A(B(#,D),C)'; omit to be asked")
    rt.add_argument("-o", "--out", help="also save the export text to this file")
    rt.set_defaults(fn=cmd_roundtrip)
    e = sub.add_parser("export", help="build from nested notation and write export file")
    e.add_argument("tree", help="e.g. 'A(B(#,D),C)'")
    e.add_argument("-o", "--out", required=True)
    r = sub.add_parser("restore", help="read an export file, validate and display it")
    r.add_argument("file")
    a = p.parse_args(argv)
    if a.cmd == "export":
        root = parse_nested(a.tree)
        print(report("TREE", root))
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(serialize(root))
        print(f"\nwritten to {a.out}")
    elif a.cmd == "restore":
        with open(a.file, encoding="utf-8", newline="") as f:
            text = f.read()
        try:
            print(report("RESTORED", deserialize(text)))
        except FormatError as ex:
            print(f"REJECTED: {ex}")
            return 1
    else:
        return a.fn(a) or 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
