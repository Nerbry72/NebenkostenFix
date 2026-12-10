"""CO2-Erstattung an Selbstversorger (§ 6 Abs. 2 CO2KostAufG).

Hat der Mieter einen eigenen Liefervertrag, ermittelt er die CO2-Kosten
selbst und verlangt vom Vermieter dessen Anteil (§ 5 Abs. 3, § 6 Abs. 2).
Der Vermieter verrechnet den Anspruch mit der naechsten Abrechnung. Die
Einstufung nimmt dieselbe Tabelle wie die Abrechnung (``co2.stufe_fuer``),
die Emission eines unterjaehrigen Lieferzeitraums wird nach § 5 Abs. 1 S. 5
auf ein Jahr umgerechnet und nach S. 3 gerundet.

Alle Daten sind erfunden.
"""

from datetime import date
from decimal import Decimal

from nebenkostenfix import co2
from nebenkostenfix.rechenkern import (
    CO2Erstattung,
    co2_erstattung_rechnen,
    rechne,
)
from tests.test_co2_etagenheizung import mieter, vorgang
from tests.test_pdf_heizung_co2 import _erzeuge, _geklebt, unkomprimiert  # noqa: F401
from nebenkostenfix.rechenkern import Wohnung

SELBST = Wohnung(id=1, name='EG', qm=50.0, selbstversorger=True)


def antrag(id=1, kg='950', euro='60.00', beginn=date(2024, 1, 1),
           ende=date(2024, 12, 31), rechnung=date(2025, 2, 10),
           anzeige=date(2025, 3, 1)):
    return CO2Erstattung(
        id=id, liefer_beginn=beginn, liefer_ende=ende,
        emission_kg=Decimal(kg), kosten=Decimal(euro),
        rechnungsdatum=rechnung, anzeige=anzeige)


def zeilen(ergebnis):
    return [z for z in ergebnis['line_items']
            if z['billing_type'] == 'co2_erstattung']


def test_abnahme_50_qm_950_kg_vermieter_12_euro():
    """950 kg / 50 m² = 19,0 kg/m²a -> Stufe 17 bis unter 22 -> 20 % von 60 €."""
    e = co2_erstattung_rechnen(antrag(), 50.0)
    assert e['kg_pro_qm'] == 19.0
    assert e['stufe'] == 3
    assert e['vermieter_prozent'] == 20
    assert e['betrag'] == Decimal('12.00')
    assert e['frist_abgelaufen'] is False


def test_unterjaehriger_lieferzeitraum_wird_auf_ein_jahr_umgerechnet():
    """§ 5 Abs. 1 S. 5: 475 kg in 181 Tagen sind 957,9 kg im Jahr.

    Ohne Umrechnung laege der Wert bei 9,5 kg/m²a (Stufe 1, nichts zu
    erstatten); umgerechnet sind es 19,2 kg/m²a und Stufe 3.
    """
    e = co2_erstattung_rechnen(
        antrag(kg='475', euro='30.00', beginn=date(2025, 1, 1),
               ende=date(2025, 6, 30)), 50.0)
    assert e['kg_pro_qm'] == 19.2
    assert e['stufe'] == 3
    assert e['betrag'] == Decimal('6.00')


def test_gutschrift_erscheint_in_der_naechsten_abrechnung():
    """Anzeige am 01.03.2025 -> verrechnet in der Abrechnung 2025."""
    ergebnis = rechne(vorgang(
        [SELBST], [mieter(1, 1)], [], co2_erstattungen=(antrag(),)))

    zeile, = zeilen(ergebnis)
    assert zeile['tenant_cost'] == Decimal('-12.00')
    assert '01.03.2025' in zeile['description']
    assert '§ 6 Abs. 2' in zeile['category']
    assert ergebnis['total_amount'] == Decimal('-12.00')
    assert ergebnis['balance'] == Decimal('-12.00')


def test_anzeige_vor_dem_zeitraum_kommt_in_die_naechste_abrechnung():
    """§ 6 Abs. 2: verrechnet wird „mit der nächsten Abrechnung“ -- auch
    wenn die Anzeige vor dem Abrechnungszeitraum liegt. Welche Anträge noch
    offen sind, entscheidet der Lader; der Kern verrechnet jeden, den er
    bekommt."""
    ergebnis = rechne(vorgang(
        [SELBST], [mieter(1, 1)], [],
        co2_erstattungen=(antrag(anzeige=date(2024, 11, 1),
                                 rechnung=date(2024, 10, 1)),)))
    zeile, = zeilen(ergebnis)
    assert zeile['tenant_cost'] == Decimal('-12.00')


