import os, sqlite3

IMG_DIR = "static/images/products"
DB = "els.db"

def run():
    if not os.path.exists(DB):
        print("❌ Base introuvable, lance d'abord python app.py"); return
    images = sorted([f for f in os.listdir(IMG_DIR) if f.lower().endswith((".jpg",".jpeg",".png",".webp"))])
    if not images:
        print(f"❌ Aucune image dans {IMG_DIR}/"); return
    conn = sqlite3.connect(DB)
    for img in images:
        name = os.path.splitext(img)[0].replace("_"," ").title()
        exists = conn.execute("SELECT 1 FROM products WHERE image=?", (img,)).fetchone()
        if exists: continue
        conn.execute("""INSERT INTO products
            (name,description,category,price_retail,price_wholesale,min_wholesale_qty,image,stock)
            VALUES (?,?,?,?,?,?,?,?)""",
            (name, "Description à compléter", "Général", 10.0, 8.0, 10, img, 50))
    conn.commit(); conn.close()
    print(f"✅ {len(images)} images importées. Modifie prix via l'admin.")

if __name__ == "__main__":
    run()