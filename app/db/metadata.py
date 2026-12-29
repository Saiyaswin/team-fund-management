"""Register the versioned schema without starting the web application."""
from app.db.base import Base
from app.modules.identity import models as identity
from app.modules.identity import auth_models
from app.modules.audit import models as audit

from app.modules.members import models as members, query_models
from app.modules.contributions import models as contributions

from app.modules.finance import models as finance

from app.modules.operations import models as operations

from app.modules.finance import upi_models

metadata = Base.metadata
