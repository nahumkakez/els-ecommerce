"""
Cree un utilisateur admin ou promeut un utilisateur existant en admin.
Usage : python tools/create_admin.py <email> [mot_de_passe]
"""
import sqlite3
import os
import sys
from werkzeug.security import generate_password_hash

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "els.db")

def main():
    if len(sys.argv) < 2:
        print("Usage : python tools/create_admin.py <email> [mot_de_passe]")
        sys.exit(1)

    email = sys.argv[1].strip().lower()
    password = sys.argv[2] if len(sys.argv) >= 3 else None

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    user = c.execute("SELECT id, name FROM users WHERE email=?", (email,)).fetchone()

    if user:
        # Promouvoir en admin
        c.execute("UPDATE users SET is_admin=1 WHERE id=?", (user[0],))
        print(f"Utilisateur {email} promu admin (id={user[0]})")
    else:
        if not password or len(password) < 8:
            print("Mot de passe requis (min 8 caracteres) pour creer un nouvel admin")
            sys.exit(1)
        name = "Admin ELS"
        hashed = generate_password_hash(password)
        c.execute(
            "INSERT INTO users (name, email, password, is_admin) VALUES (?, ?, ?, 1)",
            (name, email, hashed)
        )
        print(f"Admin cree : {email} (id={c.lastrowid})")

    conn.commit()
    conn.close()

if __name__ == "__main__":
    main()