"""CO2-Angaben auch an Wohnungsrechnungen (Gasetagenheizung)

Revision ID: d4b7e2a9c013
Revises: c5e2a8f4d6b1
Create Date: 2026-12-04

Die achtunddreissigste Wanderung: ``ck_cost_invoices_co2_nur_heizung``
liess CO2-Angaben bisher nur an Rechnungen mit Heizkostenart (also mit
Anlage) zu. Gesondert versorgte Wohnungen (Gasetagenheizung, § 5 Abs. 1
S. 2 CO2KostAufG) haben ihre Heizrechnung direkt an der Wohnung. Der CHECK
erlaubt die Angaben jetzt auch dort (``apartment_id IS NOT NULL``); dass
die Kostenart BetrKV Nr. 4, 5 oder 6 ist, prueft die Eingabe in app.py.

Kein Backfill, keine Spalte faellt weg. Der Rueckweg bricht mit einer
Meldung ab, solange eine Rechnung ohne Heizkostenart CO2-Angaben traegt --
der alte CHECK wuerde sie sonst still verlieren lassen.
"""

from alembic import op
import sqlalchemy as sa

revision = 'd4b7e2a9c013'
down_revision = 'c5e2a8f4d6b1'
branch_labels = None
depends_on = None

NAME = 'ck_cost_invoices_co2_nur_heizung'
ALT = ('(co2_kosten IS NULL AND co2_emission_kg IS NULL) '
       'OR heizkostenart IS NOT NULL')
NEU = ('(co2_kosten IS NULL AND co2_emission_kg IS NULL) '
       'OR heizkostenart IS NOT NULL OR apartment_id IS NOT NULL')


def upgrade() -> None:
    with op.batch_alter_table('cost_invoices') as batch:
        batch.drop_constraint(NAME, type_='check')
        batch.create_check_constraint(NAME, NEU)


def downgrade() -> None:
    anzahl = op.get_bind().execute(sa.text(
        'SELECT COUNT(*) FROM cost_invoices WHERE heizkostenart IS NULL '
        'AND (co2_kosten IS NOT NULL OR co2_emission_kg IS NOT NULL)')).scalar()
    if anzahl:
        raise RuntimeError(
            f'Rückweg abgebrochen: {anzahl} Wohnungsrechnung(en) tragen '
            'CO2-Angaben, die der ältere Stand nicht kennt. Entfernen Sie die '
            'CO2-Angaben dort zuerst.')
    with op.batch_alter_table('cost_invoices') as batch:
        batch.drop_constraint(NAME, type_='check')
        batch.create_check_constraint(NAME, ALT)
