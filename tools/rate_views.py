"""DDL for an authorized operator only. No application startup provisioning."""
from app.core.config import TARGETS


def definitions(environment):
    if environment not in ("test","development"):
        raise ValueError("Local TeamFund schemas only")
    db,user=TARGETS[environment,"web"]
    account=f"'{user}'@'127.0.0.1'"
    for name,query,rights in (
        ("loan_rate_settings",
         f"SELECT id,name,value,updated_by,updated_at FROM {db}.settings "
         "WHERE name='loans.monthly_rate'",
         "SELECT, INSERT (name,value,updated_by,updated_at), UPDATE (value,updated_by,updated_at)"),
        ("future_contribution_rates",
         f"SELECT id,effective_month,amount,set_by FROM {db}.rates "
         "WHERE effective_month > DATE(UTC_TIMESTAMP() + INTERVAL 330 MINUTE) "
         f"AND effective_month NOT IN (SELECT month FROM {db}.cycles)",
         "SELECT, UPDATE (amount,set_by)"),
    ):
        yield (name,
               f"CREATE ALGORITHM=MERGE SQL SECURITY DEFINER VIEW {db}.{name} AS {query} WITH CASCADED CHECK OPTION",
               f"GRANT {rights} ON {db}.{name} TO {account}")
