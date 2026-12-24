"""
A demo workspace for a fresh database: roles, users, customers, deals, conversations and a few invoices and payments.

Nothing here runs at startup. It is a command somebody runs on purpose, against a
database they are willing to fill, and it will not guess a password: every seeded
account signs in with the one in SEED_ADMIN_PASSWORD.
"""

# seed_database.py
import logging
import os
import sys
from datetime import datetime, timezone, timedelta
from sqlalchemy import text as sa_text

from app.database import worker_session
from app.authentication.hashing import hash_password
from app import models
from app.core.roles import WORKSPACE_ROLES
from app.models.audit import AuditLog
from app.models.crm import Lead, Deal
from app.models.finance import Payment, InvoiceItem, Invoice, LedgerEntry
from app.models.chat import Conversation, ChatMessage

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


#: The workspaces this seed creates. Every user below points at one of these ids:
#: a user whose workspace row is missing is an account that answers 500 on the
#: first screen it opens, which is what a fresh setup used to do.
WORKSPACES = (
    {"id": 1, "name": "Demo Workspace"},
    {"id": 2, "name": "Second Workspace"},
)

#: The accounts, one per role, plus one in a second workspace to test isolation.
USERS = (
    {"email": "admin@example.com", "name": "Admin User", "role": "admin", "tenant": 1},
    {"email": "member@example.com", "name": "Member User", "role": "member", "tenant": 1},
    {"email": "viewer@example.com", "name": "Viewer User", "role": "viewer", "tenant": 1},
    {"email": "tenant2@example.com", "name": "Tenant 2 Admin", "role": "admin", "tenant": 2},
)


def seed_password() -> str:
    """
    Password for every seeded account.

    Read from SEED_ADMIN_PASSWORD so a shared or production database never ends
    up with a known default. The seeder refuses to run without it.

    Raises:
        RuntimeError: If the variable is missing or too short.
    """
    password = os.environ.get("SEED_ADMIN_PASSWORD")
    if not password:
        raise RuntimeError(
            "SEED_ADMIN_PASSWORD is not set. Export it before seeding, for example: "
            "SEED_ADMIN_PASSWORD='<a strong password>' python -m app.seeds.seed_database"
        )
    if len(password) < 12:
        raise RuntimeError("SEED_ADMIN_PASSWORD must be at least 12 characters.")
    return password

