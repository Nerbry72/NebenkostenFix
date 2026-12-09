"""Zähler: Zweitarif nachträglich umschalten bricht die Stände.

Jeder Eingabeweg für Stände hält ein: am Zweitarifzähler gehört zu jedem
Stand der NT-Stand, am Eintarifzähler keiner (``_beide_zaehlwerke_pruefen``,
``_nt_stand_pruefen``, Tabellenimport, Wechseldialog). ``PUT
/api/meters/<id>`` schaltete ``has_dual_tariff`` aber um, ohne die
vorhandenen Stände anzusehen.

Beispiel (erfunden): Allgemeinstrom als Eintarif, Stand 01.01.2024 1000 kWh.
Nach dem Umschalten auf Zweitarif muss der nächste Stand HT und NT haben
(z. B. 1500/700). Der Kern liest den fehlenden NT-Stand vom Januar als 0 und
rechnet 700 kWh Niedertarif-Verbrauch, die so nie gemessen wurden.
Umgekehrt zählt ein Eintarifzähler ``value + value_nt`` als Stand (R-NUM-06).

Erwartet: Hat ein Zähler Stände, ist das Umschalten eine harte Absage (400
am Feld ``has_dual_tariff``, auch mit ``trotzdem``), und nichts vom selben
PUT wird gespeichert. Ohne Stände und mit unverändertem Wert bleibt der PUT
erlaubt. Alle Werte sind erfunden.
"""

from __future__ import annotations

from datetime import date

import pytest

from nebenkostenfix.models import Meter, MeterReading, db
from tests import billing_factories as f


def _widerspruch(meter_id):
    db.session.expire_all()
    m = db.session.get(Meter, meter_id)
    staende = MeterReading.query.filter_by(meter_id=meter_id).all()
    if m.has_dual_tariff:
        return [r.reading_date for r in staende if r.value_nt is None]
    return [r.reading_date for r in staende if r.value_nt is not None]


def _frisch(meter_id):
    db.session.expire_all()
    return db.session.get(Meter, meter_id)


def _ist_absage_am_tarif(antwort):
    rumpf = antwort.get_json() or {}
    return (antwort.status_code == 400
            and rumpf.get('feld') == 'has_dual_tariff'
            and 'Zählerstände' in rumpf.get('error', '')
            and 'Zählerwechsel' in rumpf.get('error', ''))


@pytest.fixture
def nachtweg(app_ctx):
    haus = f.house('Testhaus Nachtweg')
    f.apt(haus, 'EG', 60)
    strom = f.category('Allgemeinstrom')
    eintarif = f.meter(haus, strom, 'AS-E-01', is_main=False)
    f.reading(eintarif, date(2024, 1, 1), 1000.0)
    zweitarif = f.meter(haus, strom, 'AS-T-02', is_main=True)
    zweitarif.has_dual_tariff = True
    db.session.commit()
    f.reading(zweitarif, date(2024, 1, 1), 1000.0, 500.0)
    return {'haus': haus, 'strom': strom, 'eintarif': eintarif.id, 'zweitarif': zweitarif.id}


# --- Späherfälle --------------------------------------------------------------------

def test_eintarif_mit_staenden_auf_zweitarif_umschalten(auth_client, app_ctx):
    haus = f.house('Testhaus Tarifwechsel')
    f.apt(haus, 'EG', 60)
    zaehler = f.meter(haus, f.category('Allgemeinstrom'), 'AS-T-01', is_main=True)
    f.reading(zaehler, date(2024, 1, 1), 1000.0)

    antwort = auth_client.put(f'/api/meters/{zaehler.id}', data={'has_dual_tariff': 'true'})

    offen = _widerspruch(zaehler.id)
    assert not offen, (
        f'PUT {antwort.status_code}: Zweitarifzähler mit Ständen ohne NT ({offen}); '
        'der Kern liest sie als NT 0')


def test_zweitarif_mit_staenden_auf_eintarif_umschalten(auth_client, app_ctx):
    haus = f.house('Testhaus Tarifwechsel 2')
    f.apt(haus, 'EG', 60)
    zaehler = f.meter(haus, f.category('Allgemeinstrom'), 'AS-T-02', is_main=True)
    zaehler.has_dual_tariff = True
    db.session.commit()
    f.reading(zaehler, date(2024, 1, 1), 1000.0, 500.0)

    antwort = auth_client.put(f'/api/meters/{zaehler.id}', data={'has_dual_tariff': 'false'})

    offen = _widerspruch(zaehler.id)
    assert not offen, (
        f'PUT {antwort.status_code}: Eintarifzähler mit NT-Ständen ({offen}); '
        'der Kern zählt value + value_nt als Stand')


# --- Absage -------------------------------------------------------------------------

def test_eintarif_mit_stand_wird_nicht_zweitarif(auth_client, nachtweg):
    zid = nachtweg['eintarif']
    antwort = auth_client.put(f'/api/meters/{zid}', data={'has_dual_tariff': 'true'})
    assert _ist_absage_am_tarif(antwort), (antwort.status_code, antwort.get_json())
    assert _frisch(zid).has_dual_tariff is False
    assert not _widerspruch(zid)


