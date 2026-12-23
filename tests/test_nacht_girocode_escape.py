"""Der GiroCode-Kasten liest Wohnung, Mieter und Begünstigten als Markup.

Bei einer Nachzahlung setzt das PDF einen Zahlungskasten mit QR-Code und
den Zeilen „Begünstigter“ und „Verwendungszweck“
(``girocode_generator.build_girocode_elements``). Beide Werte gehen roh in
einen reportlab-``Paragraph``, der Mini-HTML liest:

* ein ``<`` in der Wohnungsbezeichnung („EG <links>“) wird als unbekanntes
  Tag verschluckt -- der gedruckte Verwendungszweck stimmt dann nicht mehr
  mit dem Text überein, den der Mieter aus dem Kasten abtippt;
* ein offenes bekanntes Tag im Namen (``<b>``) bricht den Bau des ganzen
  PDF mit einem ``ValueError`` ab.

Dieselbe Fehlerklasse ist an anderen Stellen des PDF schon behoben
(``tests/test_nacht_pdf_zaehlerkopf_escape.py``): Namen werden dort vor dem
``Paragraph`` maskiert. Der GiroCode-Kasten wurde dabei vergessen.

Alle Werte sind erfunden; die IBAN ist die Beispiel-IBAN.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from nebenkostenfix import girocode_generator
from nebenkostenfix.pdf_generator import PDFGenerator
from tests.test_pdf_rechenweg import _geklebt, unkomprimiert  # noqa: F401

IBAN = 'DE02120300000000202051'


@pytest.fixture
def vermieter(monkeypatch):
    """Begünstigter und IBAN aus der Umgebung (ohne App-Kontext, D-81)."""
    monkeypatch.setenv('VERMIETER_NAME', 'Hausverwaltung Probe')
    monkeypatch.setenv('VERMIETER_IBAN', IBAN)


def _ohne_leerraum(wert: str) -> str:
    """So, wie ``_geklebt`` den Text liefert: ohne jeden Leerraum."""
    return ''.join(wert.split())


def _posten() -> list[dict]:
    return [{
        'category': 'Grundsteuer',
        'period': '01.01.2024 - 31.12.2024',
        'description': 'Umlage nach Wohnfläche',
        'tenant_cost': Decimal('300.00'),
        'billing_type': 'qm',
    }]


def _pdf(wohnung: str, mieter: str) -> bytes:
    """Abrechnung mit 300,00 € Kosten und 250,00 € Vorauszahlung -> 50,00 € nach."""
    erzeuger = PDFGenerator(
        property_name='Haus am Anger',
        apartment_name=wohnung,
        tenant_name=mieter,
        start_date='2024-01-01',
        end_date='2024-12-31',
    )
    return erzeuger.generate(_posten(), Decimal('300.00'), Decimal('250.00'))


def test_gegenprobe_kasten_erscheint_bei_nachzahlung(vermieter, unkomprimiert):
    text = _geklebt(_pdf('Wohnung 1', 'Erika Beispiel'))
    assert 'Verwendungszweck' in text
    assert 'Nebenkosten2024Wohnung1ErikaBeispiel' in text


def test_spitze_klammer_in_wohnung_bleibt_im_verwendungszweck(vermieter, unkomprimiert):
    text = _geklebt(_pdf('EG <links>', 'Erika Beispiel'))
    # Vorbedingung: der Kasten ist da.
    assert 'Verwendungszweck' in text
    assert 'Nebenkosten2024EG<links>ErikaBeispiel' in text, (
        'Der Verwendungszweck im GiroCode-Kasten verliert „<links>“ aus der '
        'Wohnungsbezeichnung: der Text geht unmaskiert in einen reportlab-'
        'Paragraph.'
    )


def test_offenes_tag_im_mieternamen_bricht_pdf_nicht_ab(vermieter, unkomprimiert):
    try:
        pdf = _pdf('Wohnung 1', 'Erika <b>Beispiel')
    except ValueError as fehler:  # reportlab: paraparser
        pytest.fail(
            'Ein „<b>“ im Mieternamen bricht das PDF mit Nachzahlung ab, weil '
            f'der Verwendungszweck des GiroCode unmaskiert ist: {fehler}'
        )
    assert 'Erika<b>Beispiel' in _geklebt(pdf)


# --- Kaufmanns-Und: dieselbe Fehlerklasse wie im Zählerkasten ---------------
#
# Mit Leerzeichen („Erika & Max“) liest reportlab das ``&`` noch gutmütig;
# ohne Leerzeichen („Müller&Söhne“) hält es den Rest für eine Entität und
# druckt „Müller&S;öhne“. Beide Schreibweisen müssen wörtlich im Kasten
# stehen, und maskiert darf nichts sichtbar werden („&amp;“).

UND_FAELLE = [
    pytest.param('mieter', 'Erika & Max Beispiel', id='mieter-mit-leerzeichen'),
    pytest.param('wohnung', 'EG & Hof', id='wohnung-mit-leerzeichen'),
    pytest.param('beguenstigter', 'Müller & Söhne GbR', id='beguenstigter-mit-leerzeichen'),
    pytest.param('mieter', 'Erika&Max Beispiel', id='mieter-ohne-leerzeichen'),
    pytest.param('wohnung', 'EG&Hof', id='wohnung-ohne-leerzeichen'),
    pytest.param('beguenstigter', 'Müller&Söhne GbR', id='beguenstigter-ohne-leerzeichen'),
]


@pytest.mark.parametrize('feld, wert', UND_FAELLE)
def test_kaufmanns_und_steht_woertlich_im_kasten(vermieter, unkomprimiert, monkeypatch,
                                                  feld, wert):
    wohnung, mieter = 'Wohnung 1', 'Erika Beispiel'
    if feld == 'mieter':
        mieter = wert
    elif feld == 'wohnung':
        wohnung = wert
    else:
        monkeypatch.setenv('VERMIETER_NAME', wert)

    text = _geklebt(_pdf(wohnung, mieter))

    if feld == 'beguenstigter':
        # Das Deckblatt trägt den Namen schon maskiert -- geprüft wird die
        # Zeile im Kasten, direkt hinter ihrer Beschriftung.
        erwartet = 'Begünstigter:' + _ohne_leerraum(wert)
    else:
        erwartet = 'Verwendungszweck:' + _ohne_leerraum(
            f'Nebenkosten 2024 {wohnung} {mieter}')
    assert erwartet in text, (
        f'„{wert}“ steht im GiroCode-Kasten nicht wörtlich: der Wert geht '
        'unmaskiert in einen reportlab-Paragraph.'
    )
    assert '&amp;' not in text


def test_qr_payload_bekommt_die_werte_unmaskiert(vermieter, monkeypatch):
    """Maskiert wird nur die Anzeige -- die Banking-App liest „&“, nicht „&amp;“."""
    monkeypatch.setenv('VERMIETER_NAME', 'Müller & Söhne GbR')
    an_payload = {}
    an_qr = []
    echter_payload = girocode_generator._build_epc_payload
    echtes_bild = girocode_generator._generate_qr_image

    def payload_abfangen(name, iban, betrag, zweck):
        an_payload.update(name=name, iban=iban, zweck=zweck)
        return echter_payload(name, iban, betrag, zweck)

    def qr_abfangen(payload, **kwargs):
        an_qr.append(payload)
        return echtes_bild(payload, **kwargs)

    monkeypatch.setattr(girocode_generator, '_build_epc_payload', payload_abfangen)
    monkeypatch.setattr(girocode_generator, '_generate_qr_image', qr_abfangen)

    elemente = girocode_generator.build_girocode_elements(
        Decimal('50.00'), 'Erika & Max Beispiel', 'EG <links>',
        '2024-01-01', '2024-12-31')

    assert elemente, 'Vorbedingung: bei Nachzahlung gibt es den Kasten.'
    assert an_payload['name'] == 'Müller & Söhne GbR'
    assert an_payload['zweck'] == 'Nebenkosten 2024 EG <links> Erika & Max Beispiel'
    (payload,) = an_qr
    zeilen = payload.split('\n')
    assert zeilen[5] == 'Müller & Söhne GbR'
    assert zeilen[6] == IBAN
    # Der EPC-Filter streicht „&“ und „;“ -- aus „&amp;“ würde dort „amp“.
    assert 'amp' not in payload
    assert zeilen[10] == girocode_generator._sanitize_epc_text(
        'Nebenkosten 2024 EG <links> Erika & Max Beispiel')


@pytest.mark.parametrize('saldo', [Decimal('-50.00'), Decimal('0.00')],
                         ids=['guthaben', 'ausgeglichen'])
def test_ohne_nachzahlung_bleibt_der_kasten_leer(vermieter, saldo):
    assert girocode_generator.build_girocode_elements(
        saldo, 'Erika <b>Beispiel', 'EG & Hof', '2024-01-01', '2024-12-31') == []
