"""Tabellenimport: Kostenarten nur beim richtigen Namen.

Kostenarten wurden ohne Satzzeichen und nur mit a-z und Ziffern verglichen.
Eigene Kostenarten „Kosten 1-3“ und „Kosten 13“ fielen damit zusammen, Namen
ganz in anderer Schrift hatten alle denselben leeren Schlüssel: Eine Rechnung
landete ohne Hinweis bei der falschen Kostenart.

Was gilt (wie bei Haus und Wohnung, ``test_import_namen_genau``):
  1. Der genaue Name geht vor, dann die andere Schreibweise desselben Namens.
  2. Danach die üblichen Namen („Müllabfuhr“) und der Namensteil
     („Haftpflichtversicherung“), beides mit Hinweis. Auch ein Namensteil
     trifft nur bei denselben Zahlengruppen.
  3. Passen mehrere, wird die Zeile abgelehnt und nennt die Namen.

Nur fiktive Daten.
"""
import pytest

from tests.test_import_namen_genau import RECHNUNG, _haus, _uebernehmen


def _kostenarten(*namen):
    from nebenkostenfix.models import CostCategory, db
    db.session.add_all([CostCategory(name=n, allocation_method='qm', betrkv_nr=17) for n in namen])
    db.session.commit()


def _rechnung(kostenart, nummer='R-A'):
    return f'Musterhaus;{kostenart};100,00;01.01.2025;31.12.2025;{nummer};'


def _rechnungen_je_kostenart():
    from nebenkostenfix.models import CostInvoice
    return {r.invoice_number: r.category.name for r in CostInvoice.query.all()}


def _importieren(client, *kostenarten):
    _haus('Musterhaus')
    return _uebernehmen(client, 'rechnungen', RECHNUNG,
                        *[_rechnung(k, f'R-{i}') for i, k in enumerate(kostenarten, 1)])


# --- Der genaue Name geht vor ----------------------------------------------------

@pytest.mark.parametrize('namen', [
    ('Kosten 1-3', 'Kosten 13'), ('Kosten 13', 'Kosten 1-3'), ('Kosten 1-3', 'Kosten 1.3'),
    ('Уборка', 'Охрана'),
])
def test_rechnungen_gehen_an_die_genannte_kostenart(auth_client, namen):
    _kostenarten(*namen)
    status, bericht = _importieren(auth_client, *namen)
    assert status == 200, bericht
    assert _rechnungen_je_kostenart() == {'R-1': namen[0], 'R-2': namen[1]}
    assert bericht['hinweise'] == []


# --- Eine andere Zahl oder Schrift ist ein anderer Name --------------------------

@pytest.mark.parametrize('vorhanden, genannt', [
    ('Kosten 1-3', 'Kosten 13'), ('Kosten 13', 'Kosten 1-3'), ('Kosten 1', 'Kosten -1'),
    ('Wartung 12', 'Wartung 1'), ('Уборка', 'Охрана'), ('Уборка', '???'),
    ('Уборка', 'Müll Охрана'),
])
def test_andere_kostenart_wird_nicht_genommen(auth_client, vorhanden, genannt):
    _kostenarten(vorhanden)
    status, bericht = _importieren(auth_client, genannt)
    assert _rechnungen_je_kostenart() == {}
    assert status == 400
    assert [f['zeile'] for f in bericht['fehler']] == [2]
    assert bericht['fehler'][0]['meldung'].startswith(f'Kostenart: „{genannt}“ gibt es nicht.')


# --- Mehrere passen: ablehnen und die Namen nennen -------------------------------

@pytest.mark.parametrize('namen, genannt', [
    (('Kosten 1-3', 'Kosten 1.3'), 'kosten 1/3'),
    (('Pflege-Dienst', 'Pflege Dienst'), 'pflegedienst'),
    (('Wartung 1-3', 'Wartung 13'), 'Wartung'),
])
def test_mehrdeutige_kostenart_wird_abgelehnt(auth_client, namen, genannt):
    _kostenarten(*namen)
    status, bericht = _importieren(auth_client, genannt)
    assert _rechnungen_je_kostenart() == {}
    assert status == 400
    meldung = bericht['fehler'][0]['meldung']
    assert meldung.startswith(f'Kostenart: „{genannt}“ passt auf mehrere Namen: '), meldung
    assert f'„{namen[0]}“, „{namen[1]}“' in meldung, meldung


# --- Gegenproben: die gewollte Toleranz bleibt -----------------------------------

@pytest.mark.parametrize('genannt, erwartet', [
    ('grundsteuer', 'Grundsteuer'), (' Grund-Steuer ', 'Grundsteuer'),
    ('ENTWAESSERUNG', 'Entwässerung'), ('Waeschepflege', 'Wäschepflege'),
    ('Sach und Haftpflichtversicherung', 'Sach- und Haftpflichtversicherung'),
    ('Antenne Breitband oder Glasfaser', 'Antenne, Breitband oder Glasfaser'),
    ('Heizung und Warmwasser / verbundene Anlage', 'Heizung und Warmwasser (verbundene Anlage)'),
    ('Strassenreinigung und Muellbeseitigung', 'Straßenreinigung und Müllbeseitigung'),
])
def test_schreibvariante_gilt_ohne_hinweis(auth_client, genannt, erwartet):
    status, bericht = _importieren(auth_client, genannt)
    assert status == 200, bericht
    assert _rechnungen_je_kostenart() == {'R-1': erwartet}
    assert bericht['hinweise'] == []


@pytest.mark.parametrize('genannt, erwartet', [
    ('Müllabfuhr', 'Straßenreinigung und Müllbeseitigung'),
    ('MUELL-ABFUHR', 'Straßenreinigung und Müllbeseitigung'),
    ('Hausstrom', 'Allgemeinstrom'), ('Fahrstuhl', 'Aufzug'),
    ('Haftpflichtversicherung', 'Sach- und Haftpflichtversicherung'),
    ('Antenne/Breitband', 'Antenne, Breitband oder Glasfaser'),
    ('Heizung und Warmwasser', 'Heizung und Warmwasser (verbundene Anlage)'),
])
def test_ueblicher_name_und_namensteil_gelten_mit_hinweis(auth_client, genannt, erwartet):
    status, bericht = _importieren(auth_client, genannt)
    assert status == 200, bericht
    assert _rechnungen_je_kostenart() == {'R-1': erwartet}
    assert [h['meldung'] for h in bericht['hinweise']] == [
        f'Kostenart „{genannt}“ als „{erwartet}“ übernommen.']


@pytest.mark.parametrize('vorhanden, genannt', [
    ('Kosten 1-3', 'KOSTEN 1 – 3'), ('Wartung 1/2', 'wartung 1-2'), ('Уборка', 'УБОРКА'),
])
def test_schreibvariante_eigener_kostenart_gilt(auth_client, vorhanden, genannt):
    _kostenarten(vorhanden)
    status, bericht = _importieren(auth_client, genannt)
    assert status == 200, bericht
    assert _rechnungen_je_kostenart() == {'R-1': vorhanden}


def test_namensteil_mit_zahl_gilt_mit_hinweis(auth_client):
    _kostenarten('Wartung 1-3 Rauchmelder')
    status, bericht = _importieren(auth_client, 'Wartung 1-3')
    assert status == 200, bericht
    assert _rechnungen_je_kostenart() == {'R-1': 'Wartung 1-3 Rauchmelder'}
    assert len(bericht['hinweise']) == 1
