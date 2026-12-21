def valid_email(value):
    if not isinstance(value, str) or len(value) > 254 or value.count("@") != 1:
        return False
    name, domain = value.split("@")
    if len(name) > 64 or not all(name.split(".")):
        return False
    if any(not char.isalnum() and char not in ".!#$%&'*+/=?^_`{|}~-" for char in name):
        return False
    parts = domain.split(".")
    if len(parts) < 2 or parts[-1].isdigit():
        return False
    for part in parts:
        if not 1 <= len(part) <= 63 or part.startswith("-") or part.endswith("-"):
            return False
        if not part.replace("-", "").isalnum():
            return False
    return True
