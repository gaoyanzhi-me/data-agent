import uuid


# 获取uuid
def get_uuid() -> str:
    return str(uuid.uuid4())


# 获取没有-的uuid
def get_uuid_hex() -> str:
    return uuid.uuid4().hex


# 将传入的字符串转化成确定性的uuid（同一个字符串转化永远一致）
def get_confirm_uuid(key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, key))


# 将传入的字符串转化成没有-的确定性的uuid
def get_confirm_uuid_hex(key: str) -> str:
    return uuid.uuid5(uuid.NAMESPACE_DNS, key).hex
