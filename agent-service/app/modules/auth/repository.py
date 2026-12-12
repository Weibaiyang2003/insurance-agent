from sqlalchemy import exists,or_,select
from sqlalchemy.ext.asyncio import AsyncSession
from .models import User

class UserRepository:
    def __init__(self,session:AsyncSession):
        self.session = session

    # async def get_user(self,username:str,user_id:int|None=None,email:str|None=None)->User:
    #     condition = [User.username==username]
    #     if user_id:
    #         condition.append(User.id==user_id)
    #     if email:
    #         condition.append(User.email==email)
    #     stmt = select(User).where(*condition)
    #     return await self.session.scalar(stmt)
    async def get_by_id(self, user_id: int) -> User | None:
        return await self.session.get(User, user_id)

    async def get_by_username_or_email(self, account: str) -> User | None:
        stmt = select(User).where(or_(User.username == account, User.email == account))
        return await self.session.scalar(stmt)

    async def exists_by_username_or_email(self, username: str, email: str) -> bool:
        stmt = select(exists().where(or_(User.username == username, User.email == email)))
        return bool(await self.session.scalar(stmt))

    async def add(self, user: User) -> None:
        self.session.add(user)