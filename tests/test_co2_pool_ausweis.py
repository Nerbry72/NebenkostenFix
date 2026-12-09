"""CO2-Ausweis im Pool gesondert versorgter Wohnungen: nur die eigenen Kosten.

§ 5 Abs. 1 Satz 2 CO2KostAufG zaehlt fuer die Einstufung Emission und
Wohnflaeche aller vermieteten, gesondert versorgten Wohnungen zusammen. Die
Euro-Betraege im Ausweis gehoeren aber nur zu diesem Mietverhaeltnis.

Befund: Das Blatt nannte unter „CO2-Kosten der gesondert versorgten
Wohnungen“ die Summe aller Pool-Wohnungen, „davon X auf dieses
Mietverhaeltnis“ und der Vermieteranteil bezogen sich aber nur auf die
eigene Wohnung. Bei zwei Wohnungen konnte der Mieter so die CO2-Kosten der
Nachbarwohnung ausrechnen. Fuer die Einstufung braucht er nur Emission und
Wohnflaeche des Pools.

Geprueft wird: Kern-Ergebnis (das auch die Vorschau und die JSON-Antwort
tragen) und PDF-Text nennen nur die CO2-Kosten der eigenen Wohnung; die
Betraege (Vermieteranteil, Zeile, Saldo) bleiben, wie sie waren; die
einzelne Wohnung bleibt unveraendert.

Alle Daten sind erfunden.
"""

from datetime import date
from decimal import Decimal

import pytest

from nebenkostenfix.rechenkern import Mieter, Wohnung, rechne
from tests.test_co2_etagenheizung import gasrechnung, vorgang
from tests.test_pdf_heizung_co2 import _erzeuge, _geklebt, unkomprimiert  # noqa: F401

# 40 m²/1000 kg + 60 m²/900 kg = 1900 kg auf 100 m² = 19,0 kg/m²a, Stufe 3:
# 80 % Mieter, 20 % Vermieter. Die CO2-Kosten der beiden Wohnungen sind
# verschieden (70 € und 50 €), damit sich die Summe (120 €) von jeder
# einzelnen unterscheidet.
EG = Wohnung(id=1, name='EG', qm=40.0)
OG = Wohnung(id=2, name='OG', qm=60.0)


def _mieter(id, wohnung_id):
    return Mieter(id=id, name=f'Mieter {id}', einzug=date(2020, 1, 1),
                  auszug=None, wohnung_id=wohnung_id)


def _pool(ich):
    mieter_liste = [_mieter(1, 1), _mieter(2, 2)]
    return rechne(vorgang(
        [EG, OG], mieter_liste,
        [gasrechnung(1, 1, kg='1000', euro='70.00'),
         gasrechnung(2, 2, kg='900', euro='50.00')],
        ich=mieter_liste[ich]))


def test_pool_kern_ergebnis_traegt_nur_die_eigenen_co2_kosten():
    ausweis = _pool(0)['co2']

    assert ausweis['kosten'] == Decimal('70.00')
    # Die Summe des Pools steht nirgends im Ausweis -- auch nicht in der
    # Vorschau oder der JSON-Antwort, die dasselbe Ergebnis tragen.
    assert Decimal('120.00') not in _werte(ausweis)
    assert Decimal('50.00') not in _werte(ausweis)
    # Emission und Flaeche des Pools bleiben Summen (Einstufung, S. 2).
    assert ausweis['emission_kg'] == 1900.0
    assert ausweis['flaeche_qm'] == 100.0
    assert ausweis['wohnungen_anzahl'] == 2
    assert ausweis['kg_pro_qm'] == 19.0


def test_pool_betraege_bleiben_unveraendert():
    """Nur der Ausweis aendert sich, nicht das Geld: 70 € * 20 % = 14 €."""
    ergebnis = _pool(0)
    ausweis = ergebnis['co2']

    assert ausweis['stufe'] == 3
    assert ausweis['vermieter_anteil_euro'] == Decimal('14.00')
    assert ausweis['mieter_anteil_euro'] == Decimal('56.00')
    zeile = next(z for z in ergebnis['line_items'] if z['invoice_id'] == 1)
    assert zeile['tenant_cost'] == Decimal('1186.00')
    assert ergebnis['landlord_share']['total_amount'] == Decimal('14.00')
    assert ergebnis['total_amount'] == Decimal('1186.00')
    assert ergebnis['balance'] == Decimal('1186.00')


@pytest.mark.parametrize('ich, eigene, fremde, mieter_teil, vermieter_teil', [
    (0, '70,00€', '50,00€', '56,00€', '14,00€'),
    (1, '50,00€', '70,00€', '40,00€', '10,00€'),
], ids=['EG', 'OG'])
def test_pool_pdf_nennt_nur_die_co2_kosten_der_eigenen_wohnung(
        unkomprimiert, ich, eigene, fremde, mieter_teil, vermieter_teil):
    text = _geklebt(_erzeuge(_pool(ich)))

    assert (f'CO2-KostendieserWohnung:{eigene}—davon{mieter_teil}'
            f'aufdiesesMietverhältnis;derVermieteranteilbeträgt'
            f'{vermieter_teil}.') in text
    # Weder die Summe des Pools noch die Kosten der Nachbarwohnung.
    assert '120,00€' not in text
    assert fremde not in text
    assert 'CO2-KostendergesondertversorgtenWohnungen' not in text
    # Emission und Wohnflaeche des Pools stehen weiter als Summen da.
    assert ('EmissiondergesondertversorgtenWohnungen(2Wohnungen,100,0m²):'
            '1900,0kgCO2imAbrechnungszeitraum—19,0kg/m²a.') in text


def test_eine_wohnung_allein_bleibt_unveraendert(unkomprimiert):
    """50 m², 950 kg, 60 € -> 19,0 kg/m²a, Vermieter 12,00 €."""
    w = Wohnung(id=1, name='EG', qm=50.0)
    ergebnis = rechne(vorgang([w], [_mieter(1, 1)], [gasrechnung(1, 1)]))
    ausweis = ergebnis['co2']

    assert ausweis['kosten'] == Decimal('60.00')
    assert ausweis['kg_pro_qm'] == 19.0
    assert ausweis['vermieter_anteil_euro'] == Decimal('12.00')
    text = _geklebt(_erzeuge(ergebnis))
    assert ('EmissiondergesondertversorgtenWohnung(1Wohnung,50,0m²):'
            '950,0kgCO2imAbrechnungszeitraum—19,0kg/m²a.') in text
    assert ('CO2-KostendergesondertversorgtenWohnung:60,00€—davon48,00€'
            'aufdiesesMietverhältnis;derVermieteranteilbeträgt12,00€.') in text


def _werte(wert):
    """Alle Blattwerte eines verschachtelten Ergebnisses."""
    if isinstance(wert, dict):
        return [x for v in wert.values() for x in _werte(v)]
    if isinstance(wert, (list, tuple)):
        return [x for v in wert for x in _werte(v)]
    return [wert]