def test_anzeige_nach_dreizehn_monaten_bekommt_den_fristhinweis():
    spaet = antrag(rechnung=date(2024, 2, 1), anzeige=date(2025, 3, 1))
    assert co2_erstattung_rechnen(spaet, 50.0)['frist_abgelaufen'] is True

    ergebnis = rechne(vorgang(
        [SELBST], [mieter(1, 1)], [], co2_erstattungen=(spaet,)))
    hinweise = [w for w in ergebnis['warnings']
                if w.startswith('W-CO2-ERSTATTUNG-FRIST')]
    assert hinweise and '§ 6 Abs. 2 Satz 1' in hinweise[0]


def test_anzeige_genau_zwoelf_monate_danach_ist_rechtzeitig():
    knapp = antrag(rechnung=date(2024, 3, 1), anzeige=date(2025, 3, 1))
    assert co2_erstattung_rechnen(knapp, 50.0)['frist_abgelaufen'] is False


def test_hinweis_paragraf_5a_bei_heizungsanlage_nach_gmodg():
    w = Wohnung(id=1, name='EG', qm=50.0, selbstversorger=True,
                heizung_gmodg=True)
    ergebnis = rechne(vorgang([w], [mieter(1, 1)], []))
    hinweise = [x for x in ergebnis['warnings']
                if x.startswith('W-CO2-PARAGRAF-5A')]
    assert hinweise and '01.01.2028' in hinweise[0]


def test_ohne_merkmal_kein_hinweis_paragraf_5a():
    ergebnis = rechne(vorgang([SELBST], [mieter(1, 1)], []))
    assert not [x for x in ergebnis['warnings']
                if x.startswith('W-CO2-PARAGRAF-5A')]


def test_gutschrift_steht_mit_saldo_im_pdf(unkomprimiert):  # noqa: F811
    ergebnis = rechne(vorgang(
        [SELBST], [mieter(1, 1)], [], co2_erstattungen=(antrag(),)))
    text = _geklebt(_erzeuge(ergebnis))
    assert 'CO2-Erstattung' in text
    assert '-12,00' in text


def test_stufe_kommt_aus_derselben_tabelle():
    """Keine zweite Stufentabelle: Grenzwert 22,0 ist Stufe 4 wie in co2."""
    e = co2_erstattung_rechnen(antrag(kg='1100'), 50.0)
    assert e['stufe'] == co2.stufe_fuer(22.0) == 4


def test_hinweis_paragraf_5a_sagt_was_zu_tun_ist():
    assert ' Sie ' in co2.HINWEIS_PARAGRAF_5A


def test_hinweis_erstattung_nennt_erfassung_und_zahlung_ohne_abrechnung():
    """W-CO2-ERSTATTUNG: Die Software rechnet jetzt; ohne weitere Abrechnung
    zahlt der Vermieter spätestens zwölf Monate nach der Anzeige."""
    text = co2.HINWEIS_ERSTATTUNG_MIETER
    assert 'rechnet den Anspruch nicht aus' not in text
    assert 'CO2-Erstattungsanträge' in text
    assert 'zwölf Monate nach der Anzeige' in text


# --- Mit Datenbank: Oberfläche, Festsetzung, Auskunft --------------------------

from datetime import timedelta  # noqa: E402

from nebenkostenfix.billing_engine import BillingEngine  # noqa: E402
from nebenkostenfix.models import CO2Erstattungsantrag, db  # noqa: E402
from tests import billing_factories as f  # noqa: E402

ANTRAG = {'liefer_beginn': '2024-01-01', 'liefer_ende': '2024-12-31',
          'emission_kg': '950', 'co2_kosten': '60,00',
          'rechnungsdatum': '2025-02-10', 'anzeige_datum': '2025-03-01'}


def _selbstversorger():
    haus = f.house('Testhaus CO2-Erstattung')
    wohnung = f.apt(haus, 'EG', 50, selbstversorger=True)
    return f.tenant(wohnung, 'Mieter Beispiel', date(2024, 1, 1))


def _anlegen(client, mieter_id, **werte):
    antwort = client.post(f'/api/tenants/{mieter_id}/co2_erstattungen',
                          data={**ANTRAG, **werte})
    assert antwort.status_code == 201, antwort.get_data(as_text=True)
    return antwort.get_json()['id']


def _gutschriften(mieter_id, von, bis, category_ids=None, vor_abrechnung_id=None):
    ergebnis = BillingEngine(mieter_id, von, bis, category_ids,
                             vor_abrechnung_id).calculate_bill()
    return [z for z in ergebnis['line_items'] if z['billing_type'] == 'co2_erstattung']


