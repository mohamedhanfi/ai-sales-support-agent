"""SQLAlchemy models for Phase 1 and Phase 2.

Importing this package registers every table on ``Base.metadata`` so Alembic
autogenerate and the test fixtures see the full schema.
"""

from database.models.ai import AiJob, AiReplyFeedback, AiRun
from database.models.base import Base, utcnow
from database.models.conversation import Conversation
from database.models.customer import Customer
from database.models.handoff import HandoffEvent
from database.models.knowledge import Faq, StorePolicy
from database.models.message import Message
from database.models.product import Product, ProductVariant
from database.models.user import User

__all__ = [
    "AiJob",
    "AiReplyFeedback",
    "AiRun",
    "Base",
    "Conversation",
    "Customer",
    "Faq",
    "HandoffEvent",
    "Message",
    "Product",
    "ProductVariant",
    "StorePolicy",
    "User",
    "utcnow",
]
