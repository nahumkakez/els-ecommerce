"""
Installe les 34 produits ELS avec images + prix.
Lance une seule fois : python tools/setup_products.py
"""
import os
import shutil
import sqlite3

IMG_DIR = "static/images/products"
TEMP1 = "static/images/temp_cat1"
TEMP2 = "static/images/temp_cat2"
DB = "els.db"

# ============================================================
# PRODUITS DU CATALOGUE 1 (8 produits - grille 4x2)
# Ordre : gauche→droite, haut→bas
# ============================================================
CATALOGUE_1 = [
    # (fichier_temp, nom_final, nom_produit, categorie, prix_detail, prix_gros, qte_min_gros, stock, description)
    ("produit_01.jpg", "calisa_1_2kg.jpg",
     "Poudre à lever CALISA 1,2kg", "Épicerie",
     10.90, 8.85, 10, 50,
     "Poudre à lever en sachet de 1,2kg. Idéale pour la pâtisserie."),

    ("produit_02.jpg", "perdix_1_1kg.jpg",
     "Poudre à lever PERDIX 1,1kg", "Épicerie",
     11.34, 9.20, 10, 50,
     "Poudre à lever en sachet de 1,1kg. Qualité professionnelle."),

    ("produit_03.jpg", "albona_500ml.jpg",
     "Mayonnaise ALBONA 500ml", "Sauces",
     7.35, 6.05, 12, 100,
     "Mayonnaise aux œufs Albona, pot de 500ml."),

    ("produit_04.jpg", "regina_moutarde_435g.jpg",
     "Moutarde fine REGINA 435g", "Sauces",
     4.41, 3.55, 12, 100,
     "Moutarde de Dijon fine et forte Regina, 435g."),

    ("produit_05.jpg", "oeufs_fermiers_30.jpg",
     "Œufs fermiers 30 pièces", "Alimentation",
     15.40, 13.50, 5, 200,
     "Plateau de 30 œufs fermiers frais de gros calibre."),

    ("produit_06.jpg", "president_200g.jpg",
     "Beurre PRÉSIDENT 200g", "Crèmerie",
     10.90, 8.20, 6, 80,
     "Beurre de qualité Président, plaquette de 200g."),

    ("produit_07.jpg", "nutrias_200g.jpg",
     "Beurre NUTRIAS 200g", "Crèmerie",
     11.10, 9.00, 6, 80,
     "Beurre et sel non salé Nutrias, 200g."),

    ("produit_08.jpg", "regina_mayo_850g.jpg",
     "Mayonnaise fine REGINA 850g", "Sauces",
     4.53, 3.65, 12, 100,
     "Sauce mayonnaise fine et forte Regina, 850g."),
]

