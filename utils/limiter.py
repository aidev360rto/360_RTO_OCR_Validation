from flask_limiter import Limiter
from flask import request

def get_client_ip():
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr

# Initialize without default_limits to prevent global application
limiter = Limiter(key_func=get_client_ip)
