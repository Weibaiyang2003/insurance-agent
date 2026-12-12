from app.core.exceptions import ApplicationError


class PricingSchemaNotFound(ApplicationError):
    """产品没有生效的试算模板。"""

    status_code = 404
    code = "PRICING_SCHEMA_NOT_FOUND"
    message = "未找到生效的保费试算模板"


class PricingBindingNotFound(ApplicationError):
    """产品没有生效的试算绑定。"""

    status_code = 404
    code = "PRICING_BINDING_NOT_FOUND"
    message = "未找到生效的保费试算绑定"


class InvalidPricingParams(ApplicationError):
    """试算参数的格式、范围或选项有误。"""

    status_code = 400
    code = "INVALID_PRICING_PARAMS"
    message = "保费试算参数不合法"

    def __init__(self, message: str | None = None):
        self.message = message if message else type(self).message
        super().__init__(self.message)


class MissingPricingParams(ApplicationError):
    """缺少试算模板要求的必填项。"""

    status_code = 400
    code = "MISSING_PRICING_PARAMS"
    message = "缺少保费试算必填项"

    def __init__(self, message: str | None = None):
        self.message = message if message  else type(self).message
        super().__init__(self.message)
