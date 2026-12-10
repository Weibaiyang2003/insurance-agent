from app.core.exceptions import ApplicationError


class ClaimNotFound(ApplicationError):
    status_code = 404
    code = "CLAIM_NOT_FOUND"
    message = "理赔记录不存在或不属于当前用户"


class ApplicationFormNotFound(ApplicationError):
    status_code = 404
    code = "APPLICATION_FORM_NOT_FOUND"
    message = "理赔申请表文件不存在"
