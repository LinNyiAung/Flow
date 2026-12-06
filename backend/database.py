"""Startup data initialization (default categories, bootstrap admin). Storage: PostgreSQL (sql/)."""
from config import settings
import uuid
from datetime import datetime, UTC


# ==================== INITIALIZATION FUNCTIONS ====================

async def initialize_categories():
    """Initialize default categories if they don't exist"""
    from sql.categories import seed_default_categories
    if await seed_default_categories():
        print("✅ Default categories initialized")


async def initialize_admin():
    """
    Bootstrap a super admin ONLY when the admins collection is empty AND both
    ADMIN_BOOTSTRAP_EMAIL and ADMIN_BOOTSTRAP_PASSWORD are set in the environment.
    No hard-coded default credentials are ever created.
    """
    import asyncio
    from admin_utils import get_password_hash, initial_admin_password_version, verify_password

    from sql import admins as admins_db

    if await admins_db.count_admins() == 0:
        bootstrap_email = (settings.ADMIN_BOOTSTRAP_EMAIL or "").strip().lower()
        bootstrap_password = settings.ADMIN_BOOTSTRAP_PASSWORD or ""

        if not bootstrap_email or not bootstrap_password:
            print(
                "⚠️  No admin accounts exist. Set ADMIN_BOOTSTRAP_EMAIL and "
                "ADMIN_BOOTSTRAP_PASSWORD and restart to bootstrap a super admin."
            )
            return

        if len(bootstrap_password) < 8:
            print("⚠️  ADMIN_BOOTSTRAP_PASSWORD must be at least 8 characters; super admin NOT created.")
            return

        bootstrap_admin = {
            "_id": str(uuid.uuid4()),
            "name": settings.ADMIN_BOOTSTRAP_NAME or "Super Admin",
            "email": bootstrap_email,
            "password": await asyncio.to_thread(get_password_hash, bootstrap_password),
            "role": "super_admin",
            "password_version": initial_admin_password_version(),
            "created_at": datetime.now(UTC),
            "last_login": None
        }

        await admins_db.insert_admin(bootstrap_admin)
        print(f"✅ Bootstrap super admin created for {bootstrap_email}. "
              "Remove ADMIN_BOOTSTRAP_PASSWORD from the environment now.")
        return

    # Warn loudly if the legacy hard-coded default admin still exists with its default password.
    legacy = await admins_db.get_admin_by_email("admin@toepwar.com")
    if legacy and legacy.get("password"):
        try:
            if await asyncio.to_thread(verify_password, "admin123", legacy["password"]):
                print("🚨 SECURITY WARNING: admin@toepwar.com still uses the default password. "
                      "Change it or delete this admin immediately.")
        except Exception:
            pass