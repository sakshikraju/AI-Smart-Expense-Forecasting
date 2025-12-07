# backend/auth.py

import os
import hashlib
from typing import Tuple, Optional

from backend.database import (
    create_user,
    get_user_by_email,
    get_user_by_id,
)

# ---------- PASSWORD HASHING ----------


def _hash_password(password: str, salt: Optional[str] = None) -> str:
    """
    Return "salt$hash". Uses SHA-256 with a random salt.
    (Good enough for this project; for production use bcrypt/argon2.)
    """
    if salt is None:
        salt = os.urandom(16).hex()
    to_hash = (salt + password).encode("utf-8")
    hashed = hashlib.sha256(to_hash).hexdigest()
    return f"{salt}${hashed}"


def _verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, hash_val = stored_hash.split("$", 1)
    except ValueError:
        return False
    new_hash = _hash_password(password, salt).split("$", 1)[1]
    return new_hash == hash_val


# ---------- PUBLIC FUNCTIONS ----------


def register_user(name: str, email: str, password: str) -> Tuple[bool, str]:
    """
    Try to register a new user.
    Returns (success, message).
    """
    if not name or not name.strip():
        return False, "Name cannot be empty."

    if not email or not email.strip():
        return False, "Email cannot be empty."

    email = email.lower().strip()

    # Basic email sanity check
    if "@" not in email or "." not in email.split("@")[-1]:
        return False, "Please provide a valid email address."

    existing = get_user_by_email(email)
    if existing:
        return False, "A user with this email already exists. Please log in instead."

    if len(password) < 6:
        return False, "Password should be at least 6 characters."

    password_hash = _hash_password(password)

    try:
        user = create_user(name=name, email=email, password_hash=password_hash)
    except ValueError as ve:
        # create_user raises ValueError when the email already exists (race-safe)
        return False, str(ve)
    except Exception as e:
        # Unexpected database error
        return False, f"Could not create account due to an internal error: {e}"

    return True, f"Account created successfully for {user.name}. You can log in now."


def authenticate_user(email: str, password: str):
    """
    Authenticate and return the user object if OK, else (None, message).
    """
    if not email or not password:
        return None, "Please enter both email and password."

    email = email.lower().strip()
    user = get_user_by_email(email)
    if not user:
        return None, "No account found with this email."

    if not _verify_password(password, user.password_hash):
        return None, "Incorrect password. Please try again."

    return user, "Login successful."
