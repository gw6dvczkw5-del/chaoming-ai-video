"""No third-party desktop session access in the public distribution."""
def references():
    return []


def connection():
    return {"connected": False, "message": "请自备配音服务或上传已获授权的旁白。"}


def execute(*args, **kwargs):
    raise ValueError(connection()["message"])
