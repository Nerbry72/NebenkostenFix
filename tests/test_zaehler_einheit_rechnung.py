"""Zählereinheit: m³ statt kWh erkennen und richtig ausweisen.

Gefunden bei einer Gasabrechnung: Gaszähler zählen meist Kubikmeter, der
Versorger rechnet sie über Brennwert und Zustandszahl in kWh um. Die
Kostenart Nr. 4 (Heizung) leitet aber „kWh“ ab. Wer beim Zähler keine
Einheit einträgt, bekommt Kubikmeter als Kilowattstunden ausgewiesen.

Zwei Dinge folgen daraus:

1. Weist die Rechnung ihre Menge in kWh aus (``menge_kwh``) und ergeben die
   Ablesungen eines kWh-Zählers weniger als ein Fünftel davon, fragt die
   App nach: „Zählt der Zähler vielleicht m³?“. Ein m³-Gaszähler liegt
   typisch um den Faktor 10 unter der kWh-Menge. Geprüft wird nur diese
   Richtung, weil nur sie zu der Verwechslung passt.
2. Die Direktrechnung „nach Verbrauch“ nennt die Einheit des Zählers, nicht
   die der Kostenart. Die Beträge ändern sich dadurch nicht.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from nebenkostenfix.rechenkern import (
    Kategorie, Mieter, Rechnung, Stand, Vorgang, Wohnung, Zaehler, rechne)
from billing_factories import apt, house, tenant

BEGINN = date(2025, 1, 1)
EINZUG = date(2025, 4, 1)
ENDE = date(2025, 12, 31)
GRENZE = date(2026, 1, 1)
GAS = Kategorie(id=5, name='Gas', braucht_zaehler=True, betrkv_nr=4)
CODE = 'W-ZAEHLER-EINHEIT'


def _zaehler(zid=10, wohnung_id=1, ende=500.0, einheit=None, haupt=False, staende=None):
    return Zaehler(
        id=zid, nummer=f'Z-{zid}', kategorie_id=5, kategorie_name='Gas',
        ist_hauptzaehler=haupt, immobilie_id=1, wohnung_id=None if haupt else wohnung_id,
        kategorie_betrkv_nr=4, einheit=einheit,
        staende=staende if staende is not None else (Stand(BEGINN, 0.0), Stand(GRENZE, ende)))


def _vorgang(menge_kwh=Decimal('5000'), zaehler=None, wohnung_id=1, einzug=BEGINN):
    """1000,00 EUR Gas, ganzes Jahr; ein Mieter in Wohnung 1, eine Nachbarwohnung."""
    eins = Wohnung(id=1, name='Wohnung 1', qm=50.0)
    zwei = Wohnung(id=2, name='Wohnung 2', qm=50.0)
    mieter = Mieter(id=1, name='Mieter 1', einzug=einzug, auszug=None, wohnung_id=1)
    nachbar = Mieter(id=2, name='Mieter 2', einzug=BEGINN, auszug=None, wohnung_id=2)
    return Vorgang(
        mieter=mieter, wohnung=eins, immobilie_id=1, immobilie_name='Hauptstrasse 1',
        beginn=max(einzug, BEGINN), ende=ENDE, wohnungen=(eins, zwei),
        mieter_der_immobilie=(mieter, nachbar),
        profile={GAS.id: 'direkt'},
        rechnungen=(Rechnung(id=1, kategorie=GAS, betrag=Decimal('1000.00'),
                             beginn=BEGINN, ende=ENDE, wohnung_id=wohnung_id,
                             menge_kwh=menge_kwh),),
        zaehler=zaehler if zaehler is not None else (_zaehler(),),
    )


def _hinweise(ergebnis):
    return [w for w in ergebnis['warnings'] if CODE in str(w)]


# --- Warnung -------------------------------------------------------------

def test_5000_kwh_gegen_500_aus_dem_zaehler_warnt():
    """Abnahme: Rechnung 5000 kWh, Ablesungen eines kWh-Zählers 500 -> Warnung."""
    hinweise = _hinweise(rechne(_vorgang()))
    assert len(hinweise) == 1
    text = hinweise[0]
    assert 'Zählt der Zähler vielleicht m³?' in text
    assert '„Gas“' in text
    assert '5000,0 kWh' in text
    assert '500,0 kWh' in text
    assert 'Z-10' in text
    assert '01.01.2025 – 31.12.2025' in text


def test_hinweis_verspricht_keine_gleichen_betraege():
    """Der Hinweis sagt nicht, die Beträge blieben gleich.

    An einer Heizungsanlage rechnet die Einheit des Zählers mit. Ein
    solches Versprechen wäre falsch.
    """
    text = _hinweise(rechne(_vorgang()))[0]
    assert 'Beträge ändern sich' not in text
    assert 'ändern sich dadurch nicht' not in text
    assert text.endswith('Stellen Sie dann bei diesem Zähler die Maßeinheit „m³“ ein.')


def test_hinweis_nennt_einen_zaehler_in_der_einzahl():
    """Ein Zähler misst die Rechnung: der Satz spricht von ihm allein."""
    text = _hinweise(rechne(_vorgang()))[0]
    assert 'die Ablesungen von Zähler Z-10 ergeben' in text
    assert 'Zählt der Zähler vielleicht m³?' in text
    assert 'mehreren' not in text


def test_hinweis_nennt_mehrere_zaehler_in_der_mehrzahl():
    """Misst die Summe mehrerer Zähler die Rechnung, gilt Frage und Rat für jeden.

    Die Prüfung läuft nur, wenn alle Zähler der Rechnung kWh zählen; ist
    einer schon m³, bleibt sie stumm. Der Rat nennt deshalb jeden Zähler.
    """
    text = _hinweise(rechne(_haus((_zaehler(10, 1, 250.0), _zaehler(11, 2, 250.0)))))[0]
    assert 'die Ablesungen der Zähler Z-10, Z-11 ergeben zusammen' in text
    assert 'Zählen die Zähler vielleicht m³?' in text
    assert text.endswith('Stellen Sie dann bei jedem dieser Zähler die Maßeinheit „m³“ ein.')


def test_5000_kwh_gegen_4800_aus_dem_zaehler_warnt_nicht():
    """Abnahme: bei 4800 aus den Ablesungen passt die Einheit."""
    assert not _hinweise(rechne(_vorgang(zaehler=(_zaehler(ende=4800.0),))))


def test_genau_faktor_fuenf_warnt_nicht():
    """„Mehr als Faktor 5“: 2500 gegen 500 ist genau fünf, also noch kein Hinweis."""
    assert not _hinweise(rechne(_vorgang(menge_kwh=Decimal('2500'))))


def test_knapp_ueber_faktor_fuenf_warnt():
    assert _hinweise(rechne(_vorgang(menge_kwh=Decimal('2500.1'))))


def test_ohne_menge_auf_der_rechnung_keine_pruefung():
    assert not _hinweise(rechne(_vorgang(menge_kwh=None)))


def test_menge_null_wird_nicht_geprueft():
    assert not _hinweise(rechne(_vorgang(menge_kwh=Decimal('0'))))


def test_m3_zaehler_wird_nicht_geprueft():
    """Steht der Zähler schon auf m³, ist die Frage beantwortet."""
    vorgang = _vorgang(zaehler=(_zaehler(einheit='m³'),))
    assert not _hinweise(rechne(vorgang))


def test_mehr_am_zaehler_als_auf_der_rechnung_warnt_nicht():
    """Die andere Richtung passt nicht zur m³-Verwechslung und bleibt still."""
    assert not _hinweise(rechne(_vorgang(menge_kwh=Decimal('500'),
                                         zaehler=(_zaehler(ende=5000.0),))))


def test_zaehler_ohne_ablesungen_wird_nicht_geprueft():
    vorgang = _vorgang(zaehler=(_zaehler(staende=(Stand(BEGINN, 0.0),)),))
    assert not _hinweise(rechne(vorgang))


def test_zaehler_ohne_verbrauch_wird_nicht_geprueft():
    vorgang = _vorgang(zaehler=(_zaehler(ende=0.0),))
    assert not _hinweise(rechne(vorgang))


def test_rechnung_ohne_zaehler_wird_nicht_geprueft():
    vorgang = replace(_vorgang(zaehler=()), profile={})
    assert not _hinweise(rechne(vorgang))


def _haus(zaehler):
    """Dieselbe Rechnung, aber für das ganze Haus statt für Wohnung 1."""
    return replace(_vorgang(zaehler=zaehler, wohnung_id=None), profile={})


def test_hausrechnung_summiert_alle_wohnungszaehler():
    """Ohne Hauptzähler zählt die Summe aller Zähler der Rechnung: 250 + 250."""
    hinweise = _hinweise(rechne(_haus((_zaehler(10, 1, 250.0), _zaehler(11, 2, 250.0)))))
    assert len(hinweise) == 1
    assert 'Z-10' in hinweise[0] and 'Z-11' in hinweise[0]
    assert '500,0 kWh' in hinweise[0]


def test_hausrechnung_ohne_hauptzaehler_mit_luecke_warnt_nicht():
    """Falscher Alarm: Nur Wohnung 1 hat einen Zähler, Wohnung 2 keinen.

    Ohne Hauptzähler misst die Summe der Wohnungszähler dann nur einen Teil
    des Hauses. 500 gegen 5000 kWh heißt hier nicht „m³“, sondern „Wohnung 2
    fehlt“. Geprüft wird nur, wenn jede Wohnung einen Zähler der Kostenart hat.
    """
    assert not _hinweise(rechne(_haus((_zaehler(10, 1, 500.0),))))


def test_hausrechnung_ohne_hauptzaehler_zaehler_anderer_kostenart_zaehlt_nicht():
    """Ein Zähler einer anderen Kostenart in Wohnung 2 schließt die Lücke nicht."""
    fremd = replace(_zaehler(11, 2, 500.0), kategorie_id=99, kategorie_name='Wasser')
    assert not _hinweise(rechne(_haus((_zaehler(10, 1, 500.0), fremd))))


def test_hausrechnung_passt_mit_beiden_zaehlern():
    """2600 + 2400 = 5000: die Summe passt, auch wenn ein Zähler allein klein wäre."""
    vorgang = _haus((_zaehler(10, 1, 2600.0), _zaehler(11, 2, 2400.0)))
    assert not _hinweise(rechne(vorgang))


def test_hausrechnung_mit_hauptzaehler_misst_den_hauptzaehler():
    """Gibt es einen Hauptzähler, misst er die Rechnung; die Wohnungszähler nicht."""
    vorgang = _haus((_zaehler(9, ende=500.0, haupt=True),
                     _zaehler(10, 1, 2600.0), _zaehler(11, 2, 2400.0)))
    hinweise = _hinweise(rechne(vorgang))
    assert len(hinweise) == 1
    assert 'Z-9' in hinweise[0] and 'Z-10' not in hinweise[0]


def test_hausrechnung_mit_hauptzaehler_prueft_auch_bei_wohnung_ohne_zaehler():
    """Der Hauptzähler misst das ganze Haus; eine Wohnung ohne Zähler ist keine Lücke.

    Die Lückenregel gilt nur für die Summe der Wohnungszähler. Mit
    Hauptzähler wird geprüft, ob Wohnung 2 oder gar keine Wohnung einen
    eigenen Zähler hat.
    """
    for zaehler in ((_zaehler(9, ende=500.0, haupt=True), _zaehler(10, 1, 2600.0)),
                    (_zaehler(9, ende=500.0, haupt=True),)):
        hinweise = _hinweise(rechne(_haus(zaehler)))
        assert len(hinweise) == 1
        assert 'Z-9' in hinweise[0] and 'Z-10' not in hinweise[0]


def _mit_inaktiver_wohnung_zwei(vorgang):
    eins, zwei = vorgang.wohnungen
    return replace(vorgang, wohnungen=(eins, replace(zwei, ist_aktiv=False)))


def test_inaktive_wohnung_ohne_zaehler_ist_eine_luecke():
    """Auch eine inaktive Wohnung steht im Haus; ihr Verbrauch steckt in der Hausrechnung.

    Fehlt ihr ohne Hauptzähler der Zähler, misst die Summe nur einen Teil
    des Hauses: keine Prüfung, wie bei einer aktiven Wohnung.
    """
    vorgang = _mit_inaktiver_wohnung_zwei(_haus((_zaehler(10, 1, 500.0),)))
    assert not _hinweise(rechne(vorgang))


def test_zaehler_einer_inaktiven_wohnung_zaehlt_mit():
    """Hat die inaktive Wohnung einen Zähler, geht er in die Summe ein: 250 + 250."""
    vorgang = _mit_inaktiver_wohnung_zwei(
        _haus((_zaehler(10, 1, 250.0), _zaehler(11, 2, 250.0))))
    hinweise = _hinweise(rechne(vorgang))
    assert len(hinweise) == 1
    assert 'Z-11' in hinweise[0] and '500,0 kWh' in hinweise[0]


def test_ein_m3_zaehler_unter_mehreren_haelt_die_pruefung_an():
    """Ist ein Zähler der Rechnung schon m³, ist die Summe nicht in kWh."""
    vorgang = _haus((_zaehler(10, 1, 250.0), _zaehler(11, 2, 250.0, einheit='m³')))
    assert not _hinweise(rechne(vorgang))


def _prozenthaus(menge_kwh=Decimal('5000')):
    """Hausrechnung Gas nach vereinbartem Prozentsatz, jede Wohnung mit kWh-Zähler.

    Mieter 1 trägt 40 %, Mieter 2 60 %; beide haben den Hinweis zu § 2
    HeizkostenV bestätigt. Die Zähler ergeben zusammen 500 kWh.
    """
    vorgang = _vorgang(menge_kwh=menge_kwh, wohnung_id=None,
                       zaehler=(_zaehler(10, 1, 250.0), _zaehler(11, 2, 250.0)))
    return replace(
        vorgang, profile={GAS.id: 'prozent'}, prozentanteile={GAS.id: Decimal('40')},
        profile_der_immobilie={2: {GAS.id: 'prozent'}},
        prozentanteile_der_immobilie={2: {GAS.id: Decimal('60')}},
        heizkostenv_bestaetigungen=frozenset({(1, GAS.id), (2, GAS.id)}))


def test_prozentumlage_prueft_die_zaehlereinheit_trotzdem():
    """Der Hinweis gilt dem Zähler, nicht dem Verteilerschlüssel.

    Nach Prozentsatz hängt der Betrag dieses Mieters nicht an den
    Ablesungen. Der Zähler zählt trotzdem in der falschen Einheit, und seine
    Ablesungen stehen im Verbrauchsnachweis. Wie bei der Umlage nach
    Wohnfläche fragt die Abrechnung deshalb auch hier nach.
    """
    hinweise = _hinweise(rechne(_prozenthaus()))
    assert len(hinweise) == 1
    assert 'die Ablesungen der Zähler Z-10, Z-11 ergeben zusammen' in hinweise[0]
    assert '500,0 kWh' in hinweise[0]


def test_prozentumlage_rechnet_mit_und_ohne_menge_gleich():
    """Die Menge der Rechnung ändert an der Prozentumlage nichts: 40 % von 1000,00 EUR."""
    mit = rechne(_prozenthaus())['line_items'][0]
    ohne = rechne(_prozenthaus(menge_kwh=None))['line_items'][0]
    assert 'vereinbartem Prozentsatz' in mit['description']
    assert mit['tenant_cost'] == ohne['tenant_cost'] == Decimal('400.00')


def test_zwei_rechnungen_derselben_kostenart_werden_nicht_vermengt():
    """Jede Rechnung wird für sich geprüft und gemeldet."""
    vorgang = _vorgang()
    zweite = replace(vorgang.rechnungen[0], id=2, menge_kwh=Decimal('600'))
    hinweise = _hinweise(rechne(replace(vorgang, rechnungen=(vorgang.rechnungen[0], zweite))))
    assert len(hinweise) == 1


def test_rechnung_einer_anderen_wohnung_steht_nicht_in_dieser_abrechnung():
    vorgang = _vorgang(wohnung_id=2, zaehler=(_zaehler(10, 2, 500.0),))
    assert not _hinweise(rechne(vorgang))


def test_die_beträge_bleiben_gleich():
    """Die Warnung ist eine Frage, kein Eingriff: der Mieter zahlt dasselbe."""
    mit = rechne(_vorgang())
    ohne = rechne(_vorgang(menge_kwh=None))
    assert mit['line_items'][0]['tenant_cost'] == ohne['line_items'][0]['tenant_cost']
    assert mit['line_items'][0]['tenant_cost'] == Decimal('1000.00')


# --- Einheit im Text der Direktrechnung -----------------------------------

def _einzug_im_april(einheit):
    """Mieter ab April, Wohnung 1 vorher leer: der Text sagt „nach Verbrauch“."""
    zaehler = (_zaehler(staende=(Stand(BEGINN, 0.0), Stand(EINZUG, 30.0),
                                 Stand(GRENZE, 120.0)), einheit=einheit),)
    return _vorgang(menge_kwh=None, zaehler=zaehler, einzug=EINZUG)


def test_direktrechnung_nennt_die_einheit_des_gaszaehlers():
    """Abnahme: Gaszähler mit m³ und direkt zugewiesene Rechnung -> Text mit „m³“."""
    posten = rechne(_einzug_im_april('m³'))['line_items'][0]
    assert 'nach Verbrauch' in posten['description']
    assert 'm³ der Rechnung' in posten['description']
    assert 'kWh' not in posten['description']
    schritte = ' '.join(s.text for s in posten['rechenweg'])
    assert 'm³' in schritte and 'kWh' not in schritte


def test_direktrechnung_ohne_zaehlereinheit_bleibt_bei_der_kostenart():
    posten = rechne(_einzug_im_april(None))['line_items'][0]
    assert 'kWh der Rechnung' in posten['description']


def test_einheit_aendert_den_betrag_nicht():
    """750,00 EUR = 1000 × 90/120, mit m³ wie mit kWh."""
    m3 = rechne(_einzug_im_april('m³'))['line_items'][0]['tenant_cost']
    kwh = rechne(_einzug_im_april(None))['line_items'][0]['tenant_cost']
    assert m3 == kwh == Decimal('750.00')


def test_vermieteranteil_im_leerstand_nennt_die_einheit_des_zaehlers():
    """Der Leerstand vor dem Einzug steht beim Vermieter, ebenfalls in m³."""
    vorgang = _einzug_im_april('m³')
    nachbar = replace(vorgang, mieter=vorgang.mieter_der_immobilie[1],
                      wohnung=vorgang.wohnungen[1], beginn=BEGINN)
    positionen = rechne(nachbar)['landlord_share']['positions']
    leer = [p['description'] for p in positionen if 'Wohnung 1' in p['description']]
    assert leer
    assert all('m³' in t and 'kWh' not in t for t in leer)


# --- Route und Lader -------------------------------------------------------

def _daten(**felder):
    prop = house(name='Mengenhaus')
    wng = apt(prop, 'Mengen-EG', 50.0)
    tenant(wng, 'Mengenmieter', move_in=date(2024, 1, 1))
    from nebenkostenfix.models import CostCategory
    kat = CostCategory.query.filter_by(betrkv_nr=4).first()
    daten = {
        'category_id': kat.id, 'property_id': prop.id, 'apartment_id': wng.id,
        'amount': '1000.00', 'start_date': '2025-01-01', 'end_date': '2025-12-31',
    }
    daten.update(felder)
    return daten


def _rechnung_anlegen(auth_client, **felder):
    return auth_client.post('/api/invoices', json=_daten(**felder))


def _zeile(auth_client, neu):
    return next(i for i in auth_client.get('/api/invoices').get_json() if i['id'] == neu)


def test_route_speichert_und_liefert_die_menge(auth_client, app_ctx):
    antwort = _rechnung_anlegen(auth_client, menge_kwh='5000,5')
    assert antwort.status_code == 201, antwort.get_data(as_text=True)
    zeile = _zeile(auth_client, antwort.get_json()['id'])
    assert zeile.get('menge_kwh') is not None
    assert Decimal(str(zeile['menge_kwh'])) == Decimal('5000.5')


def test_route_ohne_menge_bleibt_leer(auth_client, app_ctx):
    antwort = _rechnung_anlegen(auth_client)
    assert antwort.status_code == 201
    zeile = _zeile(auth_client, antwort.get_json()['id'])
    assert 'menge_kwh' in zeile
    assert zeile['menge_kwh'] is None


def test_route_aendert_die_menge(auth_client, app_ctx):
    daten = _daten(menge_kwh='5000')
    neu = auth_client.post('/api/invoices', json=daten).get_json()['id']
    daten['menge_kwh'] = '4800'
    antwort = auth_client.put(f'/api/invoices/{neu}', json=daten)
    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    menge = _zeile(auth_client, neu).get('menge_kwh')
    assert menge is not None
    assert Decimal(str(menge)) == Decimal('4800')


def test_route_lehnt_negative_menge_ab(auth_client, app_ctx):
    antwort = _rechnung_anlegen(auth_client, menge_kwh='-1')
    assert antwort.status_code == 400
    assert antwort.get_json()['feld'] == 'menge_kwh'


def test_lader_reicht_die_menge_durch(auth_client, app_ctx):
    from nebenkostenfix.abrechnungsdaten import _rechnung
    from nebenkostenfix.models import CostInvoice
    neu = _rechnung_anlegen(auth_client, menge_kwh='5000').get_json()['id']
    assert _rechnung(CostInvoice.query.get(neu)).menge_kwh == Decimal('5000')


# --- Zählerwechsel und Prüfung zusammen ------------------------------------
#
# Der Nachfolger übernimmt beim Wechsel die Einheit des alten Zählers, und
# die Kette rechnet in der Einheit des Nachfolgers. Die Prüfung gegen die
# Rechnung sieht deshalb dieselbe Einheit wie vor dem Tausch und den
# Verbrauch beider Teile: (1250 − 1000) + (250 − 0) = 500.

def _gaszaehler_mit_wechsel(auth_client, **einheit):
    """Gaszähler GZ-ALT-01, am 01.07.2025 gegen GZ-NEU-01 getauscht, 5000 kWh laut Rechnung."""
    from nebenkostenfix.abrechnungsdaten import lade_vorgang
    from nebenkostenfix.models import CostCategory, Meter, MeterReading, db
    prop = house(name='Wechselhaus Gas')
    wng = apt(prop, 'Wechsel-EG', 50.0)
    mieter = tenant(wng, 'Wechselmieter', move_in=BEGINN)
    kat = CostCategory.query.filter_by(betrkv_nr=4).first()
    angelegt = auth_client.post('/api/meters', data={
        'category_id': str(kat.id), 'property_id': str(prop.id),
        'apartment_id': str(wng.id), 'meter_number': 'GZ-ALT-01', **einheit})
    assert angelegt.status_code == 201, angelegt.get_data(as_text=True)
    alt_id = angelegt.get_json()['id']
    db.session.add(MeterReading(meter_id=alt_id, reading_date=BEGINN, value=1000.0))
    db.session.commit()
    wechsel = auth_client.post(f'/api/meters/{alt_id}/wechsel', data={
        'datum': '2025-07-01', 'endstand': '1250', 'anfangsstand': '0',
        'meter_number': 'GZ-NEU-01'})
    assert wechsel.status_code == 201, wechsel.get_data(as_text=True)
    neu_id = wechsel.get_json()['id']
    db.session.add(MeterReading(meter_id=neu_id, reading_date=GRENZE, value=250.0))
    db.session.commit()
    rechnung = auth_client.post('/api/invoices', json={
        'category_id': kat.id, 'property_id': prop.id, 'apartment_id': wng.id,
        'amount': '1000.00', 'start_date': '2025-01-01', 'end_date': '2025-12-31',
        'menge_kwh': '5000'})
    assert rechnung.status_code == 201, rechnung.get_data(as_text=True)
    db.session.expire_all()
    return db.session.get(Meter, neu_id), lade_vorgang(mieter.id, BEGINN, ENDE)


def test_wechsel_eines_m3_gaszaehlers_bleibt_ohne_hinweis(auth_client, app_ctx):
    """Steht der alte Zähler auf m³, zählt auch der Nachfolger m³: keine Nachfrage.

    Bekäme der Nachfolger die Einheit der Kostenart (kWh), fragte die
    Prüfung nach dem Tausch erneut, obwohl der Vermieter die Frage schon
    beantwortet hat.
    """
    neu, vorgang = _gaszaehler_mit_wechsel(auth_client, einheit='m³')
    assert not _hinweise(rechne(vorgang))
    assert neu.einheit == 'm³'


def test_wechsel_eines_kwh_gaszaehlers_prueft_die_ganze_kette(auth_client, app_ctx):
    """Zählt der alte Zähler kWh, prüft die Kette mit beiden Teilen: 500 statt 250."""
    neu, vorgang = _gaszaehler_mit_wechsel(auth_client)
    hinweise = _hinweise(rechne(vorgang))
    assert len(hinweise) == 1
    assert 'GZ-ALT-01 / GZ-NEU-01' in hinweise[0]
    assert '500,0 kWh' in hinweise[0]
    assert neu.einheit == 'kWh'


# --- Mehrere Zähler einer Wohnung -------------------------------------------
#
# Eine Wohnung kann zwei Zähler derselben Kostenart haben (Küche und Bad).
# Ihr Verbrauch zählt zusammen. Die Einheit der Zeile ist die des ersten
# Zählers; Zähler in anderer Einheit zählen nicht mit und werden genannt
# (W-ZAEHLER-EINHEITEN-WOHNUNG). Die Prüfung gegen die Rechnung misst eine
# Wohnungsrechnung mit allen Zählern der Wohnung, nicht nur mit dem ersten.

#: Genau der Hinweis „Zählt der Zähler vielleicht m³?“, nicht der zu
#: gemischten Einheiten einer Wohnung, der mit demselben Wortanfang beginnt.
EINHEIT_GENAU = 'W-ZAEHLER-EINHEIT ·'
EINHEITEN_WOHNUNG = 'W-ZAEHLER-EINHEITEN-WOHNUNG'


def _genau(ergebnis):
    return [w for w in ergebnis['warnings'] if EINHEIT_GENAU in str(w)]


def _zwei_gaszaehler_im_april():
    """Wohnung 1 mit Gaszählern in Küche und Bad, beide m³, Mieter ab April.

    Küche 0 → 30 (April) → 120, Bad 0 → 10 (April) → 40: der Mieter
    verbraucht 90 + 30 = 120 von 160 m³, der Leerstand davor 40 m³.
    """
    kueche = _zaehler(10, einheit='m³', staende=(
        Stand(BEGINN, 0.0), Stand(EINZUG, 30.0), Stand(GRENZE, 120.0)))
    bad = _zaehler(11, einheit='m³', staende=(
        Stand(BEGINN, 0.0), Stand(EINZUG, 10.0), Stand(GRENZE, 40.0)))
    return _vorgang(menge_kwh=None, zaehler=(kueche, bad), einzug=EINZUG)


def test_wohnungsrechnung_mit_zwei_m3_zaehlern_nennt_m3_und_summiert():
    """750,00 EUR = 1000 × 120/160, im Text m³ statt kWh."""
    posten = rechne(_zwei_gaszaehler_im_april())['line_items'][0]
    assert 'nach Verbrauch: 120 von 160 m³ der Rechnung' in posten['description']
    assert 'kWh' not in posten['description']
    assert posten['tenant_cost'] == Decimal('750.00')
    schritte = ' '.join(s.text for s in posten['rechenweg'])
    assert 'm³' in schritte and 'kWh' not in schritte


def test_leerstand_mit_zwei_m3_zaehlern_nennt_m3():
    """Der Leerstand vor dem Einzug steht beim Vermieter, mit beiden Zählern in m³."""
    vorgang = _zwei_gaszaehler_im_april()
    nachbar = replace(vorgang, mieter=vorgang.mieter_der_immobilie[1],
                      wohnung=vorgang.wohnungen[1], beginn=BEGINN)
    positionen = rechne(nachbar)['landlord_share']['positions']
    leer = [p for p in positionen if 'Wohnung 1' in p['description']]
    assert leer
    assert all('m³' in p['description'] and 'kWh' not in p['description'] for p in leer)
    assert sum(p['amount'] for p in leer) == Decimal('250.00')


def test_wohnungsrechnung_misst_mit_allen_zaehlern_der_wohnung():
    """Küche 600 kWh allein läge unter einem Fünftel von 5000; mit Bad 4400 passt die Summe."""
    vorgang = _vorgang(zaehler=(_zaehler(10, ende=600.0), _zaehler(11, ende=4400.0)))
    assert not _genau(rechne(vorgang))


def test_wohnungsrechnung_nennt_alle_zaehler_der_wohnung():
    """Gegenprobe: 300 + 200 = 500 kWh gegen 5000, der Hinweis nennt beide Zähler."""
    vorgang = _vorgang(zaehler=(_zaehler(10, ende=300.0), _zaehler(11, ende=200.0)))
    [hinweis] = _genau(rechne(vorgang))
    assert 'die Ablesungen der Zähler Z-10, Z-11 ergeben zusammen' in hinweis
    assert '500,0 kWh' in hinweis


def test_m3_und_kwh_in_einer_wohnung_fragen_nicht_nach_m3():
    """Zählt ein Zähler der Wohnung schon m³, ist die Summe keine kWh-Menge.

    Die Frage „Zählt der Zähler vielleicht m³?“ bleibt aus. Dass der
    m³-Zähler nicht mitzählt, sagt der Hinweis zu gemischten Einheiten.
    """
    vorgang = _vorgang(zaehler=(_zaehler(10, ende=500.0), _zaehler(11, ende=50.0, einheit='m³')))
    ergebnis = rechne(vorgang)
    assert not _genau(ergebnis)
    [gemischt] = [w for w in ergebnis['warnings'] if EINHEITEN_WOHNUNG in str(w)]
    assert 'Z-11 (m³)' in gemischt
    assert ergebnis['line_items'][0]['tenant_cost'] == Decimal('1000.00')


def test_prozentumlage_mit_zwei_zaehlern_einer_wohnung_bleibt_ohne_zaehlerhinweis():
    """Nach Prozentsatz hängt der Betrag an keinem Zähler.

    Wohnung 1 hat zwei Zähler, einer in m³ und ohne Endstand. Die Hinweise
    zu gemischten Einheiten und zu Lücken gelten dem Zusammenzählen; die
    Prozentumlage zählt nichts zusammen und bleibt bei 40 % von 1000,00 EUR.
    """
    vorgang = replace(_prozenthaus(menge_kwh=None), zaehler=(
        _zaehler(10, 1, 250.0), _zaehler(11, 2, 250.0),
        _zaehler(12, 1, einheit='m³', staende=(Stand(BEGINN, 0.0),))))
    ergebnis = rechne(vorgang)
    assert not [w for w in ergebnis['warnings']
                if EINHEITEN_WOHNUNG in str(w) or 'W-ZAEHLER-MEHRERE-LUECKE' in str(w)]
    assert ergebnis['line_items'][0]['tenant_cost'] == Decimal('400.00')
