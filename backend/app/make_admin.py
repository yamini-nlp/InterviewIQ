import asyncio
import sys

from app.database import close_db, connect_db, get_db


async def make_admin(email: str) -> int:
    await connect_db()
    db = get_db()
    if db is None:
        print("Database unavailable")
        return 1
    result = await db.users.update_one({"email": email.lower().strip()}, {"$set": {"role": "admin"}})
    await close_db()
    if result.matched_count == 0:
        print("No user found with that email")
        return 1
    print("Admin role assigned")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python -m app.make_admin <email>")
        sys.exit(2)
    sys.exit(asyncio.run(make_admin(sys.argv[1])))
