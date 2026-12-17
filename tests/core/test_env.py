"""The .env loader: comments, quotes, export, and variables that are already set."""
import os

from atal.env import load_env_file


def test_inline_comments_are_not_part_of_the_value(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("OLLAMA_BASE_URL=http://localhost:11434/v1     # or the GPU box\n"
                 "LLM_RPM=60\t# pacing\n"
                 'QUOTED="keeps # this"\n'
                 "HASH_IN_VALUE=abc#def\n")
    for key in ("OLLAMA_BASE_URL", "LLM_RPM", "QUOTED", "HASH_IN_VALUE"):
        monkeypatch.delenv(key, raising=False)
    load_env_file(f)
    assert os.environ["OLLAMA_BASE_URL"] == "http://localhost:11434/v1"
    assert os.environ["LLM_RPM"] == "60"
    assert os.environ["QUOTED"] == "keeps # this"
    assert os.environ["HASH_IN_VALUE"] == "abc#def"


def test_quoted_values_end_at_the_closing_quote(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text('A="abc" # comment\n'
                 'B="abc # def" # comment\n'
                 "C='single'  # comment\n"
                 "D= # only a comment\n"
                 'E=""\n')
    for key in "ABCDE":
        monkeypatch.delenv(key, raising=False)
    load_env_file(f)
    assert os.environ["A"] == "abc"
    assert os.environ["B"] == "abc # def"
    assert os.environ["C"] == "single"
    assert os.environ["D"] == ""
    assert os.environ["E"] == ""
