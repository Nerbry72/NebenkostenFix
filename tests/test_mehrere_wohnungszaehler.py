"""Zwei Wohnungszähler derselben Kostenart in einer Wohnung.

Hat eine Wohnung zwei Zähler derselben Kostenart -- Kaltwasser in Küche und
Bad --, nahm der Rechenkern nur den mit der kleinsten id. Der Verbrauch des
zweiten fehlte ohne Hinweis in der Abrechnung des Mieters, stand aber in der
Summe aller Wohnungen: Allgemeinverbrauch und Einheitspreis rechneten mit ihm,
bezahlt hat ihn niemand. Beim Leerstand blieb umgekehrt nur der letzte Zähler
der Wohnung beim Vermieter stehen.

Jetzt wird der Verbrauch aller Wohnungszähler einer Kostenart zusammengezählt
-- in der Mieterzeile, bei der Wohnungsrechnung, beim Vermieteranteil und in
der Vorprüfung. Eine Zählerwechsel-Kette bleibt dabei ein Eintrag. Wo das
Zusammenzählen nicht stimmen kann (Zähler einer Wohnung in verschiedenen
Einheiten, ein Zähler ohne durchgehende Stände), sagt es ein Hinweis, statt
still einen Zähler wegzulassen. Alle Werte sind erfunden.
"""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal

import pytest

from nebenkostenfix import rechenkern as rk
from nebenkostenfix.rechenkern import (
    Kategorie, Mieter, Rechnung, Stand, Vorgang, Wohnung, Zaehler, pruefe, rechne,
    verbrauch_in, wohnungszaehler,
)
from tests.test_abrechnungstabelle import _js, braucht_node
from tests.test_pdf_rechenweg import unkomprimiert  # noqa: F401
from tests.test_pdf_verbrauchsnachweis import kasten

BEGINN = date(2025, 1, 1)
ENDE = date(2025, 12, 31)
GRENZE = date(2026, 1, 1)
MITTE = date(2025, 7, 1)
KALTWASSER = Kategorie(id=2, name='Kaltwasser', braucht_zaehler=True)


def _z(id, wohnung_id, *staende, haupt=False, ersetzt=None, einheit=None):
    return Zaehler(id=id, nummer=f'Z-{id}', kategorie_id=2, kategorie_name='Kaltwasser',
                   ist_hauptzaehler=haupt, immobilie_id=1, wohnung_id=wohnung_id,
                   staende=tuple(Stand(d, w) for d, w in staende),
                   ersetzt_id=ersetzt, einheit=einheit)


def _jahr(id, wohnung_id, menge, **kw):
    """Ein Zähler, am 01.01. auf 0 und am 01.01. danach auf ``menge``."""
    return _z(id, wohnung_id, (BEGINN, 0.0), (GRENZE, float(menge)), **kw)


WOHNUNGEN = (Wohnung(id=1, name='Wohnung 1', qm=50.0),
             Wohnung(id=2, name='Wohnung 2', qm=50.0))
MIETER = (Mieter(id=1, name='Mieter Eins', einzug=BEGINN, auszug=None, wohnung_id=1),
          Mieter(id=2, name='Mieter Zwei', einzug=BEGINN, auszug=None, wohnung_id=2))


def _vorgang(zaehler, wer=1, betrag='400.00', mieter=MIETER, rechnungen=None, **kw):
    grund = dict(
        mieter=MIETER[wer - 1], wohnung=WOHNUNGEN[wer - 1], immobilie_id=1,
        immobilie_name='Teststraße 1', beginn=BEGINN, ende=ENDE,
        wohnungen=WOHNUNGEN, mieter_der_immobilie=mieter,
        profile={KALTWASSER.id: 'direkt'},
        rechnungen=rechnungen or (Rechnung(id=1, kategorie=KALTWASSER, betrag=Decimal(betrag),
                                           beginn=BEGINN, ende=ENDE),),
        zaehler=tuple(zaehler),
    )
    grund.update(kw)
    return Vorgang(**grund)


def _zeile(ergebnis):
    [zeile] = ergebnis['line_items']
    return zeile


# --- Ohne Hauptzähler: Kaltwasser nach Verbrauch ------------------------------------

def _ohne_hauptzaehler():
    """Wohnung 1: Küche 10 m³ und Bad 10 m³. Wohnung 2: ein Zähler, 20 m³."""
    return (_jahr(11, 1, 10), _jahr(12, 1, 10), _jahr(13, 2, 20))


