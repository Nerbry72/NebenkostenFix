"""Konto: ein neues Passwort sperrt eine fremde Sitzung nicht aus.

``PUT /api/konto/passwort`` soll laut Docstring verhindern, dass jemand, der
eine offene Sitzung übernommen hat, „den Zugang dauerhaft übernehmen“ kann.
Wer den Verdacht hat, dass jemand mitliest, ändert sein Passwort. Die
Gerätetokens des Kontos werden dabei gelöscht (#52, ``fuer_konto_loeschen``),
jede andere Browser-Sitzung desselben Kontos bleibt aber gültig: Die Sitzung
trägt nur id, Name und Anlagezeit des Kontos (``auth._konto_stempel``), und
nichts davon ändert sich mit dem Passwort. Weil die Leerlauf-Grenze bei jeder
Anfrage nachrückt, bleibt der Fremde so lange drin, wie er will.

Erwartet: Nach dem Wechsel gilt nur noch die Sitzung, in der gewechselt wurde.
Alle anderen Sitzungen dieses Kontos fragen wieder nach dem Passwort. Nach
dem Zurücksetzen (``flask users passwd``, ``/huelle/passwort``) endet jede
Sitzung des Kontos. Das Cookie trägt dafür nur einen abgeleiteten Stempel,
nie den Passwort-Hash.

Alle Daten fiktiv.
"""

from __future__ import annotations

import re

from nebenkostenfix import auth
from nebenkostenfix.models import User, db

KONTO = "nacht-vermieterin"
ALT = "Nacht-Passwort-alt-1"
NEU = "Nacht-Passwort-neu-2"

ZWEITKONTO = "zweitkonto"
ZWEIT_PASSWORT = "zweites-passwort-9"
CLI_PASSWORT = "cli-passwort-789"
HUELLE_PASSWORT = "huelle-passwort-321"


def _konto(name=KONTO, passwort=ALT):
    konto = User(username=name)
    konto.set_password(passwort)
    db.session.add(konto)
    db.session.commit()
    return konto


def _angemeldet(app_ctx, passwort, name=KONTO):
    client = app_ctx.app.test_client()
    antwort = client.post("/login", json={"username": name, "password": passwort})
    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    return client


def _gilt(client):
    """Die Sitzung ist angemeldet: /api/auth/me und eine Fachroute gehen."""
    me = client.get("/api/auth/me")
    if me.status_code != 200:
        return False
    assert client.get("/api/properties").status_code == 200
    return True


def _beendet(client):
    """Die Sitzung ist abgemeldet: /api/auth/me und Fachrouten antworten 401."""
    return (client.get("/api/auth/me").status_code == 401
            and client.get("/api/properties").status_code == 401)


def _wechseln(client, alt=ALT, neu=NEU):
    return client.put("/api/konto/passwort",
                      json={"altes_passwort": alt, "neues_passwort": neu})


def test_passwortwechsel_beendet_die_anderen_sitzungen(app_ctx):
    konto = User(username=KONTO)
    konto.set_password(ALT)
    db.session.add(konto)
    db.session.commit()

    eigene = _angemeldet(app_ctx, ALT)
    fremde = _angemeldet(app_ctx, ALT)  # z. B. übernommene Sitzung
    assert fremde.get("/api/auth/me").status_code == 200

    wechsel = eigene.put("/api/konto/passwort",
                         json={"altes_passwort": ALT, "neues_passwort": NEU})
    assert wechsel.status_code == 200, wechsel.get_data(as_text=True)

    # Die eigene Sitzung bleibt (so will es auth._konto_stempel).
    assert eigene.get("/api/auth/me").status_code == 200

    # Die andere Sitzung kennt das neue Passwort nicht und darf nicht weiter.
    nachher = fremde.get("/api/auth/me")
    assert nachher.status_code == 401, (
        "Eine zweite Sitzung desselben Kontos ist nach dem Passwortwechsel "
        f"weiter angemeldet: {nachher.status_code} {nachher.get_json()}")
    assert fremde.get("/api/tenants").status_code == 401


