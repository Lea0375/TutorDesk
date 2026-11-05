import os
import pytest
from scripts.session_key import ensure_session_key


def test_development_key_is_persistent_private_and_not_printed(tmp_path,monkeypatch,capsys):
    monkeypatch.delenv('TUTORDESK_SECRET_KEY',raising=False)
    ensure_session_key(tmp_path)
    first=os.environ['TUTORDESK_SECRET_KEY']
    assert len(first)>=32
    monkeypatch.delenv('TUTORDESK_SECRET_KEY')
    ensure_session_key(tmp_path)
    assert os.environ['TUTORDESK_SECRET_KEY']==first
    assert (tmp_path/'.env').stat().st_mode & 0o777 == 0o600
    assert first not in capsys.readouterr().out


def test_short_development_key_is_rejected(tmp_path,monkeypatch):
    monkeypatch.setenv('TUTORDESK_SECRET_KEY','short')
    with pytest.raises(ValueError):ensure_session_key(tmp_path)
