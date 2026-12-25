"""Tabellenimport: Zähler, Mieter und Anbieter nur beim richtigen Namen.

Für Haus und Wohnung steht die Regel in ``test_import_namen_genau``. Hier gilt
sie auch für Zählernummern, Mieternamen und Anbieter: Ein Stand für „123“ hing
sonst still am Zähler „12-3“, eine Zahlung für „Firma 13“ bei „Firma 1-3“.

Dazu das Minus vor einer Zahl:
  * frei davor stehend ist es ein Vorzeichen: „Etage -1“ ist nicht „Etage 1“.
  * als Bindestrich („Whg-1“, „Haus - 1“, „1-3“) trennt es nur. Diese
    Schreibweise passt zu beiden; gibt es beide, wird die Zeile abgelehnt.

Nur fiktive Daten.
"""
from datetime import date
from decimal import Decimal

import pytest

from tests.test_import_namen_genau import (RECHNUNG, WOHNUNG, ZAHLUNG, _bestand, _haus,
                                           _mieterin_in_jeder_wohnung, _rechnung,
                                           _rechnungen_je_haus, _uebernehmen, _zahlung,
                                           _zahlungen_je_wohnung)

STAND = 'Immobilie;Zählernummer;Ablesedatum;Stand'
MIETER = 'Immobilie;Wohnung;Name;Einzug'
MIT_ANBIETER = 'Immobilie;Kostenart;Betrag (€);Zeitraum von;Zeitraum bis;Rechnungsnummer;Anbieter'


def _zaehler(*nummern):
    from nebenkostenfix.models import CostCategory, Meter, Property, db
    wasser = CostCategory.query.filter(CostCategory.name.ilike('%wasser%')).first()
    for nummer in nummern:
        db.session.add(Meter(property_id=Property.query.one().id, category_id=wasser.id,
                             meter_number=nummer, is_main_meter=True))
    db.session.commit()


def _stand(nummer, wert='70'):
    return f'Musterhaus;{nummer};31.12.2025;{wert}'


def _staende_je_zaehler():
    from nebenkostenfix.models import Meter, MeterReading, db
    return {wert: nummer for wert, nummer in db.session.query(MeterReading.value, Meter.meter_number)
            .join(Meter, MeterReading.meter_id == Meter.id).all()}


def _mieter(name, einzug=date(2024, 1, 1), auszug=None):
    from nebenkostenfix.models import Apartment, Tenant, db
    db.session.add(Tenant(apartment_id=Apartment.query.one().id, name=name, move_in_date=einzug,
                          move_out_date=auszug))
    db.session.commit()


def _miete(name, datum='03.02.2025', betrag='100,00'):
    return f'Musterhaus;EG;{name};{datum};{betrag};Miete'


def _zahlungen_je_mieter():
    from nebenkostenfix.models import Payment, Tenant, db
    return {betrag: name for betrag, name in db.session.query(Payment.amount, Tenant.name)
            .join(Tenant, Payment.tenant_id == Tenant.id).all()}


def _mieternamen():
    from nebenkostenfix.models import Tenant
    return sorted(t.name for t in Tenant.query.all())


def _rechnung_von(anbieter, nummer='R-A'):
    return f'Musterhaus;Grundsteuer;100,00;01.01.2025;31.12.2025;{nummer};{anbieter}'


def _anbieter(*namen):
    from nebenkostenfix.models import Provider, db
    db.session.add_all([Provider(name=n) for n in namen])
    db.session.commit()


def _rechnungen_je_anbieter():
    from nebenkostenfix.models import CostInvoice
    return {r.invoice_number: r.provider.name for r in CostInvoice.query.all()}


# --- Zählernummern ---------------------------------------------------------------

@pytest.mark.parametrize('vorhanden, genannt', [('12-3', '123'), ('123', '12-3'),
                                                ('WZ-1.1', 'WZ-11')])
def test_stand_geht_nicht_an_eine_andere_nummer(auth_client, vorhanden, genannt):
    _haus('Musterhaus')
    _zaehler(vorhanden)
    status, bericht = _uebernehmen(auth_client, 'zaehlerstaende', STAND, _stand(genannt))
    assert _staende_je_zaehler() == {}
    assert status == 400
    assert bericht['fehler'] == [{
        'zeile': 2, 'meldung': f'Zählernummer: „{genannt}“ gibt es in „Musterhaus“ nicht.'}]


@pytest.mark.parametrize('nummern', [('12-3', '123'), ('123', '12-3'), ('WZ-1', 'WZ.1'),
                                     ('12 3', '123')])
