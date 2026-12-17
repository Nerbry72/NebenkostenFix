"""Zahlungen: Zahlung eines gesperrten Mietverhältnisses löschen.

Ein gelöschtes Mietverhältnis mit Aufbewahrungspflicht bleibt bis
``gesperrt_bis`` gesperrt gespeichert (NK-153, D-89, R-DSGVO-02). Die
Antwort beim Löschen des Mieters sagt ausdrücklich: „Festgesetzte
Abrechnungen und Zahlungen unterliegen der Aufbewahrungspflicht (§ 147 AO,
§ 257 HGB) und bleiben bis … gesperrt gespeichert“. Neue Zahlungen weist
POST /api/payments deshalb ab, Bearbeiten des Mieters ebenso (409).

DELETE /api/payments/<id> und DELETE /api/payments/bulk fragen nicht nach
der Sperre und löschen die aufbewahrungspflichtigen Zahlungen mit 200. Damit
verschwindet genau der Datensatz, den die Sperre schützen soll; die Frist
(``aufbewahrung_bis``) hängt sogar an den Zahlungsjahren.

Erwartet: Absage (400 oder 409), die Zahlung bleibt. Alle Werte erfunden.
"""

from __future__ import annotations

from datetime import date

from nebenkostenfix.models import Payment, Tenant, db
from tests import billing_factories as f


def _gesperrter_mieter_mit_zahlungen(client):
    """Mieter mit Vorauszahlungen 2024, danach über die Route gelöscht."""
    haus = f.house('Testhaus Ahornweg')
    mieter = f.tenant(f.apt(haus, 'W1', 50), 'Mieter Erfunden',
                      date(2024, 1, 1), date(2024, 12, 31))
    f.payment(mieter, 90.00, date(2024, 1, 3))
    f.payment(mieter, 90.00, date(2024, 2, 3))
    antwort = client.delete(f'/api/tenants/{mieter.id}')
    assert antwort.status_code == 200, antwort.get_json()
    db.session.expire_all()
    mieter = db.session.get(Tenant, mieter.id)
    # Vorbedingung: die Zahlungen halten den Mieter gesperrt fest.
    assert mieter is not None and mieter.gesperrt_bis is not None
    assert 'Zahlungen' in antwort.get_json()['message']
    zahlungen = Payment.query.filter_by(tenant_id=mieter.id).order_by(Payment.id).all()
    assert len(zahlungen) == 2
    return mieter, [z.id for z in zahlungen]


def test_einzelne_zahlung_eines_gesperrten_mieters_bleibt(auth_client, app_ctx):
    mieter, ids = _gesperrter_mieter_mit_zahlungen(auth_client)

    antwort = auth_client.delete(f'/api/payments/{ids[0]}')

    db.session.expire_all()
    assert Payment.query.filter_by(tenant_id=mieter.id).count() == 2, (
        'Die aufbewahrungspflichtige Zahlung wurde gelöscht')
    assert antwort.status_code in (400, 409), antwort.get_json()


def test_sammelloeschung_verschont_zahlungen_eines_gesperrten_mieters(
        auth_client, app_ctx):
    mieter, ids = _gesperrter_mieter_mit_zahlungen(auth_client)

    antwort = auth_client.delete('/api/payments/bulk', json={'ids': ids})

    db.session.expire_all()
    assert Payment.query.filter_by(tenant_id=mieter.id).count() == 2, (
        'Die aufbewahrungspflichtigen Zahlungen wurden gelöscht')
    assert antwort.status_code in (400, 409), antwort.get_json()


def test_gegenprobe_zahlung_eines_aktiven_mieters_laesst_sich_loeschen(
        auth_client, app_ctx):
    haus = f.house('Testhaus Birkenweg')
    mieter = f.tenant(f.apt(haus, 'W2', 60), 'Mieterin Aktiv', date(2024, 1, 1))
    zahlung = f.payment(mieter, 90.00, date(2024, 1, 3))

    antwort = auth_client.delete(f'/api/payments/{zahlung.id}')

    assert antwort.status_code == 200, antwort.get_json()
    assert Payment.query.count() == 0


