from app.core.exceptions import ApplicationError


class PolicyNotFound(ApplicationError):
    status_code = 404
    code = "POLICY_NOT_FOUND"
    message = "保单不存在或不属于当前用户"