def test_zweitarif_mit_stand_wird_nicht_eintarif(auth_client, nachtweg):
    zid = nachtweg['zweitarif']
    antwort = auth_client.put(f'/api/meters/{zid}', json={'has_dual_tariff': False})
    assert _ist_absage_am_tarif(antwort), (antwort.status_code, antwort.get_json())
    assert _frisch(zid).has_dual_tariff is True
    assert not _widerspruch(zid)


def test_trotzdem_hilft_nicht_und_nichts_vom_put_bleibt(auth_client, nachtweg):
    """Harte Absage, keine 409-Rückfrage; auch die Nummer wird nicht gespeichert."""
    zid = nachtweg['zweitarif']
    antwort = auth_client.put(f'/api/meters/{zid}', data={
        'has_dual_tariff': 'false', 'meter_number': 'AS-T-NEU', 'ort': 'Dachboden',
        'trotzdem': 'true'})
    assert _ist_absage_am_tarif(antwort), (antwort.status_code, antwort.get_json())
    # Ein späterer, erlaubter PUT darf nichts vom abgelehnten mitnehmen.
    folgend = auth_client.put(f'/api/meters/{zid}', data={'geeicht_bis': '2031-12-31'})
    assert folgend.status_code == 200
    m = _frisch(zid)
    assert (m.meter_number, m.ort, m.has_dual_tariff) == ('AS-T-02', None, True)
    assert m.geeicht_bis == date(2031, 12, 31)


# --- Gegenproben --------------------------------------------------------------------

def test_unveraenderter_tarif_wie_aus_der_maske_bleibt_erlaubt(auth_client, nachtweg):
    """Die Bearbeiten-Maske schickt has_dual_tariff bei jedem Speichern mit."""
    eintarif, zweitarif = nachtweg['eintarif'], nachtweg['zweitarif']
    antwort = auth_client.put(f'/api/meters/{eintarif}', data={
        'has_dual_tariff': 'false', 'meter_number': 'AS-E-01a', 'ort': 'Keller'})
    assert antwort.status_code == 200, antwort.get_json()
    m = _frisch(eintarif)
    assert (m.meter_number, m.ort, m.has_dual_tariff) == ('AS-E-01a', 'Keller', False)
    assert auth_client.put(f'/api/meters/{zweitarif}',
                           json={'has_dual_tariff': True, 'ort': 'Flur'}).status_code == 200
    assert _frisch(zweitarif).ort == 'Flur'
    # Derselbe Zähler, jetzt mit geändertem Tarif: Absage.
    geaendert = auth_client.put(f'/api/meters/{eintarif}', data={'has_dual_tariff': 'true'})
    assert _ist_absage_am_tarif(geaendert), (geaendert.status_code, geaendert.get_json())


def test_ohne_staende_umschaltbar_mit_stand_nicht_mehr(auth_client, nachtweg):
    neu = f.meter(nachtweg['haus'], nachtweg['strom'], 'AS-L-03', is_main=False)
    zid = neu.id
    an = auth_client.put(f'/api/meters/{zid}', data={'has_dual_tariff': 'true'})
    assert an.status_code == 200 and _frisch(zid).has_dual_tariff is True
    aus = auth_client.put(f'/api/meters/{zid}', data={'has_dual_tariff': 'false'})
    assert aus.status_code == 200 and _frisch(zid).has_dual_tariff is False
    f.reading(_frisch(zid), date(2024, 6, 30), 250.0)
    wieder = auth_client.put(f'/api/meters/{zid}', data={'has_dual_tariff': 'true'})
    assert _ist_absage_am_tarif(wieder), (wieder.status_code, wieder.get_json())
    assert _frisch(zid).has_dual_tariff is False


def test_nach_dem_loeschen_der_staende_wieder_umschaltbar(auth_client, nachtweg):
    zid = nachtweg['eintarif']
    vorher = auth_client.put(f'/api/meters/{zid}', data={'has_dual_tariff': 'true'})
    assert _ist_absage_am_tarif(vorher), (vorher.status_code, vorher.get_json())
    stand = MeterReading.query.filter_by(meter_id=zid).one()
    assert auth_client.delete(f'/api/readings/{stand.id}').status_code == 200
    nachher = auth_client.put(f'/api/meters/{zid}', data={'has_dual_tariff': 'true'})
    assert nachher.status_code == 200, nachher.get_json()
    assert _frisch(zid).has_dual_tariff is True


def test_kein_widerspruch_nach_allen_versuchen(auth_client, nachtweg):
    eintarif, zweitarif = nachtweg['eintarif'], nachtweg['zweitarif']
    versuche = [
        (eintarif, {'has_dual_tariff': 'true'}),
        (zweitarif, {'has_dual_tariff': 'false'}),
        (zweitarif, {'has_dual_tariff': 'false', 'meter_number': 'AS-T-NEU',
                     'trotzdem': 'true'}),
    ]
    codes = [auth_client.put(f'/api/meters/{zid}', data=daten).status_code
             for zid, daten in versuche]
    assert codes == [400, 400, 400]
    for zid in (eintarif, zweitarif):
        assert not _widerspruch(zid), zid
