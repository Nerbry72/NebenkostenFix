"""Zählereinheit im Versionsvergleich: alte Einheit im Schnappschuss ist keine Änderung.

Seit die Direktrechnung „nach Verbrauch“ die Einheit des Zählers nennt
statt der Kostenart, trägt ``meter_details.unit`` bei einem Gaszähler „m³“,
wo der Schnappschuss einer früher festgesetzten Abrechnung noch „kWh“
hat. An den Zahlen ändert das nichts; die Einheit ist eine Angabe, keine
Rechengröße (``zaehler_einheit``).

Der Vergleich ``gleich_gerechnet`` hielt den Altbestand trotzdem für
verändert: Die zweite PDF-Fassung scheiterte mit 409, und die
Korrekturvorschau meldete nicht „unverändert“. Jetzt zählt die Einheit der
Zeile in ``meter_details`` nicht als Zahlenänderung. Ein geänderter
Zählerstand fällt weiter auf (Gegenprobe), ebenso jede Zahl in
``meter_details``.

Fiktive Daten: Testhaus Gasweg mit G1 und G2 (je 50 m²), ein Gaszähler in
m³ in G1, eine G1 zugewiesene Gasrechnung über 1000,00 EUR für 2025.
"""

import copy
from datetime import date

from billing_factories import apt, house, invoice, meter, profile, reading, tenant

ZEITRAUM = {'start_date': '2025-01-01', 'end_date': '2025-12-31'}


def _welt():
    """Liefert (Mieter-Kennung, Kennung der Endlesung von GA-1).

    Die Gasrechnung ist G1 direkt zugewiesen. Der Mieter zieht am 01.04.
    ein, G1 stand vorher leer: Sein Teil folgt dem Zähler (90 von 120 m³),
    ein berichtigter Stand ändert also den Betrag.
    """
    from nebenkostenfix.models import CostCategory, db

    gas = CostCategory.query.filter_by(betrkv_nr=4).first()
    assert gas is not None
    prop = house('Testhaus Gasweg')
    g1 = apt(prop, 'G1', 50.0)
    apt(prop, 'G2', 50.0)
    mieter = tenant(g1, 'Mieter Gas', move_in=date(2025, 4, 1))
    profile(mieter, gas, 'direkt')
    ga1 = meter(prop, gas, 'GA-1', is_main=False, apartment=g1)
    ga1.einheit = 'm³'
    reading(ga1, date(2025, 1, 1), 0.0)
    reading(ga1, date(2025, 4, 1), 30.0)
    ende_ga1 = reading(ga1, date(2026, 1, 1), 120.0)
    invoice(prop, gas, 1000.0, date(2025, 1, 1), date(2025, 12, 31), apartment=g1)
    db.session.commit()
    return mieter.id, ende_ga1.id


def _finalisiere(client, mieter_id, **zusatz):
    return client.post('/api/billing/finalize', json={
        'tenant_id': mieter_id, **ZEITRAUM, **zusatz})


def _bericht(bericht_id):
    from nebenkostenfix.models import db, TenantBillingReport

    return db.session.get(TenantBillingReport, bericht_id)


def _vorschau(client, bericht_id):
    antwort = client.get(f'/api/billing/reports/{bericht_id}/korrektur/vorschau')
    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    return antwort.get_json()


def _festgesetzt_mit_alter_einheit(auth_client):
    """Setzt fest und schreibt in den Schnappschuss die alte Einheit „kWh“.

    So sah ein Schnappschuss vor der Zählereinheit in der Direktrechnung
    aus. Liefert (Mieter, Lesung, Bericht).
    """
    from nebenkostenfix.models import db, TenantBillingReport

    mieter_id, lese_id = _welt()
    erste = _finalisiere(auth_client, mieter_id)
    assert erste.status_code == 201, erste.get_data(as_text=True)
    report = TenantBillingReport.query.one()
    version = report.aktuelle_version
    assert version.nummer == 1
    assert version.ergebnis['total_amount'] == '750.00'  # 1000 × 90/120
    assert report.document_path_detailed is None

    ergebnis = copy.deepcopy(version.ergebnis)
    zeilen = [z for z in ergebnis['line_items'] if z.get('meter_details')]
    assert zeilen, 'die Gaszeile trägt Zählerdetails'
    for zeile in zeilen:
        assert zeile['meter_details']['unit'] == 'm³'
        zeile['meter_details']['unit'] = 'kWh'
    version.ergebnis = ergebnis
    db.session.commit()
    return mieter_id, lese_id, report.id


