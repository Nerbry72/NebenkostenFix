"""CO2-Erstattungsantraege und Heizungsanlage nach GModG

Revision ID: f2c8a1d7b350
Revises: e6f1a3b8c924
Create Date: 2026-12-06

Die vierzigste Wanderung: eine neue Tabelle ``co2_erstattungsantraege``
und eine Spalte ``apartments.heizung_gmodg``.

Ein Erstattungsantrag haelt fest, was der Mieter mit eigenem Liefervertrag
nach § 6 Abs. 2 CO2KostAufG anzeigt: Lieferzeitraum, Emission, CO2-Kosten,
Datum der Lieferantenrechnung und Datum der Anzeige. Der Rechenkern stuft
ein und verrechnet den Vermieteranteil als Gutschrift in der ersten
Abrechnung nach der Anzeige; ``verrechnet_in_id`` haelt fest, welche
festgesetzte Abrechnung das war (genau einmal).

``heizung_gmodg`` (Vorgabe aus) loest nur den Hinweis auf § 5a CO2KostAufG
ab 01.01.2028 aus. Der Altbestand bekommt ``0`` -- nichts aendert sich.

Keine Tabelle und keine Spalte faellt still weg: Der Rueckweg bricht mit
einer Meldung ab, solange ein Antrag erfasst oder das Merkmal gesetzt ist.
"""

from alembic import op
import sqlalchemy as sa

revision = 'f2c8a1d7b350'
down_revision = 'e6f1a3b8c924'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'co2_erstattungsantraege',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('tenants.id'),
                  nullable=False),
        sa.Column('liefer_beginn', sa.Date(), nullable=False),
        sa.Column('liefer_ende', sa.Date(), nullable=False),
        sa.Column('emission_kg', sa.Numeric(12, 2), nullable=False),
        sa.Column('co2_kosten', sa.Numeric(12, 2), nullable=False),
        sa.Column('rechnungsdatum', sa.Date(), nullable=True),
        sa.Column('anzeige_datum', sa.Date(), nullable=False),
        sa.Column('verrechnet_in_id', sa.Integer(),
                  sa.ForeignKey('tenant_billing_reports.id'), nullable=True),
        sa.CheckConstraint(
            'emission_kg >= 0 AND co2_kosten >= 0 AND liefer_ende >= liefer_beginn',
            name='ck_co2_erstattungsantraege_werte'),
    )
    with op.batch_alter_table('apartments') as batch:
        batch.add_column(sa.Column(
            'heizung_gmodg', sa.Boolean(), nullable=False, server_default='0'))


def downgrade() -> None:
    bind = op.get_bind()
    antraege = bind.execute(sa.text(
        'SELECT COUNT(*) FROM co2_erstattungsantraege')).scalar()
    merkmal = bind.execute(sa.text(
        'SELECT COUNT(*) FROM apartments WHERE heizung_gmodg')).scalar()
    if antraege or merkmal:
        raise RuntimeError(
            f'Rückweg abgebrochen: {antraege} CO2-Erstattungsanträge und '
            f'{merkmal} Wohnungen mit „Heizungsanlage nach § 43 GModG“ kennt '
            'der ältere Stand nicht. Löschen bzw. entfernen Sie sie zuerst.')
    with op.batch_alter_table('apartments') as batch:
        batch.drop_column('heizung_gmodg')
    op.drop_table('co2_erstattungsantraege')
