"""Der Kopf des Zählerkastens maskiert Kostenart, Zählernummer und Wohnung.

Im detaillierten Verbrauchsnachweis steht über jedem Kasten eine Zeile
„KOSTENART — Zähler NUMMER (WOHNUNG)“. Sie ging roh in einen reportlab-
``Paragraph``, der Mini-HTML liest. Ein ``<`` in einem der drei Werte wurde
als Markup gelesen: unbekannte Tags verschwanden samt Inhalt („EG <links>
& Hof“ wurde zu „EG & Hof“), bekannte wurden ausgeführt („<b>fett</b>“ stand
fett da) und ein offenes bekanntes Tag brach den Bau des PDF mit einem
``ValueError`` ab. Ein ``&`` wie in „Wasser & Abwasser“ übersteht reportlab
zwar, die Kostenart wird aber erst in Großbuchstaben gesetzt und dann
maskiert -- sonst stünde ``&AMP;`` im Markup.

Gegenproben: der Kasten ohne eigenen Zähler, mit Teilzählern und mit
Zählerwechsel sieht aus wie vorher. Alle Werte sind erfunden.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from nebenkostenfix import pdf_generator
from nebenkostenfix.pdf_generator import PDFGenerator
from nebenkostenfix.rechenkern import (
    Stand,
    Zaehler,
    verbrauch_in,
    verbrauch_zusammen,
    verkette,
)
from tests.test_pdf_rechenweg import _geklebt, _summe, unkomprimiert  # noqa: F401

BEGINN = date(2025, 1, 1)
GRENZE = date(2026, 1, 1)  # halboffen: der letzte Tag ist der 31.12.2025

#: Der Gedankenstrich im Kopf kommt in WinAnsi als 0x97 aus dem Strom.
STRICH = '\x97'


def _zaehler(id_, nummer, *staende, ersetzt=None) -> Zaehler:
    return Zaehler(id=id_, nummer=nummer, kategorie_id=2, kategorie_name='Wasser',
                   ist_hauptzaehler=False, immobilie_id=1, wohnung_id=1,
                   staende=tuple(Stand(d, w) for d, w in staende),
                   ersetzt_id=ersetzt)


def _jahreszaehler(nummer: str) -> dict:
    """01.01.2025: 10 m³, 31.12.2025: 70 m³ -- Verbrauch 60 m³."""
    return verbrauch_in(_zaehler(1, nummer, (BEGINN, 10.0), (GRENZE, 70.0)),
                        BEGINN, GRENZE)


def _posten(kategorie: str, tm: dict | None) -> dict:
    return {
        'category': kategorie,
        'period': '01.01.2025 - 31.12.2025',
        'description': 'Eigenverbrauch',
        'tenant_cost': Decimal('120.00'),
        'billing_type': 'verbrauch',
        'sub_items': [{'type': 'eigen', 'description': 'Eigenverbrauch (60 m³)',
                       'cost': Decimal('120.00')}],
        'meter_details': {
            'unit': 'm³',
            'tenant_meter': tm,
            'main_meter': None,
            'tenant_consumption': 60.0,
        },
    }


def _blatt(posten: dict, wohnung: str = 'Wohnung 1') -> str:
    """Das detaillierte PDF als geklebter Text (ohne Leerraum)."""
    erzeuger = PDFGenerator(
        property_name='Haus am Anger',
        apartment_name=wohnung,
        tenant_name='Erika Beispiel',
        start_date='2025-01-01',
        end_date='2025-12-31',
        detailliert=True,
    )
    return _geklebt(erzeuger.generate([posten], _summe([posten]), Decimal('0.00')))


@pytest.fixture
def markup(monkeypatch) -> list[str]:
    """Der Mini-HTML-Text jedes ``Paragraph``, den der Generator baut.

    Im gerenderten Text sieht man nicht, in welcher Reihenfolge maskiert
    wurde: reportlab löst ``&AMP;`` wie ``&amp;`` auf. Festgehalten wird
    darum auch das Markup, das in den Paragraph hineingeht.
    """
    gesehen: list[str] = []
    echt = pdf_generator.Paragraph

    def mitschreiben(text, *args, **kwargs):
        gesehen.append(text)
        return echt(text, *args, **kwargs)

    monkeypatch.setattr(pdf_generator, 'Paragraph', mitschreiben)
    return gesehen


def _ohne_leerraum(text: str) -> str:
    return ''.join(text.split())


def _kopf(kategorie: str, zaehlerteil: str, wohnung: str) -> str:
    """Die Kopfzeile so, wie sie im geklebten Text stehen muss."""
    return _ohne_leerraum(f'{kategorie.upper()}{STRICH}{zaehlerteil}({wohnung})')


# --- Der Issuefall -----------------------------------------------------------


def test_wasser_und_abwasser_steht_in_grossbuchstaben_ohne_amp(unkomprimiert, markup):
    text = _blatt(_posten('Wasser & Abwasser', _jahreszaehler('WZ-0815')))

    # Erst Großbuchstaben, dann maskiert: „&amp;“, nicht „&AMP;“ und nicht roh.
    assert 'WASSER &amp; ABWASSER — Zähler WZ-0815 (Wohnung 1)' in markup
    assert 'GESAMT WASSER &amp; ABWASSER:' in markup
    assert not [m for m in markup if '&AMP;' in m]

    assert _kopf('Wasser & Abwasser', 'Zähler WZ-0815', 'Wohnung 1') in text
    assert 'GESAMTWASSER&ABWASSER:120,00€' in text
    assert '&AMP;' not in text
    assert '&amp;' not in text
    # Der Rest des Kastens steht unverändert darunter.
    assert 'ZählerstandBeginn01.01.2025(abgelesen):10,000m³' in text
    assert 'ZählerstandEnde31.12.2025(abgelesen):70,000m³' in text
    assert 'Eigenverbrauch(Ende-Beginn):60,000m³' in text


# --- Spitze Klammern und Ampersand in jedem der drei Werte -------------------


@pytest.mark.parametrize(('kategorie', 'nummer', 'wohnung'), [
    ('Kaltwasser', 'WZ<01>&B', 'Wohnung 1'),
    ('Kaltwasser', 'WZ-0815', 'EG <links> & Hof'),
    ('Kalt<wasser>', 'WZ-0815', 'Wohnung 1'),
    # Ein offenes bekanntes Tag hat den Bau mit ValueError abgebrochen.
    ('Kaltwasser', 'WZ <b>7', 'Wohnung 1'),
], ids=['zaehlernummer', 'wohnung', 'kostenart', 'offenes-tag'])
def test_sonderzeichen_stehen_woertlich_im_kopf(unkomprimiert, kategorie, nummer, wohnung):
    text = _blatt(_posten(kategorie, _jahreszaehler(nummer)), wohnung=wohnung)

    assert _kopf(kategorie, f'Zähler {nummer}', wohnung) in text
    assert _ohne_leerraum(f'GESAMT {kategorie.upper()}:120,00€') in text


def test_markup_in_der_zaehlernummer_wird_nicht_ausgefuehrt(unkomprimiert):
    """Vorher stand „Zähler fett“ (in Fettschrift) im Kopf."""
    text = _blatt(_posten('Kaltwasser', _jahreszaehler('<b>fett</b>')))

    assert _kopf('Kaltwasser', 'Zähler <b>fett</b>', 'Wohnung 1') in text
    assert f'KALTWASSER{STRICH}Zählerfett(' not in text


# --- Gegenproben: was vorher richtig war, bleibt so --------------------------


def test_ohne_eigenen_zaehler_bleibt_der_text(unkomprimiert):
    text = _blatt(_posten('Wasser & Abwasser', None), wohnung='EG <links> & Hof')

    assert _kopf('Wasser & Abwasser', 'Ohne eigenen Zähler', 'EG <links> & Hof') in text
    assert 'GESAMTWASSER&ABWASSER:120,00€' in text


def test_teilzaehler_bleiben_wie_bisher(unkomprimiert):
    """Zwei Wohnungszähler: der Kopf nennt beide, jede Zeile ihren Zähler."""
    tm = verbrauch_zusammen([
        _zaehler(11, 'WZ-A&1', (BEGINN, 10.0), (GRENZE, 50.0)),
        _zaehler(12, 'WZ-B', (BEGINN, 0.0), (GRENZE, 20.0)),
    ], BEGINN, GRENZE)
    text = _blatt(_posten('Kaltwasser', tm), wohnung='EG <links> & Hof')

    assert _kopf('Kaltwasser', 'Zähler WZ-A&1 + WZ-B', 'EG <links> & Hof') in text
    assert 'ZählerWZ-A&1,StandBeginn01.01.2025(abgelesen):10,000m³' in text
    assert 'ZählerWZ-A&1,StandEnde31.12.2025(abgelesen):50,000m³' in text
    assert 'VerbrauchZählerWZ-A&1:40,000m³' in text
    assert 'ZählerWZ-B,StandBeginn01.01.2025(abgelesen):0,000m³' in text
    assert 'VerbrauchZählerWZ-B:20,000m³' in text
    assert 'Eigenverbrauch(alleWohnungszählerzusammen):60,000m³' in text


def test_zaehlerwechsel_bleibt_wie_bisher(unkomprimiert):
    """Alt 10 → 40 bis 01.07., neu 0 → 30 bis Jahresende: zusammen 60 m³."""
    wechsel = date(2025, 7, 1)
    alt = _zaehler(1, 'Z-1<alt>', (BEGINN, 10.0), (wechsel, 40.0))
    neu = _zaehler(2, 'Z&2', (wechsel, 0.0), (GRENZE, 30.0), ersetzt=1)
    [kette] = verkette((alt, neu))
    text = _blatt(_posten('Kaltwasser', verbrauch_in(kette, BEGINN, GRENZE)))

    assert _kopf('Kaltwasser', 'Zähler Z-1<alt> / Z&2', 'Wohnung 1') in text
    assert 'ZählerstandBeginn01.01.2025(abgelesen):10,000m³' in text
    assert 'Zählerwechsel01.07.2025:EndstandZ-1<alt>40,000,AnfangsstandZ&20,000m³' in text
    assert 'ZählerstandEnde31.12.2025(abgelesen):30,000m³' in text
    assert 'Eigenverbrauch(beideZähler):60,000m³' in text
