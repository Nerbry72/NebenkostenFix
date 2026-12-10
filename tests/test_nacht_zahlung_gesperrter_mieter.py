"""Zahlungen: Zahlung für ein gesperrtes Mietverhältnis.

Ein gelöschtes Mietverhältnis mit Aufbewahrungspflicht bleibt bis
``gesperrt_bis`` gesperrt gespeichert (NK-153, D-89). POST /api/payments
prüfte bisher nur, ob es den Mieter gibt, und speicherte eine Zahlung oder
Serie für ihn mit 201. Danach war sie unsichtbar, weil Listen, Fristenkalender
und Berichte gesperrte Mieter ausblenden (R-DSGVO-02), und mit der Löschung
nach Fristablauf verschwand sie. Erwartet: 400 am Feld tenant_id mit
deutschem Text, keine Payment- und keine VorauszahlungSoll-Zeilen. Alle Werte
sind erfunden.
"""

from __future__ import annotations

from datetime import date

import pytest

from nebenkostenfix.models import Payment, VorauszahlungSoll, db
from nebenkostenfix.tabellenimport import ZAHLUNGSARTEN
from tests import billing_factories as f

SPERRE = date(2034, 12, 31)


def _haus():
    """Mieter Eins (gesperrt) in W1, Mieterin Zwei (aktiv) in W2."""
    haus = f.house('Testhaus Nachtweg')
    eins = f.tenant(f.apt(haus, 'W1', 45), 'Mieter Eins',
                    date(2024, 1, 1), date(2024, 12, 31))
    zwei = f.tenant(f.apt(haus, 'W2', 55), 'Mieterin Zwei', date(2024, 1, 1))
    return eins, zwei


def _sperren(mieter):
    mieter.gesperrt_bis = SPERRE
    db.session.commit()


def _einzeln(client, tenant_id, **extra):
    daten = {'tenant_id': str(tenant_id), 'amount': '500.00',
             'payment_date': '2024-06-01', 'type': 'Miete'}
    daten.update(extra)
    return client.post('/api/payments', data=daten)


def _serie(client, tenant_id):
    return client.post('/api/payments', data={
        'tenant_id': str(tenant_id), 'amount': '80.00',
        'payment_date': '2024-01-01', 'end_date': '2024-12-01',
        'type': 'Nebenkostenvorauszahlung', 'is_recurring': 'true'})


def _pruefe_absage(antwort):
    assert antwort.status_code == 400, antwort.get_json()
    rumpf = antwort.get_json()
    assert rumpf['feld'] == 'tenant_id'
    assert 'gelöscht' in rumpf['error']
    assert '31.12.2034' in rumpf['error']
    assert 'Zahlungen lassen sich dafür nicht mehr erfassen' in rumpf['error']


def test_einzelzahlung_fuer_gesperrten_mieter_wird_abgewiesen(auth_client, app_ctx):
    eins, _ = _haus()
    _sperren(eins)

    antwort = _einzeln(auth_client, eins.id)

    _pruefe_absage(antwort)
    assert Payment.query.filter_by(tenant_id=eins.id).count() == 0


def test_serie_fuer_gesperrten_mieter_legt_nichts_an(auth_client, app_ctx):
    eins, _ = _haus()
    _sperren(eins)

    antwort = _serie(auth_client, eins.id)

    _pruefe_absage(antwort)
    assert Payment.query.count() == 0
    assert VorauszahlungSoll.query.count() == 0


@pytest.mark.parametrize('art', ZAHLUNGSARTEN)
def test_jede_zahlungsart_fuer_gesperrten_mieter_wird_abgewiesen(
        auth_client, app_ctx, art):
    eins, _ = _haus()
    _sperren(eins)

    antwort = _einzeln(auth_client, eins.id, type=art)

    _pruefe_absage(antwort)
    assert Payment.query.count() == 0


