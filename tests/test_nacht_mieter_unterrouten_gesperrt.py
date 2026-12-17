"""Mieter und Verträge: Unterrouten eines gesperrten Mietverhältnisses.

Ein gelöschtes Mietverhältnis mit Aufbewahrungspflicht bleibt bis
``gesperrt_bis`` gesperrt gespeichert (NK-153, D-89). Vier schreibende
Unterrouten des Mieters luden ihn nur per get_or_404 und fragten die Sperre
nicht ab: Haushaltsgrößen, Vorauszahlungs-Soll, Kaltmiete und Kostenprofile.
Ein gelöschter Mieter nahm so neue Daten an, die keine Liste mehr zeigt
(R-DSGVO-02). Die Profilroute löschte dabei sogar die aufbewahrten Profile
und legte neue an. PUT /api/tenants und add_payment sperren das
schon.

Erwartet: 409 mit deutschem Text, der das Sperrdatum nennt, auch für die
Berichtigung eines vorhandenen Stichtags und für eine ungültige Eingabe.
Kein neuer Eintrag, die vorhandenen bleiben unverändert, ``gesperrt_bis``
bleibt. Alle Daten erfunden.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from nebenkostenfix.models import (
    Haushaltsgroesse,
    KaltmieteSoll,
    Tenant,
    TenantCostProfile,
    VorauszahlungSoll,
    db,
)
from tests import billing_factories as f

SPERRE = date(2034, 12, 31)

#: Je Route: der Satz, den die Absage nach dem Sperrdatum nennt.
FOLGE = {
    'haushaltsgroessen': 'Haushaltsgrößen lassen sich dafür nicht mehr erfassen.',
    'vorauszahlung_soll': ('Ein Vorauszahlungs-Soll lässt sich dafür nicht '
                           'mehr erfassen.'),
    'kaltmiete_soll': 'Eine Kaltmiete lässt sich dafür nicht mehr erfassen.',
    'profiles': 'Kostenprofile lassen sich dafür nicht mehr ändern.',
}
ROUTEN = list(FOLGE)


def _haus():
    """Mieter Eins (wird gesperrt) in W1 mit je einem Eintrag, Mieterin Zwei in W2."""
    haus = f.house('Testhaus Nachtweg')
    w1 = f.apt(haus, 'W1', 50)
    w2 = f.apt(haus, 'W2', 45)
    grundsteuer = f.category('Grundsteuer')
    hauswart = f.category('Hauswart')
    eins = f.tenant(w1, 'Mieter Eins', date(2024, 1, 1), date(2024, 12, 31))
    zwei = f.tenant(w2, 'Mieterin Zwei', date(2024, 1, 1))

    f.haushalt(eins, date(2024, 1, 1), 2)
    db.session.add(VorauszahlungSoll(tenant_id=eins.id, gueltig_ab=date(2024, 1, 1),
                                     betrag=Decimal('80.00')))
    db.session.add(KaltmieteSoll(tenant_id=eins.id, gueltig_ab=date(2024, 1, 1),
                                 betrag=Decimal('500.00'), indexmiete=False))
    db.session.commit()
    f.profile(eins, grundsteuer, 'qm')
    return {'eins': eins, 'zwei': zwei,
            'grundsteuer': grundsteuer, 'hauswart': hauswart}


def _sperren(mieter):
    mieter.gesperrt_bis = SPERRE
    db.session.commit()


def _url(mieter_id, route):
    return f'/api/tenants/{mieter_id}/{route}'


def _neuer_stichtag(route, d):
    """Ein Eintrag, den es noch nicht gibt (01.07.2024 bzw. neue Kostenart)."""
    if route == 'haushaltsgroessen':
        return {'data': {'gueltig_ab': '2024-07-01', 'personenanzahl': '3'}}
    if route == 'vorauszahlung_soll':
        return {'data': {'gueltig_ab': '2024-07-01', 'betrag': '90.00'}}
    if route == 'kaltmiete_soll':
        return {'data': {'gueltig_ab': '2024-07-01', 'betrag': '550.00'}}
    return {'json': {str(d['grundsteuer'].id): 'direkt',
                     str(d['hauswart'].id): 'qm'}}


def _berichtigung(route, d):
    """Der vorhandene Stichtag 01.01.2024 bzw. dieselbe Kostenart, neuer Wert."""
    if route == 'haushaltsgroessen':
        return {'data': {'gueltig_ab': '2024-01-01', 'personenanzahl': '3'}}
    if route == 'vorauszahlung_soll':
        return {'data': {'gueltig_ab': '2024-01-01', 'betrag': '90.00'}}
    if route == 'kaltmiete_soll':
        return {'data': {'gueltig_ab': '2024-01-01', 'betrag': '550.00',
                         'indexmiete': 'true'}}
    return {'json': {str(d['grundsteuer'].id): 'direkt'}}


def _stand(mieter_id):
    """Alle Einträge des Mieters in den vier Tabellen, frisch aus der DB."""
    db.session.expire_all()
    return {
        'haushaltsgroessen': sorted(
            (h.id, h.gueltig_ab, h.personenanzahl)
            for h in Haushaltsgroesse.query.filter_by(tenant_id=mieter_id)),
        'vorauszahlung_soll': sorted(
            (s.id, s.gueltig_ab, s.betrag)
            for s in VorauszahlungSoll.query.filter_by(tenant_id=mieter_id)),
        'kaltmiete_soll': sorted(
            (s.id, s.gueltig_ab, s.betrag, s.indexmiete)
            for s in KaltmieteSoll.query.filter_by(tenant_id=mieter_id)),
        'profiles': sorted(
            (p.id, p.category_id, p.billing_type, p.percentage,
             p.heizkostenv_bestaetigt)
            for p in TenantCostProfile.query.filter_by(tenant_id=mieter_id)),
    }


def _alter_stand_ohne_ids(stand, d):
    """Die vier Einträge von vor der Sperre, ohne Nummern verglichen."""
    assert [z[1:] for z in stand['haushaltsgroessen']] == [(date(2024, 1, 1), 2)]
    assert [z[1:] for z in stand['vorauszahlung_soll']] == [
        (date(2024, 1, 1), Decimal('80.00'))]
    assert [z[1:] for z in stand['kaltmiete_soll']] == [
        (date(2024, 1, 1), Decimal('500.00'), False)]
    assert [z[1:3] for z in stand['profiles']] == [(d['grundsteuer'].id, 'qm')]


def _pruefe_absage(antwort, route):
    assert antwort.status_code == 409, antwort.get_data(as_text=True)
    text = antwort.get_json()['error']
    assert 'gelöscht' in text
    assert '31.12.2034' in text
    assert FOLGE[route] in text


# --- Absagen -----------------------------------------------------------------


@pytest.mark.parametrize('route', ROUTEN)
def test_neuer_eintrag_fuer_gesperrten_mieter_wird_abgewiesen(
        auth_client, app_ctx, route):
    d = _haus()
    _sperren(d['eins'])
    vorher = _stand(d['eins'].id)

    antwort = auth_client.post(_url(d['eins'].id, route),
                               **_neuer_stichtag(route, d))

    _pruefe_absage(antwort, route)
    nachher = _stand(d['eins'].id)
    assert nachher == vorher
    _alter_stand_ohne_ids(nachher, d)


@pytest.mark.parametrize('route', ROUTEN)
def test_berichtigung_fuer_gesperrten_mieter_laesst_alte_werte_stehen(
        auth_client, app_ctx, route):
    """Auch der 200-Pfad (derselbe Stichtag, dieselbe Kostenart) ist zu."""
    d = _haus()
    _sperren(d['eins'])
    vorher = _stand(d['eins'].id)

    antwort = auth_client.post(_url(d['eins'].id, route),
                               **_berichtigung(route, d))

    _pruefe_absage(antwort, route)
    nachher = _stand(d['eins'].id)
    assert nachher == vorher
    _alter_stand_ohne_ids(nachher, d)


def test_leeres_profilobjekt_loescht_aufbewahrte_profile_nicht(
        auth_client, app_ctx):
    """``{}`` ist für einen aktiven Mieter gültig und räumt alle Profile ab."""
    d = _haus()
    _sperren(d['eins'])
    vorher = _stand(d['eins'].id)

    antwort = auth_client.post(_url(d['eins'].id, 'profiles'), json={})

    _pruefe_absage(antwort, 'profiles')
    assert _stand(d['eins'].id) == vorher


@pytest.mark.parametrize('route', ROUTEN)
def test_sperre_kommt_vor_der_eingabepruefung(auth_client, app_ctx, route):
    """Ein leerer Rumpf nennt die Sperre, nicht das fehlende Feld."""
    d = _haus()
    _sperren(d['eins'])
    vorher = _stand(d['eins'].id)

    antwort = auth_client.post(_url(d['eins'].id, route))

    _pruefe_absage(antwort, route)
    assert 'feld' not in antwort.get_json()
    assert _stand(d['eins'].id) == vorher


@pytest.mark.parametrize('route', ['haushaltsgroessen', 'vorauszahlung_soll',
                                   'kaltmiete_soll'])
def test_stichtag_vor_dem_einzug_nennt_ebenfalls_die_sperre(
        auth_client, app_ctx, route):
    d = _haus()
    _sperren(d['eins'])

    antwort = auth_client.post(_url(d['eins'].id, route), data={
        'gueltig_ab': '2023-12-31', 'personenanzahl': '3', 'betrag': '90.00'})

    _pruefe_absage(antwort, route)


def test_gesperrt_bis_bleibt_unveraendert(auth_client, app_ctx):
    d = _haus()
    _sperren(d['eins'])

    for route in ROUTEN:
        for daten in (_neuer_stichtag(route, d), _berichtigung(route, d), {}):
            assert auth_client.post(_url(d['eins'].id, route),
                                    **daten).status_code == 409

    db.session.expire_all()
    assert db.session.get(Tenant, d['eins'].id).gesperrt_bis == SPERRE


# --- Gegenproben -------------------------------------------------------------


@pytest.mark.parametrize('route', ROUTEN)
def test_gegenprobe_nicht_gesperrte_mieterin_speichert(
        auth_client, app_ctx, route):
    d = _haus()
    _sperren(d['eins'])
    zwei = d['zwei'].id

    antwort = auth_client.post(_url(zwei, route), **_neuer_stichtag(route, d))

    erwartet = 200 if route == 'profiles' else 201
    assert antwort.status_code == erwartet, antwort.get_data(as_text=True)
    stand = _stand(zwei)
    gespeichert = {
        'haushaltsgroessen': [z[1:] for z in stand['haushaltsgroessen']],
        'vorauszahlung_soll': [z[1:] for z in stand['vorauszahlung_soll']],
        'kaltmiete_soll': [z[1:3] for z in stand['kaltmiete_soll']],
        'profiles': [z[1:3] for z in stand['profiles']],
    }[route]
    assert gespeichert == {
        'haushaltsgroessen': [(date(2024, 7, 1), 3)],
        'vorauszahlung_soll': [(date(2024, 7, 1), Decimal('90.00'))],
        'kaltmiete_soll': [(date(2024, 7, 1), Decimal('550.00'))],
        'profiles': sorted([(d['grundsteuer'].id, 'direkt'),
                            (d['hauswart'].id, 'qm')]),
    }[route]


@pytest.mark.parametrize('route', ROUTEN)
def test_gegenprobe_berichtigung_ohne_sperre_bleibt_200(
        auth_client, app_ctx, route):
    """Erst die Sperre weist ab: derselbe Mieter ohne gesperrt_bis berichtigt."""
    d = _haus()

    antwort = auth_client.post(_url(d['eins'].id, route),
                               **_berichtigung(route, d))

    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    stand = _stand(d['eins'].id)
    assert {
        'haushaltsgroessen': [z[1:] for z in stand['haushaltsgroessen']],
        'vorauszahlung_soll': [z[1:] for z in stand['vorauszahlung_soll']],
        'kaltmiete_soll': [z[1:] for z in stand['kaltmiete_soll']],
        'profiles': [z[1:3] for z in stand['profiles']],
    }[route] == {
        'haushaltsgroessen': [(date(2024, 1, 1), 3)],
        'vorauszahlung_soll': [(date(2024, 1, 1), Decimal('90.00'))],
        'kaltmiete_soll': [(date(2024, 1, 1), Decimal('550.00'), True)],
        'profiles': [(d['grundsteuer'].id, 'direkt')],
    }[route]


@pytest.mark.parametrize('route', ROUTEN)
def test_unbekannte_mieter_id_bleibt_404(auth_client, app_ctx, route):
    d = _haus()
    _sperren(d['eins'])
    unbekannt = max(d['eins'].id, d['zwei'].id) + 1

    antwort = auth_client.post(_url(unbekannt, route),
                               **_neuer_stichtag(route, d))

    assert antwort.status_code == 404
    assert _stand(unbekannt) == {r: [] for r in ROUTEN}


def test_get_routen_des_gesperrten_mieters_wie_vorher(auth_client, app_ctx):
    d = _haus()
    _sperren(d['eins'])
    lesewege = ['haushaltsgroessen', 'vorauszahlungen', 'kaltmiete', 'miete',
                'profiles']

    vorher = {}
    for weg in lesewege:
        antwort = auth_client.get(_url(d['eins'].id, weg))
        assert antwort.status_code == 200, (weg, antwort.get_data(as_text=True))
        vorher[weg] = antwort.get_json()

    for route in ROUTEN:
        auth_client.post(_url(d['eins'].id, route), **_neuer_stichtag(route, d))
        auth_client.post(_url(d['eins'].id, route), **_berichtigung(route, d))

    for weg in lesewege:
        antwort = auth_client.get(_url(d['eins'].id, weg))
        assert antwort.status_code == 200
        assert antwort.get_json() == vorher[weg], weg

    assert [(h['gueltig_ab'], h['personenanzahl'])
            for h in vorher['haushaltsgroessen']] == [('2024-01-01', 2)]
    assert [(s['gueltig_ab'], s['betrag'])
            for s in vorher['vorauszahlungen']['soll']] == [('2024-01-01', '80.00')]
    assert [(s['gueltig_ab'], s['betrag'])
            for s in vorher['kaltmiete']['soll']] == [('2024-01-01', '500.00')]
    assert vorher['profiles'] == {str(d['grundsteuer'].id): 'qm'}
