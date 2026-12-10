"""Fernablesbare Erfassungsgeräte: Hinweis und Warnung zur 3-%-Kürzung.

Fehlt eine fernablesbare Ausstattung, kann der Nutzer seinen Anteil nach
§ 12 Abs. 1 Satz 2 HeizkostenV um 3 % kürzen (R-HK-05). Als Schalter dient
der 31.12.2026 (Wortlaut der Frist ungeprüft, nur aus dem Issue; die Texte
nennen dazu keine Paragrafen). Die Software kürzt nicht selbst, sie nennt
die Geräte, die nicht als fernablesbar eingetragen sind:

- Haus mit zentraler Heizungsanlage, Abrechnungszeitraum reicht über den
  31.12.2026 hinaus: Warnung W-HKV-KUERZUNG-3.
- Zeitraum endet bis zum 31.12.2026: Hinweis W-HKV-FERNABLESBAR.
- Ohne Anlage, ohne betroffenes Gerät oder mit „ja“ an jedem Gerät: nichts.

Alle Daten sind erfunden.
"""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from nebenkostenfix import heizung
from nebenkostenfix.rechenkern import (
    Heizungsanlage,
    Kategorie,
    Mieter,
    Rechnung,
    Stand,
    Vorgang,
    Wohnung,
    Zaehler,
    rechne,
)

WARNUNG = 'W-HKV-KUERZUNG-3'
HINWEIS = 'W-HKV-FERNABLESBAR'

WAERME = Kategorie(id=9, name='Heizung', braucht_zaehler=False, betrkv_nr=4)
WARMWASSER = Kategorie(id=10, name='Warmwasser', braucht_zaehler=False, betrkv_nr=5)
KALTWASSER = Kategorie(id=2, name='Wasser', braucht_zaehler=True, betrkv_nr=2)

EG = Wohnung(id=1, name='EG', qm=50.0)
OG = Wohnung(id=2, name='OG', qm=50.0)
ANLAGE = Heizungsanlage(id=1, name='Zentralheizung')


def geraet(id, nummer, wohnung_id=1, kategorie=WAERME, anlage=1, **kw):
    return Zaehler(
        id=id, nummer=nummer, kategorie_id=kategorie.id,
        kategorie_name=kategorie.name, kategorie_betrkv_nr=kategorie.betrkv_nr,
        ist_hauptzaehler=kw.pop('haupt', False), immobilie_id=1,
        wohnung_id=wohnung_id, heizungsanlage_id=anlage, **kw)


def vorgang(zaehler, beginn=date(2027, 1, 1), ende=date(2027, 12, 31),
            anlagen=(ANLAGE,), **kw):
    mieter = Mieter(id=1, name='Mieter 1', einzug=date(2020, 1, 1),
                    auszug=None, wohnung_id=1)
    return Vorgang(
        mieter=mieter, wohnung=EG, immobilie_id=1, immobilie_name='Musterweg 1',
        beginn=beginn, ende=ende, wohnungen=(EG, OG),
        mieter_der_immobilie=(mieter,), profile={}, zaehler=tuple(zaehler),
        heizungsanlagen=tuple(anlagen), **kw)


def _mit(ergebnis, kennung):
    return [w for w in ergebnis['warnings'] if w.startswith(kennung + ' ')]


def test_abnahme_heizkostenverteiler_ohne_angabe_warnt_mit_paragraf_12():
    """Attrappen-Haus mit Anlage und einem Heizkostenverteiler ohne Angabe."""
    ergebnis = rechne(vorgang([geraet(1, 'HKV-101')]))

    meldung = _mit(ergebnis, WARNUNG)
    assert len(meldung) == 1
    assert '§ 12 Abs. 1 Satz 2 HeizkostenV' in meldung[0]
    assert '31.12.2026' in meldung[0]
    assert '3 %' in meldung[0]
    assert 'HKV-101 in EG (unbekannt)' in meldung[0]
    assert not _mit(ergebnis, HINWEIS)


def test_vor_dem_fristende_nur_hinweis():
    ergebnis = rechne(vorgang(
        [geraet(1, 'HKV-101', fernablesbar=heizung.FERNABLESBAR_NEIN)],
        beginn=date(2026, 1, 1), ende=date(2026, 12, 31)))

    meldung = _mit(ergebnis, HINWEIS)
    assert len(meldung) == 1
    assert 'HKV-101 in EG (nein)' in meldung[0]
    assert '§ 12 Abs. 1 Satz 2 HeizkostenV' in meldung[0]
    assert not _mit(ergebnis, WARNUNG)


def test_zeitraum_der_ueber_das_fristende_reicht_warnt():
    """Ein Abrechnungsjahr Juli bis Juni reicht in die Zeit nach der Frist."""
    ergebnis = rechne(vorgang(
        [geraet(1, 'HKV-101')], beginn=date(2026, 7, 1), ende=date(2027, 6, 30)))

    assert len(_mit(ergebnis, WARNUNG)) == 1


def test_massgeblich_ist_der_abrechnungszeitraum_nicht_der_auszug():
    """Zieht der Mieter vor dem Fristende aus, zählt trotzdem der Zeitraum."""
    ergebnis = rechne(vorgang(
        [geraet(1, 'HKV-101')], beginn=date(2026, 1, 1), ende=date(2026, 10, 31),
        abrechnungszeitraum=(date(2026, 7, 1), date(2027, 6, 30))))

    assert len(_mit(ergebnis, WARNUNG)) == 1