# ============================================================
# PRODUITS DU CATALOGUE 2 (20 produits - grille 4x5)
# ============================================================
CATALOGUE_2 = [
    ("produit_01.jpg", "omo_ba_500g.jpg",
     "Lessive en poudre OMO Ba 500g", "Hygiène",
     21.25, 18.00, 10, 120, "Lessive en poudre OMO Ba, sachet 500g."),

    ("produit_02.jpg", "sardines_huile_125g.jpg",
     "Sardines à l'huile Bon Appétit 125g", "Conserves",
     2.62, 2.35, 20, 200, "Boîte de sardines à l'huile, 125g."),

    ("produit_03.jpg", "mayonnaise_albona_500ml.jpg",
     "Mayonnaise aux œufs ALBONA 500ml", "Sauces",
     7.75, 6.50, 12, 80, "Mayonnaise onctueuse aux œufs, pot 500ml."),

    ("produit_04.jpg", "petales_mais_375g.jpg",
     "Pétales de maïs EVERYDAY 375g", "Petit-déjeuner",
     8.60, 7.20, 10, 100, "Céréales pétales de maïs, 375g."),

    ("produit_05.jpg", "macaroni_500g.jpg",
     "Macaroni EVERYDAY 500g", "Pâtes",
     4.65, 3.90, 15, 150, "Pâtes macaroni de qualité, 500g."),

    ("produit_06.jpg", "huile_tournesol_5l.jpg",
     "Huile de tournesol BL 5L", "Huiles",
     45.10, 40.00, 6, 60, "Bidon d'huile de tournesol 5 litres."),

    ("produit_07.jpg", "twix_50g.jpg",
     "Barre chocolatée TWIX 50g", "Confiserie",
     2.60, 2.20, 24, 200, "Barre chocolatée Twix caramel, 50g."),

    ("produit_08.jpg", "mars_51g.jpg",
     "Barre chocolatée MARS 51g", "Confiserie",
     2.79, 2.40, 24, 200, "Barre chocolatée Mars, 51g."),

    ("produit_09.jpg", "milka_100g.jpg",
     "Tablette chocolat MILKA 100g", "Confiserie",
     5.59, 4.80, 20, 150, "Tablette de chocolat au lait Milka, 100g."),

    ("produit_10.jpg", "ferrero_rocher_30g.jpg",
     "Chocolat FERRERO ROCHER 30g", "Confiserie",
     39.46, 35.00, 6, 50, "Boîte de chocolats Ferrero Rocher, 30g."),

    ("produit_11.jpg", "kinder_joy_20g.jpg",
     "Chocolat KINDER Joy 20g", "Confiserie",
     4.32, 3.75, 24, 150, "Barre chocolatée Kinder Joy, 20g."),

    ("produit_12.jpg", "creme_fraise_500ml.jpg",
     "Crème glacée fraise KWAILY 500ml", "Surgelés",
     11.00, 9.50, 8, 60, "Crème glacée parfum fraise, 500ml."),

    ("produit_13.jpg", "creme_chocolat_500ml.jpg",
     "Crème glacée chocolat KWAILY 500ml", "Surgelés",
     11.25, 9.75, 8, 60, "Crème glacée parfum chocolat, 500ml."),

    ("produit_14.jpg", "biere_heineken_50cl.jpg",
     "Bière HEINEKEN 50cl", "Boissons",
     5.30, 4.60, 24, 200, "Bouteille de bière Heineken 50cl."),

    ("produit_15.jpg", "vodka_waragi_25cl.jpg",
     "Vodka ENERGY Waragi 25cl", "Boissons",
     3.25, 2.80, 24, 120, "Vodka Waragi Shaka, 25cl."),

    ("produit_16.jpg", "biere_skol_50cl.jpg",
     "Bière SKOL 50cl", "Boissons",
     4.30, 3.75, 24, 200, "Bouteille de bière Skol 50cl."),

    ("produit_17.jpg", "champagne_moet_75cl.jpg",
     "Champagne MOËT & CHANDON 75cl", "Vins & Spiritueux",
     141.30, 130.00, 3, 20, "Champagne brut impérial Moët & Chandon 75cl."),

    ("produit_18.jpg", "vin_blanc_martini_75cl.jpg",
     "Vin Blanc MARTINI 75cl", "Vins & Spiritueux",
     26.50, 24.00, 6, 40, "Vin blanc Martini, bouteille 75cl."),

    ("produit_19.jpg", "gel_wc_eucalyptus_5l.jpg",
     "Gel WC EUCALYPTUS 5L", "Hygiène",
     8.05, 7.00, 6, 60, "Gel nettoyant WC parfum eucalyptus, 5L."),

    ("produit_20.jpg", "gel_wc_citron_5l.jpg",
     "Gel WC CITRON 5L", "Hygiène",
     8.50, 7.40, 6, 60, "Gel nettoyant WC parfum citron, 5L."),
]