def test_genaue_nummer_trifft_den_richtigen_zaehler(auth_client, nummern):
    _haus('Musterhaus')
    _zaehler(*nummern)
    status, bericht = _uebernehmen(auth_client, 'zaehlerstaende', STAND,
                                   _stand(nummern[0], '70'), _stand(nummern[1], '80'))
    assert status == 200, bericht
    assert _staende_je_zaehler() == {70.0: nummern[0], 80.0: nummern[1]}


def test_nummer_die_auf_zwei_zaehler_passt_wird_abgelehnt(auth_client):
    _haus('Musterhaus')
    _zaehler('WZ-1', 'WZ.1')
    status, bericht = _uebernehmen(auth_client, 'zaehlerstaende', STAND, _stand('WZ 1'))
    assert _staende_je_zaehler() == {}
    assert status == 400
    meldung = bericht['fehler'][0]['meldung']
    assert meldung.startswith('Zählernummer: „WZ 1“ gibt es in „Musterhaus“ mehrfach'), meldung
    assert '„WZ-1“, „WZ.1“' in meldung, meldung


@pytest.mark.parametrize('nummer', ['WZ-7', 'wz-7'])
def test_stand_nach_dem_wechsel_zur_aehnlichen_nummer_wird_gemeldet(auth_client, nummer):
    """„WZ-7“ wurde gegen „WZ 7“ getauscht: Der genannte Zähler ist ausgebaut."""
    from nebenkostenfix.models import Meter, MeterReading, db
    _haus('Musterhaus')
    _zaehler('WZ-7', 'WZ 7')
    alt = Meter.query.filter_by(meter_number='WZ-7').one()
    neu = Meter.query.filter_by(meter_number='WZ 7').one()
    neu.ersetzt_id = alt.id
    db.session.add_all([
        MeterReading(meter_id=alt.id, reading_date=date(2025, 6, 30), value=160.0),
        MeterReading(meter_id=neu.id, reading_date=date(2025, 6, 30), value=0.0)])
    db.session.commit()
    status, bericht = _uebernehmen(auth_client, 'zaehlerstaende', STAND, _stand(nummer))
    assert _staende_je_zaehler() == {160.0: 'WZ-7', 0.0: 'WZ 7'}
    assert status == 400
    assert bericht['fehler'] == [{
        'zeile': 2,
        'meldung': 'Ablesedatum: Der Zähler wurde am 30.06.2025 durch einen neuen Zähler '
                   'ersetzt. Stände danach gehören an den neuen Zähler.'}]


@pytest.mark.parametrize('vorhanden, genannt', [
    ('WZ-10442', 'wz 10442'), ('WZ-10442', 'WZ10442'), ('12-3', '12 - 3'), ('12-3', '12 -3'),
    ('12-3', '12.3'), ('Zähler 7', 'ZAEHLER-7'),
    ('12345678', '1234 5678'), ('1 EMH00 1234 5678', '1EMH0012345678'),
])
def test_schreibvariante_der_nummer_gilt_weiter(auth_client, vorhanden, genannt):
    _haus('Musterhaus')
    _zaehler(vorhanden)
    status, bericht = _uebernehmen(auth_client, 'zaehlerstaende', STAND, _stand(genannt))
    assert status == 200, bericht
    assert _staende_je_zaehler() == {70.0: vorhanden}


# --- Mieternamen bei Zahlungen ---------------------------------------------------

@pytest.mark.parametrize('vorhanden, genannt', [('Firma 1-3', 'Firma 13'),
                                                ('Firma 13', 'Firma 1-3')])
def test_zahlung_geht_nicht_an_einen_anderen_mieter(auth_client, vorhanden, genannt):
    _haus('Musterhaus', 'EG')
    _mieter(vorhanden)
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _miete(genannt))
    assert _zahlungen_je_mieter() == {}
    assert status == 400
    assert bericht['fehler'] == [
        {'zeile': 2, 'meldung': f'Mieter: „{genannt}“ wohnt nicht in „EG“.'}]


@pytest.mark.parametrize('namen', [('Firma 1-3', 'Firma 13'), ('Firma 1-3', 'Firma 1.3')])
def test_genauer_mietername_geht_vor(auth_client, namen):
    _haus('Musterhaus', 'EG')
    for name in namen:
        _mieter(name)
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG,
                                   _miete(namen[0], betrag='100,00'),
                                   _miete(namen[1], betrag='200,00'))
    assert status == 200, bericht
    assert _zahlungen_je_mieter() == {Decimal('100.00'): namen[0], Decimal('200.00'): namen[1]}


