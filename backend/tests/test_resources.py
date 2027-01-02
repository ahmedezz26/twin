"""Tests for resources.py, which loads what the twin knows about its owner."""

import importlib

import resources


def test_profile_data_loads_from_any_working_directory(monkeypatch, tmp_path):
    # Start "the server" from a different folder than backend/
    monkeypatch.chdir(tmp_path)

    importlib.reload(resources)  # re-run the module's file loading from the new folder

    assert resources.facts["name"]
    assert resources.profile
    assert resources.answers
    assert resources.style
