from registry.config import get_settings
u = get_settings().EVAL_DATABASE_URL
u = getattr(u, "get_secret_value", lambda: u)()
print("variable_left_as_text:", "${" in str(u))
