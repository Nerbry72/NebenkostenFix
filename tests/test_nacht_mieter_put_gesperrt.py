"""Mieter und Verträge: PUT auf ein gesperrtes Mietverhältnis.

Ein gelöschtes Mietverhältnis mit Aufbewahrungspflicht bleibt bis
``gesperrt_bis`` gesperrt gespeichert (NK-153, D-89). PUT /api/tenants/<id>
prüfte das nicht: Name, Wohnung, Mietzeit, Anrede, Anschrift und
Zustellanschrift wurden geschrieben, ein mitgeschickter Mietvertrag landete
im Belegordner. Ein gelöschter Mieter nahm so wieder personenbezogene Daten
an, sichtbar in keiner Liste (R-DSGVO-02). Zahlungen, Abrechnungen und
Korrekturen sperren das schon.

Erwartet: 409 mit deutschem Text, der das Sperrdatum nennt, für jedes Feld;
der Mieter bleibt vollständig unverändert, im Belegordner entsteht und
verschwindet keine Datei, ``gesperrt_bis`` bleibt. Alle Daten erfunden.
"""

from __future__ import annotations

import io
import os
from datetime import date

import pytest

from nebenkostenfix.models import Tenant, db
from tests import billing_factories as f

SPERRE = date(2034, 12, 31)
VERTRAG = b'%PDF-1.4 test'
ALTER_VERTRAG = b'%PDF-1.4 alt'

#: Ein Feld je Fall. ``W2`` steht für die Nummer der zweiten Wohnung, die
#: es erst zur Laufzeit gibt.
FELDER = [
    ('name', 'Neuer Name'),
    ('apartment_id', 'W2'),
    ('move_in_date', '2024-02-01'),
    ('move_out_date', '2024-06-30'),
    ('last_billed_until', '2024-12-31'),
    ('anrede', 'Herr'),
    ('anschrift', 'Beispielweg 1, 12345 Beispielstadt'),
    ('zustellanschrift', 'Postfach 12, 12345 Beispielstadt'),
]


def _haus():
    """Mieter Eins (später gesperrt) in W1, Mieterin Zwei (aktiv) in W2."""
    haus = f.house('Testhaus Nachtweg')
    w1 = f.apt(haus, 'W1', 50)
    w2 = f.apt(haus, 'W2', 45)
    eins = f.tenant(w1, 'Mieter Eins', date(2024, 1, 1), date(2024, 12, 31))
    zwei = f.tenant(w2, 'Mieterin Zwei', date(2024, 1, 1))
    return eins, zwei, w2


def _sperren(mieter, contract_path=None):
    mieter.gesperrt_bis = SPERRE
    mieter.contract_path = contract_path
    db.session.commit()


def _alter_vertrag(app_ctx):
    """Eine vorhandene, erfundene Vertragsdatei im Belegordner."""
    relativ = os.path.join('2024', 'vertrag-alt.pdf')
    voll = os.path.join(app_ctx.ablage.wurzel, relativ)
    os.makedirs(os.path.dirname(voll), exist_ok=True)
    with open(voll, 'wb') as datei:
        datei.write(ALTER_VERTRAG)
    return relativ


def _belege(app_ctx):
    """Alle Dateien unter der Belegwurzel samt Inhalt."""
    wurzel = app_ctx.ablage.wurzel
    gefunden = {}
    for ordner, _unter, dateien in os.walk(wurzel):
        for name in dateien:
            voll = os.path.join(ordner, name)
            with open(voll, 'rb') as datei:
                gefunden[os.path.relpath(voll, wurzel)] = datei.read()
    return gefunden


def _zeile(mieter_id):
    """Die ganze Tenant-Zeile, frisch aus der Datenbank."""
    db.session.expire_all()
    mieter = db.session.get(Tenant, mieter_id)
    return {spalte.name: getattr(mieter, spalte.name)
            for spalte in Tenant.__table__.columns}


def _wert(wert, w2):
    return str(w2.id) if wert == 'W2' else wert


def _put(client, mieter_id, daten):
    return client.put(f'/api/tenants/{mieter_id}',
                      content_type='multipart/form-data', data=daten)