def test_zwei_zaehler_einer_wohnung_werden_addiert():
    """Vorher: 10 von 40 m³, also 100,00 statt 200,00 EUR."""
    zeile = _zeile(rechne(_vorgang(_ohne_hauptzaehler())))
    assert zeile['tenant_cost'] == Decimal('200.00')
    assert 'Eigenverbrauch ohne Hauptzähler (20,0 m³ / 40,0 m³ Anteil)' in zeile['description']
    assert zeile['meter_details']['tenant_consumption'] == 20.0
    assert zeile['meter_details']['tenant_meter']['meter_number'] == 'Z-11 + Z-12'


def test_die_rechnung_geht_auf_ohne_hauptzaehler():
    """Beide Mieter zusammen tragen die ganze Rechnung; vorher fehlten 100,00 EUR."""
    eins = _zeile(rechne(_vorgang(_ohne_hauptzaehler(), wer=1)))['tenant_cost']
    zwei = _zeile(rechne(_vorgang(_ohne_hauptzaehler(), wer=2)))['tenant_cost']
    assert (eins, zwei) == (Decimal('200.00'), Decimal('200.00'))
    assert eins + zwei == Decimal('400.00')


def test_eine_wohnung_im_haus_traegt_beide_zaehler():
    """Der Fall aus der Meldung: ein Haus, eine Wohnung, zwei Zähler je 10 m³."""
    v = _vorgang((_jahr(11, 1, 10), _jahr(12, 1, 10)), wohnungen=WOHNUNGEN[:1],
                 mieter_der_immobilie=MIETER[:1])
    zeile = _zeile(rechne(v))
    assert zeile['meter_details']['tenant_consumption'] == 20.0
    assert zeile['tenant_cost'] == Decimal('400.00')


# --- Zählerwechsel-Kette: einmal, nicht doppelt -------------------------------------

def _kette_und_bad():
    """Küche: Z-14 (0 → 6 bis 01.07.) gegen Z-15 getauscht (0 → 4). Bad: Z-12, 10 m³.

    Z-12 hat die kleinere id als die Kette (sie heißt nach dem neuen Zähler,
    Z-15). Vorher galt deshalb nur das Bad.
    """
    alt = _z(14, 1, (BEGINN, 0.0), (MITTE, 6.0))
    neu = _z(15, 1, (MITTE, 0.0), (GRENZE, 4.0), ersetzt=14)
    return (_jahr(12, 1, 10), alt, neu, _jahr(13, 2, 20))


def test_die_kette_ist_ein_eintrag():
    v = _vorgang(_kette_und_bad())
    assert [z.nummer for z in rk.wohnungszaehler_alle(v, 2)] == ['Z-12', 'Z-14 / Z-15']
    assert wohnungszaehler(v, 2).nummer == 'Z-12'  # der erste, wie bisher


def test_kette_und_zweiter_zaehler_ohne_doppelzaehlung():
    """6 + 4 (Kette) + 10 (Bad) = 20 m³ -- nicht 26 (alter Zähler doppelt), nicht 10."""
    zeile = _zeile(rechne(_vorgang(_kette_und_bad())))
    assert zeile['meter_details']['tenant_consumption'] == 20.0
    assert zeile['tenant_cost'] == Decimal('200.00')


def test_kette_allein_bleibt_unveraendert():
    """Gegenprobe: eine Kette ohne zweiten Zähler zählt wie vorher einmal."""
    alt = _z(14, 1, (BEGINN, 0.0), (MITTE, 6.0))
    neu = _z(15, 1, (MITTE, 0.0), (GRENZE, 4.0), ersetzt=14)
    zeile = _zeile(rechne(_vorgang((alt, neu, _jahr(13, 2, 10)), betrag='200.00')))
    assert zeile['meter_details']['tenant_consumption'] == 10.0
    assert zeile['tenant_cost'] == Decimal('100.00')
    assert 'teilzaehler' not in zeile['meter_details']['tenant_meter']


# --- Haupt- und Unterzähler ---------------------------------------------------------

def _mit_hauptzaehler():
    """Haus 100 m³; Wohnung 1: 10 + 10 m³; Wohnung 2: 30 m³; allgemein 50 m³.

    1000,00 EUR für 100 m³ sind 10 EUR je m³. Beide Wohnungen haben je eine
    Person, der Allgemeinverbrauch teilt sich also hälftig.
    """
    return (_jahr(10, None, 100, haupt=True), _jahr(11, 1, 10), _jahr(12, 1, 10),
            _jahr(13, 2, 30))


