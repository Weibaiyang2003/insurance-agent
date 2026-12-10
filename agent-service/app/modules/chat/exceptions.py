from app.core.exceptions import ApplicationError


class ChatInterruptPending(ApplicationError):
    """存在待处理审批时，阻止发送新的普通消息。"""

    status_code = 409
    code = "CHAT_INTERRUPT_PENDING"
    message = "当前有待确认的保险方案，请先确认或调整后再发送新消息"


class ChatInterruptNotFound(ApplicationError):
    """没有待处理审批时，拒绝确认或拒绝请求。"""

    status_code = 409
    code = "CHAT_INTERRUPT_NOT_FOUND"
    message = "当前会话没有待确认的方案操作"