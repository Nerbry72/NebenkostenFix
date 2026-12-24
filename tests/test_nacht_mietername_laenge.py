"""Mieter und Verträge: Mietername länger als die Spalte.

``tenants.name`` ist ``String(100)`` (models.py).
POST und PUT /api/tenants prüften aber mit ``maxlaenge=200``. SQLite setzt die
Länge nicht durch und speicherte still 101 bis 200 Zeichen; andere Felder
folgen der Spalte (Zahlungsart: String(50), Zählerort: 101 Zeichen werden
abgewiesen, tests/test_zaehler_bearbeiten.py).
Erwartet: 400 am Feld ``name``, nichts gespeichert. Alle Daten erfunden.
"""

from __future__ import annotations

from datetime import date

from nebenkostenfix.models import Tenant, db
from tests import billing_factories as f

ZU_LANG = 'Mieterin ' + 'X' * 92  # 101 Zeichen


def test_spalte_hat_100_zeichen():
    assert Tenant.__table__.c.name.type.length == 100
    assert len(ZU_LANG) == 101


def test_neuer_mieter_mit_zu_langem_namen_wird_abgewiesen(auth_client, app_ctx):
    wohnung = f.apt(f.house('Testhaus Langweg'), 'W1', 50)

    antwort = auth_client.post('/api/tenants', data={
        'apartment_id': str(wohnung.id), 'name': ZU_LANG, 'move_in_date': '2025-01-01'})

    assert Tenant.query.count() == 0, 'Name mit 101 Zeichen in String(100) gespeichert'
    assert antwort.status_code == 400
    assert antwort.get_json()['feld'] == 'name'


def test_umbenennen_auf_zu_langen_namen_wird_abgewiesen(auth_client, app_ctx):
    mieter = f.tenant(f.apt(f.house('Testhaus Langweg'), 'W1', 50), 'Mieter Kurz',
                      date(2025, 1, 1))

    antwort = auth_client.put(f'/api/tenants/{mieter.id}', json={'name': ZU_LANG})

    db.session.expire_all()
    assert db.session.get(Tenant, mieter.id).name == 'Mieter Kurz'
    assert antwort.status_code == 400
    assert antwort.get_json()['feld'] == 'name'