def test_mietername_der_auf_zwei_passt_wird_abgelehnt(auth_client):
    _haus('Musterhaus', 'EG')
    _mieter('Firma 1-3')
    _mieter('Firma 1.3')
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _miete('firma 1/3'))
    assert _zahlungen_je_mieter() == {}
    assert status == 400
    meldung = bericht['fehler'][0]['meldung']
    assert meldung.startswith('Mieter: „firma 1/3“ passt in „EG“ auf mehrere Namen'), meldung
    assert '„Firma 1-3“, „Firma 1.3“' in meldung, meldung


def test_ausgezogener_mieter_neben_aehnlichem_nachmieter_wird_nicht_geraten(auth_client):
    """Genau heißt der alte Vertrag so, am Zahltag wohnt aber die andere Schreibweise dort."""
    _haus('Musterhaus', 'EG')
    _mieter('Anna Müller', auszug=date(2024, 12, 31))
    _mieter('Anna Mueller', einzug=date(2025, 1, 1))
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG,
                                   _miete('Anna Müller', '03.01.2025'))
    assert _zahlungen_je_mieter() == {}
    assert status == 400
    meldung = bericht['fehler'][0]['meldung']
    assert meldung.startswith('Mieter: „Anna Müller“ ist am 03.01.2025 schon ausgezogen oder '
                              'noch nicht eingezogen'), meldung
    assert '„Anna Mueller“' in meldung, meldung

    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG,
                                   _miete('Anna Mueller', '03.01.2025'))
    assert status == 200, bericht
    assert _zahlungen_je_mieter() == {Decimal('100.00'): 'Anna Mueller'}


def _sperren(name):
    """Gelöscht, aber wegen der Aufbewahrungsfrist noch gesperrt gespeichert."""
    from nebenkostenfix.models import Tenant, db
    Tenant.query.filter_by(name=name).one().gesperrt_bis = date(2034, 12, 31)
    db.session.commit()


@pytest.mark.parametrize('datum', ['15.12.2024', '03.01.2025', '03.06.2025'])
def test_nach_mieterwechsel_entscheidet_nicht_das_datum_ueber_den_namen(auth_client, datum):
    _haus('Musterhaus', 'EG')
    _mieter('Anna Müller', auszug=date(2024, 12, 31))
    _mieter('Anna Mueller', einzug=date(2025, 1, 1))
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _miete('anna müller', datum))
    assert _zahlungen_je_mieter() == {}
    assert status == 400
    meldung = bericht['fehler'][0]['meldung']
    assert meldung.startswith('Mieter: „anna müller“ passt in „EG“ auf mehrere Namen'), meldung
    assert '„Anna Müller“, „Anna Mueller“' in meldung, meldung


@pytest.mark.parametrize('genannt', ['Anna Müller', 'ANNA MUELLER'])
def test_zahlung_weicht_nicht_vom_geloeschten_auf_den_aehnlichen_mieter_aus(auth_client, genannt):
    _haus('Musterhaus', 'EG')
    _mieter('Anna Müller', auszug=date(2024, 12, 31))
    _mieter('Anna Mueller', einzug=date(2025, 1, 1))
    _sperren('Anna Müller')
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _miete(genannt, '03.01.2025'))
    assert _zahlungen_je_mieter() == {}
    assert status == 400
    meldung = bericht['fehler'][0]['meldung']
    assert '„Anna Mueller“' in meldung, meldung
    # Der gelöschte Mieter kommt nur vor, wenn ihn die Tabelle selbst nennt.
    assert 'Anna Müller' not in meldung.replace(f'„{genannt}“', ''), meldung

    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG,
                                   _miete('Anna Mueller', '03.01.2025'))
    assert status == 200, bericht
    assert _zahlungen_je_mieter() == {Decimal('100.00'): 'Anna Mueller'}


def test_nur_geloeschter_mieter_wohnt_nicht_dort(auth_client):
    _haus('Musterhaus', 'EG')
    _mieter('Anna Müller')
    _sperren('Anna Müller')
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _miete('anna mueller'))
    assert _zahlungen_je_mieter() == {}
    assert status == 400
    assert bericht['fehler'] == [
        {'zeile': 2, 'meldung': 'Mieter: „anna mueller“ wohnt nicht in „EG“.'}]


