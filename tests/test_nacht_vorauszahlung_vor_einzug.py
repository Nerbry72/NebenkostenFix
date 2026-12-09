"""Eine Vorauszahlung vor dem Einzug fällt still aus jeder Abrechnung.

Die Abrechnung stutzt den Zeitraum auf das Mietverhältnis und zählt nur
Nebenkostenvorauszahlungen ab dem Einzug (``abrechnungsdaten``: ``payment_date
>= beginn``). Zahlt ein Mieter die erste Vorauszahlung wie üblich vor dem
Einzug (§ 556b Abs. 1 BGB: im Voraus), zählt sie in keiner Abrechnung: vor dem
Einzug gibt es für ihn keinen Zeitraum. Die Abrechnung verlangt diesen Betrag
ein zweites Mal, und nichts weist darauf hin.

Für den spiegelbildlichen Fall (Zahlung nach dem Auszug) gibt es seit H9 eine
Warnung (``_zahlungen_nach_auszug_warnung``), weil eine Zahlung, die "in keiner
Abrechnung zaehlt und niemandem auffiel", ein Fehler ist. Vor dem Einzug fehlt
sie. Erfassen lässt sich die Zahlung ohne Absage, die Handeingabe nimmt sie
an.

Der Test verlangt nur, dass die Zahlung nicht still verschwindet: Sie zählt
oder die Erzeugung warnt.

Fiktive Daten: Testhaus Vorweg, eine Wohnung mit 50 m², Einzug 01.01.2025,
Grundsteuer 1.200,00 EUR für 2025, Vorauszahlungen 100,00 EUR monatlich, die
für Januar am 30.12.2024 gezahlt.
"""

from datetime import date
from decimal import Decimal

from tests import billing_factories as f

AUFTRAG = {'start_date': '2025-01-01', 'end_date': '2025-12-31'}


def test_vorauszahlung_vor_dem_einzug_verschwindet_nicht_still(auth_client):
    grundsteuer = f.category('Grundsteuer')
    haus = f.house('Testhaus Vorweg')
    mieter = f.tenant(f.apt(haus, 'EG', 50.0), 'Mieter Vorweg', move_in=date(2025, 1, 1))
    f.profile(mieter, grundsteuer, 'qm')
    f.invoice(haus, grundsteuer, 1200.0, date(2025, 1, 1), date(2025, 12, 31))
    for monat in range(2, 13):
        f.payment(mieter, 100.0, date(2025, monat, 3))

    vorher = auth_client.post('/api/billing/generate',
                              json={'tenant_id': mieter.id, **AUFTRAG})
    assert vorher.status_code == 200, vorher.get_json()

    # Die Vorauszahlung für Januar, wie üblich vor dem Einzug überwiesen.
    erfasst = auth_client.post('/api/payments', json={
        'tenant_id': mieter.id, 'amount': 100, 'payment_date': '2024-12-30',
        'type': 'Nebenkostenvorauszahlung'})
    assert erfasst.status_code == 201

    nachher = auth_client.post('/api/billing/generate',
                               json={'tenant_id': mieter.id, **AUFTRAG})
    assert nachher.status_code == 200, nachher.get_json()
    v, n = vorher.get_json(), nachher.get_json()

    gezaehlt = Decimal(str(n['prepaid_amount'])) == Decimal('1200.00')
    gewarnt = len(n['warnings']) > len(v['warnings'])
    assert gezaehlt or gewarnt, (
        f"Vorauszahlungen {n['prepaid_amount']} (gezahlt 1200.00), Saldo {n['balance']}, "
        f"keine neue Warnung: {n['warnings']}")


# --- Die Warnung im Einzelnen (Bau) ------------------------------------------
#
# Fiktive Daten: Testhaus Nachtweg, Wohnung W1 mit 50 m², Grundsteuer nach
# Fläche, Hausrechnung 1.200,00 EUR für 2025, Einzug 01.01.2025,
# Vorauszahlungen 100,00 EUR monatlich.

EINZUG = date(2025, 1, 1)
TEXT_EINE = ('Vor dem Einzug am 01.01.2025 ist 1 Vorauszahlung über 100,00 € '
             'gebucht. Sie zählt in keiner Abrechnung. Prüfen Sie, ob das '
             'Zahlungsdatum stimmt oder ob sie dem Mieter gutzuschreiben ist.')
TEXT_ZWEI = ('Vor dem Einzug am 01.01.2025 sind 2 Vorauszahlungen über 200,00 € '
             'gebucht. Sie zählen in keiner Abrechnung. Prüfen Sie, ob das '
             'Zahlungsdatum stimmt oder ob sie dem Mieter gutzuschreiben sind.')
H9_TEXT = ('Nach dem Auszug am 30.06.2025 sind 3 Vorauszahlungen über 300,00 € gebucht. '
           'Sie zählen in keiner Abrechnung. Prüfen Sie, ob sie zurückzuzahlen oder '
           'falsch gebucht sind.')


