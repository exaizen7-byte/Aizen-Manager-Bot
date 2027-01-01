from sqlalchemy import BigInteger, Text, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

class Base(DeclarativeBase):
    pass

class Chat(Base):
    __tablename__ = "chats"
    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    rules: Mapped[str] = mapped_column(Text, default="")
    warn_limit: Mapped[int] = mapped_column(default=3)

class Member(Base):
    __tablename__ = "members"
    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    warns: Mapped[int] = mapped_column(default=0)
    strikes: Mapped[int] = mapped_column(default=0)

class KnownUser(Base):
    __tablename__ = "users"
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str | None] = mapped_column(index=True)

async def connect(url: str):
    engine = create_async_engine(url, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, expire_on_commit=False)

async def remember(sessions, user_id: int, username: str | None):
    async with sessions.begin() as s:
        if username:  # usernames can move between accounts
            await s.execute(update(KnownUser).where(KnownUser.username == username).values(username=None))
        await s.merge(KnownUser(user_id=user_id, username=username))
