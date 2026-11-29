from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from api.core.config import DB_ASYNC_CONNECTION_STR

async_engine = create_async_engine(
   DB_ASYNC_CONNECTION_STR,
   echo=True,
   future=True
)

# Built once at import; building it per request only repeated the same work.
async_session_factory = async_sessionmaker(
    bind=async_engine, class_=AsyncSession, expire_on_commit=False
)

async def get_async_session() -> AsyncGenerator[AsyncSession, None]:
   async with async_session_factory() as session:
       yield session
