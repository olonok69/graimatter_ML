"""A harmless stand-in for code hidden in a model file.

A real attacker's file would open a reverse shell or read credentials when it
is loaded (MITRE ATLAS AML.CS0031). This one only writes a line to ``LOG`` and
hands back the genuine model, so the file still predicts exactly as before.

Walkthrough: Demo guide §4.3 (docs/guide/Demo_Guide_EN.md).
"""

from __future__ import annotations

# Where the "payload" writes, so the demo can show that it ran.
LOG: list[str] = []


# What runs while the file loads: record the message, then return the genuine model.
def run_then_return(message: str, model):
    LOG.append(message)
    return model


class Trojan:
    """Pickles as "call run_then_return(message, model)" instead of as the model."""

    # Keep the real model and the message to log.
    def __init__(self, model, message: str) -> None:
        self.model = model
        self.message = message

    def __reduce__(self):
        # pickle stores this (callable, args) pair; pickle.loads() calls it to rebuild the object.
        return run_then_return, (self.message, self.model)