def _mit_vertrag(daten=None):
    daten = dict(daten or {})
    daten['contract_file'] = (io.BytesIO(VERTRAG), 'vertrag.pdf')
    return daten


def _pruefe_absage(antwort):
    assert antwort.status_code == 409, antwort.get_data(as_text=True)
    rumpf = antwort.get_json()
    assert 'gelöscht' in rumpf['error']
    assert '31.12.2034' in rumpf['error']
    assert 'lässt sich nicht mehr bearbeiten' in rumpf['error']


def test_zustellanschrift_fuer_gesperrten_mieter_wird_abgewiesen(
        auth_client, app_ctx):
    """Der Fall aus dem Issue: eine neue Zustellanschrift nach der Löschung."""
    eins, _, _ = _haus()
    _sperren(eins)
    vorher = _zeile(eins.id)

    antwort = _put(auth_client, eins.id,
                   {'zustellanschrift': 'Postfach 12, 12345 Beispielstadt'})

    _pruefe_absage(antwort)
    nachher = _zeile(eins.id)
    assert nachher['zustellanschrift'] is None
    assert nachher == vorher


@pytest.mark.parametrize('mit_altem_vertrag', [False, True],
                         ids=['ohne_vertrag', 'mit_vertrag'])
def test_mietvertrag_fuer_gesperrten_mieter_wird_nicht_abgelegt(
        auth_client, app_ctx, mit_altem_vertrag):
    eins, _, _ = _haus()
    alt = _alter_vertrag(app_ctx) if mit_altem_vertrag else None
    _sperren(eins, contract_path=alt)
    belege_vorher = _belege(app_ctx)
    vorher = _zeile(eins.id)

    antwort = _put(auth_client, eins.id, _mit_vertrag())

    _pruefe_absage(antwort)
    assert _zeile(eins.id) == vorher
    assert _zeile(eins.id)['contract_path'] == alt
    # Keine neue Datei, keine gelöschte, keine geänderte.
    assert _belege(app_ctx) == belege_vorher


@pytest.mark.parametrize('feld,wert', FELDER, ids=[f for f, _ in FELDER])
def test_jedes_feld_fuer_gesperrten_mieter_bleibt_unveraendert(
        auth_client, app_ctx, feld, wert):
    eins, _, w2 = _haus()
    _sperren(eins)
    vorher = _zeile(eins.id)

    antwort = _put(auth_client, eins.id, {feld: _wert(wert, w2)})

    _pruefe_absage(antwort)
    assert _zeile(eins.id) == vorher


def test_ganze_maske_samt_vertrag_wird_abgewiesen(auth_client, app_ctx):
    """So schickt die Oberfläche den Dialog: alle Felder auf einmal."""
    eins, _, w2 = _haus()
    _sperren(eins)
    belege_vorher = _belege(app_ctx)
    vorher = _zeile(eins.id)
    daten = {feld: _wert(wert, w2) for feld, wert in FELDER}

    antwort = _put(auth_client, eins.id, _mit_vertrag(daten))

    _pruefe_absage(antwort)
    assert _zeile(eins.id) == vorher
    assert _belege(app_ctx) == belege_vorher


def test_sperre_kommt_vor_der_eingabepruefung(auth_client, app_ctx):
    """Auch ein unlesbares Datum nennt die Sperre, nicht das Feld."""
    eins, _, _ = _haus()
    _sperren(eins)
    vorher = _zeile(eins.id)

    antwort = _put(auth_client, eins.id, {'move_in_date': 'kein Datum'})

    _pruefe_absage(antwort)
    assert 'feld' not in antwort.get_json()
    assert _zeile(eins.id) == vorher


def test_json_anfrage_wird_ebenso_abgewiesen(auth_client, app_ctx):
    eins, _, _ = _haus()
    _sperren(eins)
    vorher = _zeile(eins.id)

    antwort = auth_client.put(f'/api/tenants/{eins.id}', json={
        'zustellanschrift': 'Postfach 12, 12345 Beispielstadt'})

    _pruefe_absage(antwort)
    assert _zeile(eins.id) == vorher


