"""Der Vermieteranteil im PDF: eigener Baustein, nur Positionen dieses Mieters.

Befund: Der Abschnitt „Vermieteranteil (nicht auf die Mieter umgelegt)“
hing im Pflichtblock „Heizkosten und CO2“ und ließ sich im PDF-Aufbau nicht
abschalten. Er listete jede Vermieterposition des Hauses, auch den Leerstand
einer Rechnung, die direkt einer anderen Wohnung gehört -- ein Mieter ohne
eigene Heizkosten sah so die Heizkosten der Nachbarwohnung.

Geprüft wird:

* Der Abschnitt zeigt nur Positionen zu Rechnungen, die auch in der
  Abrechnung dieses Mieters vorkommen; die Summenzeile darunter rechnet
  nur die gezeigten Positionen zusammen. Der Rechenkern bleibt unberührt:
  ``landlord_share`` enthält die fremde Position weiter.
* Der Abschnitt ist ein eigener Baustein ``vermieteranteil``, nicht Pflicht,
  im Standard an und direkt hinter „Heizkosten und CO2“. Ist er aus, fehlt
  der Abschnitt; Summe und Saldo bleiben gleich.
* Ein Aufbau, der vor dem Baustein gespeichert wurde (Einstellung oder
  Schnappschuss einer Version), bekommt ihn eingeschaltet an seiner
  Standardstelle -- das Blatt bleibt, wie es war.

Alle Daten sind erfunden.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

from nebenkostenfix import pdf_layout, pdf_stil
from nebenkostenfix.geld import summe
from nebenkostenfix.pdf_generator import PDFGenerator
from nebenkostenfix.rechenkern import (
    Heizungsanlage,
    Kategorie,
    Mieter,
    Rechnung,
    Stand,
    Vorgang,
    Wohnung,
    Zaehler,
    Zahlung,
    rechne,
)
from test_pdf_heizung_co2 import _geklebt, unkomprimiert  # noqa: F401 -- Fixture

JAHR_BEGINN = date(2024, 1, 1)
JAHR_ENDE = date(2024, 12, 31)

WASSER = Kategorie(id=10, name='Wasserversorgung', braucht_zaehler=False)
#: Eine Heizrechnung (§ 2 Nr. 4 BetrKV), die direkt an Wohnung B hängt.
ETAGENHEIZUNG = Kategorie(id=4, name='Etagenheizung', braucht_zaehler=False, betrkv_nr=4)

ABSCHNITT = 'Vermieteranteil(nichtaufdieMieterumgelegt)'


def _welt() -> Vorgang:
    """Zwei Wohnungen zu 50 m²; Wohnung B steht bis Ende Juni leer.

    Abgerechnet wird die Mieterin in Wohnung A. Die Wasserrechnung gehört
    dem ganzen Haus, die Heizrechnung nur Wohnung B.
    """
    a = Wohnung(id=1, name='Wohnung A', qm=50.0)
    b = Wohnung(id=2, name='Wohnung B', qm=50.0)
    mieterin = Mieter(id=1, name='Mieterin A', einzug=JAHR_BEGINN, auszug=None, wohnung_id=1)
    nachbar = Mieter(id=2, name='Mieter B', einzug=date(2024, 7, 1), auszug=None, wohnung_id=2)
    return Vorgang(
        mieter=mieterin, wohnung=a, immobilie_id=1, immobilie_name='Musterweg 1',
        beginn=JAHR_BEGINN, ende=JAHR_ENDE, wohnungen=(a, b),
        mieter_der_immobilie=(mieterin, nachbar), profile={},
        rechnungen=(
            Rechnung(id=1, kategorie=WASSER, betrag=Decimal('1000.00'),
                     beginn=JAHR_BEGINN, ende=JAHR_ENDE, nummer='R-W-1'),
            Rechnung(id=2, kategorie=ETAGENHEIZUNG, betrag=Decimal('1200.00'),
                     beginn=JAHR_BEGINN, ende=JAHR_ENDE, nummer='R-H-B', wohnung_id=2),
        ),
    )


def _layout(**an):
    """Der Standardaufbau, einzelne Blöcke ein- oder ausgeschaltet."""
    layout = pdf_layout.standard()
    for eintrag in layout['bloecke']:
        if eintrag['block'] in an:
            eintrag['an'] = an[eintrag['block']]
    return layout


def _text(ergebnis, layout=None) -> str:
    erzeuger = PDFGenerator(
        property_name=ergebnis['property'], apartment_name=ergebnis['apartment'],
        tenant_name=ergebnis['tenant_name'], start_date=ergebnis['start_date'],
        end_date=ergebnis['end_date'])
    return _geklebt(erzeuger.generate(
        ergebnis['line_items'], ergebnis['total_amount'], ergebnis['prepaid_amount'],
        co2_ausweis=ergebnis.get('co2'), landlord_share=ergebnis.get('landlord_share'),
        layout=layout))


def _geld(betrag) -> str:
    return pdf_stil.geld(betrag).replace(' ', '').replace(' ', '')


# --- Nur die Positionen dieses Mieters -------------------------------------


def test_fremde_wohnungsrechnung_steht_nicht_im_vermieteranteil(unkomprimiert):
    """Die Heizrechnung von Wohnung B steht im Blatt der Mieterin A nirgends."""
    ergebnis = rechne(_welt())
    # Der Rechenkern bleibt, wie er ist: Er führt den Leerstand der fremden
    # Heizrechnung weiter im Vermieteranteil des Hauses.
    kategorien = {p['category'] for p in ergebnis['landlord_share']['positions']}
    assert kategorien == {'Wasserversorgung', 'Etagenheizung'}
    assert {z['category'] for z in ergebnis['line_items']} == {'Wasserversorgung'}

    text = _text(ergebnis)

    assert ABSCHNITT in text
    assert 'Etagenheizung' not in text
    wasser = next(p for p in ergebnis['landlord_share']['positions']
                  if p['category'] == 'Wasserversorgung')
    # Die Summenzeile rechnet nur, was der Abschnitt zeigt.
    assert (f"InsgesamtbeimVermieter(Leerstand{_geld(wasser['leerstand_amount'])},"
            f"Eigennutzung{_geld(Decimal('0'))}){_geld(wasser['amount'])}") in text


WAERME = Kategorie(id=9, name='Heizung', braucht_zaehler=True)


def _anlagenwelt() -> Vorgang:
    """Eine Anlage für beide Wohnungen, zwei Heizrechnungen im Jahr.

    Wohnung B steht bis Ende Juni leer. Die Heizzeile der Mieterin A fasst
    beide Rechnungen zusammen und trägt deshalb keine eigene Rechnungs-ID.
    """
    welt = _welt()

    def zaehler(zaehler_id, wohnung_id, verbraucht):
        return Zaehler(
            id=zaehler_id, nummer=f'W-{zaehler_id}', kategorie_id=WAERME.id,
            kategorie_name='Waerme', ist_hauptzaehler=False, immobilie_id=1,
            wohnung_id=wohnung_id, heizungsanlage_id=1,
            staende=(Stand(datum=JAHR_BEGINN, wert=0.0),
                     Stand(datum=date(2025, 1, 1), wert=verbraucht)))

    def heizrechnung(rechnung_id, beginn, ende):
        return Rechnung(
            id=rechnung_id, kategorie=WAERME, betrag=Decimal('1000.00'),
            beginn=beginn, ende=ende, nummer=f'R-A-{rechnung_id}',
            heizungsanlage_id=1, heizkostenart='brennstoff')

    return replace(
        welt,
        rechnungen=(heizrechnung(3, JAHR_BEGINN, date(2024, 6, 30)),
                    heizrechnung(4, date(2024, 7, 1), JAHR_ENDE)),
        zaehler=(zaehler(1, 1, 600.0), zaehler(2, 2, 400.0)),
        heizungsanlagen=(Heizungsanlage(id=1, name='Zentralheizung',
                                        verbrauchsanteil_prozent=70),),
    )


def test_leerstand_der_anlage_bleibt_im_vermieteranteil(unkomprimiert):
    """Heizzeile über zwei Rechnungen: der Leerstand an der Anlage bleibt stehen.

    Die Zeile der Mieterin hat keine eigene Rechnungs-ID, die Rechnungen
    stehen in ihren Heizdetails. Der Filter muss sie dort finden; sonst fiele
    der Leerstand von Wohnung B an der gemeinsamen Anlage aus dem Blatt.
    """
    ergebnis = rechne(_anlagenwelt())
    heizzeile = next(z for z in ergebnis['line_items'] if z.get('heizung_details'))
    assert heizzeile.get('invoice_id') is None
    assert {r['invoice_id'] for r in heizzeile['heizung_details']['rechnungen']} == {3, 4}
    positionen = ergebnis['landlord_share']['positions']
    heizung = [p for p in positionen if p['invoice_id'] in (3, 4)]
    assert heizung, 'die Welt braucht Leerstand an der Anlage'
    assert 'Heizkosten (Zentralheizung)' in {p['category'] for p in heizung}

    text = _text(ergebnis)

    assert ABSCHNITT in text
    for position in heizung:
        assert position['category'].replace(' ', '') in text
        assert _geld(position['amount']) in text
    gezeigt = summe(p['amount'] for p in positionen
                    if p['invoice_id'] is None or p['invoice_id'] in (3, 4))
    assert gezeigt == ergebnis['landlord_share']['total_amount']
    assert f"InsgesamtbeimVermieter(Leerstand{_geld(ergebnis['landlord_share']['leerstand_amount'])}" in text
    assert f'){_geld(gezeigt)}' in text


def test_ohne_eigene_vermieterposition_faellt_der_abschnitt_weg(unkomprimiert):
    """Bleibt nach dem Filter nichts übrig, steht der Abschnitt gar nicht da."""
    welt = _welt()
    ergebnis = rechne(replace(welt, rechnungen=welt.rechnungen[1:]))
    assert ergebnis['landlord_share']['positions']

    text = _text(ergebnis)

    assert ABSCHNITT not in text
    assert 'Etagenheizung' not in text


# --- Der Baustein ----------------------------------------------------------


def test_vermieteranteil_ist_eigener_abschaltbarer_baustein():
    ids = [b.id for b in pdf_layout.BLOECKE]
    assert ids.index('vermieteranteil') == ids.index('heizung_co2') + 1
    baustein = next(b for b in pdf_layout.BLOECKE if b.id == 'vermieteranteil')
    assert baustein.pflicht is False
    assert {'block': 'vermieteranteil', 'an': True} in pdf_layout.standard()['bloecke']
    geprueft = pdf_layout.pruefen(_layout(vermieteranteil=False))
    assert {'block': 'vermieteranteil', 'an': False} in geprueft['bloecke']


def test_block_aus_laesst_den_abschnitt_weg_summe_und_saldo_bleiben(unkomprimiert):
    welt = _welt()
    zahlungen = (Zahlung(datum=date(2024, 3, 1), betrag=Decimal('300.00')),)
    ergebnis = rechne(replace(welt, zahlungen=zahlungen))
    an = _text(ergebnis)
    aus = _text(ergebnis, _layout(vermieteranteil=False))

    assert ABSCHNITT in an
    assert ABSCHNITT not in aus
    assert 'InsgesamtbeimVermieter' not in aus
    saldo = ergebnis['total_amount'] - ergebnis['prepaid_amount']
    assert ergebnis['prepaid_amount'] == Decimal('300.00')
    # Summe und Saldo sind verschieden, sonst prüfte der Vergleich nur einen Betrag.
    assert saldo and abs(saldo) != ergebnis['total_amount']
    for betrag in (ergebnis['total_amount'], abs(saldo)):
        assert an.count(_geld(betrag)) >= 1
        assert aus.count(_geld(betrag)) == an.count(_geld(betrag)), betrag


def test_alter_gespeicherter_aufbau_behaelt_den_abschnitt(unkomprimiert):
    """Ein Aufbau aus der Zeit vor dem Baustein: der Abschnitt bleibt an."""
    alt = pdf_layout.standard()
    alt['bloecke'] = [e for e in alt['bloecke'] if e['block'] != 'vermieteranteil']
    geladen = pdf_layout.laden(alt)
    assert geladen == pdf_layout.standard()

    ergebnis = rechne(_welt())
    assert _text(ergebnis, alt) == _text(ergebnis)
    assert ABSCHNITT in _text(ergebnis, alt)
