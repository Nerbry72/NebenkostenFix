"""Mieter und Verträge: Abrechnung für einen gesperrten Mieter.

Ein gelöschtes Mietverhältnis mit Aufbewahrungspflicht ist bis
``gesperrt_bis`` nur noch Anker für alte Abrechnungen und Zahlungen
(NK-153, D-89, R-DSGVO-02). ``gesperrt_bis`` wird einmal beim Löschen aus
dem jüngsten Beleg berechnet (Jahr + 10).

POST /api/billing/finalize prüfte die Sperre nicht: Es entstand eine neue,
festgesetzte Abrechnung samt PDF mit dem Namen des gelöschten Mieters. Sie
stand in keiner Liste (gesperrte Mieter sind ausgeblendet), und ihre eigene
Aufbewahrungsfrist (Erstellungsjahr + 10) reichte über ``gesperrt_bis``
hinaus. ``abgelaufene_loeschen`` löschte sie also vor Ablauf ihrer Frist mit.
Zahlungen für gesperrte Mieter weist die App bereits ab.
Erwartet: 400 am Feld tenant_id mit deutschem Text für preflight, generate
und finalize (einfache und detaillierte Fassung), keine neue Abrechnung,
keine Version, keine PDF-Datei.

Eine Mieter-ID, zu der es keinen Mieter gibt, brach dieselben Routen mit 500
(AttributeError) ab. Erwartet: 400 am Feld tenant_id mit „Diesen Mieter gibt
es nicht.“, ebenfalls ohne Abrechnung, Version oder PDF. Alle Daten erfunden.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from nebenkostenfix.models import (
    BillingReportVersion,
    Tenant,
    TenantBillingReport,
    db,
)
from tests import billing_factories as f

SPERRE = date(2034, 12, 31)
ZEITRAUM = {'start_date': '2024-01-01', 'end_date': '2024-12-31'}


def test_finalize_fuer_gesperrten_mieter_legt_keine_abrechnung_an(auth_client, app_ctx):
    haus = f.house('Testhaus Sperrweg')
    mieter = f.tenant(f.apt(haus, 'W1', 45), 'Mieter Gesperrt',
                      date(2024, 1, 1), date(2024, 12, 31))
    f.payment(mieter, 80.00, date(2024, 1, 1))
    assert auth_client.delete(f'/api/tenants/{mieter.id}').status_code == 200
    db.session.expire_all()
    mieter = db.session.get(Tenant, mieter.id)
    assert mieter.gesperrt_bis == date(2034, 12, 31)

    antwort = auth_client.post('/api/billing/finalize', json={
        'tenant_id': mieter.id, 'start_date': '2024-01-01', 'end_date': '2024-12-31'})

    assert TenantBillingReport.query.filter_by(tenant_id=mieter.id).count() == 0, (
        'Für ein gelöschtes Mietverhältnis wurde eine neue Abrechnung festgesetzt')
    assert 400 <= antwort.status_code < 500, antwort.get_data(as_text=True)


# --- Testhaus Nachtweg: Mieter Eins gesperrt, Mieterin Zwei aktiv ------------


def _haus():
    """Zwei gleich große Wohnungen, Grundsteuer 1.200,00 € für 2024 nach m²."""
    haus = f.house('Testhaus Nachtweg')
    w1 = f.apt(haus, 'W1', 50)
    w2 = f.apt(haus, 'W2', 50)
    grundsteuer = f.category('Grundsteuer')
    eins = f.tenant(w1, 'Mieter Eins', date(2024, 1, 1), date(2024, 12, 31))
    zwei = f.tenant(w2, 'Mieterin Zwei', date(2024, 1, 1))
    f.profile(eins, grundsteuer, 'qm')
    f.profile(zwei, grundsteuer, 'qm')
    f.invoice(haus, grundsteuer, 1200.00, invoice_number='GS-2024')
    f.payment(eins, 50.00, date(2024, 6, 1))
    f.payment(zwei, 50.00, date(2024, 6, 1))
    return eins.id, zwei.id


def _sperren(mieter_id):
    db.session.get(Tenant, mieter_id).gesperrt_bis = SPERRE
    db.session.commit()


def _pdfs(app_ctx) -> set[Path]:
    """Alle PDF-Dateien im Belegordner (der Ordner gilt für den ganzen Lauf)."""
    return set(Path(app_ctx.nas_handler.nas_mount_path).rglob('*.pdf'))


def _abrechnen(client, weg, tenant_id, **extra):
    return client.post(f'/api/billing/{weg}',
                       json={'tenant_id': tenant_id, **ZEITRAUM, **extra})


def _pruefe_absage(antwort):
    assert antwort.status_code == 400, antwort.get_data(as_text=True)
    rumpf = antwort.get_json()
    assert rumpf['feld'] == 'tenant_id'
    assert 'gelöscht' in rumpf['error']
    assert '31.12.2034' in rumpf['error']
    assert 'Eine Abrechnung lässt sich dafür nicht mehr erstellen' in rumpf['error']


def _berichte(tenant_id):
    return TenantBillingReport.query.filter_by(tenant_id=tenant_id).count()


def _versionen(tenant_id):
    return (BillingReportVersion.query.join(TenantBillingReport)
            .filter(TenantBillingReport.tenant_id == tenant_id).count())


@pytest.mark.parametrize('detailliert', [False, True], ids=['einfach', 'detailliert'])
def test_finalize_gesperrt_400_ohne_bericht_version_pdf(auth_client, app_ctx, detailliert):
    eins, _ = _haus()
    _sperren(eins)
    pdfs_vorher = _pdfs(app_ctx)

    antwort = _abrechnen(auth_client, 'finalize', eins, detailed=detailliert)

    _pruefe_absage(antwort)
    db.session.expire_all()
    assert _berichte(eins) == 0
    assert _versionen(eins) == 0
    assert TenantBillingReport.query.count() == 0
    assert BillingReportVersion.query.count() == 0
    assert _pdfs(app_ctx) == pdfs_vorher


def test_generate_gesperrt_400(auth_client, app_ctx):
    eins, _ = _haus()
    _sperren(eins)

    antwort = _abrechnen(auth_client, 'generate', eins)

    _pruefe_absage(antwort)
    assert 'line_items' not in antwort.get_json()


def test_preflight_gesperrt_400(auth_client, app_ctx):
    eins, _ = _haus()
    _sperren(eins)

    antwort = _abrechnen(auth_client, 'preflight', eins)

    _pruefe_absage(antwort)
    assert 'checks' not in antwort.get_json()


def test_sperrdatum_bleibt_unveraendert(auth_client, app_ctx):
    eins, _ = _haus()
    _sperren(eins)

    for weg in ('preflight', 'generate', 'finalize'):
        assert _abrechnen(auth_client, weg, eins).status_code == 400
    assert _abrechnen(auth_client, 'finalize', eins, detailed=True).status_code == 400

    db.session.expire_all()
    assert db.session.get(Tenant, eins).gesperrt_bis == SPERRE


def test_zweite_fassung_fuer_gesperrten_mieter_wird_abgewiesen(auth_client, app_ctx):
    """Vor der Sperre festgesetzt: die fehlende Fassung kommt nicht mehr dazu."""
    eins, _ = _haus()
    assert _abrechnen(auth_client, 'finalize', eins).status_code == 201
    _sperren(eins)
    bericht = TenantBillingReport.query.filter_by(tenant_id=eins).one()
    einfach = bericht.document_path
    pdfs_vorher = _pdfs(app_ctx)

    antwort = _abrechnen(auth_client, 'finalize', eins, detailed=True)

    _pruefe_absage(antwort)
    db.session.expire_all()
    bericht = TenantBillingReport.query.filter_by(tenant_id=eins).one()
    assert bericht.document_path == einfach
    assert bericht.document_path_detailed is None
    assert _versionen(eins) == 1
    assert _pdfs(app_ctx) == pdfs_vorher


# --- Gegenproben --------------------------------------------------------------


def test_gegenprobe_nicht_gesperrte_mieterin_rechnet_ab(auth_client, app_ctx):
    eins, zwei = _haus()
    _sperren(eins)
    pdfs_vorher = _pdfs(app_ctx)

    vorpruefung = _abrechnen(auth_client, 'preflight', zwei)
    assert vorpruefung.status_code == 200, vorpruefung.get_data(as_text=True)

    entwurf = _abrechnen(auth_client, 'generate', zwei)
    assert entwurf.status_code == 200, entwurf.get_data(as_text=True)
    assert entwurf.get_json()['total_amount'] == pytest.approx(600.00)

    festgesetzt = _abrechnen(auth_client, 'finalize', zwei)
    assert festgesetzt.status_code == 201, festgesetzt.get_data(as_text=True)

    db.session.expire_all()
    assert _berichte(zwei) == 1
    assert _versionen(zwei) == 1
    assert TenantBillingReport.query.count() == 1
    assert len(_pdfs(app_ctx) - pdfs_vorher) == 1


def test_gegenprobe_ohne_sperre_rechnet_mieter_eins_ab(auth_client, app_ctx):
    """Erst die Sperre weist ab: derselbe Mieter ohne gesperrt_bis rechnet ab."""
    eins, _ = _haus()

    antwort = _abrechnen(auth_client, 'finalize', eins)

    assert antwort.status_code == 201, antwort.get_data(as_text=True)
    assert _berichte(eins) == 1


# --- Unbekannte Mieter-ID ------------------------------------------------------
#
# Vorher liefen preflight, generate und finalize mit einer Mieter-ID, zu der es
# keinen Mieter gibt, in einen AttributeError und antworteten mit 500 ohne
# deutsche Meldung. Erwartet: 400 am Feld tenant_id mit derselben Meldung wie
# beim Erfassen einer Zahlung, nichts angelegt.

ALLE_WEGE = [('preflight', {}), ('generate', {}), ('finalize', {}),
             ('finalize', {'detailed': True})]
WEG_IDS = ['preflight', 'generate', 'finalize', 'finalize-detailliert']


def _pruefe_unbekannt(antwort):
    assert antwort.status_code == 400, antwort.get_data(as_text=True)
    rumpf = antwort.get_json()
    assert rumpf['feld'] == 'tenant_id'
    assert rumpf['error'] == 'Diesen Mieter gibt es nicht.'


@pytest.mark.parametrize(('weg', 'extra'), ALLE_WEGE, ids=WEG_IDS)
def test_unbekannte_mieter_id_400_am_feld(auth_client, app_ctx, weg, extra):
    """Neben einem gesperrten und einem aktiven Mieter: die nächste freie Nummer."""
    eins, zwei = _haus()
    _sperren(eins)
    unbekannt = max(eins, zwei) + 1
    pdfs_vorher = _pdfs(app_ctx)

    antwort = _abrechnen(auth_client, weg, unbekannt, **extra)

    _pruefe_unbekannt(antwort)
    db.session.expire_all()
    assert TenantBillingReport.query.count() == 0
    assert BillingReportVersion.query.count() == 0
    assert _pdfs(app_ctx) == pdfs_vorher
    assert db.session.get(Tenant, eins).gesperrt_bis == SPERRE


@pytest.mark.parametrize(('weg', 'extra'), ALLE_WEGE, ids=WEG_IDS)
def test_unbekannte_mieter_id_ohne_jeden_mieter(auth_client, app_ctx, weg, extra):
    """Ganz ohne Bestand: auch die erste Nummer gibt es noch nicht."""
    pdfs_vorher = _pdfs(app_ctx)

    antwort = _abrechnen(auth_client, weg, 1, **extra)

    _pruefe_unbekannt(antwort)
    assert TenantBillingReport.query.count() == 0
    assert BillingReportVersion.query.count() == 0
    assert _pdfs(app_ctx) == pdfs_vorher


def test_krummes_datum_geht_der_unbekannten_mieter_id_vor(auth_client, app_ctx):
    """Erst die Felder, dann der Bestand: ein krummes Datum nennt das Datumsfeld."""
    antwort = _abrechnen(auth_client, 'preflight', 1, end_date='Silvester')

    assert antwort.status_code == 400, antwort.get_data(as_text=True)
    assert antwort.get_json()['feld'] == 'end_date'


def test_gegenprobe_bekannte_mieter_id_rechnet_ab(auth_client, app_ctx):
    """Neben der abgewiesenen unbekannten Nummer rechnet Mieterin Zwei wie bisher ab."""
    _, zwei = _haus()
    assert _abrechnen(auth_client, 'preflight', zwei + 1).status_code == 400

    antwort = _abrechnen(auth_client, 'generate', zwei)

    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    assert antwort.get_json()['total_amount'] == pytest.approx(600.00)
