"""Die Sicherung muss auch aus einem Datenordner mit ``#`` oder ``%`` gelingen.

``backup`` öffnet die Datenbank über eine SQLite-URI und setzte den Pfad roh
ein. In einer URI beginnt mit ``#`` das Fragment: SQLite sieht nur den Teil
davor und auch ``?mode=ro`` nicht mehr, öffnet also eine andere, leere Datei.
``%20`` liest es als Leerzeichen. Mit ``#`` und einem einzelnen ``%`` arbeitet
die App selbst normal (SQLAlchemy öffnet den Pfad, nicht die URI).

Dazu die beiden Netze darunter: Eine Kopie ohne jede Tabelle wird nicht als
Sicherung ausgegeben, und ein schon entstandenes leeres Paket ersetzt beim
Einspielen keinen Bestand.
"""

import hashlib
import json
import os
import sqlite3
import sys
import zipfile
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote

import pytest
import sqlalchemy

from nebenkostenfix import backup

HAUS = 'Testhaus Nachtweg'
MIETER = 'Mieter Eins'
BELEG = b'%PDF-1.4 test'
SOLL = {'haus': [(HAUS,)], 'mieter': [(MIETER, '2024-01-01')],
        'zahlung': [(Decimal('80.00'), '2024-01-03')]}


# --- Hilfen ----------------------------------------------------------------


@pytest.fixture
def instanz(app_ctx, tmp_path, monkeypatch):
    """Stellt die Anwendung auf einen eigenen Datenordner mit kleinem Bestand.

    Nicht nur die Adresse in der Konfiguration: Das Einspielen wandert und
    prüft über ``db.engine``, also zeigt auch die Engine dorthin.
    """
    from flask_migrate import stamp

    from nebenkostenfix.models import (
        Apartment, InvoiceDocument, Payment, Property, Tenant, db)

    maschinen = []

    def aufbauen(ordnername):
        ordner = tmp_path / ordnername
        belege = ordner / 'belege'
        belege.mkdir(parents=True)
        adresse = f'sqlite:///{ordner / "nebenkosten.db"}'
        db.session.remove()
        monkeypatch.setenv('DATA_DIR', str(ordner))
        monkeypatch.setenv('NAS_MOUNT_PATH', str(belege))
        monkeypatch.setitem(app_ctx.app.config, 'SQLALCHEMY_DATABASE_URI', adresse)
        # URL.create statt der Adresse als Text: SQLAlchemy dekodiert %20 im
        # Text selbst und suchte „Haus Eins“. Hier geht es um backup.
        maschinen.append(sqlalchemy.create_engine(
            sqlalchemy.URL.create('sqlite', database=str(ordner / 'nebenkosten.db'))))
        monkeypatch.setitem(db.engines, None, maschinen[-1])

        db.create_all()
        app_ctx.seed_database()
        stamp(revision='head')
        haus = Property(name=HAUS, is_standalone=False)
        db.session.add(haus)
        db.session.flush()
        wohnung = Apartment(property_id=haus.id, name='W1', sqm=50.0)
        db.session.add(wohnung)
        db.session.flush()
        mieter = Tenant(apartment_id=wohnung.id, name=MIETER, move_in_date=date(2024, 1, 1))
        db.session.add(mieter)
        db.session.flush()
        db.session.add(Payment(tenant_id=mieter.id, amount=Decimal('80.00'),
                               payment_date=date(2024, 1, 3),
                               type='Nebenkostenvorauszahlung'))
        db.session.add(InvoiceDocument(property_id=haus.id, filename='gas.pdf',
                                       document_path='gas.pdf'))
        db.session.commit()
        (belege / 'gas.pdf').write_bytes(BELEG)
        # Die Anwendung arbeitet wirklich in diesem Ordner.
        assert (ordner / 'nebenkosten.db').is_file()
        return app_ctx.app

    yield aufbauen
    db.session.remove()
    for maschine in maschinen:
        maschine.dispose()


def _sichern(app, ziel: Path) -> Path:
    try:
        return backup.sicherung_erstellen(app, ziel)
    except (sqlite3.Error, backup.SicherungsFehler) as fehler:
        pytest.fail(f'Keine Sicherung aus {backup.datenbankpfad(app).parent.name!r}: {fehler}')