def test_eigene_sitzung_bleibt_auch_auf_fachrouten_angemeldet(app_ctx):
    _konto()
    eigene = _angemeldet(app_ctx, ALT)
    fremde = _angemeldet(app_ctx, ALT)

    assert _wechseln(eigene).status_code == 200

    assert _gilt(eigene)
    assert _beendet(fremde)
    # Und bleibt es auch bei weiteren Anfragen.
    assert _gilt(eigene)


def test_mit_dem_neuen_passwort_wieder_anmelden(app_ctx):
    _konto()
    eigene = _angemeldet(app_ctx, ALT)
    fremde = _angemeldet(app_ctx, ALT)
    assert _wechseln(eigene).status_code == 200
    assert _beendet(fremde)

    alt = fremde.post("/login", json={"username": KONTO, "password": ALT})
    assert alt.status_code == 401
    assert _beendet(fremde)

    neu = fremde.post("/login", json={"username": KONTO, "password": NEU})
    assert neu.status_code == 200, neu.get_data(as_text=True)
    assert _gilt(fremde)
    # Die neue Anmeldung beendet die Sitzung, die gewechselt hat, nicht.
    assert _gilt(eigene)


def test_sitzung_eines_anderen_kontos_bleibt(app_ctx):
    _konto()
    _konto(ZWEITKONTO, ZWEIT_PASSWORT)
    eigene = _angemeldet(app_ctx, ALT)
    partner = _angemeldet(app_ctx, ZWEIT_PASSWORT, name=ZWEITKONTO)

    assert _wechseln(eigene).status_code == 200

    assert _gilt(partner)
    assert partner.get("/api/auth/me").get_json()["username"] == ZWEITKONTO


def test_cli_passwd_beendet_alle_sitzungen_des_kontos(app_ctx):
    _konto()
    _konto(ZWEITKONTO, ZWEIT_PASSWORT)
    a = _angemeldet(app_ctx, ALT)
    b = _angemeldet(app_ctx, ALT)
    partner = _angemeldet(app_ctx, ZWEIT_PASSWORT, name=ZWEITKONTO)
    assert _gilt(a) and _gilt(b)

    ergebnis = app_ctx.app.test_cli_runner().invoke(
        args=["users", "passwd", KONTO, "--password", CLI_PASSWORT])
    assert ergebnis.exit_code == 0, ergebnis.output
    db.session.expire_all()

    assert _beendet(a)
    assert _beendet(b)
    assert _gilt(partner)
    # Mit dem neuen Passwort geht es weiter.
    assert _gilt(_angemeldet(app_ctx, CLI_PASSWORT))


def test_huelle_passwort_beendet_alle_sitzungen_des_kontos(app_ctx, monkeypatch):
    _konto()
    _konto(ZWEITKONTO, ZWEIT_PASSWORT)
    monkeypatch.setitem(app_ctx.app.config, "DESKTOP", True)
    vorher = _angemeldet(app_ctx, ALT)
    partner = _angemeldet(app_ctx, ZWEIT_PASSWORT, name=ZWEITKONTO)
    assert _gilt(vorher)

    antwort = app_ctx.app.test_client().post("/huelle/passwort", data={
        "username": KONTO, "password": HUELLE_PASSWORT,
        "password2": HUELLE_PASSWORT})
    assert "Passwort gespeichert" in antwort.get_data(as_text=True)
    db.session.expire_all()

    assert _beendet(vorher)
    assert _gilt(partner)
    assert _gilt(_angemeldet(app_ctx, HUELLE_PASSWORT))


def test_huelle_passwort_ohne_wirkung_laesst_sitzungen_stehen(app_ctx, monkeypatch):
    """Gegenprobe: Ein abgelehntes Zurücksetzen (Wiederholung falsch) ändert
    nichts und beendet nichts."""
    _konto()
    monkeypatch.setitem(app_ctx.app.config, "DESKTOP", True)
    vorher = _angemeldet(app_ctx, ALT)

    antwort = app_ctx.app.test_client().post("/huelle/passwort", data={
        "username": KONTO, "password": HUELLE_PASSWORT,
        "password2": "etwas-anderes-12"})
    assert "stimmen nicht überein" in antwort.get_data(as_text=True)

    assert _gilt(vorher)


