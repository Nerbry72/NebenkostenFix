"""Zahlungen: Import ordnet eine Zahlung dem beendeten Vertrag zu.

Der Mieterimport lässt in derselben Wohnung zwei Mietverhältnisse mit gleichem
Namen zu, solange der Einzug verschieden ist (etwa ein neuer Vertrag nach dem
alten). Der Zahlungsimport sucht den Mieter über den Namen und nimmt unter den
„passenden“ den ersten. Passend ist auch ein Vertrag, dessen Auszug bis zu 62
Tage zurückliegt. Liegt die Zahlung mitten im laufenden Folgevertrag, aber
innerhalb dieser Nachfrist des alten, landet sie beim alten Vertrag -- nach
dessen Auszug. Dort zählt sie in keiner Abrechnung, und der Abrechnung des
Folgevertrags fehlt die Vorauszahlung (zu hohe Nachzahlung).

Erwartet: Eine Zahlung im Mietzeitraum eines Vertrags gehört zu diesem
Vertrag. Alle Daten sind erfunden.
"""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal

import pytest

from nebenkostenfix.models import Apartment, Payment, Property, Tenant, db


def _csv(*zeilen: str) -> bytes:
    return ('﻿' + '\r\n'.join(zeilen) + '\r\n').encode('utf-8')


def _lauf(client, art, inhalt, schritt):
    gelesen = client.post(f'/api/import/{art}/lesen',
                          data={'datei': (io.BytesIO(inhalt), 'daten.csv')},
                          content_type='multipart/form-data')
    assert gelesen.status_code == 200, gelesen.get_data(as_text=True)
    gelesen = gelesen.get_json()
    return client.post(f'/api/import/{art}/{schritt}', json={
        'kennung': gelesen['kennung'], 'zuordnung': gelesen['zuordnung']})


def test_zahlung_im_folgevertrag_gehoert_zum_folgevertrag(auth_client):
    haus = Property(name='Testhaus Ahornweg')
    db.session.add(haus)
    db.session.flush()
    wohnung = Apartment(property_id=haus.id, name='DG Mitte', sqm=48)
    db.session.add(wohnung)
    db.session.flush()
    alt = Tenant(apartment_id=wohnung.id, name='Erika Beispiel',
                 move_in_date=date(2023, 1, 1), move_out_date=date(2024, 6, 30))
    db.session.add(alt)
    db.session.flush()
    neu = Tenant(apartment_id=wohnung.id, name='Erika Beispiel',
                 move_in_date=date(2024, 7, 1))
    db.session.add(neu)
    db.session.commit()

    inhalt = _csv('Immobilie;Wohnung;Mieter;Datum;Betrag (€);Art',
                  'Testhaus Ahornweg;DG Mitte;Erika Beispiel;03.08.2024;140,00;'
                  'Nebenkostenvorauszahlung')
    antwort = _lauf(auth_client, 'zahlungen', inhalt, 'uebernehmen')
    assert antwort.status_code == 200, antwort.get_data(as_text=True)

    zahlung = Payment.query.one()
    assert zahlung.amount == Decimal('140.00')
    # 03.08.2024 liegt im Folgevertrag (ab 01.07.2024), nach dem Auszug des alten.
    assert zahlung.tenant_id == neu.id, (
        f'Zahlung beim beendeten Vertrag (id {alt.id}, Auszug 30.06.2024) '
        f'statt beim laufenden (id {neu.id})')


# --- Stufen der Auswahl: Mietzeit vor Nachfrist vor „außerhalb“ ---------------------

AUSSERHALB = 'außerhalb der Mietzeit'


def _haus_mit_wohnung():
    haus = Property(name='Musterhaus Lindenstraße')
    db.session.add(haus)
    db.session.flush()
    wohnung = Apartment(property_id=haus.id, name='W1', sqm=50)
    db.session.add(wohnung)
    db.session.flush()
    return wohnung


def _vertrag(wohnung, einzug, auszug=None):
    mieter = Tenant(apartment_id=wohnung.id, name='Erika Mustermann',
                    move_in_date=einzug, move_out_date=auszug)
    db.session.add(mieter)
    db.session.flush()
    return mieter


def _alt_und_neu(neu_zuerst: bool):
    """Vertrag A 01.01.2023–30.06.2024, Vertrag B ab 01.07.2024, gleicher Name."""
    wohnung = _haus_mit_wohnung()
    if neu_zuerst:
        neu = _vertrag(wohnung, date(2024, 7, 1))
        alt = _vertrag(wohnung, date(2023, 1, 1), date(2024, 6, 30))
    else:
        alt = _vertrag(wohnung, date(2023, 1, 1), date(2024, 6, 30))
        neu = _vertrag(wohnung, date(2024, 7, 1))
    db.session.commit()
    return alt, neu


