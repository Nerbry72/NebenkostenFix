"""Menge in kWh an der Rechnung

Revision ID: c5e2a8f4d6b1
Revises: c2e7b9a41d06
Create Date: 2026-11-27

Die siebenunddreissigste Wanderung (nach den Geraeten ``fc8938938dce`` und
der Prozentumlage ``a6d8f1c3b902``/``c2e7b9a41d06``): eine nullbare Spalte
``cost_invoices.menge_kwh`` samt CHECK (nicht negativ). Sie traegt die
abgerechnete Menge, wie der Beleg sie ausweist, und dient nur der Pruefung
der Zaehlereinheit: ein Gaszaehler zaehlt meist Kubikmeter, die Kostenart
Heizung leitet aber kWh ab. Kein Betrag haengt daran. Kein Backfill: leer
heisst keine Angabe, dann keine Pruefung.
"""

from alembic import op
import sqlalchemy as sa

revision = 'c5e2a8f4d6b1'
down_revision = 'c2e7b9a41d06'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('cost_invoices') as batch:
        batch.add_column(sa.Column('menge_kwh', sa.Numeric(14, 3), nullable=True))
        batch.create_check_constraint(
            'ck_cost_invoices_menge_kwh_nichtnegativ',
            'menge_kwh IS NULL OR menge_kwh >= 0')


def downgrade() -> None:
    with op.batch_alter_table('cost_invoices') as batch:
        batch.drop_constraint('ck_cost_invoices_menge_kwh_nichtnegativ', type_='check')
        batch.drop_column('menge_kwh')