def _mieter(name, move_out=None):
    grundsteuer = f.category('Grundsteuer')
    haus = f.house('Testhaus Nachtweg')
    mieter = f.tenant(f.apt(haus, 'W1', 50.0), name, move_in=EINZUG, move_out=move_out)
    f.profile(mieter, grundsteuer, 'qm')
    f.invoice(haus, grundsteuer, 1200.0, date(2025, 1, 1), date(2025, 12, 31))
    return mieter


def _erzeuge(client, mieter, auftrag=AUFTRAG):
    antwort = client.post('/api/billing/generate', json={'tenant_id': mieter.id, **auftrag})
    assert antwort.status_code == 200, antwort.get_json()
    return antwort.get_json()


def _vor_einzug(ergebnis):
    return [w for w in ergebnis['warnings'] if w.startswith('Vor dem Einzug')]


def _betraege(ergebnis):
    return {k: Decimal(str(ergebnis[k])) for k in ('total_amount', 'prepaid_amount', 'balance')}


def test_spaeherfall_warnt_mit_einzugsdatum_anzahl_und_summe(auth_client):
    mieter = _mieter('Mieter Eins')
    for monat in range(2, 13):
        f.payment(mieter, 100.0, date(2025, monat, 1))
    ohne = _erzeuge(auth_client, mieter)

    f.payment(mieter, 100.0, date(2024, 12, 30))
    mit = _erzeuge(auth_client, mieter)

    assert _vor_einzug(ohne) == []
    assert _vor_einzug(mit) == [TEXT_EINE]
    # Die Warnung blockiert nichts und rechnet nichts um.
    assert _betraege(mit) == _betraege(ohne)
    assert _betraege(mit)['prepaid_amount'] == Decimal('1100.00')


def test_zwei_zahlungen_vor_dem_einzug_nennen_anzahl_und_summe(auth_client):
    mieter = _mieter('Mieter Eins')
    f.payment(mieter, 100.0, date(2024, 12, 15))
    f.payment(mieter, 100.0, date(2024, 12, 30))
    for monat in range(2, 13):
        f.payment(mieter, 100.0, date(2025, monat, 1))

    assert _vor_einzug(_erzeuge(auth_client, mieter)) == [TEXT_ZWEI]


def test_miete_und_kaution_vor_dem_einzug_warnen_nicht(auth_client):
    mieter = _mieter('Mieter Eins')
    f.payment(mieter, 500.0, date(2024, 12, 30), ptype='Miete')
    f.payment(mieter, 900.0, date(2024, 12, 15), ptype='Kaution')
    for monat in range(1, 13):
        f.payment(mieter, 100.0, date(2025, monat, 1))

    assert _vor_einzug(_erzeuge(auth_client, mieter)) == []


def test_spaeterer_zeitraum_warnt_nicht_erneut(auth_client):
    mieter = _mieter('Mieter Eins')
    grundsteuer = f.category('Grundsteuer')
    f.invoice(mieter.apartment.property, grundsteuer, 1200.0,
              date(2026, 1, 1), date(2026, 12, 31), invoice_number='INV-2')
    f.payment(mieter, 100.0, date(2024, 12, 30))
    for monat in range(1, 12):
        f.payment(mieter, 100.0, date(2026, monat, 1))

    ergebnis = _erzeuge(auth_client, mieter,
                        {'start_date': '2026-01-01', 'end_date': '2026-12-31'})

    assert _vor_einzug(ergebnis) == []


def test_zeitraum_vor_dem_einzug_beginnend_warnt_auch(auth_client):
    # Ein Abrechnungsjahr ab 01.07.: der Einzug liegt mitten im Zeitraum.
    mieter = _mieter('Mieter Eins')
    f.payment(mieter, 100.0, date(2024, 12, 30))

    ergebnis = _erzeuge(auth_client, mieter,
                        {'start_date': '2024-07-01', 'end_date': '2025-06-30'})

    assert _vor_einzug(ergebnis) == [TEXT_EINE]


def test_gegenprobe_alle_zahlungen_ab_dem_einzugstag(auth_client):
    mieterin = _mieter('Mieterin Zwei')
    for monat in range(1, 13):
        f.payment(mieterin, 100.0, date(2025, monat, 1))

    ergebnis = _erzeuge(auth_client, mieterin)

    assert _vor_einzug(ergebnis) == []
    assert _betraege(ergebnis)['prepaid_amount'] == Decimal('1200.00')


def test_h9_nach_dem_auszug_bleibt_wie_bisher(auth_client):
    mieter = _mieter('Mieter Eins', move_out=date(2025, 6, 30))
    f.payment(mieter, 100.0, date(2024, 12, 30))
    for monat in range(2, 10):
        f.payment(mieter, 100.0, date(2025, monat, 1))

    ergebnis = _erzeuge(auth_client, mieter)

    assert H9_TEXT in ergebnis['warnings']
    assert _vor_einzug(ergebnis) == [TEXT_EINE]
    # Direkt hinter H9 eingehängt.
    stelle = ergebnis['warnings'].index(H9_TEXT)
    assert ergebnis['warnings'][stelle + 1] == TEXT_EINE
    assert _betraege(ergebnis)['prepaid_amount'] == Decimal('500.00')
