import argparse
from datetime import timedelta
from getpass import getpass

from email_validator import validate_email
from sqlalchemy import delete, select

from .auth import passwords
from .config import get_settings
from .db import Audit, Company, Lookup, PasswordReset, Session, Usage, User, database, now


def main():
    parser = argparse.ArgumentParser(description="Manage the Signalwork workspace database.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("hash-password", help="Generate an Argon2 password hash for ADMIN_PASSWORD_HASH.")
    admin = commands.add_parser("create-admin")
    admin.add_argument("email")
    admin.add_argument("--name", default="Administrator")
    purge = commands.add_parser("purge-history")
    purge.add_argument("--days", required=True, type=int)
    args = parser.parse_args()
    if args.command == "hash-password":
        password = getpass("Administrator password: ")
        if not 12 <= len(password) <= 128 or password != getpass("Confirm password: "):
            parser.error("Use matching passwords with 12 to 128 characters.")
        print(passwords.hash(password))
        return
    engine, sessions = database(get_settings().database_url)
    try:
        with sessions.begin() as db:
            if args.command == "create-admin":
                email = validate_email(args.email, check_deliverability=False).normalized.lower()
                if db.scalar(select(User.id).where(User.email == email)):
                    parser.error("That email already exists. Use a dedicated administrator email address.")
                password = getpass("New administrator password: ")
                if not 12 <= len(password) <= 128 or password != getpass("Confirm password: "):
                    parser.error("Use matching passwords with 12 to 128 characters.")
                db.add(User(email=email, full_name=args.name[:120], password_hash=passwords.hash(password), is_admin=True))
                print("Administrator created.")
            else:
                if args.days < 1:
                    parser.error("Retention must be at least one day.")
                cutoff = now() - timedelta(days=args.days)
                for model in (Lookup, Usage, Audit):
                    db.execute(delete(model).where(model.created_at < cutoff))
                db.execute(delete(Company).where(~select(Lookup.id).where(Lookup.company_id == Company.id).exists()))
                for model in (Session, PasswordReset):
                    db.execute(delete(model).where(model.expires_at <= now()))
                print("Retention cleanup completed.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
