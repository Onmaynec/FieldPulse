"""Revocable sessions, MFA, scoped staff and append-only security audit."""
import sqlalchemy as sa
from alembic import op
from app.models import AuthSession, PasswordReset, SecurityAudit

revision = "0007_access_control"
down_revision = "0006_sync_chain"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    columns = sa.inspect(bind).get_columns("users")
    names = {c["name"] for c in columns}
    for name, typ in (
        ("access_scope", sa.JSON()), ("mfa_secret", sa.Text()),
        ("mfa_pending", sa.Text()), ("mfa_pending_until", sa.DateTime(timezone=True)),
        ("mfa_last_step", sa.Integer()),
    ):
        if name not in names:
            op.add_column("users", sa.Column(name, typ, nullable=True))
    if "department" not in {c["name"] for c in sa.inspect(bind).get_columns("sites")}:
        op.add_column("sites", sa.Column("department", sa.String(80), nullable=False, server_default=""))
    for table in (AuthSession.__table__, PasswordReset.__table__, SecurityAudit.__table__):
        table.create(bind, checkfirst=True)
    # Legacy dispatchers retain their prior scope; managers have to be granted
    # access explicitly. New restricted staff default to no access.
    users = sa.table("users", sa.column("role", sa.String()), sa.column("access_scope", sa.JSON()))
    op.execute(users.update().where(users.c.role == "dispatcher", users.c.access_scope.is_(None))
               .values(access_scope={"mode": "all", "permissions": "manage", "areas": [], "departments": []}))
    if bind.dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION fp_reject_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'FieldPulse audit is append-only'; END; $$;
        """)
        for table in ("events", "admin_audit", "security_audit"):
            op.execute(f"CREATE TRIGGER fp_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
                       "FOR EACH STATEMENT EXECUTE FUNCTION fp_reject_audit_change()")


def downgrade():
    # Revoking all v0.9 sessions is deliberate; downgrade requires an archive.
    if op.get_bind().dialect.name == "postgresql":
        for table in ("events", "admin_audit", "security_audit"):
            op.execute(f"DROP TRIGGER IF EXISTS fp_append_only ON {table}")
        op.execute("DROP FUNCTION IF EXISTS fp_reject_audit_change()")
    for table in (SecurityAudit.__table__, PasswordReset.__table__, AuthSession.__table__):
        table.drop(op.get_bind(), checkfirst=True)
    op.drop_column("sites", "department")
    for name in ("mfa_last_step", "mfa_pending_until", "mfa_pending", "mfa_secret", "access_scope"):
        op.drop_column("users", name)