def test_alle_geraete_fernablesbar_kein_hinweis():
    ergebnis = rechne(vorgang([
        geraet(1, 'HKV-101', fernablesbar=heizung.FERNABLESBAR_JA),
        geraet(2, 'WW-201', wohnung_id=2, kategorie=WARMWASSER, anlage=None,
               fernablesbar=heizung.FERNABLESBAR_JA),
    ]))

    assert not _mit(ergebnis, WARNUNG)
    assert not _mit(ergebnis, HINWEIS)


def test_ohne_anlage_kein_hinweis():
    ergebnis = rechne(vorgang([geraet(1, 'HKV-101', anlage=None)], anlagen=()))

    assert not _mit(ergebnis, WARNUNG)
    assert not _mit(ergebnis, HINWEIS)


def test_nur_erfassungsgeraete_der_heizkosten_zaehlen():
    """Hauptzähler, Kaltwasser und ein abgelöster Zähler stehen nicht in der Liste."""
    ergebnis = rechne(vorgang([
        geraet(1, 'GAS-HAUPT', wohnung_id=None, anlage=None, haupt=True),
        geraet(2, 'KW-1', kategorie=KALTWASSER, anlage=None),
        geraet(3, 'HKV-ALT'),
        geraet(4, 'HKV-NEU', ersetzt_id=3),
        geraet(5, 'WW-OG', wohnung_id=2, kategorie=WARMWASSER, anlage=None,
               fernablesbar=heizung.FERNABLESBAR_NEIN),
        geraet(6, 'WMZ-HAUS', wohnung_id=None),
    ]))

    meldung = _mit(ergebnis, WARNUNG)
    assert len(meldung) == 1
    assert 'HKV-NEU in EG (unbekannt)' in meldung[0]
    assert 'WW-OG in OG (nein)' in meldung[0]
    assert 'WMZ-HAUS im Haus (unbekannt)' in meldung[0]
    for fremd in ('GAS-HAUPT', 'KW-1', 'HKV-ALT'):
        assert fremd not in meldung[0]


def test_texte_nennen_fuer_die_frist_keinen_paragrafen():
    """Der Wortlaut zur Frist liegt nicht vor: das Datum steht nur als
    Tatsache über den Zeitraum, ohne § 5 HeizkostenV."""
    tooltip = (Path(__file__).resolve().parents[1] / 'static' / 'index.html'
               ).read_text(encoding='utf-8')
    for text in (heizung.HINWEIS_KUERZUNG_3, heizung.HINWEIS_FERNABLESBAR):
        assert '§ 5' not in text
        assert 'Übergangsfrist' not in text
        assert '§ 12 Abs. 1 Satz 2 HeizkostenV' in text
        assert '31.12.2026' in text
    assert 'Übergangsfrist' not in tooltip
    assert '§ 5 Abs. 3' not in tooltip


def test_zeitraum_endet_genau_am_ersten_januar_2027_warnt():
    """Grenzfall: ein Tag nach dem 31.12.2026 reicht schon darüber hinaus."""
    ergebnis = rechne(vorgang(
        [geraet(1, 'HKV-101')], beginn=date(2026, 1, 2), ende=date(2027, 1, 1)))

    assert len(_mit(ergebnis, WARNUNG)) == 1
    assert not _mit(ergebnis, HINWEIS)


def _heizrechnung(beginn, ende):
    """Erfundene Brennstoffrechnung an der Anlage, mit CO2-Angaben."""
    return Rechnung(
        id=50, kategorie=WAERME, betrag=Decimal('10000.00'), beginn=beginn,
        ende=ende, heizungsanlage_id=1, heizkostenart='brennstoff',
        co2_kosten=Decimal('2000.00'), co2_emission_kg=Decimal('2200.00'))


def _verteiler(id, nummer, wohnung_id, beginn, ende, verbraucht, **kw):
    return geraet(id, nummer, wohnung_id=wohnung_id, staende=(
        Stand(datum=beginn, wert=0.0),
        Stand(datum=ende + timedelta(days=1), wert=verbraucht)), **kw)


@pytest.mark.parametrize(('beginn', 'ende', 'kennung'), [
    (date(2027, 1, 1), date(2027, 12, 31), WARNUNG),
    (date(2026, 1, 1), date(2026, 12, 31), HINWEIS),
])
def test_die_software_kuerzt_nicht_selbst(beginn, ende, kennung):
    """Die Meldung ändert keinen Betrag: gleiche Summen mit und ohne „ja“,
    an einer echten Heizrechnung mit Ablesungen, als Warnung und als Hinweis."""
    def lauf(fernablesbar):
        return rechne(vorgang(
            [_verteiler(1, 'HKV-101', 1, beginn, ende, 1200.0,
                        fernablesbar=fernablesbar),
             _verteiler(2, 'HKV-201', 2, beginn, ende, 800.0,
                        fernablesbar=heizung.FERNABLESBAR_JA)],
            beginn=beginn, ende=ende,
            rechnungen=(_heizrechnung(beginn, ende),)))

    ohne = lauf(heizung.FERNABLESBAR_UNBEKANNT)
    mit = lauf(heizung.FERNABLESBAR_JA)

    assert ohne['line_items']
    assert ohne['total_amount'] > 0
    assert len(_mit(ohne, kennung)) == 1
    assert 'HKV-101 in EG (unbekannt)' in _mit(ohne, kennung)[0]
    assert not _mit(mit, kennung)
    assert ohne['total_amount'] == mit['total_amount']
    assert ohne['line_items'] == mit['line_items']
    assert ohne['landlord_share'] == mit['landlord_share']
