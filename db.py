# db.py
import os
from sqlmodel import SQLModel, Field, create_engine, Session
from datetime import datetime
from typing import Optional
from passlib.hash import bcrypt

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./sikopour_chat.db")
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})


# ---------- Models ----------

class Message(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    room_key: str = Field(index=True)
    username: str
    text: str
    ts: datetime = Field(default_factory=datetime.utcnow)

class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(index=True, unique=True)
    password_hash: str

    def verify_password(self, password: str) -> bool:
        return bcrypt.verify(password, self.password_hash)

    @classmethod
    def create(cls, username: str, password: str):
        return cls(username=username, password_hash=bcrypt.hash(password))

# ---------- Helpers ----------

def init_db():
    SQLModel.metadata.create_all(engine)

def get_session():
    return Session(engine)
