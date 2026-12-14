"""Create synthetic development accounts and one matter.

Development only. The script refuses to run when the environment is production.
It creates no legal data and must never be pointed at an office database.

Usage:
    BLACKCOAT_DATABASE_URL=sqlite:///./var/dev.db python scripts/seed_dev.py
"""

import os
import sys

from sqlalchemy import select

from blackcoat.database import get_session_factory
from blackcoat.models import Matter, MatterMembership, User
from blackcoat.security import hash_password

PASSWORD = os.environ.get("BLACKCOAT_DEV_PASSWORD", "blackcoat-dev-pass")


def main() -> int:
    if os.environ.get("BLACKCOAT_ENVIRONMENT", "development") == "production":
        print("Refusing to seed synthetic accounts in production")
        return 2

    people = [
        ("advocate@blackcoat.local", "Dev Advocate", "owner"),
        ("junior@blackcoat.local", "Dev Junior", "contributor"),
        ("reviewer@blackcoat.local", "Dev Reviewer", "reviewer"),
        ("viewer@blackcoat.local", "Dev Viewer", "viewer"),
    ]
    factory = get_session_factory()
    with factory() as db:
        matter = db.scalar(select(Matter).where(Matter.reference == "GST/2026/0142"))
        if matter is None:
            matter = Matter(
                reference="GST/2026/0142",
                title="Synthetic DRC-07 appeal (development data)",
                jurisdiction="UP GST",
            )
            db.add(matter)
            db.flush()
            print(f"created matter {matter.reference}")
        for email, display_name, role in people:
            user = db.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(
                    email=email,
                    display_name=display_name,
                    password_hash=hash_password(PASSWORD),
                    role="staff",
                )
                db.add(user)
                db.flush()
                print(f"created {role} account {email}")
            membership = db.scalar(
                select(MatterMembership).where(
                    MatterMembership.matter_id == matter.id,
                    MatterMembership.user_id == user.id,
                )
            )
            # Only the advocate and the reviewer hold professional authority.
            authority = role in {"owner", "reviewer"}
            if membership is None:
                db.add(
                    MatterMembership(
                        matter_id=matter.id,
                        user_id=user.id,
                        matter_role=role,
                        professional_authority=authority,
                    )
                )
            elif membership.professional_authority != authority:
                membership.professional_authority = authority
        db.commit()
        print(f"matter id: {matter.id}")
    print("Synthetic development data is ready. Documents still need to be uploaded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
