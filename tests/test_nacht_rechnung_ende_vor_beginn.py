"""Eine Rechnung, deren Zeitraum vor seinem Beginn endet.

``_rechnungsfelder`` (POST und PUT ``/api/invoices``) las Beginn und Ende nur
als Pflichtdatum und verglich sie nicht. Eine Rechnung vom 31.12.2025 bis
01.01.2025 wurde gespeichert, überschnitt sich danach mit keinem
Abrechnungszeitraum und fehlte ohne Hinweis in der Abrechnung. Der
Tabellenimport weist denselben Fall schon ab.

Erwartet: 400 am Feld ``end_date`` mit einem Text, der beide Daten nennt, und
nichts wird angelegt oder geändert. Der Rechnungsdialog meldet es vor dem
Absenden. Schon gespeicherte vertauschte Rechnungen bleiben lesbar, löschbar
und lassen sich berichtigen.

Alle Werte sind erfunden.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

import billing_factories as f
from nebenkostenfix.models import CostInvoice, InvoiceDocument, Provider, db

APP_JS = Path(__file__).resolve().parents[1] / 'static' / 'app.js'

braucht_node = pytest.mark.skipif(shutil.which('node') is None, reason='node fehlt')


@pytest.fixture
def stamm(auth_client):
    """Haus, Wohnung, Mieter, Kostenart und Anbieter; liefert die Pflichtfelder."""
    haus = f.house('Testhaus Nachtweg')
    f.tenant(f.apt(haus, 'W1', 50), 'Mieter Eins', date(2025, 1, 1))
    grundsteuer = f.category('Grundsteuer')
    anbieter = Provider(name='Stadtwerke Beispiel')
    db.session.add(anbieter)
    db.session.commit()
    return {'category_id': grundsteuer.id, 'property_id': haus.id,
            'provider_id': anbieter.id}


def _felder(stamm, beginn, ende, betrag='1200.00', **mehr):
    return {**stamm, 'amount': betrag, 'invoice_number': 'T-1',
            'start_date': beginn, 'end_date': ende, **mehr}


def _sende(client, felder, art='json', pfad='/api/invoices', methode='POST'):
    if art == 'json':
        return client.open(pfad, method=methode, json=felder)
    return client.open(pfad, method=methode, content_type='multipart/form-data',
                       data={k: v if isinstance(v, tuple) else str(v)
                             for k, v in felder.items()})


def _abgewiesen(antwort, beginn, ende):
    """400 am Ende-Feld, und der Text nennt beide Daten, wie man sie liest."""
    assert antwort.status_code == 400, (
        f'Zeitraum mit Ende vor Beginn angenommen: {antwort.status_code} '
        f'{antwort.get_data(as_text=True)}')
    rumpf = antwort.get_json()
    assert rumpf.get('feld') == 'end_date', rumpf
    assert beginn in rumpf['error'] and ende in rumpf['error'], rumpf


def _dateien(app_ctx):
    return sorted(p for p in Path(app_ctx.ablage.wurzel).rglob('*') if p.is_file())


def _vertauschte_im_bestand(stamm, nummer):
    """Wie vor dem Fix gespeichert: an der Route vorbei, direkt in der Datenbank."""
    rechnung = CostInvoice(start_date=date(2025, 12, 31), end_date=date(2025, 1, 1),
                           amount=Decimal('1200.00'), invoice_number=nummer, **stamm)
    db.session.add(rechnung)
    db.session.commit()
    return rechnung.id


# --- Absage ---------------------------------------------------------------

@pytest.mark.parametrize('art', ['json', 'multipart'])
def test_ende_vor_beginn_wird_abgewiesen(auth_client, stamm, art):
    antwort = _sende(auth_client, _felder(stamm, '2025-12-31', '2025-01-01'), art)

    _abgewiesen(antwort, '31.12.2025', '01.01.2025')
    assert CostInvoice.query.count() == 0


def test_absage_legt_weder_beleg_noch_datei_an(app_ctx, auth_client, stamm):
    vorher = _dateien(app_ctx)

    antwort = _sende(auth_client, _felder(
        stamm, '2025-12-31', '2025-01-01',
        file=(io.BytesIO(b'%PDF-1.4 test'), 'beleg.pdf')), 'multipart')

    _abgewiesen(antwort, '31.12.2025', '01.01.2025')
    assert CostInvoice.query.count() == 0
    assert InvoiceDocument.query.count() == 0
    assert _dateien(app_ctx) == vorher


def test_abgewiesenes_put_laesst_die_rechnung_wie_sie_war(auth_client, stamm):
    neu = _sende(auth_client, _felder(stamm, '2025-01-01', '2025-12-31'))
    assert neu.status_code == 201, neu.get_data(as_text=True)
    rechnung_id = neu.get_json()['id']

    antwort = _sende(auth_client, _felder(stamm, '2025-01-01', '2024-12-31', '900.00'),
                     pfad=f'/api/invoices/{rechnung_id}', methode='PUT')

    _abgewiesen(antwort, '01.01.2025', '31.12.2024')
    db.session.expire_all()
    rechnung = db.session.get(CostInvoice, rechnung_id)
    assert (rechnung.start_date, rechnung.end_date) == (date(2025, 1, 1), date(2025, 12, 31))
    assert rechnung.amount == Decimal('1200.00')


def test_ein_tag_vor_dem_beginn_reicht_fuer_die_absage(auth_client, stamm):
    antwort = _sende(auth_client, _felder(stamm, '2025-03-02', '2025-03-01'))

    _abgewiesen(antwort, '02.03.2025', '01.03.2025')
    assert CostInvoice.query.count() == 0


# --- Bestand --------------------------------------------------------------

def test_vertauschte_rechnung_im_bestand_bleibt_lesbar_und_berichtigbar(auth_client, stamm):
    rechnung_id = _vertauschte_im_bestand(stamm, 'ALT-1')
    pfad = f'/api/invoices/{rechnung_id}'

    liste = auth_client.get('/api/invoices')
    assert liste.status_code == 200
    assert [(r['id'], r['start_date'], r['end_date']) for r in liste.get_json()] == [
        (rechnung_id, '2025-12-31', '2025-01-01')]

    # Unverändert zurückschicken geht bewusst nicht: der Betrag fehlte weiter still.
    _abgewiesen(_sende(auth_client, _felder(stamm, '2025-12-31', '2025-01-01'),
                       pfad=pfad, methode='PUT'), '31.12.2025', '01.01.2025')

    berichtigt = _sende(auth_client, _felder(stamm, '2025-01-01', '2025-12-31'),
                        pfad=pfad, methode='PUT')
    assert berichtigt.status_code == 200, berichtigt.get_data(as_text=True)
    db.session.expire_all()
    rechnung = db.session.get(CostInvoice, rechnung_id)
    assert (rechnung.start_date, rechnung.end_date) == (date(2025, 1, 1), date(2025, 12, 31))


def test_vertauschte_rechnung_im_bestand_bleibt_loeschbar(auth_client, stamm):
    rechnung_id = _vertauschte_im_bestand(stamm, 'ALT-2')

    assert auth_client.delete(f'/api/invoices/{rechnung_id}').status_code == 200
    assert CostInvoice.query.count() == 0


# --- Gegenproben ----------------------------------------------------------

@pytest.mark.parametrize('beginn, ende', [
    pytest.param('2025-03-01', '2025-03-01', id='ein Tag'),
    pytest.param('2024-07-01', '2025-06-30', id='Jahreswechsel'),
])
def test_gueltige_zeitraeume_werden_weiter_gespeichert(auth_client, stamm, beginn, ende):
    antwort = _sende(auth_client, _felder(stamm, beginn, ende))

    assert antwort.status_code == 201, antwort.get_data(as_text=True)
    rechnung = db.session.get(CostInvoice, antwort.get_json()['id'])
    assert (rechnung.start_date.isoformat(), rechnung.end_date.isoformat()) == (beginn, ende)


@pytest.mark.parametrize('feld', ['start_date', 'end_date'])
@pytest.mark.parametrize('wert', ['', 'Silvester'])
def test_fehlendes_oder_unlesbares_datum_meldet_sein_eigenes_feld(auth_client, stamm, feld, wert):
    felder = _felder(stamm, '2025-01-01', '2025-12-31')
    felder[feld] = wert

    antwort = _sende(auth_client, felder)

    assert antwort.status_code == 400
    assert antwort.get_json()['feld'] == feld


def test_andere_meldungen_kommen_weiter_zuerst(auth_client, stamm):
    """Die Prüfung steht hinter allen anderen, deren Reihenfolge bleibt."""
    tarif = _sende(auth_client, _felder(stamm, '2025-12-31', '2025-01-01', preis_ht='0.30'))
    assert tarif.status_code == 400
    assert 'Tarifpreise gehören zusammen' in tarif.get_json()['error']

    ohne_kostenart = _felder(stamm, '2025-12-31', '2025-01-01')
    del ohne_kostenart['category_id']
    antwort = _sende(auth_client, ohne_kostenart)
    assert antwort.status_code == 400
    assert antwort.get_json()['feld'] == 'category_id'


# --- Oberfläche -----------------------------------------------------------

def _js(muster: str) -> str:
    treffer = re.search(muster, APP_JS.read_text(encoding='utf-8'), re.M)
    assert treffer, f'{muster} nicht in static/app.js gefunden'
    return treffer.group(0)


def _save_invoice() -> str:
    return _js(r'^async function saveInvoice\(\) \{[\s\S]*?\n\}')


def test_dialog_vergleicht_die_daten_vor_dem_absenden():
    rumpf = _save_invoice()
    zweig = re.search(r'if \(end < start\) \{([\s\S]*?)\n    \}', rumpf)
    assert zweig, 'saveInvoice vergleicht das Ende nicht mit dem Beginn'
    assert 'showError(' in zweig.group(1)
    assert "getElementById('invoice-end').focus()" in zweig.group(1)
    assert 'return;' in zweig.group(1)
    assert rumpf.index('Pflichtfelder fehlen.') < zweig.start() < rumpf.index('fetch(')


def _dialog_speichern(beginn: str, ende: str) -> dict:
    """Führt ``saveInvoice`` mit einem nachgebauten Formular aus."""
    eingaben = {'invoice-category': '1', 'invoice-property': '2', 'invoice-provider': '3',
                'invoice-amount': '1200.00', 'invoice-start': beginn, 'invoice-end': ende}
    code = (
        f'const eingaben = {json.dumps(eingaben)};\n'
        'const felder = {}, fehler = [], anfragen = [], fokus = []; let zu = 0;\n'
        'const document = { getElementById: id => (felder[id] = felder[id] || {\n'
        '    value: eingaben[id] || "", files: [], checked: false,\n'
        '    focus: () => fokus.push(id), closest: () => null }) };\n'
        'class FormData { append() {} }\n'
        'const showError = t => fehler.push(t), showSuccess = () => {};\n'
        'const serverFehler = async () => new Error("server"), meldungZu = (e, t) => t;\n'
        'const closeAddInvoiceModal = () => { zu += 1; }, fetchInvoices = () => {};\n'
        'let kostenAnsicht = "";\n'
        'const fetch = async (url, opt) => { anfragen.push(opt.method + " " + url);\n'
        '    return { ok: true, json: async () => ({ id: 1 }) }; };\n'
        + _js(r'^const datumText = .*$') + '\n' + _save_invoice() + '\n'
        '(async () => { await saveInvoice();\n'
        '    console.log(JSON.stringify({ fehler, anfragen, fokus, zu,\n'
        '        start: felder["invoice-start"].value, ende: felder["invoice-end"].value }));\n'
        '})();')
    lauf = subprocess.run(['node', '-e', code], capture_output=True, text=True,
                          timeout=30, check=False)
    assert lauf.returncode == 0, lauf.stderr
    return json.loads(lauf.stdout.strip().splitlines()[-1])


@braucht_node
def test_dialog_meldet_den_vertauschten_zeitraum_und_bleibt_offen():
    ergebnis = _dialog_speichern('2025-12-31', '2025-01-01')

    assert ergebnis['anfragen'] == [], 'der vertauschte Zeitraum ging an den Server'
    assert len(ergebnis['fehler']) == 1
    assert '31.12.2025' in ergebnis['fehler'][0] and '01.01.2025' in ergebnis['fehler'][0]
    assert ergebnis['fokus'] == ['invoice-end']
    assert ergebnis['zu'] == 0
    assert (ergebnis['start'], ergebnis['ende']) == ('2025-12-31', '2025-01-01')


@braucht_node
@pytest.mark.parametrize('beginn, ende', [('2025-03-01', '2025-03-01'),
                                          ('2024-07-01', '2025-06-30')])
def test_dialog_schickt_gueltige_zeitraeume_weiter_ab(beginn, ende):
    ergebnis = _dialog_speichern(beginn, ende)

    assert ergebnis['fehler'] == []
    assert ergebnis['anfragen'] == ['POST /api/invoices']
    assert ergebnis['zu'] == 1