def _festsetzen(client, mieter_id, von, bis, **weiter):
    antwort = client.post('/api/billing/finalize', json={
        'tenant_id': mieter_id, 'start_date': von, 'end_date': bis, **weiter})
    assert antwort.status_code == 201, antwort.get_data(as_text=True)
    from nebenkostenfix.models import TenantBillingReport
    return TenantBillingReport.query.filter_by(tenant_id=mieter_id).order_by(
        TenantBillingReport.id.desc()).first().id


def test_api_legt_antrag_an_und_listet_ihn(auth_client, app_ctx):
    mieter = _selbstversorger()
    antrag_id = _anlegen(auth_client, mieter.id)
    liste = auth_client.get(f'/api/tenants/{mieter.id}/co2_erstattungen').get_json()
    eintrag, = liste
    assert eintrag['id'] == antrag_id
    assert eintrag['anzeige_datum'] == '2025-03-01'
    assert eintrag['vermieteranteil'] == '12.00'
    assert eintrag['stufe'] == 3
    assert eintrag['verrechnet_in'] is None
    assert eintrag['zahlen_bis'] == '2026-03-01'


def test_api_weist_ende_vor_beginn_ab(auth_client, app_ctx):
    mieter = _selbstversorger()
    antwort = auth_client.post(f'/api/tenants/{mieter.id}/co2_erstattungen',
                               data={**ANTRAG, 'liefer_ende': '2023-12-31'})
    assert antwort.status_code == 400
    assert CO2Erstattungsantrag.query.count() == 0


def test_festsetzung_verrechnet_den_antrag_genau_einmal(auth_client, app_ctx):
    """Erste Abrechnung nach der Anzeige verrechnet; die nächste nicht mehr."""
    mieter = _selbstversorger()
    antrag_id = _anlegen(auth_client, mieter.id, anzeige_datum='2024-11-01',
                         rechnungsdatum='2024-10-01')
    # Die Anzeige liegt im Vorjahr; die Abrechnung 2025 ist die erste danach.
    assert len(_gutschriften(mieter.id, '2025-01-01', '2025-12-31')) == 1
    bericht_id = _festsetzen(auth_client, mieter.id, '2025-01-01', '2025-12-31')
    db.session.expire_all()
    antrag = db.session.get(CO2Erstattungsantrag, antrag_id)
    assert antrag.verrechnet_in_id == bericht_id
    # Dieselbe Abrechnung rechnet ihn weiter (Korrektur, zweite Fassung) ...
    assert len(_gutschriften(mieter.id, '2025-01-01', '2025-12-31',
                             vor_abrechnung_id=bericht_id)) == 1
    # ... eine neue Abrechnung über denselben Zeitraum nicht ...
    assert _gutschriften(mieter.id, '2025-01-01', '2025-12-31') == []
    # ... und die nächste auch nicht.
    assert _gutschriften(mieter.id, '2026-01-01', '2026-12-31') == []
    # Ein verrechneter Antrag lässt sich nicht mehr löschen.
    assert auth_client.delete(f'/api/co2_erstattungen/{antrag_id}').status_code == 409


def test_anzeige_nach_heute_wartet(auth_client, app_ctx):
    """Erteilt wird heute; eine spätere Anzeige gehört in eine spätere Abrechnung."""
    mieter = _selbstversorger()
    morgen = (date.today() + timedelta(days=30)).isoformat()
    _anlegen(auth_client, mieter.id, anzeige_datum=morgen, rechnungsdatum='')
    assert _gutschriften(mieter.id, '2025-01-01', '2025-12-31') == []


def test_offener_antrag_laesst_sich_loeschen(auth_client, app_ctx):
    mieter = _selbstversorger()
    antrag_id = _anlegen(auth_client, mieter.id)
    assert auth_client.delete(f'/api/co2_erstattungen/{antrag_id}').status_code == 200
    assert CO2Erstattungsantrag.query.count() == 0


def test_heizung_gmodg_ueber_die_api(auth_client, app_ctx):
    mieter = _selbstversorger()
    wohnung = mieter.apartment
    antwort = auth_client.put(f'/api/apartments/{wohnung.id}', json={'heizung_gmodg': True})
    assert antwort.status_code == 200
    db.session.expire_all()
    assert wohnung.heizung_gmodg is True
    liste = auth_client.get(f'/api/properties/{wohnung.property_id}/apartments').get_json()
    assert liste[0]['heizung_gmodg'] is True


