"""Einstellungen → Konto → „Zweites Konto anlegen“ fragt das eigene Passwort ab.

Der Server verlangt beim Anlegen das Passwort des angemeldeten Kontos im Feld
``eigenes_passwort`` (siehe ``tests/test_nacht_zweites_konto_ohne_passwort.py``).
Die Oberfläche muss es abfragen, mitschicken, ein leeres Feld vorab melden und
es nach dem Anlegen leeren. Muster wie ``tests/test_zugriffsschluessel_oberflaeche.py``:
der echte Funktionsrumpf aus ``app.js`` läuft in node gegen ein Mini-DOM.
Alle Werte sind erfunden.
"""

from __future__ import annotations

import re

from tests.test_zugriffsschluessel_oberflaeche import (
    DOM,
    SEITE,
    _funktionsrumpf,
    _node,
    braucht_node,
)


def _bereich() -> str:
    beginn = SEITE.index('id="zweites-konto-bereich"')
    return SEITE[beginn:SEITE.index('id="btn-konto-anlegen"', beginn)]


def test_das_formular_fragt_das_eigene_passwort_ab():
    bereich = _bereich()
    feld = re.search(r'<input[^>]*id="konto-neu-bestaetigung"[^>]*>', bereich)
    assert feld, 'Feld für das eigene Passwort fehlt'
    assert 'type="password"' in feld.group(0)
    assert 'autocomplete="current-password"' in feld.group(0)
    beschriftung = re.search(r'<label for="konto-neu-bestaetigung">([^<]+)</label>', bereich)
    assert beschriftung, 'Feld ohne Beschriftung'
    assert 'eigenes Passwort' in beschriftung.group(1)


_ANLEGEN = '''
let geladen = 0; const ladeKonten = () => { geladen++; };
const gesendet = [];
const fetch = async (pfad, opt) => { gesendet.push([pfad, opt.method, JSON.parse(opt.body)]);
    return { ok: true, json: async () => ({ username: 'fiktive-partnerin' }) }; };
document.getElementById('konto-neu-name').value = '  fiktive-partnerin  ';
document.getElementById('konto-neu-passwort').value = 'lang-passwort-2';
'''


def _ergebnis() -> str:
    return '''
zweitesKontoAnlegen().then(() => console.log(JSON.stringify({
    gesendet, geladen, meldungen,
    name: elemente['konto-neu-name'].value,
    passwort: elemente['konto-neu-passwort'].value,
    eigenes: (elemente['konto-neu-bestaetigung'] || {}).value })));
'''


@braucht_node
def test_anlegen_schickt_das_eigene_passwort_mit_und_leert_die_felder():
    code = DOM + _funktionsrumpf('zweitesKontoAnlegen') + _ANLEGEN + '''
document.getElementById('konto-neu-bestaetigung').value = 'fiktives-eigenes-1';
''' + _ergebnis()
    erg = _node(code)
    assert erg['gesendet'] == [['/api/konten', 'POST', {
        'username': 'fiktive-partnerin', 'password': 'lang-passwort-2',
        'eigenes_passwort': 'fiktives-eigenes-1'}]]
    assert erg['meldungen'][0][0] == 'ok'
    assert (erg['name'], erg['passwort'], erg['eigenes']) == ('', '', '')
    assert erg['geladen'] == 1


@braucht_node
def test_leeres_eigenes_passwort_wird_vorab_gemeldet():
    code = DOM + _funktionsrumpf('zweitesKontoAnlegen') + _ANLEGEN + _ergebnis()
    erg = _node(code)
    assert erg['gesendet'] == []
    assert erg['meldungen'] == [['fehler', 'Bitte bestätigen Sie mit Ihrem eigenen Passwort.']]
    assert erg['passwort'] == 'lang-passwort-2'


_STUB_SERVERFEHLER = "const serverFehler = async (r) => new Error(r.fehler || 'fehler');\n"
_STUB_MELDUNGZU = "const meldungZu = (e, t) => t;\n"


@braucht_node
def test_ablehnung_des_servers_erscheint_als_fehler():
    # Die echten serverFehler und meldungZu aus app.js statt der Stubs: nur so
    # ist belegt, dass der Satz des Servers beim Nutzer ankommt.
    assert _STUB_SERVERFEHLER in DOM and _STUB_MELDUNGZU in DOM
    dom = DOM.replace(_STUB_SERVERFEHLER, '').replace(_STUB_MELDUNGZU, '')
    code = dom + _funktionsrumpf('serverFehler') + _funktionsrumpf('meldungZu') \
        + _funktionsrumpf('zweitesKontoAnlegen') + '''
let geladen = 0; const ladeKonten = () => { geladen++; };
const gesendet = [];
const fetch = async (pfad, opt) => { gesendet.push(JSON.parse(opt.body));
    return { ok: false, status: 403,
             json: async () => ({ error: 'Ihr eigenes Passwort stimmt nicht.' }) }; };
document.getElementById('konto-neu-name').value = 'fiktive-partnerin';
document.getElementById('konto-neu-passwort').value = 'lang-passwort-2';
document.getElementById('konto-neu-bestaetigung').value = 'falsch-falsch-1';
''' + _ergebnis()
    erg = _node(code)
    assert erg['gesendet'][0].get('eigenes_passwort') == 'falsch-falsch-1'
    assert erg['meldungen'] == [['fehler', 'Ihr eigenes Passwort stimmt nicht.']]
    assert erg['geladen'] == 0
    assert erg['name'] == 'fiktive-partnerin'
