"""
Initialisation des shops ELS et des tables associees.
- Cree la table shops
- Cree la table product_shops (vide au depart)
- Insere les 18 shops de Lubumbashi
- Vide la table products (repartition propre)
"""
import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "els.db")

SHOPS = [
    ("BL01", "Shop BL01", "Lubumbashi", None),
    ("BL02", "Shop BL02", "Lubumbashi", None),
    ("3",    "Shop 3",    "Lubumbashi", None),
    ("4",    "Shop 4",    "Lubumbashi", None),
    ("5",    "Shop 5",    "Lubumbashi", None),
    ("7",    "Shop 7",    "Lubumbashi", None),
    ("10",   "Shop 10",   "Lubumbashi", None),
    ("11",   "Shop 11",   "Lubumbashi", None),
    ("12",   "Shop 12",   "Lubumbashi", None),
    ("13",   "Shop 13",   "Lubumbashi", None),
    ("14",   "Shop 14",   "Lubumbashi", None),
    ("15",   "Shop 15",   "Lubumbashi", None),
    ("17",   "Shop 17",   "Lubumbashi", None),
    ("18",   "Shop 18",   "Lubumbashi", None),
    ("21",   "Shop 21",   "Lubumbashi", None),
    ("22",   "Shop 22",   "Lubumbashi", None),
    ("23",   "Shop 23",   "Lubumbashi", None),
    ("24",   "Shop 24",   "Lubumbashi", None),
]

def init():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # Table shops
    c.execute("""
        CREATE TABLE IF NOT EXISTS shops (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            numero TEXT UNIQUE NOT NULL,
            nom TEXT NOT NULL,
            quartier TEXT NOT NULL DEFAULT 'Lubumbashi',
            telephone TEXT,
            actif INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Table product_shops (lien produit <-> shop avec stock)
    c.execute("""
        CREATE TABLE IF NOT EXISTS product_shops (
            product_id INTEGER NOT NULL,
            shop_id INTEGER NOT NULL,
            stock INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (product_id, shop_id),
            FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE,
            FOREIGN KEY (shop_id) REFERENCES shops(id) ON DELETE CASCADE
        )
    """)

    # Colonne is_admin sur users (migration douce)
    c.execute("PRAGMA table_info(users)")
    cols = [r[1] for r in c.fetchall()]
    if "is_admin" not in cols:
        c.execute("ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0")
        print("Colonne is_admin ajoutee a users")

    # Vider products (repartition propre)
    c.execute("DELETE FROM products")
    c.execute("DELETE FROM sqlite_sequence WHERE name='products'")
    print("Table products videe")

    # Inserer les shops (ignorer si deja presents)
    for numero, nom, quartier, tel in SHOPS:
        try:
            c.execute(
                "INSERT INTO shops (numero, nom, quartier, telephone) VALUES (?, ?, ?, ?)",
                (numero, nom, quartier, tel)
            )
        except sqlite3.IntegrityError:
            pass  # shop deja present

    conn.commit()

    # Verification
    nb_shops = c.execute("SELECT COUNT(*) FROM shops").fetchone()[0]
    nb_products = c.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    nb_links = c.execute("SELECT COUNT(*) FROM product_shops").fetchone()[0]
    print(f"Shops : {nb_shops}")
    print(f"Produits : {nb_products}")
    print(f"Liens product_shops : {nb_links}")

    conn.close()

if __name__ == "__main__":
    init()