def test_auskunft_enthaelt_die_erstattungsantraege(auth_client, app_ctx):
    import io
    import json
    import zipfile
    mieter = _selbstversorger()
    _anlegen(auth_client, mieter.id)
    antwort = auth_client.get(f'/api/tenants/{mieter.id}/export')
    with zipfile.ZipFile(io.BytesIO(antwort.data)) as archiv:
        auskunft = json.loads(archiv.read('mieter-auskunft.json'))
    eintrag, = auskunft['co2_erstattungsantraege']
    assert eintrag['anzeige_datum'] == '2025-03-01'


def test_korrektur_aelterer_abrechnung_nimmt_offenen_antrag_nicht_auf(auth_client, app_ctx):
    """Eine festgesetzte ältere Abrechnung bleibt, wie sie war.

    Der Antrag kam nach ihrer Festsetzung; er gehört in die nächste neue
    Abrechnung, nicht in die Korrektur oder zweite Fassung der alten.
    """
    mieter = _selbstversorger()
    alt_id = _festsetzen(auth_client, mieter.id, '2024-01-01', '2024-12-31')
    antrag_id = _anlegen(auth_client, mieter.id)
    assert _gutschriften(mieter.id, '2024-01-01', '2024-12-31',
                         vor_abrechnung_id=alt_id) == []
    # Die zweite Fassung trägt dieselben Zahlen, also keine unechte 409.
    antwort = auth_client.post('/api/billing/finalize', json={
        'tenant_id': mieter.id, 'start_date': '2024-01-01',
        'end_date': '2024-12-31', 'detailed': True})
    assert antwort.status_code == 201, antwort.get_data(as_text=True)
    db.session.expire_all()
    assert db.session.get(CO2Erstattungsantrag, antrag_id).verrechnet_in_id is None


def test_zweite_teilabrechnung_im_selben_zeitraum_ohne_zweite_gutschrift(
        auth_client, app_ctx):
    """Teilabrechnungen ohne Überschneidung sind eigene Abrechnungen."""
    mieter = _selbstversorger()
    erste = f.category('Grundsteuer Teil A')
    zweite = f.category('Müllabfuhr Teil B')
    antrag_id = _anlegen(auth_client, mieter.id, anzeige_datum='2024-11-01',
                         rechnungsdatum='2024-10-01')
    erster_bericht = _festsetzen(auth_client, mieter.id, '2025-01-01', '2025-12-31',
                                 category_ids=[erste.id])
    db.session.expire_all()
    assert db.session.get(CO2Erstattungsantrag, antrag_id).verrechnet_in_id == erster_bericht
    assert _gutschriften(mieter.id, '2025-01-01', '2025-12-31',
                         category_ids=[zweite.id]) == []
    zweiter_bericht = _festsetzen(auth_client, mieter.id, '2025-01-01', '2025-12-31',
                                  category_ids=[zweite.id])
    assert zweiter_bericht != erster_bericht
    db.session.expire_all()
    assert db.session.get(CO2Erstattungsantrag, antrag_id).verrechnet_in_id == erster_bericht


def test_loeschen_der_abrechnung_macht_den_antrag_wieder_offen(auth_client, app_ctx):
    mieter = _selbstversorger()
    antrag_id = _anlegen(auth_client, mieter.id, anzeige_datum='2024-11-01',
                         rechnungsdatum='2024-10-01')
    bericht_id = _festsetzen(auth_client, mieter.id, '2025-01-01', '2025-12-31')
    assert auth_client.delete(f'/api/billing/reports/{bericht_id}').status_code == 200
    db.session.expire_all()
    assert db.session.get(CO2Erstattungsantrag, antrag_id).verrechnet_in_id is None
    assert len(_gutschriften(mieter.id, '2025-01-01', '2025-12-31')) == 1


def test_vorauszahlungsvorschlag_rechnet_ohne_gutschrift(auth_client, app_ctx):
    """Die Gutschrift ist einmalig; sie drückt keine künftige Vorauszahlung."""
    from app import _vorauszahlung_vorschlag
    mieter = _selbstversorger()
    for monat in range(1, 13):
        f.payment(mieter, 50, date(2025, monat, 1))
    _anlegen(auth_client, mieter.id, anzeige_datum='2024-11-01',
             rechnungsdatum='2024-10-01')
    ergebnis = BillingEngine(mieter.id, '2025-01-01', '2025-12-31').calculate_bill()
    assert Decimal(str(ergebnis['total_amount'])) == Decimal('-12.00')
    vorschlag = _vorauszahlung_vorschlag(mieter, ergebnis, None,
                                         stichtag=date(2026, 1, 15))
    assert vorschlag['kosten'] == '0.00'
    assert vorschlag['neu'] == '0.00'
