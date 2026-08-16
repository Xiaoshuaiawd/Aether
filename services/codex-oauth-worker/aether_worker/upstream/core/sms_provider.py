"""Aether guard for upstream phone/SMS branches that are out of scope."""


class SmsProviderError(RuntimeError):
    pass


class SmsNoBalanceError(SmsProviderError):
    pass


class SmsCodeTimeout(SmsProviderError):
    pass


def __getattr__(name: str):
    raise RuntimeError(f"SMS/phone flow is disabled in Aether OAuth recovery: {name}")