def _zahlung_importieren(client, datum: str) -> dict:
    inhalt = _csv('Immobilie;Wohnung;Mieter;Datum;Betrag (€);Art',
                  f'Musterhaus Lindenstraße;W1;Erika Mustermann;{datum};100,00;'
                  'Nebenkostenvorauszahlung')
    antwort = _lauf(client, 'zahlungen', inhalt, 'uebernehmen')
    assert antwort.status_code == 200, antwort.get_data(as_text=True)
    bericht = antwort.get_json()
    assert bericht['fehler'] == [] and bericht['uebernommen'] is True, bericht
    return bericht


def _ausserhalb(bericht: dict) -> list[str]:
    return [h['meldung'] for h in bericht['hinweise'] if AUSSERHALB in h['meldung']]


@pytest.mark.parametrize('neu_zuerst', [False, True], ids=['alt_zuerst', 'neu_zuerst'])
@pytest.mark.parametrize('datum, gehoert_zu', [
    ('03.08.2024', 'neu'),   # Späherfall: im Folgevertrag, in der Nachfrist des alten
    ('01.07.2024', 'neu'),   # erster Tag des Folgevertrags
    ('30.06.2024', 'alt'),   # letzter Tag des alten Vertrags
])
def test_zahlung_geht_an_den_vertrag_ihrer_mietzeit(auth_client, neu_zuerst, datum, gehoert_zu):
    alt, neu = _alt_und_neu(neu_zuerst)
    erwartet = {'alt': alt, 'neu': neu}[gehoert_zu]

    bericht = _zahlung_importieren(auth_client, datum)

    zahlung = Payment.query.one()  # genau eine Zahlung, also keine beim anderen Vertrag
    assert zahlung.amount == Decimal('100.00')
    assert zahlung.tenant_id == erwartet.id, (
        f'{datum}: Zahlung bei Vertrag id {zahlung.tenant_id} statt bei id {erwartet.id}')
    assert _ausserhalb(bericht) == []


def test_nachfrist_ohne_folgevertrag_bleibt_beim_beendeten_vertrag(auth_client):
    wohnung = _haus_mit_wohnung()
    alt = _vertrag(wohnung, date(2023, 1, 1), date(2024, 6, 30))
    db.session.commit()

    # 15.08.2024: nach dem Auszug, aber in der 62-Tage-Nachfrist -- kein Hinweis.
    bericht = _zahlung_importieren(auth_client, '15.08.2024')
    zahlung = Payment.query.one()
    assert zahlung.tenant_id == alt.id and zahlung.payment_date == date(2024, 8, 15)
    assert _ausserhalb(bericht) == []

    # 15.10.2024: nach der Nachfrist -- weiter beim Vertrag, aber mit Hinweis.
    bericht = _zahlung_importieren(auth_client, '15.10.2024')
    spaet = Payment.query.filter_by(payment_date=date(2024, 10, 15)).one()
    assert spaet.tenant_id == alt.id
    assert _ausserhalb(bericht) == ['Die Zahlung liegt außerhalb der Mietzeit von „Erika Mustermann“.']


def test_zahlung_vor_jedem_vertrag_bekommt_den_hinweis_wie_bisher(auth_client):
    alt, neu = _alt_und_neu(neu_zuerst=False)

    bericht = _zahlung_importieren(auth_client, '15.12.2022')

    zahlung = Payment.query.one()
    # Wie bisher der erste Kandidat (der zuerst angelegte Vertrag), mit Hinweis.
    assert zahlung.tenant_id == alt.id
    assert _ausserhalb(bericht) == ['Die Zahlung liegt außerhalb der Mietzeit von „Erika Mustermann“.']


def test_unbekannter_name_bleibt_ein_fehler(auth_client):
    _alt_und_neu(neu_zuerst=False)
    inhalt = _csv('Immobilie;Wohnung;Mieter;Datum;Betrag (€);Art',
                  'Musterhaus Lindenstraße;W1;Max Muster;03.08.2024;100,00;'
                  'Nebenkostenvorauszahlung')
    bericht = _lauf(auth_client, 'zahlungen', inhalt, 'uebernehmen').get_json()
    assert [f['meldung'] for f in bericht['fehler']] == ['Mieter: „Max Muster“ wohnt nicht in „W1“.']
    assert Payment.query.count() == 0
