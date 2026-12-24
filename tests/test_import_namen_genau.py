"""Tabellenimport: Haus und Wohnung nur beim richtigen Namen.

Die Vergleichsform des Imports wirft Satzzeichen weg. „Musterweg 1-3“ und
„Musterweg 13“ waren damit dasselbe Haus, „1.1“ und „11“ dieselbe Wohnung:
Rechnungen und Zahlungen landeten ohne Hinweis beim falschen Datensatz.

Was gilt:
  1. Der genaue Name geht vor.
  2. Eine andere Schreibweise („Musterstr 5“ für „Musterstr. 5“) trifft
     weiter, aber nur bei denselben Zahlengruppen: „1-3“ ist nicht „13“.
  3. Passen mehrere und keiner genau, wird die Zeile abgelehnt.

Nur fiktive Daten.
"""
from datetime import date
from decimal import Decimal

import pytest

from tests.test_tabellenimport import _csv, _lauf, _lesen

RECHNUNG = 'Immobilie;Kostenart;Betrag (€);Zeitraum von;Zeitraum bis;Rechnungsnummer;Nur für Wohnung'
ZAHLUNG = 'Immobilie;Wohnung;Mieter;Datum;Betrag (€);Art'
WOHNUNG = 'Immobilie;Wohnung;Fläche (m²)'


def _haus(name, *wohnungen):
    from nebenkostenfix.models import Apartment, Property, db
    haus = Property(name=name)
    db.session.add(haus)
    db.session.flush()
    db.session.add_all([Apartment(property_id=haus.id, name=w, sqm=50.0) for w in wohnungen])
    db.session.commit()


def _mieterin_in_jeder_wohnung(name='Anna Mieterin'):
    from nebenkostenfix.models import Apartment, Tenant, db
    for wohnung in Apartment.query.all():
        db.session.add(Tenant(apartment_id=wohnung.id, name=name, move_in_date=date(2024, 1, 1)))
    db.session.commit()


def _uebernehmen(client, art, kopf, *zeilen):
    antwort = _lauf(client, art, _lesen(client, art, _csv(kopf, *zeilen)), 'uebernehmen')
    return antwort.status_code, antwort.get_json()


def _rechnung(haus, nummer='R-A', wohnung=''):
    return f'{haus};Grundsteuer;100,00;01.01.2025;31.12.2025;{nummer};{wohnung}'


def _zahlung(wohnung, betrag='100,00'):
    return f'Musterhaus;{wohnung};Anna Mieterin;03.02.2025;{betrag};Miete'


def _rechnungen_je_haus():
    from nebenkostenfix.models import CostInvoice
    return {r.invoice_number: r.property.name for r in CostInvoice.query.all()}


def _zahlungen_je_wohnung():
    from nebenkostenfix.models import Apartment, Payment, Tenant, db
    return {betrag: name for betrag, name in db.session.query(Payment.amount, Apartment.name)
            .join(Tenant, Payment.tenant_id == Tenant.id)
            .join(Apartment, Tenant.apartment_id == Apartment.id).all()}


def _bestand():
    from nebenkostenfix.models import Apartment
    return sorted((w.property.name, w.name) for w in Apartment.query.all())


# --- Der genaue Name geht vor ----------------------------------------------------

@pytest.mark.parametrize('haeuser', [('Musterweg 1-3', 'Musterweg 13'),
                                     ('Musterweg 13', 'Musterweg 1-3')])
def test_rechnungen_gehen_an_das_genannte_haus(auth_client, haeuser):
    for name in haeuser:
        _haus(name)
    status, bericht = _uebernehmen(auth_client, 'rechnungen', RECHNUNG,
                                   _rechnung('Musterweg 1-3', 'R-A'),
                                   _rechnung('Musterweg 13', 'R-B'))
    assert status == 200, bericht
    assert _rechnungen_je_haus() == {'R-A': 'Musterweg 1-3', 'R-B': 'Musterweg 13'}


