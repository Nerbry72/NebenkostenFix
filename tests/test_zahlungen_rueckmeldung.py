"""Zahlungen: Rückmeldung nach dem Löschen und Erfassen, übergroße Kennungen.

Drei Befunde:

* Die Sammellöschung nannte die Zahl der übergebenen Kennungen. Mit einer
  unbekannten oder doppelten Kennung meldete sie mehr Zahlungen, als sie
  gelöscht hatte.
* Eine Serie mit einem einzigen Termin meldete „1 Zahlungen“. Seit die
  Oberfläche den Satz des Servers zeigt, steht das auf dem Bildschirm.
* Eine Kennung außerhalb des 64-Bit-Bereichs ging bis an SQLite durch und
  endete dort in einem OverflowError, also einer 500. In der Adresse ist sie
  eine unbekannte Kennung (404), in einer Liste eine unbrauchbare Eingabe
  (400).

Alle Werte erfunden.
"""

from __future__ import annotations

from datetime import date

import pytest
from werkzeug.routing import IntegerConverter

from nebenkostenfix.models import Payment, db
from tests import billing_factories as f

#: Die größte Zahl, die SQLite in einer Ganzzahl-Spalte hält.
GRENZE = 9223372036854775807


def _mieterin():
    haus = f.house('Testhaus Lindenweg')
    return f.tenant(f.apt(haus, 'W1', 50), 'Mieterin Muster', date(2024, 1, 1))


def _zwei_zahlungen():
    mieterin = _mieterin()
    return [f.payment(mieterin, 90.00, date(2024, 2, 1)).id,
            f.payment(mieterin, 90.00, date(2024, 3, 1)).id]


def _anzahl():
    db.session.expire_all()
    return Payment.query.count()


# --- Sammellöschung nennt die gelöschten Zeilen -------------------------------


def test_sammelloeschung_zaehlt_unbekannte_kennung_nicht_mit(auth_client, app_ctx):
    ids = _zwei_zahlungen()

    antwort = auth_client.delete('/api/payments/bulk', json={'ids': ids + [999999]})

    assert antwort.status_code == 200, antwort.get_json()
    assert antwort.get_json() == {'message': '2 Zahlungen gelöscht'}
    assert _anzahl() == 0


def test_sammelloeschung_zaehlt_doppelte_kennung_einmal(auth_client, app_ctx):
    ids = _zwei_zahlungen()

    antwort = auth_client.delete('/api/payments/bulk', json={'ids': [ids[0], ids[0]]})

    assert antwort.status_code == 200, antwort.get_json()
    assert antwort.get_json() == {'message': '1 Zahlung gelöscht'}
    assert _anzahl() == 1


def test_sammelloeschung_ohne_treffer_sagt_dass_nichts_geloescht_wurde(
        auth_client, app_ctx):
    _zwei_zahlungen()

    antwort = auth_client.delete('/api/payments/bulk', json={'ids': [999998, 999999]})

    assert antwort.status_code == 200, antwort.get_json()
    assert antwort.get_json() == {'message': 'Keine Zahlung gelöscht'}
    assert _anzahl() == 2


# --- Serie mit einem Termin ---------------------------------------------------


def test_serie_mit_einem_termin_meldet_die_einzahl(auth_client, app_ctx):
    mieterin = _mieterin()

    antwort = auth_client.post('/api/payments', json={
        'tenant_id': mieterin.id, 'amount': 90, 'type': 'Miete',
        'payment_date': '2024-02-01', 'is_recurring': True,
        'end_date': '2024-02-15'})

    assert antwort.status_code == 201, antwort.get_json()
    assert antwort.get_json()['message'] == '1 Zahlung erfolgreich erfasst'
    assert _anzahl() == 1


# --- Übergroße Kennungen ------------------------------------------------------


@pytest.mark.parametrize('kennung', [GRENZE + 1, 99999999999999999999])
@pytest.mark.parametrize('methode, pfad', [
    ('DELETE', '/api/payments/{}'),
    ('DELETE', '/api/invoices/{}'),
    ('GET', '/api/tenants/{}/export'),
    ('GET', '/api/billing/reports/{}/details'),
])
def test_uebergrosse_kennung_in_der_adresse_ist_404(
        auth_client, app_ctx, methode, pfad, kennung):
    antwort = auth_client.open(pfad.format(kennung), method=methode)

    assert antwort.status_code == 404, antwort.get_data(as_text=True)


def test_groesste_erlaubte_kennung_erreicht_die_route(auth_client, app_ctx):
    """Gegenprobe: die Grenze selbst ist eine gewöhnliche, unbekannte Kennung."""
    with app_ctx.app.test_request_context(
            f'/api/payments/{GRENZE}', method='DELETE') as anfrage:
        assert anfrage.request.endpoint == 'delete_payment'
        assert anfrage.request.view_args == {'id': GRENZE}
    assert auth_client.delete(f'/api/payments/{GRENZE}').status_code == 404


def test_jede_route_mit_ganzzahl_weist_die_uebergrosse_ab(auth_client, app_ctx):
    """Auch die Routen aus den Modulen (Geräte, Zugriffsschlüssel)."""
    adressen = app_ctx.app.url_map.bind('')
    geprueft, falsch = 0, []
    for regel in app_ctx.app.url_map.iter_rules():
        werte = {name: GRENZE + 1 if isinstance(konverter, IntegerConverter) else 'x'
                 for name, konverter in regel._converters.items()}
        if GRENZE + 1 not in werte.values():
            continue
        for methode in sorted(regel.methods - {'HEAD', 'OPTIONS'}):
            pfad = adressen.build(regel.endpoint, werte, method=methode)
            status = auth_client.open(pfad, method=methode).status_code
            geprueft += 1
            if status != 404:
                falsch.append((methode, regel.rule, status))
    assert geprueft > 50
    assert not falsch, falsch


def test_uebergrosse_kennung_ohne_anmeldung_bleibt_gesperrt(anon_client):
    """Erst die Anmeldung, dann 404: sonst verriete die Antwort die Route."""
    antwort = anon_client.delete(f'/api/payments/{GRENZE + 1}')

    assert antwort.status_code == 401
    assert antwort.get_json()['code'] == 'auth_required'


@pytest.mark.parametrize('kennung', [
    GRENZE + 1, -GRENZE - 2, 99999999999999999999, '99999999999999999999',
    float('inf')])
def test_uebergrosse_kennung_in_der_auswahl_ist_400(auth_client, app_ctx, kennung):
    ids = _zwei_zahlungen()

    antwort = auth_client.delete('/api/payments/bulk', json={'ids': ids + [kennung]})

    assert antwort.status_code == 400, antwort.get_data(as_text=True)
    rumpf = antwort.get_json()
    assert rumpf['feld'] == 'ids'
    assert '"Auswahl" (ids)' in rumpf['error']
    assert _anzahl() == 2, 'Bei einer Absage bleibt jede Zahlung stehen'