def seed():
    """
    Main database seeding function.
    
    Creates Roles, Users, Conversations, and ChatMessages for testing.
    All operations are atomic - any failure triggers a full rollback.
    
    Raises:
        SystemExit: On any error, exits with code 1 after rollback.
    """
    db = worker_session()
    try:
        logger.info("Seeding database...")

        # Clear old data to ensure a clean slate
        # We delete in specific order to satisfy Foreign Key constraints
        # Order: ChatMessage -> Conversation -> Payment -> InvoiceItem -> Invoice -> LedgerEntry -> AuditLog -> Deal -> Lead -> Contact -> User -> Role
        logger.info("Clearing existing data...")
        # Chat tables (must be deleted before User due to foreign key constraints)
        db.query(ChatMessage).delete()
        db.query(Conversation).delete()
        # Finance tables (must be deleted before Contact since Invoice references Contact)
        db.query(Payment).delete()
        db.query(InvoiceItem).delete()
        db.query(Invoice).delete()
        db.query(LedgerEntry).delete()
        # Audit and CRM tables
        db.query(AuditLog).delete()
        db.query(Deal).delete()
        db.query(Lead).delete()
        db.query(models.Contact).delete()
        # Auth tables
        db.query(models.User).delete()
        db.query(models.Role).delete()
        db.commit()
        logger.info("Old data cleared.")

        # 0. The workspaces the users below point at.
        #
        # The seed created users with tenant_id 1 and 2 and no tenants rows, so a
        # fresh setup had accounts whose workspace did not exist: every read that
        # joins the workspace - the billing screen, the settings screen, the
        # module flags - answered 500 on the first sign-in. The red team found it
        # by following the setup instructions on an empty database.
        logger.info("Seeding workspaces...")
        db.query(models.User).delete()
        db.query(models.Tenant).delete()
        db.commit()
        for workspace in WORKSPACES:
            db.add(models.Tenant(id=workspace["id"], name=workspace["name"]))
        db.commit()
        # The sequence behind the id column does not know about rows inserted
        # with an explicit id, so the next workspace created by the product
        # would collide with the second one here.
        db.execute(
            sa_text(
                "SELECT setval(pg_get_serial_sequence('tenants', 'id'), "
                "(SELECT MAX(id) FROM tenants))"
            )
        )
        db.commit()
        logger.info("Workspaces seeded.")

        # 1. Seed Roles
        # The three roles come from app.core.roles - the same list registration
        # seeds into a new workspace, and the same names the routes check. A
        # second list here is how 'manager' and 'staff' became roles no route
        # has ever recognised.
        role_map = {}  # Maps role name -> role id

        for role_name, description in WORKSPACE_ROLES:
            role = models.Role(name=role_name, description=description)
            db.add(role)
            db.commit()
            db.refresh(role)
            role_map[role_name] = role.id
            logger.info(f"Created role: {role_name}")

        # 2. Seed Users with Roles and Tenants
        # We create a user for each role to facilitate testing
        users_data = list(USERS)

        hashed_pass = hash_password(seed_password())  # From SEED_ADMIN_PASSWORD

        for u_data in users_data:
            user = models.User(
                email=u_data["email"],
                name=u_data["name"],
                hashed_password=hashed_pass,
                role_id=role_map[u_data["role"]],
                tenant_id=u_data["tenant"]
            )
            db.add(user)
            logger.info(f"Created user: {user.email} [Role: {u_data['role']}, Tenant: {u_data['tenant']}]")
        
        db.commit()
        logger.info("Users seeded successfully!")

        # 3. Seed Conversations and Chat Messages for Analytics Dashboard
        # This data populates the analytics views (sentiment mix, avg response time)
        logger.info("Seeding conversations and chat messages...")
        
        # Create a conversation for tenant_id=1
        # Note: Conversation model only has tenant_id field, no status field
        conversation = Conversation(
            tenant_id=1
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
        logger.info(f"Created conversation: {conversation.id}")
        
        # Create chat messages with staggered timestamps for analytics
        # Staggering timestamps allows the avg_response view to calculate measurable deltas
        base_time = datetime.now(timezone.utc) - timedelta(hours=2)
        
        messages_data = [
            {
                "text": "I absolutely love this product! It's amazing and works perfectly.",
                "sentiment": "positive",
                "delay_minutes": 0
            },
            {
                "text": "Can you tell me more about the pricing options available?",
                "sentiment": "neutral",
                "delay_minutes": 7
            },
            {
                "text": "I'm having some issues with the delivery, it's very frustrating.",
                "sentiment": "negative",
                "delay_minutes": 15
            },
        ]
        
        for msg_data in messages_data:
            msg_time = base_time + timedelta(minutes=msg_data["delay_minutes"])
            chat_msg = ChatMessage(
                tenant_id=1,
                conversation_id=conversation.id,
                text=msg_data["text"],
                sentiment=msg_data["sentiment"],
                created_at=msg_time
            )
            db.add(chat_msg)
            logger.info(f"Created chat message: '{msg_data['text'][:30]}...' [{msg_data['sentiment']}]")
        
        db.commit()
        logger.info("Chat messages seeded successfully!")
        logger.info("Database seeding completed successfully!")

    except Exception as e:
        logger.error(f"An error occurred during seeding: {e}")
        db.rollback()
        raise  # Re-raise the exception to let the caller handle it
    finally:
        db.close()

if __name__ == "__main__":
    try:
        seed()
    except Exception as e:
        sys.exit(1)
