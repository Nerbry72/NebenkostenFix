"""Konto: ein zweites Konto ließ sich ohne das eigene Passwort anlegen.

`konto_passwort_aendern` verlangt das alte Passwort, damit, so der Docstring,
„wer eine offene Sitzung uebernimmt, [...] damit nicht den Zugang dauerhaft
uebernehmen koennen“ soll. `anmeldung_ausschalten` begründet seine
Passwortbestätigung ebenso: „die Sitzung allein beweist nicht, dass hier der
richtige Nutzer sitzt“.

POST /api/konten fragte dagegen nicht nach dem Passwort. Mit einer
übernommenen Sitzung legte man sich ein eigenes Konto mit eigenem Passwort
an. Ein späterer Passwortwechsel des Inhabers beendet nur dessen andere
Sitzungen, das fremde Konto blieb. Der Zugang war damit dauerhaft
übernommen.

Jetzt verlangt die Route das Passwort des angemeldeten Kontos im Feld
``eigenes_passwort``. Ein falsches zählt im Anmeldeschutz wie bei
/api/konto/passwort und /api/anmeldung/aus. Alle Daten hier sind erfunden.
"""
import pytest

from tests.conftest import TEST_PASSWORD, TEST_USER

PFAD = "/api/konten"
EINDRINGLING = "fiktiver-eindringling"
EINDRINGLING_PASSWORT = "fiktives-eigenes-passwort"
FALSCH = "falsch-falsch-1"
FEHLTEXT = "Ihr eigenes Passwort stimmt nicht."


def _anlegen(client, **bestaetigung):
    daten = {"username": EINDRINGLING, "password": EINDRINGLING_PASSWORT}
    daten.update(bestaetigung)
    return client.post(PFAD, json=daten)


def _konto_da(name=EINDRINGLING):
    from nebenkostenfix.models import User
    return User.query.filter_by(username=name).first() is not None


# --- Ohne Bestätigung kein Konto ---------------------------------------------------

def test_zweites_konto_braucht_passwortbestaetigung(auth_client, app_ctx):
    # Nur die Sitzung, keine Bestätigung mit dem Passwort des Inhabers.
    res = _anlegen(auth_client)

    assert res.status_code == 403, (
        f"Konto ohne Passwortbestätigung angelegt (Status {res.status_code})")
    assert res.get_json()["error"] == FEHLTEXT
    assert not _konto_da()


def test_falsches_eigenes_passwort_legt_kein_konto_an(auth_client, app_ctx):
    res = _anlegen(auth_client, eigenes_passwort=FALSCH)

    assert res.status_code == 403
    assert res.get_json()["error"] == FEHLTEXT
    assert not _konto_da()


@pytest.mark.parametrize("wert", [
    12345,
    [TEST_PASSWORD],
    {"passwort": TEST_PASSWORD},
    True,
    None,
    "",
])
def test_eigenes_passwort_kein_text_ist_falsch_nicht_500(auth_client, app_ctx, wert):
    """Zahl, Liste oder Objekt im Feld ergeben 403 wie ein falsches
    Passwort, keinen Serverfehler."""
    res = _anlegen(auth_client, eigenes_passwort=wert)

    assert res.status_code == 403, res.get_data(as_text=True)
    assert res.get_json()["error"] == FEHLTEXT
    assert not _konto_da()


def test_falsches_eigenes_passwort_zaehlt_im_anmeldeschutz(auth_client, app_ctx):
    """Wie bei /api/konto/passwort: nach der Grenze ist gesperrt, auch mit
    dem richtigen Passwort, und die Anmeldung des Kontos gleich mit."""
    from nebenkostenfix import anmeldeschutz

    for _ in range(anmeldeschutz.GRENZE_KONTO):
        assert _anlegen(auth_client, eigenes_passwort=FALSCH).status_code == 403

    gesperrt = _anlegen(auth_client, eigenes_passwort=TEST_PASSWORD)
    assert gesperrt.status_code == 429
    assert gesperrt.get_json()["code"] == "anmeldung_gesperrt"
    assert int(gesperrt.headers["Retry-After"]) > 0
    assert not _konto_da()

    anmeldung = app_ctx.app.test_client().post("/login", json={
        "username": TEST_USER, "password": TEST_PASSWORD})
    assert anmeldung.status_code == 429


@pytest.mark.parametrize("bestaetigung", [{}, {"eigenes_passwort": FALSCH}])
def test_fremdes_konto_ueberlebt_passwortwechsel_nicht_unbemerkt(
        auth_client, app_ctx, bestaetigung):
    """Ablauf aus Sicht des Angreifers: Konto anlegen, der Inhaber wechselt
    sein Passwort, der Angreifer meldet sich trotzdem wieder an."""
    angelegt = _anlegen(auth_client, **bestaetigung)
    assert angelegt.status_code == 403
    # Inhaber bemerkt etwas und wechselt das Passwort.
    wechsel = auth_client.put("/api/konto/passwort", json={
        "altes_passwort": TEST_PASSWORD,
        "neues_passwort": "neues-fiktives-passwort-9",
    })
    assert wechsel.status_code == 200, wechsel.get_data(as_text=True)
    fremd = app_ctx.app.test_client()
    wieder = fremd.post("/login", json={
        "username": EINDRINGLING,
        "password": EINDRINGLING_PASSWORT,
    })
    assert wieder.status_code == 401, (
        "Mit einer übernommenen Sitzung angelegtes Konto meldet sich nach dem "
        f"Passwortwechsel von {TEST_USER!r} weiter an")