def test_haupt_und_unterzaehler_mit_zwei_zaehlern_einer_wohnung():
    """200 EUR eigen (20 m³) + 250 EUR allgemein (25 von 50 m³). Vorher 100 + 250."""
    zeile = _zeile(rechne(_vorgang(_mit_hauptzaehler(), betrag='1000.00')))
    md = zeile['meter_details']
    assert md['tenant_consumption'] == 20.0
    assert md['sum_sub_consumption'] == 50.0
    assert md['allgemein_consumption'] == 50.0
    eigen, allgemein = zeile['sub_items']
    assert eigen['description'] == 'Eigenverbrauch (20,0 m³)'
    assert eigen['cost'] == Decimal('200.00')
    assert allgemein['cost'] == Decimal('250.00')
    assert zeile['tenant_cost'] == Decimal('450.00')


def test_haupt_und_unterzaehler_gehen_auf():
    eins = _zeile(rechne(_vorgang(_mit_hauptzaehler(), wer=1, betrag='1000.00')))
    zwei = _zeile(rechne(_vorgang(_mit_hauptzaehler(), wer=2, betrag='1000.00')))
    assert eins['tenant_cost'] + zwei['tenant_cost'] == Decimal('1000.00')


def test_leere_wohnung_mit_zwei_zaehlern_beim_vermieter():
    """Wohnung 2 steht leer, ihre zwei Zähler messen 10 + 10 m³. Vorher nur 10 m³."""
    zaehler = (_jahr(10, None, 100, haupt=True), _jahr(11, 1, 30),
               _jahr(12, 2, 10), _jahr(13, 2, 10))
    ergebnis = rechne(_vorgang(zaehler, betrag='1000.00', mieter_der_immobilie=MIETER[:1]))
    eigen = [p for p in ergebnis['landlord_share']['positions']
             if 'vermieter_consumption' in p]
    assert [p['vermieter_consumption'] for p in eigen] == [20.0]
    assert [p['amount'] for p in eigen] == [Decimal('200.00')]


# --- Wohnungsrechnung -----------------------------------------------------------------

def _wohnungsrechnung(betrag='300.00', wohnung_id=1):
    return (Rechnung(id=1, kategorie=KALTWASSER, betrag=Decimal(betrag),
                     beginn=BEGINN, ende=ENDE, wohnung_id=wohnung_id),)


def test_wohnungsrechnung_teilt_nach_beiden_zaehlern():
    """Abrechnung bis 30.06.: 6 + 2 von 10 + 10 m³ = 8/20 von 300 EUR. Vorher 6/10."""
    kueche = _z(11, 1, (BEGINN, 0.0), (MITTE, 6.0), (GRENZE, 10.0))
    bad = _z(12, 1, (BEGINN, 0.0), (MITTE, 2.0), (GRENZE, 10.0))
    v = _vorgang((kueche, bad), ende=date(2025, 6, 30), rechnungen=_wohnungsrechnung())
    zeile = _zeile(rechne(v))
    assert zeile['tenant_cost'] == Decimal('120.00')
    assert 'nach Verbrauch: 8 von 20 m³ der Rechnung' in zeile['description']


def test_wohnungsrechnung_einer_leeren_wohnung_mit_zwei_zaehlern():
    """Die leere Wohnung 2 hat eine eigene Rechnung; beim Vermieter stehen 20 m³."""
    zaehler = (_jahr(11, 1, 5), _jahr(12, 2, 10), _jahr(13, 2, 10))
    ergebnis = rechne(_vorgang(zaehler, mieter_der_immobilie=MIETER[:1],
                               rechnungen=_wohnungsrechnung('200.00', wohnung_id=2)))
    [anteil] = [p for p in ergebnis['landlord_share']['positions']
                if 'vermieter_consumption' in p]
    assert anteil['vermieter_consumption'] == 20.0
    assert anteil['amount'] == Decimal('200.00')


# --- Vorprüfung -----------------------------------------------------------------------

def test_vorpruefung_sieht_beide_wohnungszaehler():
    checks = pruefe(_vorgang(_mit_hauptzaehler(), betrag='1000.00'))['checks']
    wohnung = [c['meter_number'] for c in checks if c['meter_type'] == 'Wohnungszähler']
    assert wohnung == ['Z-11', 'Z-12']