def test_gesperrt_bis_bleibt_unveraendert(auth_client, app_ctx):
    eins, _, w2 = _haus()
    _sperren(eins)

    for feld, wert in FELDER:
        assert _put(auth_client, eins.id,
                    {feld: _wert(wert, w2)}).status_code == 409
    assert _put(auth_client, eins.id, _mit_vertrag()).status_code == 409

    assert _zeile(eins.id)['gesperrt_bis'] == SPERRE


# --- Gegenproben -------------------------------------------------------------


@pytest.mark.parametrize('feld,wert', FELDER, ids=[f for f, _ in FELDER])
def test_gegenprobe_nicht_gesperrte_mieterin_speichert_jedes_feld(
        auth_client, app_ctx, feld, wert):
    eins, zwei, w2 = _haus()
    _sperren(eins)
    if feld == 'apartment_id':
        # Zwei wohnt schon in W2; der Umzug geht nach W1.
        wert = str(eins.apartment_id)
    else:
        wert = _wert(wert, w2)

    antwort = _put(auth_client, zwei.id, {feld: wert})

    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    gespeichert = _zeile(zwei.id)[feld]
    if isinstance(gespeichert, date):
        gespeichert = gespeichert.isoformat()
    assert str(gespeichert) == wert
    assert _zeile(zwei.id)['gesperrt_bis'] is None


def test_gegenprobe_nicht_gesperrte_mieterin_bekommt_den_vertrag(
        auth_client, app_ctx):
    eins, zwei, _ = _haus()
    _sperren(eins)
    belege_vorher = _belege(app_ctx)

    antwort = _put(auth_client, zwei.id, _mit_vertrag())

    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    pfad = _zeile(zwei.id)['contract_path']
    assert pfad
    neu = {k: v for k, v in _belege(app_ctx).items() if k not in belege_vorher}
    assert neu == {os.path.normpath(pfad): VERTRAG}


def test_gegenprobe_ohne_sperre_speichert_mieter_eins_weiter(
        auth_client, app_ctx):
    """Erst die Sperre weist ab: derselbe Mieter ohne gesperrt_bis speichert."""
    eins, _, _ = _haus()

    antwort = _put(auth_client, eins.id,
                   {'zustellanschrift': 'Postfach 12, 12345 Beispielstadt'})

    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    assert _zeile(eins.id)['zustellanschrift'] == (
        'Postfach 12, 12345 Beispielstadt')


def test_unbekannte_mieter_id_bleibt_404(auth_client, app_ctx):
    eins, zwei, _ = _haus()
    _sperren(eins)
    unbekannt = max(eins.id, zwei.id) + 1

    antwort = _put(auth_client, unbekannt, {'name': 'Neuer Name'})

    assert antwort.status_code == 404


def test_liste_und_auskunft_des_gesperrten_mieters_wie_vorher(
        auth_client, app_ctx):
    eins, zwei, w2 = _haus()
    _sperren(eins)
    _put(auth_client, eins.id, _mit_vertrag(
        {feld: _wert(wert, w2) for feld, wert in FELDER}))

    gesperrte = auth_client.get('/api/tenants?gesperrte=1').get_json()
    assert [(t['id'], t['name'], t['gesperrt_bis'], t['zustellanschrift'],
             t['contract_path']) for t in gesperrte] == [
        (eins.id, 'Mieter Eins', '2034-12-31', None, None)]
    aktive = auth_client.get('/api/tenants').get_json()
    assert [t['id'] for t in aktive] == [zwei.id]

    auskunft = auth_client.get(f'/api/tenants/{eins.id}/export')
    assert auskunft.status_code == 200
    assert auskunft.mimetype == 'application/zip'


def test_loeschen_des_gesperrten_mieters_bleibt_moeglich(auth_client, app_ctx):
    """DELETE prüft die Sperre nicht; der neue Riegel gilt nur für PUT."""
    eins, _, _ = _haus()
    _sperren(eins)

    antwort = auth_client.delete(f'/api/tenants/{eins.id}')

    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    assert antwort.get_json()['message'].startswith('Mieter gelöscht')
