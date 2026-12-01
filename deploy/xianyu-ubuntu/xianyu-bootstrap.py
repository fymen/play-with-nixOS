import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path


def password_hash(password):
    return hashlib.sha256(password.encode()).hexdigest()


admin_password = Path("/run/credentials/admin-password").read_text().strip()
if len(admin_password) < 24:
    raise RuntimeError("Missing or invalid Xianyu admin password")

# Let the application create its own schema before securing the initial admin.
from db_manager import db_manager

with closing(sqlite3.connect(db_manager.db_path)) as connection, connection:
    changed = connection.execute(
        "UPDATE users SET password_hash = ? WHERE username = 'admin' AND password_hash = ?",
        (password_hash(admin_password), password_hash("admin123")),
    ).rowcount
    if changed:
        connection.execute(
            "UPDATE system_settings SET value = 'false' "
            "WHERE key IN ('registration_enabled', 'show_default_login_info')"
        )
    elif not connection.execute("SELECT 1 FROM users WHERE username = 'admin'").fetchone():
        raise RuntimeError("Xianyu database did not initialize the admin account")