# --- Hinweise, wo das Zusammenzählen nicht stimmen kann ------------------------------

def test_verschiedene_einheiten_werden_nicht_addiert_aber_genannt():
    """Z-12 steht auf kWh: verrechnet werden nur die m³ von Z-11, mit Hinweis."""
    zaehler = (_jahr(11, 1, 10), _jahr(12, 1, 7, einheit='kWh'), _jahr(13, 2, 30))
    ergebnis = rechne(_vorgang(zaehler))
    zeile = _zeile(ergebnis)
    assert zeile['meter_details']['tenant_consumption'] == 10.0
    # Der Nenner zählt dieselben Zähler wie die Wohnungen: 10 + 30 m³.
    assert zeile['tenant_cost'] == Decimal('100.00')
    [hinweis] = [w for w in ergebnis['warnings'] if 'W-ZAEHLER-EINHEITEN-WOHNUNG' in w]
    assert '„Kaltwasser“' in hinweis and 'Wohnung 1' in hinweis
    assert 'Z-12 (kWh)' in hinweis and 'm³' in hinweis


def test_hauszaehler_ohne_wohnung_bleiben_im_nenner():
    """Zwei Hauszähler ohne Wohnung, einer in m³, einer in kWh.

    Sie gehören zu keiner Wohnung und bilden keine Gruppe: Beide bleiben wie
    vorher im Nenner (10 + 10 + 10 + 20 = 50), und kein Hinweis nennt eine
    Wohnung, die sie gar nicht hat.
    """
    zaehler = (_jahr(20, None, 10), _jahr(21, None, 10, einheit='kWh'),
               _jahr(11, 1, 10), _jahr(13, 2, 20))
    ergebnis = rechne(_vorgang(zaehler, betrag='500.00'))
    zeile = _zeile(ergebnis)
    assert zeile['meter_details']['tenant_consumption'] == 10.0
    assert zeile['tenant_cost'] == Decimal('100.00')
    assert not [w for w in ergebnis['warnings'] if 'W-ZAEHLER-EINHEITEN-WOHNUNG' in w]


def test_hauszaehler_ohne_wohnung_mit_hauptzaehler_bleiben_im_abzug():
    """Mit Hauptzähler werden beide Hauszähler vom Hausverbrauch abgezogen."""
    zaehler = (_jahr(10, None, 100, haupt=True), _jahr(20, None, 10),
               _jahr(21, None, 10, einheit='kWh'), _jahr(11, 1, 10), _jahr(13, 2, 30))
    ergebnis = rechne(_vorgang(zaehler, betrag='1000.00'))
    md = _zeile(ergebnis)['meter_details']
    assert md['sum_sub_consumption'] == 60.0
    assert md['allgemein_consumption'] == 40.0
    assert not [w for w in ergebnis['warnings'] if 'W-ZAEHLER-EINHEITEN-WOHNUNG' in w]


def test_verschiedene_einheiten_mit_hauptzaehler_gehen_auf():
    """Wohnung 1: Z-11 10 m³ und Z-12 7 kWh. Der kWh-Zähler steckt im Allgemeinverbrauch.

    Haus 100 m³, abgezogen werden 10 + 30 m³, allgemein bleiben 60 m³ (hälftig
    je 300,00 EUR). Mieter Eins 100 + 300, Mieter Zwei 300 + 300: zusammen die
    Rechnung.
    """
    zaehler = (_jahr(10, None, 100, haupt=True), _jahr(11, 1, 10),
               _jahr(12, 1, 7, einheit='kWh'), _jahr(13, 2, 30))
    eins = rechne(_vorgang(zaehler, wer=1, betrag='1000.00'))
    zwei = rechne(_vorgang(zaehler, wer=2, betrag='1000.00'))
    md = _zeile(eins)['meter_details']
    assert md['tenant_consumption'] == 10.0
    assert md['sum_sub_consumption'] == 40.0
    assert md['allgemein_consumption'] == 60.0
    assert _zeile(eins)['tenant_cost'] == Decimal('400.00')
    assert _zeile(zwei)['tenant_cost'] == Decimal('600.00')
    assert _zeile(eins)['tenant_cost'] + _zeile(zwei)['tenant_cost'] == Decimal('1000.00')
    assert [w for w in eins['warnings'] if 'W-ZAEHLER-EINHEITEN-WOHNUNG' in w]


