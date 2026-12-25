"""Программы пространства, кроме Claude: у каждой свои окно, команда и вход (Gemini — space_agy, Codex — space_codex).

Один словарь на все места, где открывают или возобновляют окно: метка → модуль с ``new_window`` и ``command``."""
from __future__ import annotations

from gas_pult import space_agy, space_codex

ALT_AGENTS = {space_agy.MARK: space_agy, space_codex.MARK: space_codex}
