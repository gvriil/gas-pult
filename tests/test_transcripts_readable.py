"""Журнал, который пульту не прочесть (права пространства сбились, 18.12), — как будто его нет: ``current`` берёт
последний читаемый, а не роняет панель ошибкой «Permission denied»."""

import os

import pytest

from gas_pult import transcripts

SID = "0000aaaa-1111-4bbb-8ccc-222233334444"


@pytest.mark.skipif(os.geteuid() == 0, reason="root читает всё")
def test_unreadable_log_is_skipped(tmp_path):
    home = tmp_path / "claude"
    d = transcripts.project_dir("/srv/x/projects/a", home)
    d.mkdir(parents=True)
    old, new = d / "old.jsonl", d / f"{SID}.jsonl"
    old.write_text('{"type":"user"}\n')
    new.write_text('{"type":"user"}\n')
    os.utime(old, (1, 1))
    os.chmod(new, 0)
    try:
        assert transcripts.current("/srv/x/projects/a", home) == old           # свежий не прочесть — прежний
        assert transcripts.current("/srv/x/projects/a", home, SID) is None     # по метке — «журнала нет»
        os.chmod(new, 0o600)
        assert transcripts.current("/srv/x/projects/a", home) == new
    finally:
        os.chmod(new, 0o600)
