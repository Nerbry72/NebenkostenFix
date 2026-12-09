"""Das Feld „fernablesbar“ am Zähler: Formularweg, Datenbank, Laden.

Ein Wärme- oder Warmwasserzähler oder Heizkostenverteiler ist fernablesbar
(„ja“), nicht („nein“) oder es ist unbekannt („unbekannt“, Vorgabe). Die API
nimmt den Wert beim Anlegen und Bearbeiten, die Liste gibt ihn zurück, die
Datenbank hält nur diese drei Werte fest, und der Rechenkern bekommt ihn
mit. Zusammen ergibt das die Warnung zur 3-%-Kürzung nach § 12 Abs. 1
Satz 2 HeizkostenV in einer Abrechnung aus der Datenbank.

Alle Daten sind erfunden.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import text

from nebenkostenfix.abrechnungsdaten import lade_vorgang
from nebenkostenfix.models import Heizungsanlage, Meter, db
from nebenkostenfix.rechenkern import rechne
from tests import billing_factories as f


@pytest.fixture
def haus(app_ctx):
    h = f.house('Musterweg 3')
    wohnung = f.apt(h, 'EG', 60)
    anlage = Heizungsanlage(property_id=h.id, name='Zentralheizung')
    db.session.add(anlage)
    db.session.commit()
    return h, wohnung, anlage


def _neu(client, haus, **mehr):
    h, wohnung, anlage = haus
    daten = {'category_id': f.category('Heizung').id, 'property_id': h.id,
             'apartment_id': wohnung.id, 'meter_number': 'HKV-7',
             'heizungsanlage_id': anlage.id, **mehr}
    return client.post('/api/meters', json=daten)


def _liste(client):
    return {m['id']: m for m in client.get('/api/meters').get_json()}


def test_ohne_angabe_ist_es_unbekannt(auth_client, haus):
    antwort = _neu(auth_client, haus)
    assert antwort.status_code == 201
    assert _liste(auth_client)[antwort.get_json()['id']]['fernablesbar'] == 'unbekannt'


def test_anlegen_und_bearbeiten_nehmen_den_wert(auth_client, haus):
    antwort = _neu(auth_client, haus, fernablesbar='ja')
    zid = antwort.get_json()['id']
    assert _liste(auth_client)[zid]['fernablesbar'] == 'ja'

    assert auth_client.put(f'/api/meters/{zid}',
                           json={'fernablesbar': 'nein'}).status_code == 200
    assert _liste(auth_client)[zid]['fernablesbar'] == 'nein'
    # Ein PUT ohne das Feld laesst es stehen.
    assert auth_client.put(f'/api/meters/{zid}', json={'ort': 'Bad'}).status_code == 200
    assert _liste(auth_client)[zid]['fernablesbar'] == 'nein'


def test_unbekannter_wert_ist_ein_400(auth_client, haus):
    antwort = _neu(auth_client, haus, fernablesbar='vielleicht')
    assert antwort.status_code == 400
    assert antwort.get_json()['feld'] == 'fernablesbar'
    assert Meter.query.count() == 0


def test_der_neue_zaehler_beim_wechsel_beginnt_unbekannt(auth_client, haus):
    alt = _neu(auth_client, haus, fernablesbar='nein').get_json()['id']
    antwort = auth_client.post(f'/api/meters/{alt}/wechsel', data={
        'datum': '2026-07-01', 'endstand': '40', 'meter_number': 'HKV-8',
        'anfangsstand': '0'})
    assert antwort.status_code == 201
    assert _liste(auth_client)[antwort.get_json()['id']]['fernablesbar'] == 'unbekannt'
    mit = auth_client.post(f'/api/meters/{antwort.get_json()["id"]}/wechsel', data={
        'datum': '2026-09-01', 'endstand': '5', 'meter_number': 'HKV-9',
        'anfangsstand': '0', 'fernablesbar': 'ja'})
    assert mit.status_code == 201
    assert _liste(auth_client)[mit.get_json()['id']]['fernablesbar'] == 'ja'


def test_die_datenbank_nimmt_nur_die_drei_werte(haus):
    h, wohnung, _ = haus
    m = f.meter(h, f.category('Heizung'), 'HKV-1', is_main=False, apartment=wohnung)
    assert m.fernablesbar == 'unbekannt'
    with pytest.raises(Exception):
        db.session.execute(text(
            "UPDATE meters SET fernablesbar = 'vielleicht' WHERE id = :i"), {'i': m.id})
        db.session.commit()
    db.session.rollback()


def test_abrechnung_aus_der_datenbank_warnt(haus):
    """Abnahme über den Ladeweg: Verteiler ohne Angabe, Zeitraum 2027."""
    h, wohnung, anlage = haus
    mieter = f.tenant(wohnung, 'Mieter Probe', move_in=date(2020, 1, 1))
    m = f.meter(h, f.category('Heizung'), 'HKV-1', is_main=False, apartment=wohnung)
    m.heizungsanlage_id = anlage.id
    db.session.commit()

    vorgang = lade_vorgang(mieter.id, date(2027, 1, 1), date(2027, 12, 31))
    assert [z.fernablesbar for z in vorgang.zaehler] == ['unbekannt']
    warnungen = rechne(vorgang)['warnings']
    treffer = [w for w in warnungen if w.startswith('W-HKV-KUERZUNG-3 ')]
    assert len(treffer) == 1
    assert '§ 12 Abs. 1 Satz 2 HeizkostenV' in treffer[0]
    assert 'HKV-1 in EG (unbekannt)' in treffer[0]

    m.fernablesbar = 'ja'
    db.session.commit()
    warnungen = rechne(lade_vorgang(mieter.id, date(2027, 1, 1), date(2027, 12, 31)))['warnings']
    assert not [w for w in warnungen if w.startswith('W-HKV-KUERZUNG-3 ')]
