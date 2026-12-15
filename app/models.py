"""Import every ORM model so Base.metadata is complete for Alembic and tests."""

from suite_auth.sessions import SessionRow  # noqa: F401
from suite_common.db import Base  # noqa: F401
from suite_common.events import OutboxRow, ProcessedEvent  # noqa: F401

import gamebook.db.models  # noqa: F401