def test_zahlungen_gehen_in_die_genannte_wohnung(auth_client):
    _haus('Musterhaus', '1.1', '11')
    _mieterin_in_jeder_wohnung()
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG,
                                   _zahlung('1.1', '100,00'), _zahlung('11', '200,00'))
    assert status == 200, bericht
    assert _zahlungen_je_wohnung() == {Decimal('100.00'): '1.1', Decimal('200.00'): '11'}


def test_genauer_name_trifft_auch_neben_einer_schreibvariante(auth_client):
    _haus('Musterstr. 5')
    _haus('Musterstr 5')
    status, bericht = _uebernehmen(auth_client, 'rechnungen', RECHNUNG,
                                   _rechnung(' Musterstr. 5 ', 'R-A'),
                                   _rechnung('Musterstr 5', 'R-B'))
    assert status == 200, bericht
    assert _rechnungen_je_haus() == {'R-A': 'Musterstr. 5', 'R-B': 'Musterstr 5'}


# --- Andere Zahlengruppen sind ein anderer Name ----------------------------------

@pytest.mark.parametrize('vorhanden, genannt', [('Musterweg 1-3', 'Musterweg 13'),
                                                ('Musterweg 13', 'Musterweg 1-3')])
def test_haus_mit_anderer_nummer_wird_nicht_genommen(auth_client, vorhanden, genannt):
    _haus(vorhanden)
    status, bericht = _uebernehmen(auth_client, 'rechnungen', RECHNUNG, _rechnung(genannt))
    assert _rechnungen_je_haus() == {}
    assert status == 400
    assert bericht['fehler'][0]['zeile'] == 2
    assert bericht['fehler'][0]['meldung'].startswith(f'Immobilie: „{genannt}“ gibt es nicht.')


def test_wohnung_mit_anderer_nummer_wird_nicht_genommen(auth_client):
    _haus('Musterhaus', '1.1')
    _mieterin_in_jeder_wohnung()
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _zahlung('11'))
    assert _zahlungen_je_wohnung() == {}
    assert status == 400
    assert bericht['fehler'] == [
        {'zeile': 2, 'meldung': 'Wohnung: „11“ gibt es in „Musterhaus“ nicht.'}]


def test_wohnungsimport_trennt_haeuser_und_wohnungen_in_einer_datei(auth_client):
    zeilen = ('Musterweg 1-3;1.1;50', 'Musterweg 1-3;11;60', 'Musterweg 13;1.1;70')
    probe = _lauf(auth_client, 'wohnungen',
                  _lesen(auth_client, 'wohnungen', _csv(WOHNUNG, *zeilen))).get_json()
    assert probe['fehler'] == [] and probe['angelegt'] == {'immobilien': 2, 'wohnungen': 3}, probe
    status, bericht = _uebernehmen(auth_client, 'wohnungen', WOHNUNG, *zeilen)
    assert status == 200, bericht
    assert _bestand() == [('Musterweg 1-3', '1.1'), ('Musterweg 1-3', '11'),
                          ('Musterweg 13', '1.1')]


def test_wohnungsimport_legt_neben_vorhandenem_haus_ein_neues_an(auth_client):
    _haus('Musterweg 1-3', 'EG')
    status, bericht = _uebernehmen(auth_client, 'wohnungen', WOHNUNG, 'Musterweg 13;OG;60')
    assert status == 200, bericht
    assert _bestand() == [('Musterweg 1-3', 'EG'), ('Musterweg 13', 'OG')]


# --- Mehrere passen: ablehnen statt raten ----------------------------------------

def test_mehrdeutiges_haus_wird_abgelehnt(auth_client):
    _haus('Musterstr. 5')
    _haus('Musterstr 5')
    status, bericht = _uebernehmen(auth_client, 'rechnungen', RECHNUNG,
                                   _rechnung('Musterstr. 5', 'R-A'),
                                   _rechnung('MUSTERSTR 5', 'R-B'))
    assert _rechnungen_je_haus() == {}
    assert status == 400
    assert [f['zeile'] for f in bericht['fehler']] == [3]
    meldung = bericht['fehler'][0]['meldung']
    assert meldung.startswith('Immobilie: „MUSTERSTR 5“'), meldung
    assert '„Musterstr. 5“, „Musterstr 5“' in meldung, meldung


