"""Zahlungen: die Serie hinterlegt ihr Soll ab dem Monatsersten.

POST /api/payments mit is_recurring hinterlegt bei einer Nebenkostenvorauszahlung
den Betrag als Soll (R-VZ-02). Stichtag war der Zahltag, zum Beispiel der
03.03.2024. ``vz.soll_ist`` rechnet tagesgenau (R-VZ-02 Nr. 2), also war der
März nur zu 29/31 geschuldet (93,55 € von 100,00 €). Die volle Märzzahlung
zählte als Überzahlung von 6,45 € und wurde gegen spätere Rückstände gerechnet.
Fehlte die Aprilzahlung, nannten Saldo und Zahlungserinnerung 93,55 € statt
100,00 €.

Erwartet (R-VZ-02 Nr. 1, das Soll gilt ab dem ersten Monat der Serie): der
Stichtag ist der Erste des ersten Monats, frühestens der Einzugstag. Die
Zahlungstermine bleiben, wie sie waren. Alle Namen, Daten und Beträge sind
erfunden.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from nebenkostenfix import zeit
from nebenkostenfix.models import Payment, VorauszahlungSoll, db
from tests import billing_factories as f

VZ = 'Nebenkostenvorauszahlung'


@pytest.fixture
def heute_fest(monkeypatch):
    """Ohne festen Tag liefe das Soll nach der Serie bis heute als Rückstand
    weiter. Am 20.12.2024 ist der Dezember laufend und zählt noch nicht."""
    monkeypatch.setattr(zeit, 'jetzt_utc', lambda: datetime(2024, 12, 20, 12, 0, 0))


@pytest.fixture
def haus(app_ctx, heute_fest):
    """Mieter Eins wohnt seit Jahresbeginn, Mieterin Zwei zieht zur Monatsmitte ein."""
    nachtweg = f.house('Testhaus Nachtweg')
    eins = f.tenant(f.apt(nachtweg, 'W1', 50), 'Mieter Eins', date(2024, 1, 1))
    zwei = f.tenant(f.apt(nachtweg, 'W2', 50), 'Mieterin Zwei', date(2024, 3, 15))
    db.session.commit()
    return eins, zwei


def _serie(client, mieter, beginn, ende='2024-12-03', betrag='100.00', art=VZ):
    antwort = client.post('/api/payments', data={
        'tenant_id': str(mieter.id), 'amount': betrag, 'type': art,
        'payment_date': beginn, 'end_date': ende, 'is_recurring': 'true'})
    assert antwort.status_code == 201, antwort.get_json()
    return antwort


def _soll(mieter):
    db.session.expire_all()
    return [(s.gueltig_ab, s.betrag) for s in
            VorauszahlungSoll.query.filter_by(tenant_id=mieter.id)
            .order_by(VorauszahlungSoll.gueltig_ab)]


def _ansicht(client, mieter):
    antwort = client.get(f'/api/tenants/{mieter.id}/vorauszahlungen')
    assert antwort.status_code == 200
    return antwort.get_json()


def _monat(ansicht, monat):
    return next(m for m in ansicht['monate'] if m['monat'] == monat)


# --- Der erste Monat trägt das volle Soll ---------------------------------------

def test_serie_ab_dem_dritten_hinterlegt_das_soll_ab_dem_ersten(auth_client, haus):
    eins, _ = haus
    _serie(auth_client, eins, '2024-03-03')

    assert _soll(eins) == [(date(2024, 3, 1), Decimal('100.00'))]
    ansicht = _ansicht(auth_client, eins)
    maerz = _monat(ansicht, '2024-03')
    assert (maerz['soll'], maerz['ist'], maerz['rueckstand']) == ('100.00', '100.00', False)
    assert ansicht['ueberzahlt'] == '0.00'
    assert (ansicht['offen'], ansicht['saldo']) == ('0.00', '0.00')
    assert ansicht['erinnerung'] is None


# --- Eine fehlende Monatszahlung kostet den vollen Betrag ------------------------

def test_fehlende_aprilzahlung_fordert_den_vollen_monatsbetrag(auth_client, haus):
    eins, _ = haus
    _serie(auth_client, eins, '2024-03-03')
    april = Payment.query.filter_by(tenant_id=eins.id, payment_date=date(2024, 4, 3)).one()
    assert auth_client.delete(f'/api/payments/{april.id}').status_code == 200

    ansicht = _ansicht(auth_client, eins)
    monat = _monat(ansicht, '2024-04')
    assert (monat['soll'], monat['ist'], monat['rueckstand']) == ('100.00', '0.00', True)
    assert (ansicht['offen'], ansicht['ueberzahlt'], ansicht['saldo']) == (
        '100.00', '0.00', '100.00')
    erinnerung = ansicht['erinnerung']
    assert '04/2024: fällig 100,00 €, gezahlt 0,00 €, offen 100,00 €' in erinnerung
    assert 'Offen sind insgesamt 100,00 €.' in erinnerung
    assert 'Überzahlungen' not in erinnerung


# --- Einzug zur Monatsmitte: vor dem Einzug gibt es kein Soll ---------------------

def test_serie_ab_dem_einzugstag_behaelt_den_einzugstag(auth_client, haus):
    _, zwei = haus
    _serie(auth_client, zwei, '2024-03-15', ende='2024-12-15')

    assert _soll(zwei) == [(date(2024, 3, 15), Decimal('100.00'))]
    # 17 von 31 Tagen: 100 € × 17/31 = 54,84 €, tagesgenau wie bisher.
    maerz = _monat(_ansicht(auth_client, zwei), '2024-03')
    assert maerz['soll'] == '54.84'


def test_serie_nach_dem_einzug_im_selben_monat_gilt_ab_dem_einzug(auth_client, haus):
    _, zwei = haus
    _serie(auth_client, zwei, '2024-03-20', ende='2024-12-20')

    assert _soll(zwei) == [(date(2024, 3, 15), Decimal('100.00'))]


# --- Ein Stichtag am Monatsersten wird berichtigt, nicht verdoppelt -------------

def test_vorhandener_stichtag_am_ersten_wird_berichtigt(auth_client, haus):
    eins, _ = haus
    vorher = auth_client.post(f'/api/tenants/{eins.id}/vorauszahlung_soll',
                              data={'gueltig_ab': '2024-03-01', 'betrag': '80.00'})
    assert vorher.status_code == 201, vorher.get_json()

    antwort = _serie(auth_client, eins, '2024-03-03')

    assert _soll(eins) == [(date(2024, 3, 1), Decimal('100.00'))]
    assert 'soll_unveraendert' not in antwort.get_json()


# --- Die Serie ersetzt jedes Soll vom Stichtag bis zum Zahltag --------------------
#
# Blieb ein Eintrag zwischen dem Monatsersten und dem Zahltag stehen, gewann er in
# ``soll_ist`` als der spätere: Ab seinem Tag galt dauerhaft der alte Betrag.

def _soll_anlegen(client, mieter, *eintraege):
    for ab, betrag in eintraege:
        antwort = client.post(f'/api/tenants/{mieter.id}/vorauszahlung_soll',
                              data={'gueltig_ab': ab, 'betrag': betrag})
        assert antwort.status_code == 201, antwort.get_json()


def test_soll_am_zahltag_wird_ersetzt_und_gilt_nicht_weiter(auth_client, haus):
    eins, _ = haus
    _soll_anlegen(auth_client, eins, ('2024-03-03', '80.00'))

    antwort = _serie(auth_client, eins, '2024-03-03').get_json()

    assert _soll(eins) == [(date(2024, 3, 1), Decimal('100.00'))]
    ansicht = _ansicht(auth_client, eins)
    assert {m['monat']: m['soll'] for m in ansicht['monate'] if m['monat'] >= '2024-03'} == {
        f'2024-{monat:02d}': '100.00' for monat in range(3, 13)}
    assert (ansicht['offen'], ansicht['ueberzahlt'], ansicht['saldo']) == (
        '0.00', '0.00', '0.00')
    assert antwort['message'] == (
        '10 Zahlungen erfolgreich erfasst. '
        'Das bisherige Soll von 80,00 € ab 03.03.2024 wurde ersetzt.')
    assert 'soll_unveraendert' not in antwort


def test_soll_zwischen_stichtag_und_zahltag_wird_ersetzt(auth_client, haus):
    eins, _ = haus
    _soll_anlegen(auth_client, eins, ('2024-03-10', '80.00'))

    antwort = _serie(auth_client, eins, '2024-03-15', ende='2024-12-15').get_json()

    assert _soll(eins) == [(date(2024, 3, 1), Decimal('100.00'))]
    assert _monat(_ansicht(auth_client, eins), '2024-04')['soll'] == '100.00'
    assert 'Das bisherige Soll von 80,00 € ab 10.03.2024 wurde ersetzt.' in antwort['message']


def test_ersetztes_soll_am_monatsersten_steht_in_der_meldung(auth_client, haus):
    eins, _ = haus
    _soll_anlegen(auth_client, eins, ('2024-03-01', '80.00'))

    antwort = _serie(auth_client, eins, '2024-03-03').get_json()

    assert _soll(eins) == [(date(2024, 3, 1), Decimal('100.00'))]
    assert antwort['message'] == (
        '10 Zahlungen erfolgreich erfasst. '
        'Das bisherige Soll von 80,00 € ab 01.03.2024 wurde ersetzt.')


def test_mehrere_ersetzte_soll_betraege_stehen_alle_in_der_meldung(auth_client, haus):
    """Der gleich hohe Eintrag vom 05.03. geht mit auf, ist aber keine Meldung wert."""
    eins, _ = haus
    _soll_anlegen(auth_client, eins, ('2024-03-01', '80.00'), ('2024-03-05', '100.00'),
                  ('2024-03-10', '90.00'))

    antwort = _serie(auth_client, eins, '2024-03-15', ende='2024-12-15').get_json()

    assert _soll(eins) == [(date(2024, 3, 1), Decimal('100.00'))]
    assert antwort['message'] == (
        '10 Zahlungen erfolgreich erfasst. Das bisherige Soll von '
        '80,00 € ab 01.03.2024 und 90,00 € ab 10.03.2024 wurde ersetzt.')


def test_gleich_hohes_soll_am_zahltag_geht_ohne_meldung_auf(auth_client, haus):
    eins, _ = haus
    _soll_anlegen(auth_client, eins, ('2024-03-03', '100.00'))

    antwort = _serie(auth_client, eins, '2024-03-03').get_json()

    assert _soll(eins) == [(date(2024, 3, 1), Decimal('100.00'))]
    assert antwort['message'] == '10 Zahlungen erfolgreich erfasst'


def test_einzug_im_monat_ersetzt_ab_dem_einzugstag(auth_client, haus):
    _, zwei = haus
    _soll_anlegen(auth_client, zwei, ('2024-03-18', '80.00'))

    antwort = _serie(auth_client, zwei, '2024-03-20', ende='2024-12-20').get_json()

    assert _soll(zwei) == [(date(2024, 3, 15), Decimal('100.00'))]
    assert 'Das bisherige Soll von 80,00 € ab 18.03.2024 wurde ersetzt.' in antwort['message']


def test_soll_vor_dem_stichtag_und_nach_dem_zahltag_bleibt(auth_client, haus):
    """Die geplante Erhöhung liegt einen Tag nach dem Zahltag, noch im selben Monat;
    auch das Soll eines anderen Mieters bleibt."""
    eins, zwei = haus
    _soll_anlegen(auth_client, eins, ('2024-02-29', '70.00'), ('2024-03-04', '120.00'),
                  ('2024-07-01', '130.00'))
    _soll_anlegen(auth_client, zwei, ('2024-03-15', '60.00'))

    antwort = _serie(auth_client, eins, '2024-03-03').get_json()

    assert _soll(eins) == [
        (date(2024, 2, 29), Decimal('70.00')), (date(2024, 3, 1), Decimal('100.00')),
        (date(2024, 3, 4), Decimal('120.00')), (date(2024, 7, 1), Decimal('130.00'))]
    assert _soll(zwei) == [(date(2024, 3, 15), Decimal('60.00'))]
    assert antwort['message'] == '10 Zahlungen erfolgreich erfasst'


# --- Gegenproben: was sich nicht ändert ------------------------------------------

def test_mietserie_laesst_das_vorauszahlungs_soll_stehen(auth_client, haus):
    eins, _ = haus
    _soll_anlegen(auth_client, eins, ('2024-03-03', '80.00'))

    antwort = _serie(auth_client, eins, '2024-03-03', art='Miete').get_json()

    assert _soll(eins) == [(date(2024, 3, 3), Decimal('80.00'))]
    assert antwort['message'] == '10 Zahlungen erfolgreich erfasst'


def test_serie_am_fuenfzehnten_traegt_das_soll_fuer_den_ganzen_ersten_monat(auth_client, app_ctx):
    """Januar und Februar sind gezahlt, der März bis zum Auszug fehlt: offen sind
    100,00 €, nicht 54,84 € (100 € × 17/31 im Januar, Rest als Überzahlung)."""
    mieter = f.tenant(f.apt(f.house('Testhaus Serienweg'), 'EG', 50), 'Mieter Serie',
                      date(2024, 1, 1), date(2024, 3, 31))
    _serie(auth_client, mieter, '2024-01-15', ende='2024-02-15')

    assert _soll(mieter) == [(date(2024, 1, 1), Decimal('100.00'))]
    ansicht = _ansicht(auth_client, mieter)
    assert _monat(ansicht, '2024-01')['soll'] == '100.00'
    assert ansicht['saldo'] == '100.00', (ansicht['offen'], ansicht['ueberzahlt'])


def test_serie_vor_dem_einzug_legt_kein_soll_an(auth_client, haus):
    _, zwei = haus
    _serie(auth_client, zwei, '2024-03-10', ende='2024-05-10')

    assert Payment.query.filter_by(tenant_id=zwei.id).count() == 3
    assert _soll(zwei) == []


def test_mietserie_legt_kein_soll_an(auth_client, haus):
    eins, _ = haus
    _serie(auth_client, eins, '2024-03-03', art='Miete')

    assert Payment.query.filter_by(tenant_id=eins.id).count() == 10
    assert VorauszahlungSoll.query.count() == 0


def test_zahlungstermine_bleiben_am_zahltag(auth_client, haus):
    eins, _ = haus
    antwort = _serie(auth_client, eins, '2024-03-03')

    assert antwort.get_json()['message'] == '10 Zahlungen erfolgreich erfasst'
    termine = [p.payment_date for p in
               Payment.query.filter_by(tenant_id=eins.id).order_by(Payment.payment_date)]
    assert termine == [date(2024, monat, 3) for monat in range(3, 13)]


def test_serie_ab_dem_ersten_bleibt_wie_bisher(auth_client, haus):
    eins, _ = haus
    _serie(auth_client, eins, '2024-03-01', ende='2024-12-01')

    assert _soll(eins) == [(date(2024, 3, 1), Decimal('100.00'))]
    ansicht = _ansicht(auth_client, eins)
    assert (ansicht['offen'], ansicht['ueberzahlt'], ansicht['saldo']) == (
        '0.00', '0.00', '0.00')