# ============================================================
# PRODUITS INDIVIDUELS (déjà dans static/images/products)
# ============================================================
INDIVIDUELS = [
    ("congelateur_1p.jpg",
     "Congélateur 1 porte FAST COOLING", "Électroménager",
     350.00, 320.00, 3, 15,
     "Congélateur horizontal 1 porte avec couvercle, technologie Fast Cooling."),

    ("congelateur_2p.jpg",
     "Congélateur 2 portes FAST COOLING", "Électroménager",
     520.00, 480.00, 3, 10,
     "Congélateur horizontal 2 portes, grande capacité Fast Cooling."),

    ("tv_43_rocher.jpg",
     "Télévision LED 43\" 4K UHD Bluetooth", "Électronique",
     285.00, 260.00, 3, 25,
     "TV LED 43 pouces 4K UHD avec Bluetooth intégré et pieds."),

    ("tv_43_live.jpg",
     "Télévision LED 43\" Live Smart", "Électronique",
     295.00, 270.00, 3, 25,
     "TV LED 43 pouces avec application Live intégrée."),

    ("huile_regina_5l.jpg",
     "Huile végétale REGINA 5L", "Huiles",
     25.00, 22.00, 6, 80,
     "Huile végétale enrichie en vitamines A-E Regina, bidon 5 litres."),

    ("tv_simba.jpg",
     "Télévision LED SIMBA 43\" Smart", "Électronique",
     275.00, 250.00, 3, 25,
     "TV LED 43 pouces SIMBA avec applications intégrées."),
]

# ============================================================
# EXÉCUTION
# ============================================================
def install():
    if not os.path.exists(DB):
        print("❌ Base introuvable. Lance d'abord : python app.py")
        return

    # 1. Copier les 8 du catalogue 1
    print("\n📦 Copie catalogue 1...")
    for (src, dst, *_rest) in CATALOGUE_1:
        s = os.path.join(TEMP1, src)
        d = os.path.join(IMG_DIR, dst)
        if os.path.exists(s):
            shutil.copy(s, d)
            print(f"✅ {dst}")
        else:
            print(f"⚠️ Manquant : {s}")

    # 2. Copier les 20 du catalogue 2
    print("\n📦 Copie catalogue 2...")
    for (src, dst, *_rest) in CATALOGUE_2:
        s = os.path.join(TEMP2, src)
        d = os.path.join(IMG_DIR, dst)
        if os.path.exists(s):
            shutil.copy(s, d)
            print(f"✅ {dst}")
        else:
            print(f"⚠️ Manquant : {s}")

    # 3. Vérifier les 6 individuelles
    print("\n📦 Vérification individuelles...")
    for (img, *_rest) in INDIVIDUELS:
        d = os.path.join(IMG_DIR, img)
        if os.path.exists(d):
            print(f"✅ {img}")
        else:
            print(f"⚠️ Manquant : {d}")

    # 4. Insérer en base
    print("\n💾 Insertion en base...")
    conn = sqlite3.connect(DB)
    added = 0
    all_products = []
    for row in CATALOGUE_1:
        all_products.append(row[1:])  # skip src
    for row in CATALOGUE_2:
        all_products.append(row[1:])
    for row in INDIVIDUELS:
        all_products.append(row)

    for prod in all_products:
        img, name, cat, pd, pw, mq, stock, desc = prod
        exists = conn.execute("SELECT 1 FROM products WHERE image=?", (img,)).fetchone()
        if exists:
            print(f"⚠️ Existe déjà : {name}")
            continue
        conn.execute("""INSERT INTO products
            (name, description, category, price_retail, price_wholesale,
             min_wholesale_qty, image, stock, active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)""",
            (name, desc, cat, pd, pw, mq, img, stock))
        print(f"✅ {name} — {pd}$ / {pw}$ gros")
        added += 1

    conn.commit()
    conn.close()
    print(f"\n🎉 {added} produit(s) ajouté(s) en base !")
    print("👉 Lance : python app.py")
    print("👉 Puis : http://127.0.0.1:5000")

if __name__ == "__main__":
    install()