def test_zaehler_ohne_durchgehende_staende_bekommt_einen_hinweis():
    """Z-11 endet am 01.07., Z-12 beginnt dort -- ohne Wechselverweis.

    Sieht aus wie ein Tausch, der nicht als Zählerwechsel erfasst wurde: dann
    zählte der Verbrauch doppelt. Gerechnet wird wie erfasst, aber gesagt.
    """
    alt = _z(11, 1, (BEGINN, 0.0), (MITTE, 6.0))
    neu = _z(12, 1, (MITTE, 0.0), (GRENZE, 4.0))
    ergebnis = rechne(_vorgang((alt, neu, _jahr(13, 2, 20))))
    [hinweis] = [w for w in ergebnis['warnings'] if 'W-ZAEHLER-MEHRERE-LUECKE' in w]
    assert 'Z-11' in hinweis and 'Wohnung 1' in hinweis and 'Zählerwechsel' in hinweis


def test_zwei_durchgehende_zaehler_bleiben_ohne_hinweis():
    ergebnis = rechne(_vorgang(_ohne_hauptzaehler()))
    assert not [w for w in ergebnis['warnings'] if 'W-ZAEHLER-' in w]


# --- Die Auskunft und das Blatt -------------------------------------------------------

def test_verbrauch_zusammen_nennt_jeden_zaehler():
    d = rk.verbrauch_zusammen([_jahr(11, 1, 10), _jahr(12, 1, 7.5)], BEGINN, GRENZE)
    assert d['consumption'] == pytest.approx(17.5)
    assert d['meter_number'] == 'Z-11 + Z-12'
    assert [t['consumption'] for t in d['teilzaehler']] == [10.0, 7.5]
    assert d['status'] == 'excellent'


def test_verbrauch_zusammen_mit_einem_zaehler_ist_verbrauch_in():
    z = _jahr(11, 1, 10)
    assert rk.verbrauch_zusammen([z], BEGINN, GRENZE) == verbrauch_in(z, BEGINN, GRENZE)


def test_ein_zaehler_ohne_staende_macht_die_summe_unsicher():
    d = rk.verbrauch_zusammen([_jahr(11, 1, 10), _z(12, 1)], BEGINN, GRENZE)
    assert d['consumption'] == pytest.approx(10.0)
    assert d['status'] == 'warning'


def test_ohne_jeden_stand_bleibt_die_summe_leer():
    d = rk.verbrauch_zusammen([_z(11, 1), _z(12, 1)], BEGINN, GRENZE)
    assert d['status'] == 'no_data'
    assert d['consumption'] == 0.0


def test_die_ampel_der_summe_ist_die_des_schwaechsten_zaehlers():
    """Z-12 ist zehn Tage nach dem Stichtag abgelesen: 'acceptable' für beide."""
    spaet = _z(12, 1, (date(2025, 1, 11), 0.0), (GRENZE, 5.0))
    d = rk.verbrauch_zusammen([_jahr(11, 1, 10), spaet], BEGINN, GRENZE)
    assert [t['status'] for t in d['teilzaehler']] == ['excellent', 'acceptable']
    assert d['status'] == 'acceptable'
    assert d['is_interpolated'] is True


def test_tage_ohne_stand():
    assert rk.tage_ohne_stand(_z(11, 1), BEGINN, GRENZE) == 365
    assert rk.tage_ohne_stand(_jahr(11, 1, 10), BEGINN, GRENZE) == 0
    assert rk.tage_ohne_stand(_z(11, 1, (BEGINN, 0.0), (MITTE, 6.0)), BEGINN, GRENZE) == 184


