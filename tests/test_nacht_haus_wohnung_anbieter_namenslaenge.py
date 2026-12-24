"""Haus-, Wohnungs- und Anbietername folgen der Spaltenlänge.

``properties.name``, ``apartments.name`` und ``providers.name`` sind
``String(100)``. Die Routen prüften aber mit ``maxlaenge=200``; SQLite setzt
die Länge nicht durch und speicherte 101 bis 200 Zeichen ohne Meldung. Wie
beim Mieternamen (tests/test_mietername_laenge_bestand.py) gilt:

* Anlegen und Umbenennen über 100 Zeichen: 400 am Feld ``name``, nichts
  gespeichert. Genau 100 Zeichen sind erlaubt.
* Ein Bestand, der schon 101 bis 200 Zeichen trägt, bleibt bearbeitbar: Das
  Formular schickt den Namen bei jedem Speichern mit, der unveränderte
  Altname geht durch. Ein geänderter Name muss in die Spalte passen.
* Der Tabellenimport legt keinen solchen Namen an, weder gekürzt noch
  ungeprüft.
* Die Eingabefelder begrenzen auf 100 Zeichen.

Alle Daten erfunden.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest

from nebenkostenfix.models import Apartment, CostInvoice, Property, Provider, db
from tests import billing_factories as f

GENAU_100 = 'Testhaus ' + 'Z' * 91
ZU_LANG = 'Testhaus ' + 'X' * 92
ALTNAME = 'Erbengemeinschaft Beispiel ' + 'Y' * 123
ANDERS_150 = ALTNAME[:-1] + 'Q'


def test_testdaten_und_spalten_haben_die_gedachte_laenge():
    assert len(GENAU_100) == 100
    assert len(ZU_LANG) == 101
    assert len(ALTNAME) == 150 and len(ANDERS_150) == 150 and ANDERS_150 != ALTNAME
    for modell in (Property, Apartment, Provider):
        assert modell.__table__.c.name.type.length == 100, modell.__tablename__


# --- Anlegen ---------------------------------------------------------------------

def _haus_nachtweg() -> Property:
    return f.house('Testhaus Nachtweg')


def _post_haus(client, name):
    return client.post('/api/properties', json={'name': name, 'is_standalone': False})


def _post_wohnung(client, name):
    haus = Property.query.filter_by(name='Testhaus Nachtweg').one()
    return client.post('/api/apartments', json={
        'name': name, 'property_id': haus.id, 'sqm': 50})


def _post_anbieter(client, name):
    return client.post('/api/providers', json={'name': name})


ANLEGEN = [
    pytest.param(Property, _post_haus, id='immobilie'),
    pytest.param(Apartment, _post_wohnung, id='wohnung'),
    pytest.param(Provider, _post_anbieter, id='anbieter'),
]


@pytest.mark.parametrize('modell, anlegen', ANLEGEN)
def test_anlegen_mit_zu_langem_namen_wird_abgewiesen(auth_client, app_ctx, modell, anlegen):
    _haus_nachtweg()
    vorher = modell.query.count()

    antwort = anlegen(auth_client, ZU_LANG)

    assert modell.query.count() == vorher, 'Name mit 101 Zeichen in String(100) gespeichert'
    assert antwort.status_code == 400
    fehler = antwort.get_json()
    assert fehler['feld'] == 'name'
    assert 'erlaubt sind 100' in fehler['error']


@pytest.mark.parametrize('modell, anlegen', ANLEGEN)
def test_anlegen_mit_genau_100_zeichen_speichert_vollstaendig(auth_client, app_ctx,
                                                              modell, anlegen):
    _haus_nachtweg()

    antwort = anlegen(auth_client, GENAU_100)

    assert antwort.status_code == 201, antwort.get_data(as_text=True)
    assert db.session.get(modell, antwort.get_json()['id']).name == GENAU_100


@pytest.mark.parametrize('modell, anlegen, name', [
    pytest.param(Property, _post_haus, 'Testhaus Lindenweg', id='immobilie'),
    pytest.param(Apartment, _post_wohnung, 'W1', id='wohnung'),
    pytest.param(Provider, _post_anbieter, 'Stadtwerke Beispiel', id='anbieter'),
])
def test_normale_namen_wie_bisher(auth_client, app_ctx, modell, anlegen, name):
    _haus_nachtweg()

    antwort = anlegen(auth_client, name)

    assert antwort.status_code == 201
    assert db.session.get(modell, antwort.get_json()['id']).name == name


# --- Umbenennen ------------------------------------------------------------------

def test_haus_umbenennen_auf_zu_langen_namen_wird_abgewiesen(auth_client, app_ctx):
    haus = _haus_nachtweg()

    antwort = auth_client.put(f'/api/properties/{haus.id}', json={'name': ZU_LANG})

    assert antwort.status_code == 400
    assert antwort.get_json()['feld'] == 'name'
    db.session.expire_all()
    assert db.session.get(Property, haus.id).name == 'Testhaus Nachtweg'


def test_wohnung_umbenennen_auf_zu_langen_namen_wird_abgewiesen(auth_client, app_ctx):
    wohnung = f.apt(_haus_nachtweg(), 'W1', 50)

    antwort = auth_client.put(f'/api/apartments/{wohnung.id}', json={'name': ZU_LANG})

    assert antwort.status_code == 400
    assert antwort.get_json()['feld'] == 'name'
    db.session.expire_all()
    assert db.session.get(Apartment, wohnung.id).name == 'W1'


def test_umbenennen_auf_genau_100_zeichen_geht(auth_client, app_ctx):
    haus = _haus_nachtweg()
    wohnung = f.apt(haus, 'W1', 50)

    assert auth_client.put(f'/api/properties/{haus.id}',
                           json={'name': GENAU_100}).status_code == 200
    assert auth_client.put(f'/api/apartments/{wohnung.id}',
                           json={'name': GENAU_100}).status_code == 200
    db.session.expire_all()
    assert db.session.get(Property, haus.id).name == GENAU_100
    assert db.session.get(Apartment, wohnung.id).name == GENAU_100


# --- Bestand mit zu langem Namen ---------------------------------------------------

def _bestandshaus() -> Property:
    haus = _haus_nachtweg()
    # So steht es in einem Bestand, der unter der alten Grenze angelegt wurde.
    haus.name = ALTNAME
    db.session.commit()
    return haus


def _bestandswohnung() -> Apartment:
    wohnung = f.apt(_haus_nachtweg(), 'Platzhalter', 50)
    wohnung.name = ALTNAME
    db.session.commit()
    return wohnung


def _haus_wie_formular(name):
    # saveProperty schickt Name, Einzelobjekt und Jahresbeginn immer mit.
    return {'name': name, 'is_standalone': True, 'abrechnungsjahr_beginn': ''}


def _wohnung_wie_formular(wohnung, name):
    # saveApartment schickt alle Felder des Dialogs immer mit.
    return {'name': name, 'sqm': 55, 'property_id': wohnung.property_id,
            'nutzungsart': 'wohnen', 'eigennutzung': False, 'selbstversorger': False,
            'heizung_gmodg': False}


def test_bestandshaus_mit_langem_namen_bleibt_bearbeitbar(auth_client, app_ctx):
    haus = _bestandshaus()

    antwort = auth_client.put(f'/api/properties/{haus.id}', json=_haus_wie_formular(ALTNAME))

    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    db.session.expire_all()
    gespeichert = db.session.get(Property, haus.id)
    assert gespeichert.is_standalone is True
    assert gespeichert.name == ALTNAME


def test_bestandshaus_neuer_zu_langer_name_wird_abgewiesen(auth_client, app_ctx):
    haus = _bestandshaus()

    antwort = auth_client.put(f'/api/properties/{haus.id}',
                              json=_haus_wie_formular(ANDERS_150))

    assert antwort.status_code == 400
    assert antwort.get_json()['feld'] == 'name'
    db.session.expire_all()
    gespeichert = db.session.get(Property, haus.id)
    assert gespeichert.name == ALTNAME
    assert gespeichert.is_standalone is False


def test_bestandswohnung_mit_langem_namen_bleibt_bearbeitbar(auth_client, app_ctx):
    wohnung = _bestandswohnung()

    antwort = auth_client.put(f'/api/apartments/{wohnung.id}',
                              json=_wohnung_wie_formular(wohnung, ALTNAME))

    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    db.session.expire_all()
    gespeichert = db.session.get(Apartment, wohnung.id)
    assert gespeichert.sqm == 55
    assert gespeichert.name == ALTNAME


def test_bestandswohnung_neuer_zu_langer_name_wird_abgewiesen(auth_client, app_ctx):
    wohnung = _bestandswohnung()

    antwort = auth_client.put(f'/api/apartments/{wohnung.id}',
                              json=_wohnung_wie_formular(wohnung, ANDERS_150))

    assert antwort.status_code == 400
    assert antwort.get_json()['feld'] == 'name'
    db.session.expire_all()
    gespeichert = db.session.get(Apartment, wohnung.id)
    assert gespeichert.name == ALTNAME
    assert gespeichert.sqm == 50


def test_bestand_darf_auf_kurzen_namen_umbenannt_werden(auth_client, app_ctx):
    haus = _bestandshaus()
    wohnung = f.apt(haus, 'Platzhalter', 50)
    wohnung.name = ALTNAME
    db.session.commit()

    assert auth_client.put(f'/api/properties/{haus.id}',
                           json={'name': 'Testhaus Kurz'}).status_code == 200
    assert auth_client.put(f'/api/apartments/{wohnung.id}',
                           json={'name': 'W Kurz'}).status_code == 200
    db.session.expire_all()
    assert db.session.get(Property, haus.id).name == 'Testhaus Kurz'
    assert db.session.get(Apartment, wohnung.id).name == 'W Kurz'


# --- Tabellenimport --------------------------------------------------------------

def _csv(*zeilen: str) -> bytes:
    return ('﻿' + '\r\n'.join(zeilen) + '\r\n').encode('utf-8')


def _uebernehmen(client, art, inhalt):
    gelesen = client.post(f'/api/import/{art}/lesen',
                          data={'datei': (io.BytesIO(inhalt), f'{art}.csv')},
                          content_type='multipart/form-data')
    assert gelesen.status_code == 200, gelesen.get_data(as_text=True)
    gelesen = gelesen.get_json()
    return client.post(f'/api/import/{art}/uebernehmen', json={
        'kennung': gelesen['kennung'], 'zuordnung': gelesen['zuordnung']})


@pytest.mark.parametrize('zeile, spalte', [
    pytest.param(f'{ZU_LANG};W1;50', 'Immobilie', id='haus'),
    pytest.param(f'Testhaus Nachtweg;{ZU_LANG};50', 'Wohnung', id='wohnung'),
])
def test_tabellenimport_weist_zu_langen_haus_oder_wohnungsnamen_ab(auth_client, app_ctx,
                                                                 zeile, spalte):
    antwort = _uebernehmen(auth_client, 'wohnungen',
                           _csv('Immobilie;Wohnung;Fläche (m²)', zeile))

    assert antwort.status_code == 400
    meldungen = [fehler['meldung'] for fehler in antwort.get_json()['fehler']]
    assert len(meldungen) == 1, meldungen
    assert meldungen[0].startswith(f'{spalte}:') and 'erlaubt 100' in meldungen[0], meldungen
    assert Property.query.count() == 0
    assert Apartment.query.count() == 0


def test_tabellenimport_weist_zu_langen_anbieternamen_ab(auth_client, app_ctx):
    _haus_nachtweg()
    antwort = _uebernehmen(auth_client, 'rechnungen', _csv(
        'Immobilie;Kostenart;Betrag (€);Zeitraum von;Zeitraum bis;Rechnungsnummer;Anbieter',
        f'Testhaus Nachtweg;Grundsteuer;120,00;01.01.2025;31.12.2025;GS-1;{ZU_LANG}'))

    assert antwort.status_code == 400
    meldungen = [fehler['meldung'] for fehler in antwort.get_json()['fehler']]
    assert len(meldungen) == 1, meldungen
    assert meldungen[0].startswith('Anbieter:') and 'erlaubt 100' in meldungen[0], meldungen
    assert Provider.query.count() == 0
    assert CostInvoice.query.count() == 0


def test_tabellenimport_nimmt_genau_100_zeichen_vollstaendig(auth_client, app_ctx):
    wohnung_100 = 'W' + 'Z' * 99
    antwort = _uebernehmen(auth_client, 'wohnungen', _csv(
        'Immobilie;Wohnung;Fläche (m²)', f'{GENAU_100};{wohnung_100};50'))
    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    assert Property.query.one().name == GENAU_100
    assert Apartment.query.one().name == wohnung_100

    antwort = _uebernehmen(auth_client, 'rechnungen', _csv(
        'Immobilie;Kostenart;Betrag (€);Zeitraum von;Zeitraum bis;Anbieter',
        f'{GENAU_100};Grundsteuer;120,00;01.01.2025;31.12.2025;{GENAU_100}'))
    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    assert Provider.query.one().name == GENAU_100


# --- Formular --------------------------------------------------------------------

@pytest.mark.parametrize('feld', ['prop-name', 'apt-name', 'new-provider-name',
                                  'anbieter-neu-name'])
def test_formularfeld_begrenzt_auf_die_spaltenlaenge(feld):
    html = (Path(__file__).resolve().parent.parent / 'static' / 'index.html').read_text(
        encoding='utf-8')
    assert re.search(rf'<input[^>]*id="{feld}"[^>]*maxlength="100"', html) or \
        re.search(rf'<input[^>]*maxlength="100"[^>]*id="{feld}"', html), feld