def _berichtige_zaehlerstand(lese_id, wert=90.0):
    from nebenkostenfix.models import db, MeterReading

    db.session.get(MeterReading, lese_id).value = wert
    db.session.commit()


# --- Der Befund: alte Einheit, gleiche Zahlen --------------------------------


def test_alte_zaehlereinheit_im_schnappschuss_ist_in_der_vorschau_unveraendert(
        auth_client, app_ctx):
    _, _, bericht_id = _festgesetzt_mit_alter_einheit(auth_client)

    vorschau = _vorschau(auth_client, bericht_id)

    assert vorschau['unveraendert'] is True
    assert vorschau['summe']['alt'] == vorschau['summe']['neu']


def test_alte_zaehlereinheit_im_schnappschuss_haelt_die_zweite_fassung_nicht_auf(
        auth_client, app_ctx):
    mieter_id, _, bericht_id = _festgesetzt_mit_alter_einheit(auth_client)

    zweite = _finalisiere(auth_client, mieter_id, detailed=True)
    assert zweite.status_code == 201, zweite.get_data(as_text=True)

    report = _bericht(bericht_id)
    assert report.document_path_detailed is not None
    assert len(report.versionen) == 1


# --- Gegenproben: echte Änderungen fallen weiter auf --------------------------


def test_alte_zaehlereinheit_und_geaenderter_stand_bleiben_eine_aenderung(
        auth_client, app_ctx):
    mieter_id, lese_id, bericht_id = _festgesetzt_mit_alter_einheit(auth_client)
    _berichtige_zaehlerstand(lese_id)

    vorschau = _vorschau(auth_client, bericht_id)
    assert vorschau['unveraendert'] is False
    assert vorschau['summe']['alt'] != vorschau['summe']['neu']

    zweite = _finalisiere(auth_client, mieter_id, detailed=True)
    assert zweite.status_code == 409, zweite.get_data(as_text=True)
    assert _bericht(bericht_id).document_path_detailed is None


def _zeile(**zaehlerdetails):
    details = {'unit': 'm³', 'tenant_consumption': 100.0,
               'tenant_meter': {'unit': 'm³', 'consumption': 100.0}}
    details.update(zaehlerdetails)
    return {'total_amount': '1200.00',
            'line_items': [{'category': 'Gas', 'tenant_cost': '1200.00',
                            'meter_details': details}]}


def test_nur_die_zeileneinheit_der_zaehlerdetails_zaehlt_nicht():
    from nebenkostenfix.abrechnung_version import gleich_gerechnet

    neu = _zeile()
    assert gleich_gerechnet(_zeile(unit='kWh'), neu) is True
    # Jede Zahl in den Zählerdetails zählt weiter.
    assert gleich_gerechnet(_zeile(unit='kWh', tenant_consumption=80.0), neu) is False
    assert gleich_gerechnet(
        _zeile(tenant_meter={'unit': 'm³', 'consumption': 80.0}), neu) is False
    # Eng begrenzt: „unit“ an anderer Stelle bleibt Teil des Vergleichs.
    assert gleich_gerechnet(
        _zeile(tenant_meter={'unit': 'kWh', 'consumption': 100.0}), neu) is False
    alt, mit_einheit = copy.deepcopy(neu), copy.deepcopy(neu)
    alt['line_items'][0]['unit'] = 'kWh'
    mit_einheit['line_items'][0]['unit'] = 'm³'
    assert gleich_gerechnet(alt, mit_einheit) is False
