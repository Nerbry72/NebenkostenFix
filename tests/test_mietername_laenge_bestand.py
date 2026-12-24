"""Mietername und Spaltenlänge: Bestand, Tabellenimport und Formular.

``tenants.name`` ist ``String(100)``. Bis zur Angleichung ließ die Prüfung
200 Zeichen zu, und SQLite hat sie gespeichert. Diese Tests legen fest:

* Ein Mieter, der schon 101 bis 200 Zeichen im Namen hat, bleibt
  bearbeitbar. Das Formular schickt den Namen bei jedem Speichern mit; der
  unveränderte Altname geht durch, sonst scheiterte jede Änderung (etwa am
  Auszugsdatum) mit 400.
* Ein geänderter Name muss in die Spalte passen, auch beim Bestandsmieter.
* Genau 100 Zeichen sind erlaubt.
* Der Tabellenimport legt keinen Mieter mit zu langem Namen an.
* Das Eingabefeld im Formular begrenzt auf 100 Zeichen.

Alle Daten erfunden.
"""

from __future__ import annotations

import io
import re
from datetime import date
from pathlib import Path

from nebenkostenfix.models import Tenant, db
from tests import billing_factories as f

ALTNAME = 'Erbengemeinschaft Beispiel ' + 'Y' * 123  # 150 Zeichen
GENAU_100 = 'Mieter ' + 'Z' * 93


def test_testdaten_haben_die_gedachte_laenge():
    assert len(ALTNAME) == 150
    assert len(GENAU_100) == 100


def _bestandsmieter():
    mieter = f.tenant(f.apt(f.house('Testhaus Altbestand'), 'W1', 50), 'Platzhalter',
                      date(2024, 1, 1))
    # So steht es in einem Bestand, der unter der alten Grenze angelegt wurde.
    mieter.name = ALTNAME
    db.session.commit()
    return mieter


def test_bestandsmieter_mit_langem_namen_bleibt_bearbeitbar(auth_client, app_ctx):
    mieter = _bestandsmieter()

    # Wie das Formular: Name und Wohnung gehen immer mit.
    antwort = auth_client.put(f'/api/tenants/{mieter.id}', data={
        'name': ALTNAME, 'apartment_id': str(mieter.apartment_id),
        'move_in_date': '2024-01-01', 'move_out_date': '2025-06-30'})

    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    db.session.expire_all()
    gespeichert = db.session.get(Tenant, mieter.id)
    assert gespeichert.move_out_date == date(2025, 6, 30)
    assert gespeichert.name == ALTNAME


def test_bestandsmieter_neuer_zu_langer_name_wird_abgewiesen(auth_client, app_ctx):
    mieter = _bestandsmieter()
    anders = ALTNAME[:-1] + 'Q'

    antwort = auth_client.put(f'/api/tenants/{mieter.id}', data={
        'name': anders, 'apartment_id': str(mieter.apartment_id),
        'move_in_date': '2024-01-01', 'move_out_date': '2025-06-30'})

    assert antwort.status_code == 400
    assert antwort.get_json()['feld'] == 'name'
    db.session.expire_all()
    gespeichert = db.session.get(Tenant, mieter.id)
    assert gespeichert.name == ALTNAME
    assert gespeichert.move_out_date is None


def test_bestandsmieter_darf_auf_kurzen_namen_umbenannt_werden(auth_client, app_ctx):
    mieter = _bestandsmieter()

    antwort = auth_client.put(f'/api/tenants/{mieter.id}', json={'name': 'Mieterin Kurz'})

    assert antwort.status_code == 200
    db.session.expire_all()
    assert db.session.get(Tenant, mieter.id).name == 'Mieterin Kurz'


def test_genau_100_zeichen_sind_erlaubt(auth_client, app_ctx):
    wohnung = f.apt(f.house('Testhaus Grenze'), 'W1', 50)

    antwort = auth_client.post('/api/tenants', data={
        'apartment_id': str(wohnung.id), 'name': GENAU_100, 'move_in_date': '2025-01-01'})

    assert antwort.status_code == 201
    assert Tenant.query.one().name == GENAU_100


def _csv(*zeilen: str) -> bytes:
    return ('﻿' + '\r\n'.join(zeilen) + '\r\n').encode('utf-8')


def test_tabellenimport_weist_zu_langen_mieternamen_ab(auth_client, app_ctx):
    f.apt(f.house('Testhaus Import'), 'EG', 50)
    zu_lang = 'Mieterin ' + 'X' * 92  # 101 Zeichen
    inhalt = _csv('Immobilie;Wohnung;Name;Einzug',
                  f'Testhaus Import;EG;{zu_lang};01.03.2024')

    gelesen = auth_client.post('/api/import/mieter/lesen',
                               data={'datei': (io.BytesIO(inhalt), 'mieter.csv')},
                               content_type='multipart/form-data').get_json()
    antwort = auth_client.post('/api/import/mieter/uebernehmen', json={
        'kennung': gelesen['kennung'], 'zuordnung': gelesen['zuordnung']})

    assert antwort.status_code == 400
    meldungen = [fehler['meldung'] for fehler in antwort.get_json()['fehler']]
    assert len(meldungen) == 1 and 'erlaubt 100' in meldungen[0], meldungen
    assert Tenant.query.count() == 0


def test_formularfeld_begrenzt_auf_die_spaltenlaenge():
    html = (Path(__file__).resolve().parent.parent / 'static' / 'index.html').read_text(
        encoding='utf-8')
    assert re.search(r'<input[^>]*id="tenant-name"[^>]*maxlength="100"', html)