def _bestand(datei: Path) -> dict:
    """Haus, Mieter und Zahlung aus einer SQLite-Datei, ohne den Weg über
    ``backup``: ``sqlite3.connect`` nimmt hier den Pfad, keine URI."""
    with closing(sqlite3.connect(datei)) as verbindung:
        tabellen = {z[0] for z in verbindung.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        assert 'properties' in tabellen, 'Die Datenbank enthält keine Tabellen.'
        return {
            'haus': verbindung.execute('SELECT name FROM properties').fetchall(),
            'mieter': verbindung.execute(
                'SELECT name, move_in_date FROM tenants').fetchall(),
            'zahlung': [(Decimal(str(betrag)), tag) for betrag, tag in verbindung.execute(
                'SELECT amount, payment_date FROM payments')],
        }


def _zeilen(datei: Path) -> dict:
    with closing(sqlite3.connect(datei)) as verbindung:
        namen = [z[0] for z in verbindung.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version'")]
        return {name: verbindung.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                for name in namen}


def _auspacken(archiv: Path, ziel: Path) -> Path:
    with zipfile.ZipFile(archiv) as paket:
        ziel.write_bytes(paket.read(backup.DB_IM_ARCHIV))
    return ziel


def _ohne_tabellen(_quelle, ziel) -> None:
    """Was der Fehler hinterließ: die Kopie einer leeren Datenbank."""
    with closing(sqlite3.connect(':memory:')) as leer, \
            closing(sqlite3.connect(ziel)) as kopie:
        leer.backup(kopie)


# --- Sichern aus Ordnern mit Sonderzeichen ---------------------------------


def test_sicherung_aus_ordner_mit_raute_enthaelt_den_bestand(app_ctx, tmp_path, monkeypatch):
    from flask_migrate import stamp

    from nebenkostenfix.models import Property, db

    stamp(revision='head')
    db.session.add(Property(name='Musterhaus Lindenstraße'))
    db.session.commit()

    ordner = tmp_path / 'Haus #1'
    ordner.mkdir()
    datei = ordner / 'nebenkosten.db'
    with closing(sqlite3.connect(backup.datenbankpfad(app_ctx.app))) as quelle, \
            closing(sqlite3.connect(datei)) as kopie:
        quelle.backup(kopie)
    adresse = f'sqlite:///{datei}'

    # Gegenprobe: Die Anwendung kann mit diesem Pfad arbeiten.
    maschine = sqlalchemy.create_engine(adresse)
    with maschine.connect() as verbindung:
        assert verbindung.execute(
            sqlalchemy.text('SELECT name FROM properties')).scalars().all() == [
                'Musterhaus Lindenstraße']
    maschine.dispose()

    monkeypatch.setitem(app_ctx.app.config, 'SQLALCHEMY_DATABASE_URI', adresse)
    archiv, grund = None, None
    try:
        archiv = backup.sicherung_erstellen(app_ctx.app, tmp_path / 'ziel')
    except Exception as fehler:  # jeder Abbruch heißt: keine Sicherung
        grund = f'{type(fehler).__name__}: {fehler}'
    assert archiv is not None, f'Keine Sicherung aus dem Ordner „Haus #1“: {grund}'

    with zipfile.ZipFile(archiv) as paket:
        gesichert = tmp_path / 'gesichert.db'
        gesichert.write_bytes(paket.read(backup.DB_IM_ARCHIV))
    with closing(sqlite3.connect(gesichert)) as verbindung:
        tabellen = {z[0] for z in verbindung.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        assert 'properties' in tabellen, (
            'Die Sicherung meldet Erfolg, enthält aber eine leere Datenbank.')
        assert verbindung.execute('SELECT name FROM properties').fetchall() == [
            ('Musterhaus Lindenstraße',)]


@pytest.mark.parametrize('ordnername', [
    'Haus #1', 'Haus%20Eins', '100% Miete', 'Müller #2 %23'])
def test_sicherung_enthaelt_genau_den_bestand(instanz, tmp_path, ordnername):
    app = instanz(ordnername)
    quelle = backup.datenbankpfad(app)

    archiv = _sichern(app, tmp_path / 'ziel')

    assert _bestand(_auspacken(archiv, tmp_path / 'gesichert.db')) == SOLL
    manifest = backup.manifest_lesen(archiv)
    assert manifest['zaehlwerte'] == _zeilen(quelle)
    assert manifest['zaehlwerte']['payments'] == 1


def test_neben_dem_datenordner_entsteht_keine_fremde_datei(instanz, tmp_path):
    app = instanz('Haus #1')
    ziel = tmp_path / 'ziel'
    ziel.mkdir()
    vorher = sorted(p.name for p in tmp_path.iterdir())

    _sichern(app, ziel)

    assert sorted(p.name for p in tmp_path.iterdir()) == vorher


def test_zaehlen_und_pruefen_lesen_die_genannte_datei(tmp_path):
    ordner = tmp_path / 'Haus #1'
    ordner.mkdir()
    datei = ordner / 'klein.db'
    with closing(sqlite3.connect(datei)) as verbindung:
        verbindung.execute('CREATE TABLE posten (id INTEGER PRIMARY KEY)')
        verbindung.executemany('INSERT INTO posten VALUES (?)', [(1,), (2,), (3,)])
        verbindung.commit()

    assert backup.zaehlwerte(datei) == {'posten': 3}
    backup._datenbank_pruefen(datei)

    datei.write_bytes(b'SQLite format 3\x00' + b'\xff' * 4080)
    with pytest.raises(backup.SicherungsFehler, match='Datenbank im Archiv'):
        backup._datenbank_pruefen(datei)


@pytest.mark.parametrize('ordnername', ['Haus #1', 'daten'])
def test_rundlauf_sichern_und_einspielen(instanz, tmp_path, ordnername):
    """``daten`` ist die Gegenprobe: Ein gewöhnlicher Ordner verhält sich
    wie bisher."""
    from nebenkostenfix.models import Property, db

    app = instanz(ordnername)
    quelle = backup.datenbankpfad(app)
    archiv = _sichern(app, tmp_path / 'ziel')
    assert _bestand(_auspacken(archiv, tmp_path / 'gesichert.db')) == SOLL
    Property.query.one().name = 'Umbenanntes Haus'
    db.session.commit()
    (backup.belegwurzel() / 'gas.pdf').unlink()

    bericht = backup.sicherung_einspielen(app, archiv)

    assert _bestand(quelle) == SOLL
    assert (backup.belegwurzel() / 'gas.pdf').read_bytes() == BELEG
    assert bericht['fehlende_verweise'] == []
    rueckweg = _auspacken(Path(bericht['sicherheitskopie']), tmp_path / 'rueckweg.db')
    assert _bestand(rueckweg) == {**SOLL, 'haus': [('Umbenanntes Haus',)]}


# --- Keine stille Leersicherung --------------------------------------------


def test_kopie_ohne_tabellen_bricht_das_sichern_ab(instanz, tmp_path, monkeypatch):
    app = instanz('daten')
    ziel = tmp_path / 'ziel'
    monkeypatch.setattr(backup, '_datenbank_ziehen', _ohne_tabellen)

    with pytest.raises(backup.SicherungsFehler, match='keine Daten'):
        backup.sicherung_erstellen(app, ziel)

    assert list(ziel.iterdir()) == []


def test_einspielen_ueber_eine_leere_datei_geht_weiter(instanz, tmp_path):
    """Eine Quelldatei mit 0 Bytes hat nichts zu verlieren: Die
    Sicherheitskopie davor darf das Einspielen nicht verhindern."""
    from nebenkostenfix.models import db

    app = instanz('daten')
    quelle = backup.datenbankpfad(app)
    archiv = _sichern(app, tmp_path / 'ziel')
    db.session.remove()
    db.engine.dispose()
    for beiwerk in ('-wal', '-shm'):
        quelle.with_name(quelle.name + beiwerk).unlink(missing_ok=True)
    quelle.write_bytes(b'')

    bericht = backup.sicherung_einspielen(app, archiv)

    assert Path(bericht['sicherheitskopie']).is_file()
    assert _bestand(quelle) == SOLL


def test_leeres_paket_ersetzt_keinen_bestand(instanz, tmp_path):
    """Pakete, die der Fehler schon erzeugt hat: Manifest und Prüfsummen
    stimmen, nur die Datenbank ist leer."""
    app = instanz('daten')
    quelle = backup.datenbankpfad(app)
    archiv = _sichern(app, tmp_path / 'ziel')
    leer = tmp_path / 'leer.db'
    _ohne_tabellen(None, leer)
    with zipfile.ZipFile(archiv) as paket:
        inhalt = {name: paket.read(name) for name in paket.namelist()}
    inhalt[backup.DB_IM_ARCHIV] = leer.read_bytes()
    manifest = json.loads(inhalt[backup.MANIFEST_NAME])
    manifest['datenbank'].update(
        groesse=leer.stat().st_size, sha256=hashlib.sha256(leer.read_bytes()).hexdigest())
    manifest['zaehlwerte'] = {}
    inhalt[backup.MANIFEST_NAME] = json.dumps(manifest).encode()
    ablage = tmp_path / 'alt'
    ablage.mkdir()
    with zipfile.ZipFile(ablage / 'sicherung-leer.nkfix', 'w') as paket:
        for name, daten in inhalt.items():
            paket.writestr(name, daten)

    with pytest.raises(backup.SicherungsFehler, match='enthält keine Daten.*nichts eingespielt'):
        backup.sicherung_einspielen(app, ablage / 'sicherung-leer.nkfix')

    assert _bestand(quelle) == SOLL
    assert (backup.belegwurzel() / 'gas.pdf').read_bytes() == BELEG
    # Abgelehnt vor der Sicherheitskopie, nicht erst danach.
    assert [p.name for p in ablage.iterdir()] == ['sicherung-leer.nkfix']


# --- Der Helfer ------------------------------------------------------------


def test_helfer_oeffnet_nur_lesend(tmp_path):
    datei = tmp_path / 'Haus #1.db'
    with closing(sqlite3.connect(datei)) as verbindung:
        verbindung.execute('CREATE TABLE posten (id INTEGER)')
        verbindung.commit()

    with closing(backup._nur_lesend(datei)) as verbindung:
        with pytest.raises(sqlite3.OperationalError, match='readonly'):
            verbindung.execute('INSERT INTO posten VALUES (1)')

    with pytest.raises(sqlite3.OperationalError):
        backup._nur_lesend(tmp_path / 'fehlt #2.db')
    assert [p.name for p in tmp_path.iterdir()] == ['Haus #1.db']


def test_netzwerkpfad_wird_nicht_zum_servernamen(monkeypatch):
    """``file://server/...`` lehnt SQLite ab; der Pfad einer Windows-Freigabe
    muss als Pfad ankommen. Reine Textprüfung, ohne Netz."""
    aufrufe = []
    pfad = '\\\\server\\freigabe\\nk.db'
    with monkeypatch.context() as ersatz:
        ersatz.setattr(backup.sqlite3, 'connect',
                       lambda adresse, **optionen: aufrufe.append((adresse, optionen)))
        backup._nur_lesend(pfad)

    [(adresse, optionen)] = aufrufe
    assert optionen == {'uri': True}
    assert not adresse.startswith('file://')
    kodiert, _, abfrage = adresse.removeprefix('file:').partition('?')
    assert unquote(kodiert) == pfad
    assert abfrage == 'mode=ro'


@pytest.mark.skipif(sys.platform != 'linux', reason='Nur Linux erlaubt solche Dateinamen.')
def test_ordnername_ohne_gueltiges_utf8(tmp_path):
    """Alte Freigaben tragen Umlaute in Latin-1. Das ging bisher und muss
    trotz der Kodierung weiter gehen."""
    ordner = tmp_path / os.fsdecode(b'M\xfcller')
    ordner.mkdir()
    datei = ordner / 'nk.db'
    with closing(sqlite3.connect(datei)) as verbindung:
        verbindung.execute('CREATE TABLE posten (id INTEGER)')
        verbindung.commit()

    assert backup.zaehlwerte(datei) == {'posten': 0}