@pytest.mark.parametrize('genannt', ['Anna Müller', 'anna mueller'])
def test_folgevertrag_mit_gleicher_schreibweise_geht_weiter_nach_datum(auth_client, genannt):
    from nebenkostenfix.models import Payment, Tenant, db
    _haus('Musterhaus', 'EG')
    _mieter('Anna Müller', auszug=date(2024, 12, 31))
    _mieter('Anna Müller', einzug=date(2025, 1, 1))
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG,
                                   _miete(genannt, '15.12.2024', '100,00'),
                                   _miete(genannt, '03.01.2025', '200,00'))
    assert status == 200, bericht
    assert bericht['hinweise'] == []
    einzuege = dict(db.session.query(Payment.amount, Tenant.move_in_date)
                    .join(Tenant, Payment.tenant_id == Tenant.id).all())
    assert einzuege == {Decimal('100.00'): date(2024, 1, 1), Decimal('200.00'): date(2025, 1, 1)}


def test_zahlung_kurz_nach_dem_auszug_gilt_weiter(auth_client):
    """Auch neben einem Nachmieter mit anderem Namen, ohne Hinweis."""
    _haus('Musterhaus', 'EG')
    _mieter('Anna Müller', auszug=date(2024, 12, 31))
    _mieter('Ben Beispiel', einzug=date(2025, 1, 1))
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG,
                                   _miete('anna mueller', '20.01.2025'))
    assert status == 200, bericht
    assert _zahlungen_je_mieter() == {Decimal('100.00'): 'Anna Müller'}
    assert bericht['hinweise'] == []


@pytest.mark.parametrize('vorhanden, genannt', [
    ('Firma 1-3', 'FIRMA 1 – 3'), ('Dr. Anna Müller', 'dr anna mueller'),
    ('Beispiel, Ben', 'Beispiel Ben'),
])
def test_schreibvariante_des_mieters_gilt_weiter(auth_client, vorhanden, genannt):
    _haus('Musterhaus', 'EG')
    _mieter(vorhanden)
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _miete(genannt))
    assert status == 200, bericht
    assert _zahlungen_je_mieter() == {Decimal('100.00'): vorhanden}


# --- Mieterimport ----------------------------------------------------------------

def test_mieter_mit_anderer_zahl_ist_kein_duplikat(auth_client):
    _haus('Musterhaus', 'EG')
    _mieter('Firma 1-3')
    status, bericht = _uebernehmen(auth_client, 'mieter', MIETER, 'Musterhaus;EG;Firma 13;01.01.2024')
    assert status == 200, bericht
    assert _mieternamen() == ['Firma 1-3', 'Firma 13']


@pytest.mark.parametrize('genannt', ['Firma 1-3', 'firma 1 – 3'])
def test_mieter_in_anderer_schreibweise_bleibt_ein_duplikat(auth_client, genannt):
    _haus('Musterhaus', 'EG')
    _mieter('Firma 1-3')
    status, bericht = _uebernehmen(auth_client, 'mieter', MIETER,
                                   f'Musterhaus;EG;{genannt};01.01.2024')
    assert _mieternamen() == ['Firma 1-3']
    assert status == 400 and 'gibt es in dieser Wohnung schon' in bericht['fehler'][0]['meldung']


# --- Minus vor einer Zahl --------------------------------------------------------

MINUS = [('Etage 1', 'Etage -1'), ('Etage -1', 'Etage 1'), ('Etage 1', 'Etage −1'),
         ('Etage 1', 'Etage –1'), ('1', '-1')]


@pytest.mark.parametrize('vorhanden, genannt', MINUS)
def test_minus_trennt_haeuser(auth_client, vorhanden, genannt):
    _haus(vorhanden)
    status, bericht = _uebernehmen(auth_client, 'rechnungen', RECHNUNG, _rechnung(genannt))
    assert _rechnungen_je_haus() == {}
    assert status == 400
    assert bericht['fehler'][0]['meldung'].startswith(f'Immobilie: „{genannt}“ gibt es nicht.')


@pytest.mark.parametrize('vorhanden, genannt', MINUS)
def test_minus_trennt_wohnungen(auth_client, vorhanden, genannt):
    _haus('Musterhaus', vorhanden)
    _mieterin_in_jeder_wohnung()
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _zahlung(genannt))
    assert _zahlungen_je_wohnung() == {}
    assert status == 400
    assert bericht['fehler'] == [
        {'zeile': 2, 'meldung': f'Wohnung: „{genannt}“ gibt es in „Musterhaus“ nicht.'}]