# --- Bau: Absage mit 409, Sperrdatum im Text, Sammellöschung ganz oder gar nicht

SPERRE = date(2034, 12, 31)


def _haus():
    """Mieter Eins (gesperrt) in W1, Mieterin Zwei (aktiv) in W2, je zwei Zahlungen."""
    haus = f.house('Testhaus Nachtweg')
    eins = f.tenant(f.apt(haus, 'W1', 50), 'Mieter Eins',
                    date(2024, 1, 1), date(2024, 12, 31))
    zwei = f.tenant(f.apt(haus, 'W2', 45), 'Mieterin Zwei', date(2024, 1, 1))
    zahlungen_eins = [
        f.payment(eins, 80.00, date(2024, 2, 1)).id,
        f.payment(eins, 500.00, date(2024, 3, 1), 'Miete').id,
    ]
    zahlungen_zwei = [
        f.payment(zwei, 90.00, date(2024, 2, 1)).id,
        f.payment(zwei, 90.00, date(2024, 3, 1)).id,
    ]
    eins.gesperrt_bis = SPERRE
    db.session.commit()
    return eins.id, zwei.id, zahlungen_eins, zahlungen_zwei


def _zahlungen(mieter_id):
    """(id, Betrag, Tag, Art) aller Zahlungen des Mieters, frisch aus der DB."""
    db.session.expire_all()
    return [(z.id, float(z.amount), z.payment_date, z.type)
            for z in Payment.query.filter_by(tenant_id=mieter_id)
            .order_by(Payment.id)]


def _pruefe_absage(antwort):
    assert antwort.status_code == 409, antwort.get_data(as_text=True)
    text = antwort.get_json()['error']
    assert 'gelöscht' in text
    assert '31.12.2034' in text
    assert 'nicht löschen' in text
    # R-DSGVO-02: der gesperrte Mieter erscheint nirgends mit Namen.
    assert 'Mieter Eins' not in text
    assert 'feld' not in antwort.get_json()
    return text


def test_einzelloeschung_gesperrt_nennt_sperrdatum_und_behaelt_beide(
        auth_client, app_ctx):
    eins, _, ids_eins, _ = _haus()
    vorher = _zahlungen(eins)

    antwort = auth_client.delete(f'/api/payments/{ids_eins[0]}')

    _pruefe_absage(antwort)
    assert _zahlungen(eins) == vorher
    assert len(vorher) == 2


def test_sammelloeschung_gesperrt_antwortet_409_und_behaelt_beide(
        auth_client, app_ctx):
    eins, _, ids_eins, _ = _haus()
    vorher = _zahlungen(eins)

    antwort = auth_client.delete('/api/payments/bulk', json={'ids': ids_eins})

    text = _pruefe_absage(antwort)
    assert 'keine Zahlung gelöscht' in text
    assert _zahlungen(eins) == vorher


def test_sammelloeschung_gemischt_loescht_keine_einzige(auth_client, app_ctx):
    eins, zwei, ids_eins, ids_zwei = _haus()
    vorher_eins, vorher_zwei = _zahlungen(eins), _zahlungen(zwei)

    # Die aktive Zahlung zuerst: auch sie bleibt, keine halbe Löschung.
    for ids in ([ids_zwei[0], ids_eins[0]], [ids_eins[1], ids_zwei[1]]):
        antwort = auth_client.delete('/api/payments/bulk', json={'ids': ids})
        _pruefe_absage(antwort)

    assert _zahlungen(eins) == vorher_eins
    assert _zahlungen(zwei) == vorher_zwei
    assert Payment.query.count() == 4


def test_sammelloeschung_mehrere_gesperrte_nennt_anzahl(auth_client, app_ctx):
    eins, zwei, ids_eins, ids_zwei = _haus()
    haus = f.house('Testhaus Morgenweg')
    drei = f.tenant(f.apt(haus, 'W3', 40), 'Mieter Drei',
                    date(2024, 1, 1), date(2024, 6, 30))
    id_drei = f.payment(drei, 70.00, date(2024, 2, 1)).id
    drei.gesperrt_bis = date(2034, 12, 31)
    db.session.commit()

    antwort = auth_client.delete(
        '/api/payments/bulk', json={'ids': ids_eins + [id_drei, ids_zwei[0]]})

    text = _pruefe_absage(antwort)
    assert '3 der ausgewählten Zahlungen' in text
    assert 'Mieter Drei' not in text
    assert Payment.query.count() == 5