@braucht_node
def test_die_anzeige_nennt_jeden_zaehler_und_die_summe():
    """„Details zur Abrechnung“ zeigt dieselben Zahlen wie das Blatt."""
    tm = rk.verbrauch_zusammen([_jahr(11, 1, 10), _z(12, 1, (BEGINN, 0.0), (GRENZE, 7.5))],
                               BEGINN, GRENZE)
    tm['teilzaehler'][1]['meter_number'] = '<b>Z-12</b>'
    md = {'unit': 'm³', 'tenant_consumption': 17.5, 'tenant_meter': tm, 'main_meter': None}
    posten = {'category': 'Kaltwasser', 'period': '01.01.2025 – 31.12.2025',
              'tenant_cost': 175, 'description': 'Eigenverbrauch', 'billing_type': 'direkt',
              'meter_details': md}
    html = _js(f'abrechnungsDetailZeilen({json.dumps(posten)})')
    angaben = dict(re.findall(r'<dt>(.*?)</dt><dd>(.*?)</dd>', html))
    assert angaben['Wohnungszähler Z-11'].startswith('10,0 m³')
    assert angaben['Wohnungszähler &lt;b&gt;Z-12&lt;/b&gt;'].startswith('7,5 m³')
    assert angaben['Ihre Wohnungszähler zusammen'].startswith('17,5 m³')
    assert 'Ihr Wohnungszähler' not in angaben


@braucht_node
def test_geschaetzt_oeffnet_den_geschaetzten_zaehler():
    """Ist nur Z-12 geschätzt, führt „geschätzt“ an der Summe zu Z-12, nicht zu Z-11."""
    spaet = _z(12, 1, (date(2025, 1, 11), 0.0), (GRENZE, 5.0))
    tm = rk.verbrauch_zusammen([_jahr(11, 1, 10), spaet], BEGINN, GRENZE)
    md = {'unit': 'm³', 'tenant_consumption': 15.0, 'tenant_meter': tm, 'main_meter': None}
    posten = {'category': 'Kaltwasser', 'period': '01.01.2025 – 31.12.2025',
              'tenant_cost': 150, 'description': 'Eigenverbrauch', 'billing_type': 'direkt',
              'meter_details': md}
    html = _js(f'abrechnungsDetailZeilen({json.dumps(posten)})')
    angaben = dict(re.findall(r'<dt>(.*?)</dt><dd>(.*?)</dd>', html))
    assert 'openInterpolationAudit(12,' in angaben['Ihre Wohnungszähler zusammen']
    assert 'openInterpolationAudit(11,' not in html


@braucht_node
def test_die_anzeige_mit_einem_zaehler_bleibt():
    tm = rk.verbrauch_zusammen([_jahr(11, 1, 10)], BEGINN, GRENZE)
    md = {'unit': 'm³', 'tenant_consumption': 10.0, 'tenant_meter': tm, 'main_meter': None}
    posten = {'category': 'Kaltwasser', 'period': '01.01.2025 – 31.12.2025',
              'tenant_cost': 100, 'description': 'Eigenverbrauch', 'billing_type': 'direkt',
              'meter_details': md}
    angaben = dict(re.findall(r'<dt>(.*?)</dt><dd>(.*?)</dd>',
                              _js(f'abrechnungsDetailZeilen({json.dumps(posten)})')))
    assert list(angaben) == ['Ihr Wohnungszähler']


def test_das_blatt_zeigt_beide_zaehler_und_die_summe(unkomprimiert):
    text = kasten(rk.verbrauch_zusammen([_jahr(11, 1, 10), _jahr(12, 1, 7.5)], BEGINN, GRENZE))
    assert 'ZählerZ-11,StandBeginn01.01.2025(abgelesen):0,000m³' in text
    assert 'ZählerZ-11,StandEnde31.12.2025(abgelesen):10,000m³' in text
    assert 'VerbrauchZählerZ-11:10,000m³' in text
    assert 'VerbrauchZählerZ-12:7,500m³' in text
    assert 'Eigenverbrauch(alleWohnungszählerzusammen):17,500m³' in text
    assert 'AblesungenZählerZ-12:01.01.2025:0,000·01.01.2026:7,500' in text


def test_das_blatt_mit_kette_und_zaehler_ohne_staende(unkomprimiert):
    """Die Kette zeigt ihren Wechsel, der Zähler ohne Stände sagt es."""
    v = _vorgang(_kette_und_bad() + (_z(16, 1),))
    tm = rk.verbrauch_zusammen(rk.wohnungszaehler_alle(v, 2), BEGINN, GRENZE)
    text = kasten(tm)
    assert 'Zählerwechsel01.07.2025:EndstandZ-146,000,AnfangsstandZ-150,000m³' in text
    assert 'VerbrauchZählerZ-14/Z-15:10,000m³' in text
    assert 'ZählerZ-16:keineAblesungenimZeitraum,Verbrauch0,000m³' in text
    assert 'Eigenverbrauch(alleWohnungszählerzusammen):20,000m³' in text