def test_mehrdeutiges_haus_wird_auch_beim_wohnungsimport_abgelehnt(auth_client):
    _haus('Musterstr. 5')
    _haus('Musterstr 5')
    status, bericht = _uebernehmen(auth_client, 'wohnungen', WOHNUNG, 'MUSTERSTR 5;EG;60')
    assert _bestand() == []
    assert status == 400
    assert '„Musterstr. 5“, „Musterstr 5“' in bericht['fehler'][0]['meldung']


def test_mehrdeutige_wohnung_wird_abgelehnt(auth_client):
    _haus('Musterhaus', 'EG-links', 'EG links')
    _mieterin_in_jeder_wohnung()
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _zahlung('eg links'))
    assert _zahlungen_je_wohnung() == {}
    assert status == 400
    meldung = bericht['fehler'][0]['meldung']
    assert meldung.startswith('Wohnung: „eg links“') and 'Musterhaus' in meldung, meldung
    assert '„EG-links“, „EG links“' in meldung, meldung


@pytest.mark.parametrize('genannt', ['Musterhaus', 'MUSTERHAUS'])
def test_gleichnamige_haeuser_werden_abgelehnt(auth_client, genannt):
    _haus('Musterhaus')
    _haus('Musterhaus')
    status, bericht = _uebernehmen(auth_client, 'rechnungen', RECHNUNG, _rechnung(genannt))
    assert _rechnungen_je_haus() == {}
    assert status == 400
    meldung = bericht['fehler'][0]['meldung']
    assert meldung.startswith('Immobilie: „Musterhaus“ gibt es mehrfach'), meldung


def test_gleichnamige_wohnungen_werden_abgelehnt(auth_client):
    _haus('Musterhaus', 'EG', 'EG')
    _mieterin_in_jeder_wohnung()
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _zahlung('EG'))
    assert _zahlungen_je_wohnung() == {}
    assert status == 400
    meldung = bericht['fehler'][0]['meldung']
    assert meldung.startswith('Wohnung: „EG“ gibt es in „Musterhaus“ mehrfach'), meldung


# --- Gegenproben: Schreibvarianten gelten weiter ---------------------------------

@pytest.mark.parametrize('vorhanden, genannt', [
    ('Musterstr. 5', 'Musterstr 5'), ('Musterstr. 5', 'MUSTERSTR.5'),
    ('Müllerweg 1-3', 'Muellerweg 1 – 3'), ('Musterweg 12 a', 'musterweg 12a'),
])
def test_schreibvariante_trifft_dasselbe_haus(auth_client, vorhanden, genannt):
    _haus(vorhanden)
    status, bericht = _uebernehmen(auth_client, 'rechnungen', RECHNUNG, _rechnung(genannt))
    assert status == 200, bericht
    assert _rechnungen_je_haus() == {'R-A': vorhanden}


def test_schreibvariante_trifft_dieselbe_wohnung(auth_client):
    _haus('Musterhaus', 'Whg. 1.1')
    _mieterin_in_jeder_wohnung()
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _zahlung('whg 1-1'))
    assert status == 200, bericht
    assert _zahlungen_je_wohnung() == {Decimal('100.00'): 'Whg. 1.1'}


def test_wohnungsimport_fasst_schreibvarianten_zusammen(auth_client):
    status, bericht = _uebernehmen(auth_client, 'wohnungen', WOHNUNG,
                                   'Musterstr. 5;EG;50', 'Musterstr 5;OG;60')
    assert status == 200, bericht
    assert _bestand() == [('Musterstr. 5', 'EG'), ('Musterstr. 5', 'OG')]


def test_vorhandene_wohnung_in_anderer_schreibweise_gibt_es_schon(auth_client):
    _haus('Musterhaus', 'EG-links', 'EG links')
    status, bericht = _uebernehmen(auth_client, 'wohnungen', WOHNUNG, 'Musterhaus;eg links;60')
    assert status == 400
    assert bericht['fehler'] == [
        {'zeile': 2, 'meldung': 'Wohnung: „eg links“ gibt es in „Musterhaus“ schon.'}]