@pytest.mark.parametrize('vorhanden, genannt', MINUS)
def test_minus_trennt_mieter(auth_client, vorhanden, genannt):
    _haus('Musterhaus', 'EG')
    _mieter(vorhanden)
    status, _bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _miete(genannt))
    assert _zahlungen_je_mieter() == {}
    assert status == 400


@pytest.mark.parametrize('vorhanden, genannt', MINUS)
def test_minus_trennt_zaehler(auth_client, vorhanden, genannt):
    _haus('Musterhaus')
    _zaehler(vorhanden)
    status, _bericht = _uebernehmen(auth_client, 'zaehlerstaende', STAND, _stand(genannt))
    assert _staende_je_zaehler() == {}
    assert status == 400


def test_wohnungsimport_legt_etage_eins_und_minus_eins_an(auth_client):
    status, bericht = _uebernehmen(auth_client, 'wohnungen', WOHNUNG,
                                   'Musterhaus;Etage 1;50', 'Musterhaus;Etage -1;60')
    assert status == 200, bericht
    assert _bestand() == [('Musterhaus', 'Etage -1'), ('Musterhaus', 'Etage 1')]


@pytest.mark.parametrize('vorhanden, genannt', [
    ('Whg-1', 'Whg 1'), ('Whg 1', 'Whg-1'), ('Whg. 1', 'Whg.-1'), ('Haus - 1', 'Haus 1'),
    ('Haus 1', 'haus – 1'), ('Whg-1', 'Whg -1'), ('Etage -1', 'Etage-1'), ('Etage -1', 'ETAGE −1'),
    ('Teil 1-3', 'Teil 1 -3'),
])
def test_bindestrich_als_trenner_bleibt_schreibvariante(auth_client, vorhanden, genannt):
    _haus('Musterhaus', vorhanden)
    _mieterin_in_jeder_wohnung()
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _zahlung(genannt))
    assert status == 200, bericht
    assert _zahlungen_je_wohnung() == {Decimal('100.00'): vorhanden}


def test_bindestrich_der_minus_oder_trenner_sein_kann_wird_abgelehnt(auth_client):
    _haus('Musterhaus', 'Etage 1', 'Etage -1')
    _mieterin_in_jeder_wohnung()
    status, bericht = _uebernehmen(auth_client, 'zahlungen', ZAHLUNG, _zahlung('Etage-1'))
    assert _zahlungen_je_wohnung() == {}
    assert status == 400
    assert '„Etage 1“, „Etage -1“' in bericht['fehler'][0]['meldung']


# --- Anbieter --------------------------------------------------------------------

def test_anbieter_mit_anderer_zahl_wird_neu_angelegt(auth_client):
    _haus('Musterhaus')
    _anbieter('Dienst 1-3')
    status, bericht = _uebernehmen(auth_client, 'rechnungen', MIT_ANBIETER,
                                   _rechnung_von('Dienst 13', 'R-A'),
                                   _rechnung_von('dienst 1 - 3', 'R-B'))
    assert status == 200, bericht
    assert _rechnungen_je_anbieter() == {'R-A': 'Dienst 13', 'R-B': 'Dienst 1-3'}
    assert bericht['angelegt'] == {'rechnungen': 2, 'anbieter': 1}


def test_genauer_anbieter_geht_vor_und_mehrdeutiger_wird_abgelehnt(auth_client):
    _haus('Musterhaus')
    _anbieter('Dienst 1-3', 'Dienst 1.3')
    status, bericht = _uebernehmen(auth_client, 'rechnungen', MIT_ANBIETER,
                                   _rechnung_von('Dienst 1-3', 'R-A'),
                                   _rechnung_von('Dienst 1.3', 'R-B'))
    assert status == 200, bericht
    assert _rechnungen_je_anbieter() == {'R-A': 'Dienst 1-3', 'R-B': 'Dienst 1.3'}
    status, bericht = _uebernehmen(auth_client, 'rechnungen', MIT_ANBIETER,
                                   _rechnung_von('Dienst 1/3', 'R-C'))
    assert status == 400
    assert bericht['fehler'][0]['meldung'].startswith('Anbieter: „Dienst 1/3“ passt auf mehrere')


