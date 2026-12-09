"""Zwei Heizungs- oder Warmwasserzähler einer Wohnung im HeizkostenV-Weg.

Hat eine Wohnung zwei Zähler für denselben Zweck einer Anlage -- zwei
Wärmemengenzähler, zwei Warmwasserzähler --, nahm die Verteilung nach § 7
und § 8 HeizkostenV nur einen davon: die Zähler je Wohnung standen in einem
Wörterbuch, und der spätere überschrieb den früheren. Der Verbrauch des
anderen fehlte ohne Hinweis beim Mieter und im Nenner.

Jetzt zählt der Verbrauch aller Zähler einer Wohnung je Zweck zusammen,
eine Zählerwechsel-Kette bleibt ein Eintrag. Wo das Zusammenzählen nicht
stimmen kann (Zähler einer Wohnung in verschiedenen Einheiten, ein Zähler
ohne durchgehende Stände), sagt es ein Hinweis. Alle Werte sind erfunden.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from nebenkostenfix import heizung
from nebenkostenfix import rechenkern as rk
from nebenkostenfix.rechenkern import (
    Heizungsanlage, Kategorie, Mieter, Rechnung, Stand, Vorgang, Wohnung, Zaehler, rechne,
)
from tests import test_zwischenablesung as za

BEGINN = date(2024, 1, 1)
ENDE = date(2024, 12, 31)
GRENZE = date(2025, 1, 1)
MITTE = date(2024, 7, 1)

WAERME = Kategorie(id=9, name='Heizung', braucht_zaehler=True, betrkv_nr=4)
WARMWASSER = Kategorie(id=10, name='Warmwasser', braucht_zaehler=True, betrkv_nr=5)

WOHNUNGEN = (Wohnung(id=1, name='Wohnung 1', qm=50.0),
             Wohnung(id=2, name='Wohnung 2', qm=50.0))
MIETER = (Mieter(id=1, name='Mieter Eins', einzug=date(2020, 1, 1), auszug=None, wohnung_id=1),
          Mieter(id=2, name='Mieter Zwei', einzug=date(2020, 1, 1), auszug=None, wohnung_id=2))


def _z(id, wohnung_id, *staende, kategorie=WAERME, ersetzt=None, einheit=None):
    return Zaehler(id=id, nummer=f'WMZ-{id}', kategorie_id=kategorie.id,
                   kategorie_name=kategorie.name, ist_hauptzaehler=False, immobilie_id=1,
                   wohnung_id=wohnung_id,
                   staende=tuple(Stand(d, w) for d, w in staende),
                   heizungsanlage_id=1, kategorie_betrkv_nr=kategorie.betrkv_nr,
                   ersetzt_id=ersetzt, einheit=einheit)


def _jahr(id, wohnung_id, menge, **kw):
    """Ein Zähler, am 01.01. auf 0 und am 01.01. danach auf ``menge``."""
    return _z(id, wohnung_id, (BEGINN, 0.0), (GRENZE, float(menge)), **kw)


def _anlage(versorgt=heizung.HEIZUNG, name='Zentralheizung'):
    return Heizungsanlage(id=1, name=name, versorgt=versorgt, verbrauchsanteil_prozent=70)


def _vorgang(zaehler, wer=1, anlage=None, mieter=MIETER):
    return Vorgang(
        mieter=MIETER[wer - 1], wohnung=WOHNUNGEN[wer - 1], immobilie_id=1,
        immobilie_name='Teststraße 1', beginn=BEGINN, ende=ENDE,
        wohnungen=WOHNUNGEN, mieter_der_immobilie=mieter, profile={},
        rechnungen=(Rechnung(id=1, kategorie=WAERME, betrag=Decimal('10000.00'),
                             beginn=BEGINN, ende=ENDE, heizungsanlage_id=1,
                             heizkostenart='brennstoff'),),
        zaehler=tuple(zaehler),
        heizungsanlagen=(anlage or _anlage(),),
    )


def _heizzeile(ergebnis):
    [zeile] = [z for z in ergebnis['line_items'] if z['billing_type'] == 'heizkosten']
    return zeile


# --- Der Fall aus der Meldung ------------------------------------------------------

def _zwei_und_einer():
    """Wohnung 1: zwei Wärmemengenzähler je 1.000 kWh. Wohnung 2: einer, 1.000 kWh."""
    return (_jahr(11, 1, 1000), _jahr(12, 1, 1000), _jahr(13, 2, 1000))


def test_zwei_waermezaehler_einer_wohnung_werden_addiert():
    """7.000 · 2.000 / 3.000 = 4.666,67 plus 3.000 · 50 / 100 = 1.500,00.

    Vorher: 1.000 von 2.000 kWh, also 3.500 + 1.500 = 5.000,00 EUR.
    """
    zeile = _heizzeile(rechne(_vorgang(_zwei_und_einer())))
    details = zeile['heizung_details']
    assert details['tenant_consumption'] == 2000.0
    assert details['total_consumption'] == 3000.0
    assert details['erfasst'] is True
    assert zeile['tenant_cost'] == Decimal('6166.67')
    assert '2000,0 von 3000,0 kWh' in zeile['sub_items'][0]['description']


def test_beide_wohnungen_tragen_zusammen_die_rechnung():
    eins = _heizzeile(rechne(_vorgang(_zwei_und_einer(), wer=1)))['tenant_cost']
    zwei = _heizzeile(rechne(_vorgang(_zwei_und_einer(), wer=2)))['tenant_cost']
    assert (eins, zwei) == (Decimal('6166.67'), Decimal('3833.33'))
    assert eins + zwei == Decimal('10000.00')


def test_anlagen_zweckzaehler_nennt_alle_zaehler_der_wohnung():
    v = _vorgang(_zwei_und_einer())
    zaehler = rk.anlagen_zweckzaehler(v, 1, heizung.HEIZUNG, {1, 2})
    assert {w: [z.nummer for z in zs] for w, zs in zaehler.items()} == {
        1: ['WMZ-11', 'WMZ-12'], 2: ['WMZ-13']}


# --- Zählerwechsel-Kette: einmal, nicht doppelt -------------------------------------

def test_kette_und_zweiter_zaehler_ohne_doppelzaehlung():
    """Kette 600 + 400 und zweiter Zähler 1.000 = 2.000 kWh, nicht 2.600 und nicht 1.000."""
    alt = _z(11, 1, (BEGINN, 0.0), (MITTE, 600.0))
    neu = _z(14, 1, (MITTE, 0.0), (GRENZE, 400.0), ersetzt=11)
    zaehler = (alt, _jahr(12, 1, 1000), _jahr(13, 2, 1000), neu)
    zeile = _heizzeile(rechne(_vorgang(zaehler)))
    assert zeile['heizung_details']['tenant_consumption'] == 2000.0
    assert zeile['heizung_details']['total_consumption'] == 3000.0
    assert zeile['tenant_cost'] == Decimal('6166.67')
    v = _vorgang(zaehler)
    assert [z.nummer for z in rk.anlagen_zweckzaehler(v, 1, heizung.HEIZUNG, {1, 2})[1]] == [
        'WMZ-12', 'WMZ-11 / WMZ-14']


def test_kette_allein_bleibt_ein_zaehler():
    """Gegenprobe: Wohnung 1 nur mit der Kette (1.000 kWh) -- 3.500 + 1.500."""
    alt = _z(11, 1, (BEGINN, 0.0), (MITTE, 600.0))
    neu = _z(14, 1, (MITTE, 0.0), (GRENZE, 400.0), ersetzt=11)
    ergebnis = rechne(_vorgang((alt, _jahr(13, 2, 1000), neu)))
    zeile = _heizzeile(ergebnis)
    assert zeile['heizung_details']['tenant_consumption'] == 1000.0
    assert zeile['tenant_cost'] == Decimal('5000.00')
    assert not [w for w in ergebnis['warnings'] if 'W-ZAEHLER-MEHRERE-LUECKE' in w]


# --- Verschiedene Einheiten in einer Wohnung ---------------------------------------

def test_zaehler_anderer_einheit_bleibt_mit_hinweis_draussen():
    """Wohnung 1: WMZ-11 1.000 kWh, WMZ-12 in m³. Wohnung 2: 3.000 kWh.

    WMZ-12 zählt nicht dazu und nicht in den Nenner: 7.000 · 1.000 / 4.000
    = 1.750 plus 1.500 = 3.250,00. Vorher mischte der Nenner kWh und m³, und
    alles ging nach Fläche (5.000,00).
    """
    zaehler = (_jahr(11, 1, 1000), _jahr(12, 1, 5, einheit='m³'), _jahr(13, 2, 3000))
    ergebnis = rechne(_vorgang(zaehler))
    zeile = _heizzeile(ergebnis)
    assert zeile['heizung_details']['erfasst'] is True
    assert zeile['heizung_details']['unit'] == 'kWh'
    assert zeile['heizung_details']['total_consumption'] == 4000.0
    assert zeile['tenant_cost'] == Decimal('3250.00')
    [hinweis] = [w for w in ergebnis['warnings'] if 'W-ZAEHLER-EINHEITEN-WOHNUNG' in w]
    assert 'Heizkosten (Zentralheizung)' in hinweis
    assert 'WMZ-12' in hinweis and 'Wohnung 1' in hinweis


def test_verschiedene_einheiten_zwischen_wohnungen_bleiben_flaeche():
    """Gegenprobe: eine Wohnung ganz in m³, die andere in kWh -- wie bisher nach Fläche."""
    zaehler = (_jahr(11, 1, 5, einheit='m³'), _jahr(12, 1, 5, einheit='m³'), _jahr(13, 2, 3000))
    zeile = _heizzeile(rechne(_vorgang(zaehler)))
    assert zeile['heizung_details']['erfasst'] is False
    assert zeile['tenant_cost'] == Decimal('5000.00')


# --- Warmwasser nach § 8 ----------------------------------------------------------

def test_zwei_warmwasserzaehler_einer_wohnung_werden_addiert():
    """Reine Warmwasseranlage: Wohnung 1 15 + 15 m³, Wohnung 2 70 m³.

    7.000 · 30 / 100 = 2.100 plus 1.500 = 3.600,00. Vorher 15 von 85 m³.
    """
    zaehler = (_jahr(21, 1, 15, kategorie=WARMWASSER), _jahr(22, 1, 15, kategorie=WARMWASSER),
               _jahr(23, 2, 70, kategorie=WARMWASSER))
    zeile = _heizzeile(rechne(_vorgang(
        zaehler, anlage=_anlage(heizung.WARMWASSER, name='Boiler'))))
    assert zeile['category'] == 'Warmwasserkosten (Boiler)'
    assert zeile['heizung_details']['tenant_consumption'] == 30.0
    assert zeile['heizung_details']['total_consumption'] == 100.0
    assert zeile['heizung_details']['unit'] == 'm³'
    assert zeile['tenant_cost'] == Decimal('3600.00')


# --- Ein Zähler ohne durchgehende Stände --------------------------------------------

def test_zaehler_mit_luecke_bekommt_einen_hinweis():
    """WMZ-12 endet zur Jahresmitte: vermutlich ein Tausch ohne Zählerwechsel."""
    zaehler = (_jahr(11, 1, 1000), _z(12, 1, (BEGINN, 0.0), (MITTE, 500.0)), _jahr(13, 2, 1000))
    ergebnis = rechne(_vorgang(zaehler))
    [hinweis] = [w for w in ergebnis['warnings'] if 'W-ZAEHLER-MEHRERE-LUECKE' in w]
    assert 'Heizkosten (Zentralheizung)' in hinweis
    assert 'WMZ-12' in hinweis and 'Wohnung 1' in hinweis


def test_kein_lueckenhinweis_bei_durchgehenden_zaehlern():
    ergebnis = rechne(_vorgang(_zwei_und_einer()))
    assert not [w for w in ergebnis['warnings'] if 'W-ZAEHLER-' in w]


# --- Leerstand: der Rest aller Zähler bleibt beim Vermieter -------------------------

def test_leere_wohnung_mit_zwei_zaehlern_im_vermieteranteil():
    """Wohnung 1 steht leer, ihre zwei Zähler zählen beide beim Vermieter (2.000 kWh)."""
    ergebnis = rechne(_vorgang(_zwei_und_einer(), wer=2, mieter=MIETER[1:]))
    zeile = _heizzeile(ergebnis)
    assert zeile['tenant_cost'] == Decimal('3833.33')
    [verbrauch] = [p for p in ergebnis['landlord_share']['positions']
                   if p['category'] == 'Heizkosten (Zentralheizung)'
                   and 'vermieter_consumption' in p]
    assert verbrauch['vermieter_consumption'] == 2000.0
    assert verbrauch['total_consumption'] == 3000.0
    assert [u['apartment'] for u in verbrauch['units']] == ['Wohnung 1']


# --- Schätzquote nach § 9a: dieselben Zähler wie die Abrechnung ---------------------

def test_schaetzquote_sieht_den_zweiten_zaehler():
    """WMZ-11 hat nur einen Stand -- Wohnung 1 ist nicht ordnungsgemäß erfasst.

    Vorher überschrieb WMZ-12 ihn, und die Prüfung sah nichts: 50 von 100 m².
    """
    zaehler = (_z(11, 1, (BEGINN, 0.0)), _jahr(12, 1, 1000), _jahr(13, 2, 1000))
    [q] = rk.schaetzquoten(_vorgang(zaehler), {1}, BEGINN, ENDE)
    assert [w['wohnung'] for w in q['wohnungen']] == ['Wohnung 1']
    assert q['quote'] == Decimal(50)
    assert q['wohnungen'][0]['nummer'] == 'WMZ-11'


def test_schaetzquote_ohne_befund_bei_zwei_guten_zaehlern():
    assert rk.schaetzquoten(_vorgang(_zwei_und_einer()), {1}, BEGINN, ENDE) == []


# --- Zwischenablesung beim Auszug (§ 9b) --------------------------------------------

def _auszug(zweiter_staende):
    """Mieterin in Wohnung 1 zieht zum Wechseltag aus; Wohnung 1 hat zwei Wärmezähler."""
    anna = Mieter(id=1, name='Anna Mieterin', einzug=date(2020, 1, 1), auszug=za.WECHSEL,
                  wohnung_id=1)
    bert = Mieter(id=2, name='Bert Nachbar', einzug=date(2020, 1, 1), auszug=None,
                  wohnung_id=2)
    zaehler = (za.waermezaehler(1, 1, za.DREI_STAENDE),
               za.waermezaehler(2, 2, (za.stand(za.JAHR_BEGINN, 0), za.stand(za.JAHR_GRENZE, 800))),
               za.waermezaehler(3, 1, zweiter_staende))
    return za.heizzeile(rechne(za.haus(mieter=anna, ende=za.WECHSEL,
                                       alle_mieter=(anna, bert), zaehler=zaehler)))


def test_zwischenablesung_an_beiden_zaehlern_zaehlt():
    """Beide Zähler der Wohnung sind am Wechseltag abgelesen: 1.000 + 500 kWh, gemessen."""
    zeile = _auszug((za.stand(za.JAHR_BEGINN, 0),
                     za.stand(za.WECHSEL, 500, heizung.ZWISCHENABLESUNG),
                     za.stand(za.JAHR_GRENZE, 700)))
    details = zeile['heizung_details']
    assert details['ersatzmassstab'] is None
    assert details['tenant_consumption'] == 1500.0
    assert details['zwischenablesung'] == [
        {'datum': za.WECHSEL.isoformat(), 'stand': 1000.0},
        {'datum': za.WECHSEL.isoformat(), 'stand': 500.0}]


def test_fehlt_die_zwischenablesung_an_einem_zaehler_gilt_der_ersatzmassstab():
    zeile = _auszug((za.stand(za.JAHR_BEGINN, 0), za.stand(za.JAHR_GRENZE, 700)))
    details = zeile['heizung_details']
    assert details['ersatzmassstab'] == {'daten': ['30.06.2025']}
    assert details['zwischenablesung'] is None