def test_sperre_wird_vor_der_abrechnung_geprueft(auth_client, app_ctx):
    """Mit einer fremden Abrechnungsnummer nennt der Fehler die Sperre."""
    eins, _ = _haus()
    _sperren(eins)

    antwort = _einzeln(auth_client, eins.id, type='Nebenkostenzahlung',
                       billing_report_id='1')

    _pruefe_absage(antwort)
    assert Payment.query.count() == 0


def test_vorhandene_zahlungen_des_gesperrten_mieters_bleiben(auth_client, app_ctx):
    eins, _ = _haus()
    f.payment(eins, 80.00, date(2024, 1, 1))
    f.payment(eins, 500.00, date(2024, 1, 1), 'Miete')
    _sperren(eins)
    vorher = sorted((z.payment_date, z.type, f'{z.amount:.2f}')
                    for z in Payment.query.filter_by(tenant_id=eins.id))

    assert _einzeln(auth_client, eins.id).status_code == 400
    assert _serie(auth_client, eins.id).status_code == 400

    nachher = sorted((z.payment_date, z.type, f'{z.amount:.2f}')
                     for z in Payment.query.filter_by(tenant_id=eins.id))
    assert nachher == vorher == [
        (date(2024, 1, 1), 'Miete', '500.00'),
        (date(2024, 1, 1), 'Nebenkostenvorauszahlung', '80.00')]
    assert VorauszahlungSoll.query.count() == 0


def test_gegenprobe_einzelzahlung_nicht_gesperrter_mieterin(auth_client, app_ctx):
    eins, zwei = _haus()
    _sperren(eins)

    antwort = _einzeln(auth_client, zwei.id)

    assert antwort.status_code == 201, antwort.get_json()
    zahlungen = Payment.query.all()
    assert [(z.tenant_id, z.payment_date, z.type, f'{z.amount:.2f}')
            for z in zahlungen] == [(zwei.id, date(2024, 6, 1), 'Miete', '500.00')]
    liste = auth_client.get('/api/payments').get_json()
    assert [(p['tenant_id'], p['payment_date']) for p in liste] == [
        (zwei.id, '2024-06-01')]


def test_gegenprobe_serie_nicht_gesperrter_mieterin(auth_client, app_ctx):
    eins, zwei = _haus()
    _sperren(eins)

    antwort = _serie(auth_client, zwei.id)

    assert antwort.status_code == 201, antwort.get_json()
    assert antwort.get_json()['message'] == '12 Zahlungen erfolgreich erfasst'
    zahlungen = Payment.query.order_by(Payment.payment_date).all()
    assert {z.tenant_id for z in zahlungen} == {zwei.id}
    assert [z.payment_date for z in zahlungen] == [
        date(2024, monat, 1) for monat in range(1, 13)]
    soll = VorauszahlungSoll.query.all()
    assert [(s.tenant_id, s.gueltig_ab, f'{s.betrag:.2f}') for s in soll] == [
        (zwei.id, date(2024, 1, 1), '80.00')]
    liste = auth_client.get('/api/payments').get_json()
    assert len(liste) == 12
    assert {p['tenant_id'] for p in liste} == {zwei.id}


def test_gegenprobe_ohne_sperre_bucht_mieter_eins_weiter(auth_client, app_ctx):
    """Erst die Sperre weist ab: derselbe Mieter ohne gesperrt_bis bucht."""
    eins, _ = _haus()

    antwort = _einzeln(auth_client, eins.id)

    assert antwort.status_code == 201, antwort.get_json()
    assert Payment.query.filter_by(tenant_id=eins.id).count() == 1


def test_unbekannte_mieter_id_bleibt_400(auth_client, app_ctx):
    eins, zwei = _haus()
    _sperren(eins)
    unbekannt = max(eins.id, zwei.id) + 1

    antwort = _einzeln(auth_client, unbekannt)

    assert antwort.status_code == 400, antwort.get_json()
    rumpf = antwort.get_json()
    assert rumpf['feld'] == 'tenant_id'
    assert rumpf['error'] == 'Diesen Mieter gibt es nicht.'
    assert Payment.query.count() == 0