def test_doppelt_angelegter_anbieter_haelt_die_rechnung_nicht_auf(auth_client):
    """Anbieter lassen sich nicht umbenennen: Ein gleicher Name ist hier kein Fehler."""
    _haus('Musterhaus')
    _anbieter('Stadtkasse', 'Stadtkasse')
    status, bericht = _uebernehmen(auth_client, 'rechnungen', MIT_ANBIETER,
                                   _rechnung_von('stadtkasse'))
    assert status == 200, bericht
    assert _rechnungen_je_anbieter() == {'R-A': 'Stadtkasse'}


# --- Andere Schriften ------------------------------------------------------------

@pytest.mark.parametrize('vorhanden, genannt', [('Дом 1', 'Сад 1'), ('Σπίτι', 'Κήπος'),
                                                ('Haus René', 'Haus Renè')])
def test_buchstaben_anderer_schriften_zaehlen_mit(auth_client, vorhanden, genannt):
    _haus(vorhanden)
    status, _bericht = _uebernehmen(auth_client, 'rechnungen', RECHNUNG, _rechnung(genannt))
    assert _rechnungen_je_haus() == {}
    assert status == 400


def test_gross_und_klein_gilt_auch_in_anderer_schrift(auth_client):
    _haus('Дом 1')
    status, bericht = _uebernehmen(auth_client, 'rechnungen', RECHNUNG, _rechnung('ДОМ-1'))
    assert status == 200, bericht
    assert _rechnungen_je_haus() == {'R-A': 'Дом 1'}


# --- Rechnung nur für eine Wohnung, Tabellen-Erfassung ---------------------------

def _wohnung_je_rechnung():
    from nebenkostenfix.models import Apartment, CostInvoice
    namen = {w.id: w.name for w in Apartment.query.all()}
    return {r.invoice_number: namen.get(r.apartment_id) for r in CostInvoice.query.all()}


def test_rechnung_nur_fuer_die_genannte_wohnung(auth_client):
    _haus('Musterhaus', 'Etage 1', '1.1')
    status, bericht = _uebernehmen(auth_client, 'rechnungen', RECHNUNG,
                                   _rechnung('Musterhaus', 'R-A', 'etage 1'),
                                   _rechnung('Musterhaus', 'R-B', 'Etage -1'),
                                   _rechnung('Musterhaus', 'R-C', '11'))
    assert _wohnung_je_rechnung() == {}
    assert status == 400
    assert [f['zeile'] for f in bericht['fehler']] == [3, 4]
    status, bericht = _uebernehmen(auth_client, 'rechnungen', RECHNUNG,
                                   _rechnung('Musterhaus', 'R-A', 'etage 1'))
    assert status == 200, bericht
    assert _wohnung_je_rechnung() == {'R-A': 'Etage 1'}


def _tabelle(client, **werte):
    antwort = client.post('/api/import/rechnungen/tabelle', json={'uebernehmen': True, 'zeilen': [
        {'kostenart': 'Grundsteuer', 'betrag': '100,00', 'von': '01.01.2025', 'bis': '31.12.2025',
         'rechnungsnummer': 'R-A', **werte}]})
    return antwort.status_code, antwort.get_json()


def test_tabelle_nimmt_das_gewaehlte_von_zwei_gleichnamigen_haeusern(auth_client):
    from nebenkostenfix.models import CostInvoice, Property
    _haus('Musterhaus', 'EG')
    _haus('Musterhaus', 'EG')
    zweites = Property.query.order_by(Property.id.desc()).first()
    status, bericht = _tabelle(auth_client, immobilie='Musterhaus', immobilie_id=zweites.id,
                               wohnung='EG')
    assert status == 200, bericht
    rechnung = CostInvoice.query.one()
    assert rechnung.property_id == zweites.id
    assert rechnung.apartment_id == zweites.apartments[0].id


def test_tabelle_ohne_id_nimmt_weiter_den_genauen_namen(auth_client):
    _haus('Musterweg 1-3')
    _haus('Musterweg 13')
    status, bericht = _tabelle(auth_client, immobilie='Musterweg 13', anbieter='Dienst 13')
    assert status == 200, bericht
    assert _rechnungen_je_haus() == {'R-A': 'Musterweg 13'}


@pytest.mark.parametrize('kennung', [999, True, 'eins', 1.5])
def test_tabelle_mit_unbekannter_id_faellt_nicht_auf_den_namen_zurueck(auth_client, kennung):
    _haus('Musterhaus')
    status, bericht = _tabelle(auth_client, immobilie='Musterhaus', immobilie_id=kennung)
    assert _rechnungen_je_haus() == {}
    assert status == 400
    assert bericht['fehler'][0]['meldung'].startswith('Immobilie: Die ausgewählte Immobilie')
