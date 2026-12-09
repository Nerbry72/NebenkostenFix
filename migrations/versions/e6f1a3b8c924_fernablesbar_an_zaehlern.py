"""Fernablesbar am Zaehler (R-HK-05)

Revision ID: e6f1a3b8c924
Revises: d4b7e2a9c013
Create Date: 2026-12-05

Die neununddreissigste Wanderung: eine Spalte mit drei Werten an
``meters``. ``fernablesbar`` sagt, ob ein Waerme- oder Warmwasserzaehler
oder Heizkostenverteiler fernablesbar ist: ``ja``, ``nein`` oder
``unbekannt``. Reicht der Abrechnungszeitraum ueber den 31.12.2026
hinaus, warnt der Rechenkern vor dem Kuerzungsrecht von 3 vom Hundert
nach § 12 Abs. 1 Satz 2 HeizkostenV (R-HK-05); gerechnet wird mit der
Angabe nicht.

Der Altbestand bekommt durch den serverseitigen Vorgabewert ``unbekannt``
-- er weiss es nicht, und eine Zusicherung zu raten waere falsch. Der CHECK
haelt die Datenbank auf den drei Werten fest, aus demselben Grund wie bei
``ck_meter_readings_ablesungsart``.

Keine Spalte faellt still weg: Der Rueckweg bricht mit einer Meldung ab,
solange ein Zaehler eine Angabe ausser ``unbekannt`` traegt.
"""

from alembic import op
import sqlalchemy as sa

revision = 'e6f1a3b8c924'
down_revision = 'd4b7e2a9c013'
branch_labels = None
depends_on = None

CHECK = 'ck_meters_fernablesbar'


def upgrade() -> None:
    with op.batch_alter_table('meters') as batch:
        batch.add_column(sa.Column(
            'fernablesbar', sa.String(length=10), nullable=False,
            server_default='unbekannt'))
        batch.create_check_constraint(
            CHECK, "fernablesbar IN ('unbekannt', 'ja', 'nein')")


def downgrade() -> None:
    anzahl = op.get_bind().execute(sa.text(
        "SELECT COUNT(*) FROM meters WHERE fernablesbar != 'unbekannt'")).scalar()
    if anzahl:
        raise RuntimeError(
            f'Rückweg abgebrochen: {anzahl} Zähler tragen eine Angabe zu '
            '„fernablesbar“, die der ältere Stand nicht kennt. Setzen Sie sie '
            'dort zuerst auf „unbekannt“.')
    with op.batch_alter_table('meters') as batch:
        batch.drop_constraint(CHECK, type_='check')
        batch.drop_column('fernablesbar')
