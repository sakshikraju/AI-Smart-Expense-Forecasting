# backend/database.py

import os
from datetime import datetime, date
from typing import Dict, Optional

from sqlalchemy import (
    create_engine,
    Column,
    Integer,
    String,
    Float,
    DateTime,
    Date,
    ForeignKey,
    Text,
)
from sqlalchemy.orm import sessionmaker, declarative_base, relationship
from sqlalchemy.exc import IntegrityError

# ---------- ENGINE & SESSION ----------

DB_URL = "sqlite:///smart_expense.db"

# check_same_thread=False is needed because Streamlit uses multiple threads
engine = create_engine(DB_URL, connect_args={"check_same_thread": False})

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    """
    Get a new DB session (use as a generator).
    Remember to close the session in the consumer (or use 'with' style).
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------- MODELS ----------


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    expenses = relationship("ExpenseRecord", back_populates="user")


class ExpenseRecord(Base):
    __tablename__ = "expense_records"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    # Expense data (match your Excel columns)
    date = Column(Date, nullable=False)
    expense_head = Column(String(255))
    sub_category = Column(String(255))
    amount = Column(Float, nullable=False)
    department = Column(String(255))
    payment_method = Column(String(255))
    vendor = Column(String(255))
    notes = Column(Text)

    # Extra metadata
    category_name = Column(String(255))  # Excel sheet name (e.g. "Marketing")
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="expenses")


# ---------- INIT ----------


def init_db():
    """Create tables if they don't exist."""
    Base.metadata.create_all(bind=engine)


# ---------- USER HELPERS (used by auth.py and main.py) ----------


def get_user_by_email(email: str) -> Optional[User]:
    """
    Return the User or None. Normalizes email to lowercase/trim before lookup.
    """
    db = SessionLocal()
    try:
        return db.query(User).filter(User.email == email.lower().strip()).first()
    finally:
        db.close()


def get_user_by_id(user_id: int) -> Optional[User]:
    db = SessionLocal()
    try:
        return db.query(User).filter(User.id == user_id).first()
    finally:
        db.close()


def create_user(name: str, email: str, password_hash: str) -> User:
    """
    Create a new user. Raises ValueError with a friendly message if email already exists.
    """
    db = SessionLocal()
    try:
        user = User(
            name=name.strip(),
            email=email.lower().strip(),
            password_hash=password_hash,
        )
        db.add(user)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            # Re-check existence to raise a clear error
            existing = db.query(User).filter(User.email == email.lower().strip()).first()
            if existing:
                raise ValueError("A user with this email already exists.")
            # If it wasn't a unique constraint on email, re-raise to surface the original problem
            raise
        db.refresh(user)
        return user
    finally:
        db.close()


# ---------- EXPENSE DATA HELPERS ----------


def clear_user_expenses(user_id: int):
    """Delete old expenses for this user (used before re-import)."""
    db = SessionLocal()
    try:
        db.query(ExpenseRecord).filter(ExpenseRecord.user_id == user_id).delete()
        db.commit()
    finally:
        db.close()


def save_data_dict_for_user(user_id: int, data_dict: Dict[str, "pandas.DataFrame"]):
    """
    Save the Excel data (dict of DataFrames keyed by sheet name) for a user.
    Existing records for that user are cleared first.
    Expects each DataFrame to have columns: Date, Expense Head, Sub-Category, Amount, Department,
    Payment Method, Vendor, Notes
    """
    import pandas as pd  # local import to avoid circulars

    if not data_dict:
        return

    db = SessionLocal()
    try:
        # remove old data for this user
        db.query(ExpenseRecord).filter(ExpenseRecord.user_id == user_id).delete()

        for sheet_name, df in data_dict.items():
            if df is None:
                continue
            if hasattr(df, "empty") and df.empty:
                continue

            for _, row in df.iterrows():
                date_val = row.get("Date")
                if pd.isna(date_val):
                    continue

                if isinstance(date_val, datetime):
                    date_val = date_val.date()
                elif isinstance(date_val, str):
                    try:
                        date_val = pd.to_datetime(date_val).date()
                    except Exception:
                        continue

                amount_val = row.get("Amount", None)
                # handle missing or NaN amounts
                if amount_val is None:
                    continue
                try:
                    if isinstance(amount_val, float) and pd.isna(amount_val):
                        continue
                    amount_float = float(amount_val)
                except Exception:
                    continue

                rec = ExpenseRecord(
                    user_id=user_id,
                    date=date_val,
                    expense_head=row.get("Expense Head"),
                    sub_category=row.get("Sub-Category"),
                    amount=amount_float,
                    department=row.get("Department"),
                    payment_method=row.get("Payment Method"),
                    vendor=row.get("Vendor"),
                    notes=row.get("Notes"),
                    category_name=sheet_name,
                )
                db.add(rec)

        db.commit()
    finally:
        db.close()


def load_data_dict_for_user(user_id: int) -> Dict[str, "pandas.DataFrame"]:
    """
    Load user's stored expenses and return a dict[str, DataFrame]
    shaped like load_excel_data() output.
    """
    import pandas as pd

    db = SessionLocal()
    try:
        records = (
            db.query(ExpenseRecord)
            .filter(ExpenseRecord.user_id == user_id)
            .order_by(ExpenseRecord.date.asc())
            .all()
        )
    finally:
        db.close()

    if not records:
        return {}

    from collections import defaultdict

    grouped = defaultdict(list)

    for r in records:
        grouped[r.category_name or "Expenses"].append(
            {
                "Date": pd.to_datetime(r.date),
                "Expense Head": r.expense_head,
                "Sub-Category": r.sub_category,
                "Amount": r.amount,
                "Department": r.department,
                "Payment Method": r.payment_method,
                "Vendor": r.vendor,
                "Notes": r.notes,
            }
        )

    data_dict: Dict[str, "pandas.DataFrame"] = {}
    for sheet_name, rows in grouped.items():
        df = pd.DataFrame(rows)
        # match the preprocessing expectations
        df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
        df["Amount"] = pd.to_numeric(df["Amount"], errors="coerce")
        df = df.dropna(subset=["Date", "Amount"])
        data_dict[sheet_name] = df

    return data_dict


# ---------- DEBUG / UTILITY HELPERS ----------


def list_all_users():
    """Return a list of all User objects (useful for debugging)."""
    db = SessionLocal()
    try:
        return db.query(User).order_by(User.id).all()
    finally:
        db.close()


def delete_all_users():
    """Delete all users (use carefully; useful for dev/testing)."""
    db = SessionLocal()
    try:
        db.query(ExpenseRecord).delete()
        db.query(User).delete()
        db.commit()
    finally:
        db.close()


# Initialize DB on import (safe: will only create missing tables)
init_db()
