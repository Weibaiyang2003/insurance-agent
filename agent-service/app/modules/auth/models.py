from app.common.models import Base,CreateAtMixin,UpdateAtMixin
from sqlalchemy import String,BigInteger
from sqlalchemy.orm import Mapped,mapped_column


class User(Base,CreateAtMixin,UpdateAtMixin):
    """ 用户ORM模型 """
    __tablename__='users'

    id:Mapped[int]=mapped_column(BigInteger,autoincrement=True,primary_key=True,comment='序号')
    username:Mapped[str]=mapped_column(String(80),comment="用户名")
    email:Mapped[str]=mapped_column(String(160),comment="登录邮箱")
    password_hash:Mapped[str]=mapped_column(String(255),comment="哈希密码")
    display_name:Mapped[str|None]=mapped_column(String(100),comment="页面显示的用户名称")
    status:Mapped[str]=mapped_column(String(30),default='active',server_default='active',comment='账号状态')




