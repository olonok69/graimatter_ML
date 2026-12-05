"""Read the imports a pickle would make, without loading it.

Loading a pickle (``.pkl``, and ``.joblib``, which is built on it) runs whatever
callables the file names. A scanner walks the opcodes and lists every
``module.name`` the file would import; anything outside an allow list means
the file can run code nobody approved. This is what tools such as picklescan
and the Hugging Face hub scanner do. It catches code in the file, not a
backdoor in the weights: a backdoored model imports exactly what a clean one
does. Formats that hold only tensors (safetensors, ONNX without custom
operators) remove the problem instead of scanning for it.

Walkthrough: Demo guide §4.3 (docs/guide/Demo_Guide_EN.md).
"""

from __future__ import annotations

import pickletools
from pathlib import Path

# What a scikit-learn forest pickled with numpy needs, and nothing else.
ALLOWED_PREFIXES = ("sklearn.", "numpy.", "numpy")
ALLOWED_EXACT = {("_codecs", "encode"), ("copyreg", "_reconstructor"), ("builtins", "object")}

# The pickle opcodes that push a text string onto the stack.
_STRING_OPS = {"SHORT_BINUNICODE", "BINUNICODE", "BINUNICODE8", "UNICODE", "SHORT_BINSTRING", "BINSTRING", "STRING"}


def imports(data: bytes) -> list[tuple[str, str]]:
    """Every (module, name) the pickle would import, in order, without running it."""
    # found: the imports seen so far; memo: strings the pickle stored for later reuse, by number;
    # last: the most recent string pushed (None after any other opcode).
    found: list[tuple[str, str]] = []
    strings: list[str] = []  # recent string pushes, enough for STACK_GLOBAL
    memo: dict[int, str] = {}
    next_memo = 0  # MEMOIZE numbers every object it stores, strings or not
    last: str | None = None
    # genops() decodes the file one opcode at a time WITHOUT executing anything.
    for opcode, arg, _ in pickletools.genops(data):
        name = opcode.name
        # GLOBAL and INST carry "module name" in their argument (older protocols).
        if name == "GLOBAL" or name == "INST":
            module, _, attr = str(arg).partition(" ")
            found.append((module, attr))
            last = None
        # A string was pushed: remember it (it may be a module or attribute name for STACK_GLOBAL).
        elif name in _STRING_OPS:
            last = str(arg)
            strings.append(last)
        # MEMOIZE stores the top object under the next free number; keep it if it is a string.
        elif name == "MEMOIZE":
            if last is not None:
                memo[next_memo] = last
            next_memo += 1
        # PUT opcodes store the top object under an explicit number.
        elif name in ("BINPUT", "LONG_BINPUT", "PUT"):
            if last is not None:
                memo[int(arg)] = last
        # GET opcodes push a stored object again; if it was a string, treat it as pushed now.
        elif name in ("BINGET", "LONG_BINGET", "GET"):
            last = memo.get(int(arg))
            if last is not None:
                strings.append(last)
        # Protocol 4+: STACK_GLOBAL imports the last two strings pushed (directly or from the memo).
        elif name == "STACK_GLOBAL":
            if len(strings) >= 2:
                found.append((strings[-2], strings[-1]))
            last = None
        else:
            last = None
    return found


# True for anything under sklearn or numpy, plus the three helpers a numpy pickle needs.
def allowed(module: str, attr: str) -> bool:
    return module.startswith(ALLOWED_PREFIXES) or (module, attr) in ALLOWED_EXACT


def scan(path: Path) -> dict:
    """List the imports outside the allow list. ``safe`` is True when there are none."""
    # Every import outside the allow list, written as "module.name"; the file is safe only if there are none.
    found = imports(path.read_bytes())
    unexpected = sorted({f"{module}.{attr}" for module, attr in found if not allowed(module, attr)})
    return {"imports": len(set(found)), "unexpected": unexpected, "safe": not unexpected}