def _hash_teile(password_hash):
    """Methode, Salz und Digest des werkzeug-Hashes (``methode$salz$digest``)
    plus der ganze Hash. Keiner davon darf im Cookie stehen."""
    teile = [password_hash]
    teile += [t for t in password_hash.split("$") if len(t) >= 8]
    return teile


def test_cookie_traegt_nur_einen_abgeleiteten_stempel(app_ctx):
    konto = _konto()
    client = _angemeldet(app_ctx, ALT)
    password_hash = konto.password_hash

    with client.session_transaction() as sitzung:
        werte = dict(sitzung)
    stempel = werte.get(auth.SESSION_PASSWORT_KEY)
    assert stempel, werte
    assert stempel == auth._passwort_stempel(konto)
    assert re.fullmatch(r"[0-9a-f]{16}", stempel), stempel
    for wert in werte.values():
        for teil in _hash_teile(password_hash):
            assert teil not in str(wert)

    # Auch das rohe Cookie (signiert, nicht verschlüsselt) und sein
    # entschlüsselter Inhalt enthalten keinen Teil des Hashes.
    roh = client.get_cookie(app_ctx.app.config.get("SESSION_COOKIE_NAME", "session"))
    assert roh is not None
    inhalt = app_ctx.app.session_interface.get_signing_serializer(
        app_ctx.app).loads(roh.value)
    klartext = repr(inhalt) + roh.value
    for teil in _hash_teile(password_hash):
        assert teil not in klartext


def test_stempel_wechselt_mit_dem_passwort(app_ctx):
    """Nach dem Wechsel trägt die eigene Sitzung den neuen Stempel."""
    konto = _konto()
    eigene = _angemeldet(app_ctx, ALT)
    with eigene.session_transaction() as sitzung:
        vorher = sitzung[auth.SESSION_PASSWORT_KEY]

    assert _wechseln(eigene).status_code == 200
    db.session.expire_all()

    with eigene.session_transaction() as sitzung:
        nachher = sitzung[auth.SESSION_PASSWORT_KEY]
    assert nachher != vorher
    assert nachher == auth._passwort_stempel(db.session.get(User, konto.id))


def test_sitzung_ohne_passwortstempel_endet(app_ctx):
    """Eine Sitzung von vor dem Update hat keinen Passwortstempel. Sie endet
    einmal, danach meldet man sich neu an."""
    _konto()
    client = _angemeldet(app_ctx, ALT)
    with client.session_transaction() as sitzung:
        del sitzung[auth.SESSION_PASSWORT_KEY]

    assert client.get("/api/auth/me").status_code == 401
    with client.session_transaction() as sitzung:
        assert auth.SESSION_USER_KEY not in sitzung

    assert _gilt(_angemeldet(app_ctx, ALT))


def test_sitzung_mit_falschem_passwortstempel_endet(app_ctx):
    _konto()
    client = _angemeldet(app_ctx, ALT)
    with client.session_transaction() as sitzung:
        sitzung[auth.SESSION_PASSWORT_KEY] = "0" * 16

    assert _beendet(client)


def test_falsches_altes_passwort_beendet_keine_sitzung(app_ctx):
    _konto()
    eigene = _angemeldet(app_ctx, ALT)
    andere = _angemeldet(app_ctx, ALT)

    antwort = _wechseln(eigene, alt="falsches-passwort-1")
    assert antwort.status_code == 400

    assert _gilt(eigene)
    assert _gilt(andere)
    db.session.expire_all()
    assert User.query.filter_by(username=KONTO).one().check_password(ALT)


def test_zu_kurzes_neues_passwort_beendet_keine_sitzung(app_ctx):
    _konto()
    eigene = _angemeldet(app_ctx, ALT)
    andere = _angemeldet(app_ctx, ALT)

    antwort = _wechseln(eigene, neu="kurz")
    assert antwort.status_code == 400

    assert _gilt(eigene)
    assert _gilt(andere)


def test_abmelden_geht_wie_bisher(app_ctx):
    _konto()
    client = _angemeldet(app_ctx, ALT)
    andere = _angemeldet(app_ctx, ALT)

    client.post("/logout")

    assert _beendet(client)
    assert _gilt(andere)
