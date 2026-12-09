"""Hausrechnung: die Einheit kommt vom Zähler, nicht aus der Kostenart.

Befund: Die Wohnungsrechnung nennt seit der Zählereinheit (Phase 55) die
Einheit des Zählers. Ein Gaszähler, der Kubikmeter zählt, steht dort in m³,
obwohl die Kostenart Nr. 4 (Heizung) „kWh“ ableitet. Die Hausrechnung
derselben Kostenart (Umlageart ``direkt`` oder ``nur_allgemein``, Haupt-
und Wohnungszähler) nahm die Einheit dagegen weiter aus der Kostenart:
Beschreibung, Teilposten und Zählerdetails sagten „kWh“, wo der Zähler m³
gezählt hat. Der Betrag stimmte, weil sich die Einheit im Anteil
eigener / gesamt herauskürzt; die Angabe für den Mieter war falsch
(R-DOC-01).

Jetzt gilt für die Hausrechnung dieselbe Quelle wie für die Wohnung:

1. Gibt es einen Hauptzähler, nennt die Zeile dessen Einheit.
2. Sonst die des (ersten) Zählers der Wohnung.
3. Ohne Zähler bleibt die Kostenart der Rückfall.
4. Abwasser misst das Frischwasser und bleibt in m³.

Die Beträge ändern sich dadurch nicht. Alle Daten sind erfunden.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from nebenkostenfix.abrechnung_version import gleich_gerechnet, json_sicher
from nebenkostenfix.rechenkern import (
    Kategorie, Mieter, Rechnung, Stand, Vorgang, Wohnung, Zaehler, rechne)

BEGINN = date(2025, 1, 1)
ENDE = date(2025, 12, 31)
GRENZE = date(2026, 1, 1)
GAS = Kategorie(id=5, name='Gas', braucht_zaehler=True, betrkv_nr=4)
WASSER = Kategorie(id=2, name='Wasserversorgung', braucht_zaehler=True, betrkv_nr=2)
ENTWAESSERUNG = Kategorie(id=3, name='Entwässerung', braucht_zaehler=False, betrkv_nr=3)


def _gaszaehler(zid, wohnung_id=None, ende=0.0, einheit='m³', haupt=False):
    return Zaehler(
        id=zid, nummer=f'G-{zid}', kategorie_id=GAS.id, kategorie_name=GAS.name,
        ist_hauptzaehler=haupt, immobilie_id=1,
        wohnung_id=None if haupt else wohnung_id,
        kategorie_betrkv_nr=GAS.betrkv_nr, einheit=einheit,
        staende=(Stand(BEGINN, 0.0), Stand(GRENZE, ende)))


def _haupt(einheit='m³'):
    return _gaszaehler(9, ende=1000.0, einheit=einheit, haupt=True)


def _eigen(einheit='m³'):
    return _gaszaehler(10, wohnung_id=1, ende=400.0, einheit=einheit)


def _nachbar(einheit='m³'):
    return _gaszaehler(11, wohnung_id=2, ende=300.0, einheit=einheit)


def _haus(zaehler, art='direkt', kategorie=GAS, **mehr):
    """1000,00 EUR für das ganze Haus, zwei Wohnungen, beide das ganze Jahr vermietet."""
    eins = Wohnung(id=1, name='Wohnung 1', qm=50.0)
    zwei = Wohnung(id=2, name='Wohnung 2', qm=50.0)
    mieter = Mieter(id=1, name='Mieter 1', einzug=BEGINN, auszug=None, wohnung_id=1)
    nachbar = Mieter(id=2, name='Mieter 2', einzug=BEGINN, auszug=None, wohnung_id=2)
    return Vorgang(
        mieter=mieter, wohnung=eins, immobilie_id=1, immobilie_name='Musterweg 1',
        beginn=BEGINN, ende=ENDE, wohnungen=(eins, zwei),
        mieter_der_immobilie=(mieter, nachbar),
        profile={kategorie.id: art},
        profile_der_immobilie={2: {kategorie.id: art}},
        rechnungen=(Rechnung(id=1, kategorie=kategorie, betrag=Decimal('1000.00'),
                             beginn=BEGINN, ende=ENDE),),
        zaehler=tuple(zaehler), **mehr)


def _zeile(vorgang):
    [zeile] = rechne(vorgang)['line_items']
    return zeile


def _texte(zeile):
    """Alles, was die Zeile dem Mieter in Worten sagt."""
    return ' '.join([zeile['description']]
                    + [p['description'] for p in zeile['sub_items']]
                    + [s.text for s in zeile['rechenweg']])


# --- Gas mit m³-Zählern -----------------------------------------------------

def test_hausrechnung_gas_mit_m3_hauptzaehler_nennt_m3():
    """Abnahme: Gas nach Nr. 4, Hauptzähler in m³ -> die Hausrechnung sagt m³, nicht kWh."""
    zeile = _zeile(_haus((_haupt(), _eigen(), _nachbar())))
    assert 'Eigenverbrauch' in zeile['description']
    assert zeile['meter_details']['unit'] == 'm³'
    texte = _texte(zeile)
    assert 'm³' in texte
    assert 'kWh' not in texte


def test_hauptzaehler_hat_vorrang_vor_dem_wohnungszaehler():
    """Zeigen Haupt- und Wohnungszähler Verschiedenes, nennt die Zeile die des Hauptzählers.

    Der Hauptzähler misst die Rechnung und setzt den Preis je Einheit; ein
    Wohnungszähler ohne eigenes Feld leitet aus Nr. 4 „kWh“ ab.
    """
    zeile = _zeile(_haus((_haupt('m³'), _eigen(None), _nachbar(None))))
    assert zeile['meter_details']['unit'] == 'm³'
    assert 'kWh' not in zeile['description']


def test_hauptzaehler_in_kwh_bleibt_kwh():
    """Gegenprobe zum Vorrang: zählt der Hauptzähler kWh, steht kWh da."""
    zeile = _zeile(_haus((_haupt('kWh'), _eigen('m³'), _nachbar('m³'))))
    assert zeile['meter_details']['unit'] == 'kWh'


def test_nur_allgemein_mit_m3_hauptzaehler_nennt_m3():
    """Auch der reine Allgemeinanteil nennt die Einheit des Hauptzählers."""
    zeile = _zeile(_haus((_haupt(), _eigen(), _nachbar()), art='nur_allgemein'))
    assert 'Anteil am Allgemeinverbrauch' in zeile['description']
    assert zeile['meter_details']['unit'] == 'm³'
    texte = _texte(zeile)
    assert 'm³' in texte and 'kWh' not in texte


def test_ohne_hauptzaehler_nennt_die_einheit_des_wohnungszaehlers():
    """Ohne Hauptzähler zählt der Zähler der Wohnung, hier in m³."""
    zeile = _zeile(_haus((_eigen(), _nachbar())))
    assert 'Eigenverbrauch ohne Hauptzähler' in zeile['description']
    assert zeile['meter_details']['unit'] == 'm³'
    texte = _texte(zeile)
    assert 'm³' in texte and 'kWh' not in texte


def test_mehrere_wohnungszaehler_nennen_die_einheit_des_ersten():
    """Zwei m³-Zähler in Wohnung 1: die Einheit des ersten, wie in der Wohnungsrechnung."""
    bad = _gaszaehler(12, wohnung_id=1, ende=100.0)
    zeile = _zeile(_haus((_eigen(), bad, _nachbar())))
    assert zeile['meter_details']['unit'] == 'm³'
    assert 'kWh' not in zeile['description']


# --- Rückfall auf die Kostenart -------------------------------------------

def test_zaehler_ohne_einheit_bleiben_bei_der_kostenart():
    """Tragen die Zähler keine Einheit, bleibt es bei der Ableitung aus Nr. 4: kWh."""
    zeile = _zeile(_haus((_haupt(None), _eigen(None), _nachbar(None))))
    assert zeile['meter_details']['unit'] == 'kWh'
    assert 'kWh' in zeile['description']


def test_ohne_zaehler_bleibt_die_kostenart_der_rueckfall():
    """Gar kein Zähler der Kostenart: die Einheit kommt aus der Kostenart."""
    zeile = _zeile(_haus(()))
    assert 'Entfällt' in zeile['description']
    assert zeile['meter_details']['unit'] == 'kWh'


def test_wohnung_ohne_eigenen_zaehler_nennt_den_hauptzaehler():
    """Wohnung 1 ohne Zähler, nur Allgemeinanteil: die Einheit des Hauptzählers."""
    zeile = _zeile(_haus((_haupt(), _nachbar())))
    assert zeile['meter_details']['unit'] == 'm³'
    assert 'kWh' not in zeile['description']


# --- Abwasser ----------------------------------------------------------------

def _wasserzaehler(zid, wohnung_id=None, ende=0.0, einheit=None, haupt=False):
    return Zaehler(
        id=zid, nummer=f'W-{zid}', kategorie_id=WASSER.id, kategorie_name=WASSER.name,
        ist_hauptzaehler=haupt, immobilie_id=1,
        wohnung_id=None if haupt else wohnung_id,
        kategorie_betrkv_nr=WASSER.betrkv_nr, einheit=einheit,
        staende=(Stand(BEGINN, 0.0), Stand(GRENZE, ende)))


def _abwasser(einheit_haupt=None):
    zaehler = (_wasserzaehler(20, ende=100.0, einheit=einheit_haupt, haupt=True),
               _wasserzaehler(21, wohnung_id=1, ende=40.0),
               _wasserzaehler(22, wohnung_id=2, ende=30.0))
    return _haus(zaehler, kategorie=ENTWAESSERUNG, wasser_kategorie_id=WASSER.id)


def test_abwasser_bleibt_in_kubikmetern():
    """Abwasser misst am Frischwasser und steht in m³."""
    zeile = _zeile(_abwasser())
    assert 'Eigenverbrauch' in zeile['description']
    assert zeile['meter_details']['unit'] == 'm³'
    assert 'm³' in zeile['description']


def test_abwasser_bleibt_m3_auch_bei_anderer_einheit_am_frischwasserzaehler():
    """Abwasser bleibt m³, auch wenn am Frischwasser-Hauptzähler etwas anderes steht.

    Die Kostenart Entwässerung rechnet nach Kubikmetern; die Einheit des
    Frischwasserzählers übernimmt sie nicht.
    """
    zeile = _zeile(_abwasser(einheit_haupt='Einheiten'))
    assert zeile['meter_details']['unit'] == 'm³'
    assert 'Einheiten' not in zeile['description']


# --- Beträge ---------------------------------------------------------------

def test_einheit_aendert_den_betrag_nicht():
    """550,00 EUR = 400 eigen + 300 Allgemein / 2, mit m³ wie ohne Einheit am Zähler."""
    m3 = _zeile(_haus((_haupt(), _eigen(), _nachbar())))
    ohne = _zeile(_haus((_haupt(None), _eigen(None), _nachbar(None))))
    assert m3['tenant_cost'] == ohne['tenant_cost'] == Decimal('550.00')
    assert m3['meter_details']['main_consumption'] == ohne['meter_details']['main_consumption']


def test_alte_abrechnung_mit_kwh_gilt_als_gleich_gerechnet():
    """Ein Schnappschuss mit der alten Einheit kWh braucht keine Korrektur.

    Die Einheit in den Zählerdetails ist eine Angabe, keine Rechengröße;
    Beschreibung und Teilposten sind Wortlaut.
    """
    vorgang = _haus((_haupt(), _eigen(), _nachbar()))
    neu = json_sicher(rechne(vorgang))
    alt = json_sicher(rechne(vorgang))
    [zeile] = alt['line_items']
    zeile['meter_details']['unit'] = 'kWh'
    zeile['description'] = zeile['description'].replace('m³', 'kWh')
    for posten in zeile['sub_items']:
        posten['description'] = posten['description'].replace('m³', 'kWh')
    assert gleich_gerechnet(alt, neu)


def test_zweite_wohnung_sieht_dieselbe_einheit():
    """Der Nachbar bekommt für dieselbe Hausrechnung dieselbe Einheit."""
    vorgang = _haus((_haupt(), _eigen(), _nachbar()))
    nachbar = replace(vorgang, mieter=vorgang.mieter_der_immobilie[1],
                      wohnung=vorgang.wohnungen[1],
                      profile={GAS.id: 'direkt'},
                      profile_der_immobilie={1: {GAS.id: 'direkt'}})
    zeile = _zeile(nachbar)
    assert zeile['meter_details']['unit'] == 'm³'
    assert 'kWh' not in _texte(zeile)