# --- Gegenproben: was vorher galt, gilt weiter --------------------------------------

def test_mit_richtigem_eigenem_passwort_wie_bisher(auth_client, app_ctx):
    res = _anlegen(auth_client, eigenes_passwort=TEST_PASSWORD)

    assert res.status_code == 201, res.get_data(as_text=True)
    assert res.get_json() == {"username": EINDRINGLING}
    neu = app_ctx.app.test_client().post("/login", json={
        "username": EINDRINGLING, "password": EINDRINGLING_PASSWORT})
    assert neu.status_code == 200


def test_drittes_konto_bleibt_abgewiesen(auth_client, app_ctx):
    from nebenkostenfix.models import User

    assert _anlegen(auth_client, eigenes_passwort=TEST_PASSWORD).status_code == 201
    dritt = auth_client.post(PFAD, json={
        "username": "fiktiver-dritter", "password": "lang-passwort-3",
        "eigenes_passwort": TEST_PASSWORD})
    assert dritt.status_code == 400
    assert dritt.get_json()["error"].startswith("Zwei Konten reichen")
    assert User.query.count() == 2


def test_name_und_passwort_werden_weiter_geprueft(auth_client, app_ctx):
    from nebenkostenfix.models import User

    kurz = auth_client.post(PFAD, json={
        "username": EINDRINGLING, "password": "kurz",
        "eigenes_passwort": TEST_PASSWORD})
    assert kurz.status_code == 400
    assert "mindestens 10 Zeichen" in kurz.get_json()["error"]
    doppelt = auth_client.post(PFAD, json={
        "username": TEST_USER, "password": EINDRINGLING_PASSWORT,
        "eigenes_passwort": TEST_PASSWORD})
    assert doppelt.status_code == 400
    assert "gibt es schon" in doppelt.get_json()["error"]
    leer = auth_client.post(PFAD, json={
        "username": "   ", "password": EINDRINGLING_PASSWORT,
        "eigenes_passwort": TEST_PASSWORD})
    assert leer.status_code == 400
    assert User.query.count() == 1


def test_ohne_anmeldung_weiter_401(anon_client, app_ctx):
    res = _anlegen(anon_client, eigenes_passwort=TEST_PASSWORD)
    assert res.status_code == 401
    assert not _konto_da()


def test_route_lehnt_selbst_ab_wenn_niemand_angemeldet_ist(auth_client, app_ctx, monkeypatch):
    """Die Route verlässt sich nicht allein auf die Sperre vor jeder Anfrage:
    liefert ``current_user`` in der Route niemanden (etwa weil die Sitzung
    dazwischen endete), antwortet sie selbst mit 401 statt abzustürzen."""
    from nebenkostenfix import auth

    echt = auth.current_user
    aufrufe = []

    def erst_da_dann_weg():
        # Der erste Aufruf ist die Sperre vor der Anfrage, der zweite die Route.
        nutzer = echt() if not aufrufe else None
        aufrufe.append(nutzer is not None)
        return nutzer

    monkeypatch.setattr(auth, "current_user", erst_da_dann_weg)
    res = _anlegen(auth_client, eigenes_passwort=TEST_PASSWORD)

    assert res.status_code == 401, res.get_data(as_text=True)
    assert res.get_json()["code"] == "auth_required"
    # Die Sperre ließ durch, erst die Route lehnte ab.
    assert aufrufe == [True, False]
    assert not _konto_da()


def test_offener_modus_weiter_409(app_ctx, monkeypatch, tmp_path):
    from nebenkostenfix import datenordner
    monkeypatch.setattr(datenordner, "datenordner", lambda: tmp_path)
    monkeypatch.setitem(app_ctx.app.config, "DESKTOP", True)

    res = _anlegen(app_ctx.app.test_client(), eigenes_passwort=TEST_PASSWORD)
    assert res.status_code == 409
    assert not _konto_da()


def test_zugriffsschluessel_weiter_403(auth_client, anon_client, app_ctx):
    neu = auth_client.post("/api/zugriffsschluessel", json={
        "name": "Fiktives Skript", "umfang": "erfassen"})
    assert neu.status_code == 201, neu.get_data(as_text=True)
    kopf = {"Authorization": f"Bearer {neu.get_json()['schluessel']}"}

    res = anon_client.post(PFAD, headers=kopf, json={
        "username": EINDRINGLING, "password": EINDRINGLING_PASSWORT,
        "eigenes_passwort": TEST_PASSWORD})
    assert res.status_code == 403
    assert not _konto_da()
