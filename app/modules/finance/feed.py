"""Include historical allocations and signed sandbox splits without duplicate IDs."""
from sqlalchemy import BigInteger, select, union_all
from sqlalchemy.orm import registry
from app.modules.contributions.models import Settlement
from .models import Split

feed = union_all(select(Settlement.id, Settlement.obligation_id, Settlement.amount,
                        Settlement.paid_at, Settlement.method),
                 select(-Split.id.cast(BigInteger), Split.obligation_id, Split.amount, Split.paid_at, Split.method)).subquery()


@registry().mapped
class Allocation:
    __table__ = feed
    __mapper_args__ = {"primary_key":[feed.c.id]}
