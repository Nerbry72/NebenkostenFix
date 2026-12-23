"""Frist-Texte in Hilfe, Glossar, Jahresansicht und Korrektur-Vorschau.

Nach dem Fristende (§ 556 Abs. 3 BGB) ist eine Nachzahlung nur grundsätzlich
ausgeschlossen: § 556 Abs. 3 S. 3 BGB nimmt den Fall aus, dass der Vermieter
die Verspätung nicht zu vertreten hat. Jede Stelle, die das Fristende
erklärt, nennt diese Ausnahme und das Guthaben.

``frist_ende()`` liefert den letzten Tag, an dem die Abrechnung noch
rechtzeitig ist. Ein Satz „endete am <frist_ende>“ läse sich, als sei die
Frist an diesem Tag schon vorbei; deshalb heißt es überall wie in
``nebenkostenfix/frist.py`` „endete mit Ablauf des …“.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from nebenkostenfix import hilfe

WURZEL = Path(__file__).resolve().parents[1]
AUSNAHME = 'es sei denn, Sie haben die Verspätung nicht zu vertreten'


def _ein_absatz(text: str) -> str:
    return re.sub(r'\s+', ' ', text)


def _nennt_ausnahme(text: str) -> None:
    text = _ein_absatz(text)
    assert AUSNAHME in text, text
    assert 'grundsätzlich nicht mehr verlangen' in text, text
    assert '§ 556 Abs. 3 S. 3 BGB' in text, text
    assert 'ein Guthaben müssen Sie trotzdem auszahlen' in text, text
    assert 'keine Nachzahlung mehr verlangen' not in text, text


def _glossarsatz(text: str) -> str:
    for zeile in text.splitlines():
        if zeile.startswith('| abrechnungsfrist |'):
            return zeile
    raise AssertionError('Begriff abrechnungsfrist fehlt im Glossar')


def test_glossar_nennt_die_ausnahme():
    glossar = (WURZEL / 'docs' / 'glossar.md').read_text(encoding='utf-8')
    _nennt_ausnahme(_glossarsatz(glossar))


def test_hilfe_begriffe_json_nennt_die_ausnahme():
    begriffe = json.loads((WURZEL / 'static' / 'hilfe-begriffe.json').read_text(encoding='utf-8'))
    satz = next(b['satz'] for b in begriffe if b['schluessel'] == 'abrechnungsfrist')
    _nennt_ausnahme(satz)


def test_kurzanleitung_schritt_frist_nennt_die_ausnahme():
    titel, absaetze = next(s for s in hilfe.KURZANLEITUNG if 'die Frist' in s[0])
    _nennt_ausnahme(' '.join(absaetze))


def test_hilfeseite_fristen_nennt_die_ausnahme():
    seite = (WURZEL / 'static' / 'index.html').read_text(encoding='utf-8')
    treffer = re.search(r'Welche Fristen gelten\?</h4>\s*<p class="karten-text">(.*?)</p>',
                        seite, re.S)
    assert treffer, 'Hilfe „Welche Fristen gelten?“ nicht gefunden'
    _nennt_ausnahme(treffer.group(1))


def test_jahresansicht_sagt_endete_mit_ablauf():
    skript = (WURZEL / 'static' / 'app.js').read_text(encoding='utf-8')
    fn = re.search(r'function jahrFristZeigen\(\) \{.*?\n\}', skript, re.S)
    assert fn, 'jahrFristZeigen nicht gefunden'
    assert 'endete mit Ablauf des ${ende}. Eine Nachzahlung' in fn.group(0)
    assert 'endete am' not in fn.group(0)


def test_zustellung_gemeldet_nennt_die_abrechnungsfrist_je_nach_stand():
    """Der Block „Zustellung gemeldet“ sagt vor und am Fristende „bis
    einschließlich“, erst danach „endete mit Ablauf des“, und nutzt den
    Begriff aus dem Glossar. Den Wechsel am Grenztag prüft der Rauchtest."""
    skript = (WURZEL / 'static' / 'app.js').read_text(encoding='utf-8')
    fn = re.search(r'function berichtZustellungsBlock\(.*?\n\}', skript, re.S)
    assert fn, 'berichtZustellungsBlock nicht gefunden'
    block = _ein_absatz(fn.group(0))
    assert 'Abrechnungsfrist bis einschließlich' in block
    assert 'Abrechnungsfrist endete mit Ablauf des' in block
    assert 'Nachforderungsfrist' not in block


# Die Korrektur-Vorschau prüft tests/test_korrektur_vorschau.py über den
# Endpunkt (test_zulasten_nach_fristende_warnt).
