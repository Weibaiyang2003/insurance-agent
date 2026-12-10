from app.core.exceptions import ApplicationError
class InsurancePlanNotFound(ApplicationError):
    status_code = 404
    code = "INSURANCE_PLAN_NOT_FOUND"
    message = "方案不存在或不属于当前用户"


class InsurancePlanItemNotFound(ApplicationError):
    status_code = 404
    code = "PLAN_ITEM_NOT_FOUND"
    message = "方案项不存在或不属于当前方案"


class InsurancePlanUserUnavailable(ApplicationError):
    status_code = 401
    code = "INSURANCE_PLAN_USER_UNAVAILABLE"
    message = "用户不存在"


class InsurancePlanInvalidRequest(ApplicationError):
    status_code = 400
    code = "INSURANCE_PLAN_INVALID_REQUEST"

    # 接收具体的异常原因
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message