def test_gesperrt_bis_bleibt_unveraendert(auth_client, app_ctx):
    eins, _, ids_eins, ids_zwei = _haus()

    assert auth_client.delete(f'/api/payments/{ids_eins[0]}').status_code == 409
    assert auth_client.delete(f'/api/payments/{ids_eins[1]}').status_code == 409
    assert auth_client.delete('/api/payments/bulk',
                              json={'ids': ids_eins}).status_code == 409
    assert auth_client.delete(
        '/api/payments/bulk', json={'ids': ids_eins + ids_zwei}).status_code == 409

    db.session.expire_all()
    assert db.session.get(Tenant, eins).gesperrt_bis == SPERRE


# --- Gegenproben -------------------------------------------------------------


def test_gegenprobe_aktive_mieterin_einzeln_und_gesammelt(auth_client, app_ctx):
    eins, zwei, ids_eins, ids_zwei = _haus()
    vorher_eins = _zahlungen(eins)

    einzeln = auth_client.delete(f'/api/payments/{ids_zwei[0]}')
    assert einzeln.status_code == 200, einzeln.get_json()
    assert einzeln.get_json() == {'message': 'Zahlung gelöscht'}
    assert [z[0] for z in _zahlungen(zwei)] == [ids_zwei[1]]

    f.payment(db.session.get(Tenant, zwei), 90.00, date(2024, 4, 1))
    rest = [z[0] for z in _zahlungen(zwei)]
    gesammelt = auth_client.delete('/api/payments/bulk', json={'ids': rest})
    assert gesammelt.status_code == 200, gesammelt.get_json()
    assert gesammelt.get_json() == {'message': '2 Zahlungen gelöscht'}
    assert _zahlungen(zwei) == []

    assert _zahlungen(eins) == vorher_eins


def test_gegenprobe_unbekannte_id_bleibt_404(auth_client, app_ctx):
    _, _, ids_eins, ids_zwei = _haus()
    unbekannt = max(ids_eins + ids_zwei) + 1

    assert auth_client.delete(f'/api/payments/{unbekannt}').status_code == 404
    assert Payment.query.count() == 4


def test_gegenprobe_leere_oder_fehlende_auswahl_wie_bisher(auth_client, app_ctx):
    """Vorher festgehalten: 400 mit Feld ``ids``, gelöscht wird nichts."""
    _haus()
    erwartet = {
        'leer': ({'ids': []}, 'Das Feld "Auswahl" (ids) darf nicht leer sein.'),
        'fehlt': ({}, 'Das Feld "Auswahl" (ids) fehlt.'),
        'null': ({'ids': None}, 'Das Feld "Auswahl" (ids) fehlt.'),
    }
    for rumpf, fehler in erwartet.values():
        antwort = auth_client.delete('/api/payments/bulk', json=rumpf)
        assert antwort.status_code == 400
        assert antwort.get_json() == {'error': fehler, 'feld': 'ids'}
    assert Payment.query.count() == 4


def test_gegenprobe_fristloeschung_entfernt_gesperrten_samt_zahlungen(
        auth_client, app_ctx):
    from nebenkostenfix import mieter_daten

    eins, zwei, _, ids_zwei = _haus()
    assert mieter_daten.abgelaufene_loeschen(date(2034, 12, 31)) == 0
    assert len(_zahlungen(eins)) == 2

    assert mieter_daten.abgelaufene_loeschen(date(2035, 1, 1)) == 1

    db.session.expire_all()
    assert db.session.get(Tenant, eins) is None
    assert Payment.query.filter_by(tenant_id=eins).count() == 0
    assert [z[0] for z in _zahlungen(zwei)] == ids_zwei
