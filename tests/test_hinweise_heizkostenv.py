"""Hinweise je Haus zu HeizkostenV und CO2KostAufG.

a) Haus ohne Heizungsanlage, Heizrechnungen direkt an den Wohnungen
   (BetrKV Nr. 4, 5 oder 6): die Verteilung nach § 7 Abs. 1 HeizkostenV
   betrifft die Kosten der zentralen Heizungsanlage, für die CO2-Kosten
   verweist der Hinweis auf § 5 Abs. 1 Satz 2 CO2KostAufG. Er sagt keinen
   CO2-Ausweis zu: den gibt es nur, wenn die Wohnung des Mieters selbst
   gesondert versorgt wird. Info-Hinweis, keine Sperre.
b) Wohnung mit „Mieter hat eigenen Energievertrag“: Hinweis auf den
   Erstattungsanspruch des Mieters nach § 6 CO2KostAufG. Info-Hinweis.

Alle Daten sind erfunden.
"""

from decimal import Decimal

from nebenkostenfix.rechenkern import (
    Heizungsanlage,
    Kategorie,
    Rechnung,
    Wohnung,
    rechne,
)
from tests.test_co2_etagenheizung import (
    BEGINN,
    ENDE,
    WAERME,
    gasrechnung,
    mieter,
    vorgang,
)


OHNE_ANLAGE = 'W-HKV-OHNE-ANLAGE'
ERSTATTUNG = 'W-CO2-ERSTATTUNG'


def _mit(ergebnis, kennung):
    return [w for w in ergebnis['warnings'] if w.startswith(kennung)]


def test_haus_ohne_anlage_mit_gas_je_wohnung_gibt_hinweis():
    a = Wohnung(id=1, name='EG', qm=50.0)
    b = Wohnung(id=2, name='OG', qm=50.0)
    ergebnis = rechne(vorgang(
        [a, b], [mieter(1, 1), mieter(2, 2)],
        [gasrechnung(1, 1), gasrechnung(2, 2)]))

    meldung = _mit(ergebnis, OHNE_ANLAGE)
    assert len(meldung) == 1
    assert '§ 7 Abs. 1 HeizkostenV' in meldung[0]
    assert '§ 5 Abs. 1 Satz 2 CO2KostAufG' in meldung[0]
    assert 'EG, OG' in meldung[0]
    # Info-Hinweis, keine Sperre: hier ist die eigene Wohnung im Pool.
    assert ergebnis['co2'] is not None


def _verspricht_ausweis(text):
    """Der Hinweis darf keinen CO2-Ausweis zusagen: ob es einen gibt, haengt
    davon ab, ob die Wohnung dieses Mieters selbst gesondert versorgt wird."""
    klein = text.lower()
    return 'trotzdem' in klein or 'ausweis' in klein or 'bleibt' in klein


def test_mieter_ohne_eigene_heizrechnung_neben_etagenheizung():
    """Der Nachbar hat eine direkte Gasrechnung, dieser Mieter keine: der
    Hinweis zum Haus kommt, ein CO2-Ausweis entsteht fuer ihn nicht -- also
    darf der Hinweis auch keinen versprechen."""
    a = Wohnung(id=1, name='EG', qm=50.0)
    b = Wohnung(id=2, name='OG', qm=50.0)
    ergebnis = rechne(vorgang(
        [a, b], [mieter(1, 1), mieter(2, 2)], [gasrechnung(2, 2)]))

    meldung = _mit(ergebnis, OHNE_ANLAGE)
    assert len(meldung) == 1
    assert '(OG)' in meldung[0]
    assert ergebnis['co2'] is None
    assert not _verspricht_ausweis(meldung[0])
    assert not _mit(ergebnis, ERSTATTUNG)


def test_selbstversorger_bekommt_keinen_widerspruch_zur_erstattung():
    """Selbstversorger mit direkter Rechnung: kein Ausweis fuer ihn, der
    Hinweis zum Haus steht neben W-CO2-ERSTATTUNG ohne Gegenaussage."""
    w = Wohnung(id=1, name='EG', qm=50.0, selbstversorger=True)
    ergebnis = rechne(vorgang([w], [mieter(1, 1)], [gasrechnung(1, 1)]))

    meldung = _mit(ergebnis, OHNE_ANLAGE)
    assert len(meldung) == 1
    assert _mit(ergebnis, ERSTATTUNG)
    assert ergebnis['co2'] is None
    assert not _verspricht_ausweis(meldung[0])


def test_haus_ohne_anlage_und_ohne_direkte_heizrechnung_kein_hinweis():
    a = Wohnung(id=1, name='EG', qm=50.0)
    b = Wohnung(id=2, name='OG', qm=50.0)
    strom = Rechnung(
        id=1, kategorie=Kategorie(id=2, name='Allgemeinstrom',
                                  braucht_zaehler=False, betrkv_nr=11),
        betrag=Decimal('100.00'), beginn=BEGINN, ende=ENDE)
    ergebnis = rechne(vorgang(
        [a, b], [mieter(1, 1), mieter(2, 2)], [strom]))

    assert not _mit(ergebnis, OHNE_ANLAGE)


def test_haus_mit_anlage_kein_hinweis_ohne_anlage():
    a = Wohnung(id=1, name='EG', qm=50.0)
    b = Wohnung(id=2, name='OG', qm=50.0)
    anlage = Heizungsanlage(id=1, name='Zentralheizung')
    heiz = Rechnung(
        id=10, kategorie=WAERME, betrag=Decimal('10000.00'), beginn=BEGINN,
        ende=ENDE, heizungsanlage_id=1, heizkostenart='brennstoff',
        co2_kosten=Decimal('2000.00'), co2_emission_kg=Decimal('2200.00'))
    ergebnis = rechne(vorgang(
        [a, b], [mieter(1, 1), mieter(2, 2)],
        [heiz, gasrechnung(2, 2)], heizungsanlagen=(anlage,)))

    assert not _mit(ergebnis, OHNE_ANLAGE)


def test_selbstversorger_bekommt_hinweis_auf_erstattung():
    w = Wohnung(id=1, name='EG', qm=50.0, selbstversorger=True)
    ergebnis = rechne(vorgang([w], [mieter(1, 1)], []))

    meldung = _mit(ergebnis, ERSTATTUNG)
    assert len(meldung) == 1
    assert '§ 6 CO2KostAufG' in meldung[0]
    assert 'EG' in meldung[0]


def test_ohne_eigenen_energievertrag_kein_hinweis_auf_erstattung():
    w = Wohnung(id=1, name='EG', qm=50.0)
    ergebnis = rechne(vorgang([w], [mieter(1, 1)], [gasrechnung(1, 1)]))

    assert not _mit(ergebnis, ERSTATTUNG)
