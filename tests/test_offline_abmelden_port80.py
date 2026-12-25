"""Servermodus, Menü „Abmelden“ ohne Verbindung: Ist die Adresse mit
ausdrücklichem Standardport eingetragen (``http://host:80``), blieb das
Gerätetoken im Schlüsselbund stehen.

Beim Verbinden übernimmt ``server_pruefen`` die eine Weiterleitung
http → https; das Token liegt danach unter ``https://host``. Die
Offline-Abmeldung bildete die https-Form aber als
``_nach_https(eingetragen, 'https://' + netloc)``; mit ``netloc = host:80``
ergab das ``https://host:80`` -> Port 80 != 443 -> None. Abgemeldet wurde nur
``http://host:80``, wo kein Token liegt: Die App meldete „nicht angemeldet“,
das Token blieb, der nächste Start meldete still wieder an.

Gegenproben: Bei einem anderen Port übernimmt die Prüfung keine Weiterleitung,
also wird dort auch kein Token unter ``https://host`` angefasst.

Kein Netz: pywebview ist nachgebaut wie in ``tests/test_desktop.py``,
``server_pruefen`` meldet offline, ``_geraete_post`` wird nur aufgezeichnet.
Alle Daten sind fiktiv.
"""

from __future__ import annotations

import pytest

import desktop
from nebenkostenfix import windows_ordner
from tests.test_desktop import _menuepunkt, lokal, servermodus  # noqa: F401 -- Fixtures
from tests.test_desktop_angemeldet import Attrappe, _plattform_fest, _sofort  # noqa: F401

HOST = 'nk.beispiel.test'
TOKEN = 'nkg_fiktiv'  # kurz und ohne Zufallsteil: gitleaks hält es nicht für ein Geheimnis


def _offline_abmelden(servermodus, monkeypatch, eingetragen, gespeichert_unter):
    """Startet den Servermodus offline mit ``eingetragen``, legt das Token unter
    ``gespeichert_unter`` ab und wählt „Abmelden“. Gibt Schlüsselbund,
    Meldungen und die Widerruf-Aufrufe (Basis, Pfad, Daten) zurück."""
    _, gestartet = servermodus
    monkeypatch.setattr(desktop, 'server_pruefen',
                        lambda *_, **__: (False, desktop.NICHT_ERREICHBAR, None))
    windows_ordner.einstellungen_schreiben(server=eingetragen)
    attrappe = Attrappe()
    attrappe.set_password(desktop.DIENST, gespeichert_unter, TOKEN)
    monkeypatch.setattr(desktop, '_systembackend', lambda: attrappe)
    posts = []

    def geraete_post(basis, pfad, daten, zeit=10):
        posts.append((basis, pfad, daten))
        return 0, {}

    monkeypatch.setattr(desktop, '_geraete_post', geraete_post)
    meldungen = []
    monkeypatch.setattr(desktop, '_meldung', lambda text, **_: meldungen.append(text))
    monkeypatch.setattr(desktop.threading, 'Thread', _sofort)
    assert desktop.main([]) == 0
    _menuepunkt(gestartet, 'Abmelden')()
    return attrappe, meldungen, posts


def test_port_80_loescht_das_token_der_uebernommenen_https_adresse(servermodus, monkeypatch):
    """Der gemeldete Fall: http://host:80 eingetragen, Token unter https://host."""
    attrappe, meldungen, posts = _offline_abmelden(
        servermodus, monkeypatch, f'http://{HOST}:80', f'https://{HOST}')
    assert attrappe.daten == {}, (
        f'Offline-Abmeldung bei http://{HOST}:80 ließ das Gerätetoken unter '
        f'https://{HOST} im Schlüsselbund stehen; Meldung: {meldungen}')
    assert meldungen == [desktop.LOKAL_ABGEMELDET]
    assert posts == [(f'https://{HOST}', '/api/geraete/widerrufen', {'token': TOKEN})]


def test_port_80_loescht_das_token_der_eingetragenen_adresse(servermodus, monkeypatch):
    attrappe, meldungen, posts = _offline_abmelden(
        servermodus, monkeypatch, f'http://{HOST}:80', f'http://{HOST}:80')
    assert attrappe.daten == {}
    assert meldungen == [desktop.LOKAL_ABGEMELDET]
    assert [basis for basis, _, _ in posts] == [f'http://{HOST}:80']


@pytest.mark.parametrize('eingetragen', ['http://[2001:db8::1]:80', 'http://[2001:db8::1]'])
def test_ipv6_loescht_das_token_der_uebernommenen_https_adresse(servermodus, monkeypatch,
                                                                eingetragen):
    attrappe, meldungen, posts = _offline_abmelden(
        servermodus, monkeypatch, eingetragen, 'https://[2001:db8::1]')
    assert attrappe.daten == {}, f'{eingetragen}: Token blieb stehen; Meldung: {meldungen}'
    assert meldungen == [desktop.LOKAL_ABGEMELDET]
    assert [basis for basis, _, _ in posts] == ['https://[2001:db8::1]']


@pytest.mark.parametrize('eingetragen', [f'http://{HOST}:8080', f'https://{HOST}:8443'])
def test_ein_anderer_port_laesst_das_token_unter_https_host_stehen(servermodus, monkeypatch,
                                                                   eingetragen):
    """Gegenprobe: Hier übernimmt die Prüfung keine Weiterleitung nach
    https://host, das Token dort gehört nicht zu dieser Adresse."""
    attrappe, meldungen, posts = _offline_abmelden(
        servermodus, monkeypatch, eingetragen, f'https://{HOST}')
    assert attrappe.daten == {(desktop.DIENST, f'https://{HOST}'): TOKEN}
    assert meldungen == [desktop.NICHT_ANGEMELDET]
    assert posts == []


def test_ohne_port_bleibt_es_wie_bisher(servermodus, monkeypatch):
    attrappe, meldungen, posts = _offline_abmelden(
        servermodus, monkeypatch, f'http://{HOST}', f'https://{HOST}')
    assert attrappe.daten == {}
    assert meldungen == [desktop.LOKAL_ABGEMELDET]
    assert [basis for basis, _, _ in posts] == [f'https://{HOST}']
