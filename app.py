from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.lib.colors import HexColor
import io
from flask import send_file
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import sqlite3, os, secrets
from functools import wraps
from datetime import datetime
# Taux de change USD → FC (Franc Congolais)
EXCHANGE_RATE_FC = 2300
app = Flask(__name__)
import os
app.secret_key = os.environ.get("SECRET_KEY", "els-secret-key-fixe-production-2024-xyz789")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
@app.after_request
def security_headers(response):
    """Ajoute des headers de sécurité à toutes les réponses."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(self), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://unpkg.com https://cdn.jsdelivr.net; "
        "script-src 'self' 'unsafe-inline' https://unpkg.com https://cdn.jsdelivr.net; "
        "img-src 'self' data: https://*.tile.openstreetmap.org; "
        "font-src 'self'"
    )
    return response
@app.before_request
def force_https():
    """Force HTTPS en production (Render)."""
    if os.environ.get("RENDER") and not request.is_secure:
        url = request.url.replace("http://", "https://", 1)
        return redirect(url, code=301)
DB = "els.db"
UPLOAD_FOLDER = os.path.join("static", "images", "products")
ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

DELIVERY_ZONES = {
    "Centre-ville Lubumbashi": 3.0,
    "Kenya": 4.0,
    "Katuba": 4.0,
    "Kampemba": 5.0,
    "Ruashi": 5.0,
    "Annexe": 6.0,
    "Golf": 5.0,
    "Bel-Air": 4.0,
    "Gambela": 6.0,
    "Navundu": 7.0,
}

BULK_DISCOUNTS = [(500, 5), (1000, 10), (2000, 15)]

# ---------- DB ----------
def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        phone TEXT,
        role TEXT DEFAULT 'client',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS products(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        description TEXT,
        category TEXT,
        price_retail REAL NOT NULL,
        price_wholesale REAL NOT NULL,
        min_wholesale_qty INTEGER DEFAULT 10,
        image TEXT,
        stock INTEGER DEFAULT 0,
        active INTEGER DEFAULT 1
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS orders(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        subtotal REAL NOT NULL,
        discount REAL DEFAULT 0,
        delivery_fee REAL DEFAULT 0,
        total REAL NOT NULL,
        status TEXT DEFAULT 'pending',
        payment_method TEXT,
        payment_status TEXT DEFAULT 'unpaid',
        payment_phone TEXT,
        delivery_zone TEXT,
        delivery_address TEXT,
        latitude REAL,
        longitude REAL,
        notes TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        validated_at TEXT,
        FOREIGN KEY(user_id) REFERENCES users(id)
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS order_items(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL,
        product_id INTEGER NOT NULL,
        product_name TEXT NOT NULL,
        quantity INTEGER NOT NULL,
        unit_price REAL NOT NULL,
        price_type TEXT,
        line_total REAL NOT NULL,
        FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE
    )""")
    conn.commit()

    admin = conn.execute("SELECT id FROM users WHERE role='admin'").fetchone()
    if not admin:
        conn.execute(
            "INSERT INTO users(name,email,password,phone,role) VALUES (?,?,?,?,?)",
            ("Admin ELS", "admin@els.cd", generate_password_hash("admin123"), "+243970000000", "admin")
        )
        conn.commit()
    conn.close()

# ---------- SECURITY ----------
def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]

def check_csrf():
    token = request.form.get("csrf_token", "")
    if not token or token != session.get("csrf"):
        abort(400, "Token CSRF invalide")

def login_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*a, **kw)
    return wrapper

def admin_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if "user_id" not in session:
            return redirect(url_for("login"))
        if session.get("role") != "admin":
            abort(403)
        return f(*a, **kw)
    return wrapper

# ---------- PRICE ----------
def compute_unit_price(product, qty):
    if product["min_wholesale_qty"] > 0 and qty >= product["min_wholesale_qty"]:
        return product["price_wholesale"], "gros"
    return product["price_retail"], "détail"

def build_cart_data():
    cart = session.get("cart", {})
    if not cart:
        return [], 0, 0, 0
    conn = get_db()
    ids = list(cart.keys())
    placeholders = ",".join("?" * len(ids))
    products = conn.execute(f"SELECT * FROM products WHERE id IN ({placeholders}) AND active=1", ids).fetchall()
    conn.close()
    items = []
    subtotal = 0.0
    for p in products:
        pid = str(p["id"])
        qty = int(cart.get(pid, 0))
        if qty <= 0: continue
        unit, ptype = compute_unit_price(p, qty)
        line = unit * qty
        items.append({"id": p["id"], "name": p["name"], "image": p["image"],
                      "qty": qty, "unit_price": unit, "price_type": ptype, "line_total": line})
        subtotal += line
    discount = 0
    for threshold, pct in BULK_DISCOUNTS:
        if subtotal >= threshold:
            discount = subtotal * pct / 100
    return items, subtotal, discount, subtotal - discount

# ---------- CONTEXT ----------
@app.context_processor
def inject():
    return dict(
        csrf_token=csrf_token,
        zones=DELIVERY_ZONES,
        cart_count=sum(session.get("cart", {}).values()),
        is_admin=session.get("role") == "admin",
        EXCHANGE_RATE=EXCHANGE_RATE_FC
    )
# ---------- ROUTES CLIENT ----------
@app.route("/")
@login_required
def home():
    q = request.args.get("q", "").strip()
    cat = request.args.get("cat", "")
    conn = get_db()
    sql = "SELECT * FROM products WHERE active=1"
    params = []
    if q:
        sql += " AND (name LIKE ? OR description LIKE ?)"
        params += [f"%{q}%", f"%{q}%"]
    if cat:
        sql += " AND category = ?"
        params.append(cat)
    products = conn.execute(sql + " ORDER BY id DESC", params).fetchall()
    categories = conn.execute("SELECT DISTINCT category FROM products WHERE category IS NOT NULL AND active=1").fetchall()
    conn.close()
    return render_template("index.html", products=products, categories=categories, q=q, cat=cat)

@app.route("/product/<int:pid>")
@login_required
def product_detail(pid):
    conn = get_db()
    p = conn.execute("SELECT * FROM products WHERE id=? AND active=1", (pid,)).fetchone()
    conn.close()
    if not p: abort(404)
    return render_template("product_detail.html", p=p)

# Stockage en mémoire des tentatives de login (par email)
LOGIN_ATTEMPTS = {}

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        
        # Vérifie le nombre de tentatives récentes
        now = datetime.now()
        attempts = LOGIN_ATTEMPTS.get(email, [])
        # Garde uniquement les tentatives des 15 dernières minutes
        attempts = [t for t in attempts if (now - t).total_seconds() < 900]
        
        if len(attempts) >= 5:
            flash("Trop de tentatives. Réessayez dans 15 minutes.", "error")
            return render_template("login.html")
        
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        conn.close()
        
        if user and check_password_hash(user["password"], password):
            LOGIN_ATTEMPTS.pop(email, None)
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session["role"] = user["role"]
            return redirect(url_for("home"))
        else:
            attempts.append(now)
            LOGIN_ATTEMPTS[email] = attempts
            remaining = 5 - len(attempts)
            flash(f"Identifiants incorrects. {remaining} tentative(s) restante(s).", "error")
    
    return render_template("login.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        if not name or not email or len(password) < 6:
            flash("Champs invalides (mot de passe min 6)", "error")
            return render_template("register.html")
        try:
            conn = get_db()
            conn.execute("INSERT INTO users(name,email,password,phone) VALUES (?,?,?,?)",
                         (name, email, generate_password_hash(password), phone))
            conn.commit()
            conn.close()
            flash("Compte créé ! Connectez-vous.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Email déjà utilisé", "error")
    return render_template("register.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# ---------- PANIER ----------
@app.route("/cart")
@login_required
def cart():
    items, subtotal, discount, total = build_cart_data()
    return render_template("cart.html", items=items, subtotal=subtotal, discount=discount, total=total)

@app.route("/cart/add/<int:pid>", methods=["POST"])
@login_required
def cart_add(pid):
    check_csrf()
    qty = max(1, int(request.form.get("qty", 1)))
    cart = session.get("cart", {})
    cart[str(pid)] = cart.get(str(pid), 0) + qty
    session["cart"] = cart
    flash("Ajouté au panier ✅", "success")
    return redirect(request.referrer or url_for("home"))

@app.route("/cart/update/<int:pid>", methods=["POST"])
@login_required
def cart_update(pid):
    check_csrf()
    qty = int(request.form.get("qty", 1))
    cart = session.get("cart", {})
    if qty <= 0:
        cart.pop(str(pid), None)
    else:
        cart[str(pid)] = qty
    session["cart"] = cart
    return redirect(url_for("cart"))

@app.route("/cart/remove/<int:pid>")
@login_required
def cart_remove(pid):
    cart = session.get("cart", {})
    cart.pop(str(pid), None)
    session["cart"] = cart
    return redirect(url_for("cart"))

# ---------- CHECKOUT ----------
@app.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    items, subtotal, discount, total = build_cart_data()
    if not items:
        flash("Panier vide", "error")
        return redirect(url_for("cart"))

    if request.method == "POST":
        check_csrf()
        zone = request.form.get("zone", "")
        address = request.form.get("address", "").strip()
        phone = request.form.get("phone", "").strip()
        pay_method = request.form.get("payment_method", "")
        notes = request.form.get("notes", "").strip()
        lat = request.form.get("latitude") or None
        lng = request.form.get("longitude") or None

        if zone not in DELIVERY_ZONES or not address or not phone or not pay_method:
            flash("Veuillez remplir tous les champs", "error")
            return redirect(url_for("checkout"))

        delivery_fee = DELIVERY_ZONES[zone]
        grand_total = total + delivery_fee

        conn = get_db()
        try:
            with conn:
                cur = conn.execute("""INSERT INTO orders
                    (user_id,subtotal,discount,delivery_fee,total,status,
                     payment_method,payment_status,payment_phone,
                     delivery_zone,delivery_address,latitude,longitude,notes)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (session["user_id"], subtotal, discount, delivery_fee, grand_total,
                     "pending", pay_method, "unpaid", phone,
                     zone, address, lat, lng, notes))
                order_id = cur.lastrowid
                for it in items:
                    conn.execute("""INSERT INTO order_items
                        (order_id,product_id,product_name,quantity,unit_price,price_type,line_total)
                        VALUES (?,?,?,?,?,?,?)""",
                        (order_id, it["id"], it["name"], it["qty"],
                         it["unit_price"], it["price_type"], it["line_total"]))
                except Exception as e:
            conn.rollback()
            conn.close()
            print(f"ERREUR COMMANDE: {e}")
            # Si c'est une erreur de clé étrangère (utilisateur supprimé de la base)
            if "FOREIGN KEY" in str(e):
                session.clear()
                flash("Votre session a expiré. Veuillez vous reconnecter.", "error")
                return redirect(url_for("login"))
            flash("Erreur lors de la commande. Veuillez réessayer.", "error")
            return redirect(url_for("checkout"))
@app.route("/order/success/<int:oid>")
@login_required
def order_success(oid):
    conn = get_db()
    o = conn.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (oid, session["user_id"])).fetchone()
    conn.close()
    if not o: abort(404)
    return render_template("order_success.html", o=o)
# ---------- PAIEMENT MOBILE MONEY ----------
MERCHANT_NUMBERS = {
    "mpesa":  {"name": "M-Pesa", "number": "+243 ", "holder": "ELS Entreprise"},
    "airtel": {"name": "Airtel Money", "number": "+243 999536725", "holder": "ELS Entreprise"},
    "orange": {"name": "Orange Money", "number": "+243 ", "holder": "ELS Entreprise"},
    "cash":   {"name": "Paiement à la livraison", "number": "—", "holder": "—"},
}

@app.route("/payment/<int:oid>", methods=["GET", "POST"])
@login_required
def payment_instructions(oid):
    conn = get_db()
    o = conn.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (oid, session["user_id"])).fetchone()
    conn.close()
    if not o: abort(404)

    if request.method == "POST":
        check_csrf()
        tx_code = request.form.get("transaction_code", "").strip()
        if not tx_code or len(tx_code) < 4:
            flash("Code de transaction invalide (min 4 caractères)", "error")
            return redirect(url_for("payment_instructions", oid=oid))

        conn = get_db()
        conn.execute("""UPDATE orders SET transaction_code=?, payment_status='awaiting_confirmation'
                        WHERE id=?""", (tx_code, oid))
        conn.commit()
        conn.close()
        flash("Code de transaction enregistré. L'admin va confirmer votre paiement ✅", "success")
        return redirect(url_for("my_orders"))

    merchant = MERCHANT_NUMBERS.get(o["payment_method"], {})
    return render_template("payment.html", o=o, merchant=merchant)

# ---------- VALIDATION PAIEMENT (ADMIN) ----------
@app.route("/admin/orders/<int:oid>/confirm-payment", methods=["POST"])
@admin_required
def admin_confirm_payment(oid):
    check_csrf()
    conn = get_db()
    conn.execute("""UPDATE orders SET payment_status='paid', status='paid', 
                    payment_confirmed_at=? WHERE id=?""",
                 (datetime.now().isoformat(), oid))
    conn.commit()
    conn.close()
    flash(f"✅ Paiement de la commande #{oid} confirmé", "success")
    return redirect(request.referrer or url_for("admin_orders"))

# ---------- FACTURE PDF ----------
@app.route("/invoice/<int:oid>")
@login_required
def invoice(oid):
    conn = get_db()
    o = conn.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not o:
        conn.close(); abort(404)
    if o["user_id"] != session["user_id"] and session.get("role") != "admin":
        conn.close(); abort(403)
    items = conn.execute("SELECT * FROM order_items WHERE order_id=?", (oid,)).fetchall()
    user = conn.execute("SELECT * FROM users WHERE id=?", (o["user_id"],)).fetchone()
    conn.close()
    return render_template("invoice.html", o=o, items=items, user=user, 
                         now=datetime.now().strftime("%d/%m/%Y %H:%M"))

@app.route("/my-orders")
@login_required
def my_orders():
    conn = get_db()
    orders = conn.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC", (session["user_id"],)).fetchall()
    conn.close()
    return render_template("my_orders.html", orders=orders)

@app.route("/order/<int:oid>")
@login_required
def order_detail(oid):
    conn = get_db()
    o = conn.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not o:
        conn.close(); abort(404)
    if o["user_id"] != session["user_id"] and session.get("role") != "admin":
        conn.close(); abort(403)
    items = conn.execute("SELECT * FROM order_items WHERE order_id=?", (oid,)).fetchall()
    conn.close()
    return render_template("order_detail.html", o=o, items=items)

# ---------- ADMIN ----------
@app.route("/admin")
@admin_required
def admin_dashboard():
    from datetime import timedelta
    conn = get_db()

    stats = {
        "total_orders": conn.execute("SELECT COUNT(*) c FROM orders").fetchone()["c"],
        "pending_orders": conn.execute("SELECT COUNT(*) c FROM orders WHERE status='pending'").fetchone()["c"],
        "revenue": conn.execute("SELECT COALESCE(SUM(total),0) s FROM orders WHERE payment_status='paid'").fetchone()["s"],
        "products": conn.execute("SELECT COUNT(*) c FROM products WHERE active=1").fetchone()["c"],
        "clients": conn.execute("SELECT COUNT(*) c FROM users WHERE role='client'").fetchone()["c"],
    }

    recent = conn.execute("""SELECT o.*, u.name client FROM orders o
                             JOIN users u ON u.id=o.user_id
                             ORDER BY o.id DESC LIMIT 10""").fetchall()

    # Ventes des 7 derniers jours
    rows = conn.execute("""
        SELECT date(created_at) as d,
               COALESCE(SUM(total),0) as total,
               COUNT(*) as nb
        FROM orders
        WHERE created_at >= date('now','-6 days')
        GROUP BY date(created_at)
    """).fetchall()
    sales_map = {r["d"]: (float(r["total"]), int(r["nb"])) for r in rows}

    labels, sales_data, order_counts = [], [], []
    today = datetime.now().date()
    for i in range(6, -1, -1):
        day = today - timedelta(days=i)
        key = day.strftime("%Y-%m-%d")
        total, nb = sales_map.get(key, (0.0, 0))
        labels.append(day.strftime("%d/%m"))
        sales_data.append(total)
        order_counts.append(nb)

    # Top 5 produits
    top_rows = conn.execute("""
        SELECT product_name, SUM(quantity) as qty
        FROM order_items
        GROUP BY product_name
        ORDER BY qty DESC
        LIMIT 5
    """).fetchall()
    top_labels = [r["product_name"] for r in top_rows]
    top_qty    = [int(r["qty"]) for r in top_rows]

    # Répartition statuts
    status_rows = conn.execute("SELECT status, COUNT(*) c FROM orders GROUP BY status").fetchall()
    status_labels = [r["status"] for r in status_rows]
    status_data   = [int(r["c"]) for r in status_rows]

    conn.close()

    return render_template("admin/dashboard.html",
                           stats=stats, recent=recent,
                           labels=labels, sales_data=sales_data, order_counts=order_counts,
                           top_labels=top_labels, top_qty=top_qty,
                           status_labels=status_labels, status_data=status_data)

@app.route("/admin/products")
@admin_required
def admin_products():
    conn = get_db()
    products = conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
    conn.close()
    return render_template("admin/products.html", products=products)

@app.route("/admin/products/add", methods=["POST"])
@admin_required
def admin_product_add():
    check_csrf()
    name = request.form.get("name", "").strip()
    desc = request.form.get("description", "").strip()
    cat = request.form.get("category", "Général").strip() or "Général"
    pr = float(request.form.get("price_retail", 0) or 0)
    pw = float(request.form.get("price_wholesale", 0) or 0)
    mq = int(request.form.get("min_wholesale_qty", 10) or 10)
    stock = int(request.form.get("stock", 0) or 0)
    image = ""
    file = request.files.get("image")
    if file and file.filename:
        ext = file.filename.rsplit(".", 1)[-1].lower()
        if ext in ALLOWED_EXTENSIONS:
            fname = secrets.token_hex(4) + "_" + secure_filename(file.filename)
            file.save(os.path.join(UPLOAD_FOLDER, fname))
            image = fname
    if not name or pr <= 0 or pw <= 0:
        flash("Nom et prix obligatoires", "error")
        return redirect(url_for("admin_products"))
    conn = get_db()
    conn.execute("""INSERT INTO products(name,description,category,price_retail,price_wholesale,min_wholesale_qty,image,stock)
                    VALUES (?,?,?,?,?,?,?,?)""", (name, desc, cat, pr, pw, mq, image, stock))
    conn.commit()
    conn.close()
    flash("Produit ajouté ✅", "success")
    return redirect(url_for("admin_products"))

@app.route("/admin/products/delete/<int:pid>")
@admin_required
def admin_product_delete(pid):
    conn = get_db()
    conn.execute("UPDATE products SET active=0 WHERE id=?", (pid,))
    conn.commit()
    conn.close()
    flash("Produit désactivé", "success")
    return redirect(url_for("admin_products"))

@app.route("/admin/orders")
@admin_required
def admin_orders():
    status = request.args.get("status", "")
    conn = get_db()
    sql = "SELECT o.*, u.name client, u.email FROM orders o JOIN users u ON u.id=o.user_id"
    params = []
    if status:
        sql += " WHERE o.status=?"
        params.append(status)
    orders = conn.execute(sql + " ORDER BY o.id DESC", params).fetchall()
    conn.close()
    return render_template("admin/orders.html", orders=orders, status_filter=status)

@app.route("/admin/orders/<int:oid>/status", methods=["POST"])
@admin_required
def admin_order_status(oid):
    check_csrf()
    new_status = request.form.get("status")
    valid = {"pending", "confirmed", "paid", "shipped", "delivered", "cancelled"}
    if new_status not in valid:
        flash("Statut invalide", "error")
        return redirect(url_for("admin_orders"))
    conn = get_db()
    if new_status in ("paid", "shipped", "delivered"):
        conn.execute("UPDATE orders SET status=?, payment_status='paid', validated_at=? WHERE id=?",
                     (new_status, datetime.now().isoformat(), oid))
    else:
        conn.execute("UPDATE orders SET status=? WHERE id=?", (new_status, oid))
    conn.commit()
    conn.close()
    flash(f"Commande #{oid} → {new_status}", "success")
    return redirect(request.referrer or url_for("admin_orders"))
# ---------- FACTURE PDF TÉLÉCHARGEABLE ----------
@app.route("/invoice/<int:oid>/pdf")
@login_required
def invoice_pdf(oid):
    conn = get_db()
    o = conn.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not o:
        conn.close()
        abort(404)
    if o["user_id"] != session["user_id"] and session.get("role") != "admin":
        conn.close()
        abort(403)
    items = conn.execute("SELECT * FROM order_items WHERE order_id=?", (oid,)).fetchall()
    user = conn.execute("SELECT * FROM users WHERE id=?", (o["user_id"],)).fetchone()
    conn.close()

    # Génération du PDF en mémoire
    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4

    # --- EN-TÊTE ROUGE ---
    p.setFillColor(HexColor("#ff1a1a"))
    p.rect(0, height - 3*cm, width, 3*cm, fill=1, stroke=0)

    # Logo ELS (3 carrés)
    for i, letter in enumerate(["E", "L", "S"]):
        x = 1.5*cm + i*1.2*cm
        y = height - 2.2*cm
        p.setFillColor(HexColor("#ffffff"))
        p.roundRect(x, y, 1*cm, 1*cm, 0.15*cm, fill=1, stroke=0)
        p.setFillColor(HexColor("#ff1a1a"))
        p.setFont("Helvetica-Bold", 18)
        p.drawCentredString(x + 0.5*cm, y + 0.3*cm, letter)

    # Nom entreprise
    p.setFillColor(HexColor("#ffffff"))
    p.setFont("Helvetica-Bold", 20)
    p.drawString(5.5*cm, height - 1.7*cm, "ELS Store")
    p.setFont("Helvetica", 10)
    p.drawString(5.5*cm, height - 2.2*cm, "Lubumbashi, RDC · +243 970 000 000")

    # "FACTURE" à droite
    p.setFont("Helvetica-Bold", 24)
    p.drawRightString(width - 1.5*cm, height - 1.7*cm, "FACTURE")
    p.setFont("Helvetica", 11)
    p.drawRightString(width - 1.5*cm, height - 2.2*cm, f"#EL-{o['id']:04d}")
    p.drawRightString(width - 1.5*cm, height - 2.6*cm, datetime.now().strftime("%d/%m/%Y %H:%M"))

    # --- INFOS CLIENT + LIVRAISON ---
    y = height - 4.5*cm
    p.setFillColor(HexColor("#333333"))
    p.setFont("Helvetica-Bold", 11)
    p.drawString(1.5*cm, y, "FACTURÉ À")
    p.drawString(11*cm, y, "LIVRAISON")

    p.setFont("Helvetica", 10)
    p.setFillColor(HexColor("#555555"))
    p.drawString(1.5*cm, y - 0.5*cm, user["name"])
    p.drawString(1.5*cm, y - 0.9*cm, user["email"])
    p.drawString(1.5*cm, y - 1.3*cm, o["payment_phone"] or "")

    p.drawString(11*cm, y - 0.5*cm, o["delivery_zone"] or "")
    p.drawString(11*cm, y - 0.9*cm, o["delivery_address"] or "")
    p.drawString(11*cm, y - 1.3*cm, f"Statut : {o['status']}")

    # --- TABLEAU PRODUITS ---
    y = height - 7*cm
    p.setFillColor(HexColor("#ff1a1a"))
    p.rect(1.5*cm, y, width - 3*cm, 0.8*cm, fill=1, stroke=0)

    p.setFillColor(HexColor("#ffffff"))
    p.setFont("Helvetica-Bold", 10)
    p.drawString(1.8*cm, y + 0.25*cm, "PRODUIT")
    p.drawString(9*cm, y + 0.25*cm, "TYPE")
    p.drawRightString(12*cm, y + 0.25*cm, "PRIX UNIT.")
    p.drawRightString(14*cm, y + 0.25*cm, "QTÉ")
    p.drawRightString(width - 1.8*cm, y + 0.25*cm, "TOTAL")

    y -= 0.4*cm
    p.setFillColor(HexColor("#333333"))
    p.setFont("Helvetica", 9)
    for i, it in enumerate(items):
        y -= 0.7*cm
        if i % 2 == 0:
            p.setFillColor(HexColor("#f8f8f8"))
            p.rect(1.5*cm, y - 0.15*cm, width - 3*cm, 0.65*cm, fill=1, stroke=0)
        p.setFillColor(HexColor("#333333"))
        p.setFont("Helvetica", 9)
        name = it["product_name"][:42] + ("..." if len(it["product_name"]) > 42 else "")
        p.drawString(1.8*cm, y, name)
        p.drawString(9*cm, y, it["price_type"])
        p.drawRightString(12*cm, y, f"{it['unit_price']:.2f} $")
        p.drawRightString(14*cm, y, str(it["quantity"]))
        p.drawRightString(width - 1.8*cm, y, f"{it['line_total']:.2f} $")

    # --- TOTAUX ---
    y -= 1.2*cm
    p.setFont("Helvetica", 10)
    p.setFillColor(HexColor("#555555"))
    p.drawRightString(14*cm, y, "Sous-total :")
    p.drawRightString(width - 1.8*cm, y, f"{o['subtotal']:.2f} $")

    if o["discount"] > 0:
        y -= 0.6*cm
        p.setFillColor(HexColor("#00cc66"))
        p.drawRightString(14*cm, y, "Réduction :")
        p.drawRightString(width - 1.8*cm, y, f"-{o['discount']:.2f} $")

    y -= 0.6*cm
    p.setFillColor(HexColor("#555555"))
    p.drawRightString(14*cm, y, "Livraison :")
    p.drawRightString(width - 1.8*cm, y, f"{o['delivery_fee']:.2f} $")

    y -= 1*cm
    p.setStrokeColor(HexColor("#ff1a1a"))
    p.setLineWidth(1.5)
    p.line(11*cm, y + 0.3*cm, width - 1.5*cm, y + 0.3*cm)
    p.setFillColor(HexColor("#ff1a1a"))
    p.setFont("Helvetica-Bold", 14)
    p.drawRightString(14*cm, y - 0.3*cm, "TOTAL :")
    p.drawRightString(width - 1.8*cm, y - 0.3*cm, f"{o['total']:.2f} $")

    # Mode paiement
    y -= 1.2*cm
    p.setFillColor(HexColor("#555555"))
    p.setFont("Helvetica", 9)
    p.drawRightString(width - 1.8*cm, y, 
        f"Mode de paiement : {o['payment_method'].upper()} — {o['payment_status']}")

    # --- PIED DE PAGE ---
    p.setFillColor(HexColor("#999999"))
    p.setFont("Helvetica-Oblique", 9)
    p.drawCentredString(width/2, 2*cm, "Merci pour votre confiance !")
    p.drawCentredString(width/2, 1.5*cm, "ELS Entreprise · Lubumbashi · RDC")
    p.drawCentredString(width/2, 1*cm, "Ce document tient lieu de facture officielle.")

    p.showPage()
    p.save()
    buffer.seek(0)

    return send_file(
        buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"facture_ELS_{o['id']:04d}.pdf"
    )

    # ---------- CARTE LIVREUR ----------
@app.route("/admin/orders/<int:oid>/map")
@admin_required
def order_map(oid):
    conn = get_db()
    o = conn.execute("""SELECT o.*, u.name client, u.email 
                        FROM orders o JOIN users u ON u.id=o.user_id 
                        WHERE o.id=?""", (oid,)).fetchone()
    if not o:
        conn.close(); abort(404)
    items = conn.execute("SELECT * FROM order_items WHERE order_id=?", (oid,)).fetchall()
    conn.close()
    return render_template("order_map.html", o=o, items=items)
# ---------- SUIVI COMMANDE TEMPS RÉEL ----------
@app.route("/order/<int:oid>/suivi")
@login_required
def order_tracking(oid):
    conn = get_db()
    o = conn.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not o:
        conn.close()
        abort(404)
    if o["user_id"] != session["user_id"] and session.get("role") != "admin":
        conn.close()
        abort(403)
    items = conn.execute("SELECT * FROM order_items WHERE order_id=?", (oid,)).fetchall()
    conn.close()
    return render_template("order_tracking.html", o=o, items=items)
# ============================================================
# FONCTIONS D'INITIALISATION (à placer AVANT if __name__)
# ============================================================
def seed_products_if_empty():
    """Ajoute les 34 produits si la base est vide."""
    conn = get_db()
    count = conn.execute("SELECT COUNT(*) c FROM products WHERE active=1").fetchone()["c"]
    if count > 0:
        conn.close()
        return
    print("Base vide, insertion de 34 produits...")

    products = [
        ("Poudre à lever CALISA 1,2kg", "Poudre à lever en sachet de 1,2kg.", "Épicerie", 10.90, 8.85, 10, "calisa_1_2kg.jpg", 50),
        ("Poudre à lever PERDIX 1,1kg", "Poudre à lever en sachet de 1,1kg.", "Épicerie", 11.34, 9.20, 10, "perdix_1_1kg.jpg", 50),
        ("Mayonnaise ALBONA 500ml", "Mayonnaise aux œufs, pot 500ml.", "Sauces", 7.35, 6.05, 12, "albona_500ml.jpg", 100),
        ("Moutarde fine REGINA 435g", "Moutarde de Dijon, 435g.", "Sauces", 4.41, 3.55, 12, "regina_moutarde_435g.jpg", 100),
        ("Œufs fermiers 30 pièces", "Plateau de 30 œufs fermiers.", "Alimentation", 15.40, 13.50, 5, "oeufs_fermiers_30.jpg", 200),
        ("Beurre PRÉSIDENT 200g", "Beurre de qualité, 200g.", "Crèmerie", 10.90, 8.20, 6, "president_200g.jpg", 80),
        ("Beurre NUTRIAS 200g", "Beurre non salé, 200g.", "Crèmerie", 11.10, 9.00, 6, "nutrias_200g.jpg", 80),
        ("Mayonnaise fine REGINA 850g", "Sauce mayonnaise fine, 850g.", "Sauces", 4.53, 3.65, 12, "regina_mayo_850g.jpg", 100),
        ("Lessive OMO Ba 500g", "Lessive en poudre, 500g.", "Hygiène", 21.25, 18.00, 10, "omo_ba_500g.jpg", 120),
        ("Sardines Bon Appétit 125g", "Sardines à l'huile, 125g.", "Conserves", 2.62, 2.35, 20, "sardines_huile_125g.jpg", 200),
        ("Mayonnaise ALBONA 500ml (2)", "Mayonnaise onctueuse, 500ml.", "Sauces", 7.75, 6.50, 12, "mayonnaise_albona_500ml.jpg", 80),
        ("Pétales de maïs EVERYDAY 375g", "Céréales pétales de maïs, 375g.", "Petit-déjeuner", 8.60, 7.20, 10, "petales_mais_375g.jpg", 100),
        ("Macaroni EVERYDAY 500g", "Pâtes macaroni, 500g.", "Pâtes", 4.65, 3.90, 15, "macaroni_500g.jpg", 150),
        ("Huile de tournesol BL 5L", "Bidon d'huile 5 litres.", "Huiles", 45.10, 40.00, 6, "huile_tournesol_5l.jpg", 60),
        ("Barre chocolatée TWIX 50g", "Twix caramel, 50g.", "Confiserie", 2.60, 2.20, 24, "twix_50g.jpg", 200),
        ("Barre chocolatée MARS 51g", "Mars, 51g.", "Confiserie", 2.79, 2.40, 24, "mars_51g.jpg", 200),
        ("Tablette chocolat MILKA 100g", "Chocolat au lait, 100g.", "Confiserie", 5.59, 4.80, 20, "milka_100g.jpg", 150),
        ("Chocolat FERRERO ROCHER 30g", "Ferrero Rocher, 30g.", "Confiserie", 39.46, 35.00, 6, "ferrero_rocher_30g.jpg", 50),
        ("Chocolat KINDER Joy 20g", "Kinder Joy, 20g.", "Confiserie", 4.32, 3.75, 24, "kinder_joy_20g.jpg", 150),
        ("Crème glacée fraise KWAILY 500ml", "Glace fraise, 500ml.", "Surgelés", 11.00, 9.50, 8, "creme_fraise_500ml.jpg", 60),
        ("Crème glacée chocolat KWAILY 500ml", "Glace chocolat, 500ml.", "Surgelés", 11.25, 9.75, 8, "creme_chocolat_500ml.jpg", 60),
        ("Bière HEINEKEN 50cl", "Heineken, 50cl.", "Boissons", 5.30, 4.60, 24, "biere_heineken_50cl.jpg", 200),
        ("Vodka ENERGY Waragi 25cl", "Waragi Shaka, 25cl.", "Boissons", 3.25, 2.80, 24, "vodka_waragi_25cl.jpg", 120),
        ("Bière SKOL 50cl", "Skol, 50cl.", "Boissons", 4.30, 3.75, 24, "biere_skol_50cl.jpg", 200),
        ("Champagne MOËT & CHANDON 75cl", "Brut impérial, 75cl.", "Vins & Spiritueux", 141.30, 130.00, 3, "champagne_moet_75cl.jpg", 20),
        ("Vin Blanc MARTINI 75cl", "Martini blanc, 75cl.", "Vins & Spiritueux", 26.50, 24.00, 6, "vin_blanc_martini_75cl.jpg", 40),
        ("Gel WC EUCALYPTUS 5L", "Gel nettoyant WC, 5L.", "Hygiène", 8.05, 7.00, 6, "gel_wc_eucalyptus_5l.jpg", 60),
        ("Gel WC CITRON 5L", "Gel nettoyant WC, 5L.", "Hygiène", 8.50, 7.40, 6, "gel_wc_citron_5l.jpg", 60),
        ("Congélateur 1 porte FAST COOLING", "Congélateur horizontal 1 porte.", "Électroménager", 350.00, 320.00, 3, "congelateur_1p.jpg", 15),
        ("Congélateur 2 portes FAST COOLING", "Congélateur horizontal 2 portes.", "Électroménager", 520.00, 480.00, 3, "congelateur_2p.jpg", 10),
        ("TV LED 43 4K UHD Bluetooth", "TV LED 43 pouces 4K.", "Électronique", 285.00, 260.00, 3, "tv_43_rocher.jpg", 25),
        ("TV LED 43 Live Smart", "TV LED 43 pouces Live.", "Électronique", 295.00, 270.00, 3, "tv_43_live.jpg", 25),
        ("Huile végétale REGINA 5L", "Huile enrichie A-E, 5L.", "Huiles", 25.00, 22.00, 6, "huile_regina_5l.jpg", 80),
        ("TV LED SIMBA 43 Smart", "TV LED 43 pouces SIMBA.", "Électronique", 275.00, 250.00, 3, "tv_simba.jpg", 25),
    ]

    for p in products:
        conn.execute("""INSERT INTO products
            (name, description, category, price_retail, price_wholesale,
             min_wholesale_qty, image, stock, active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)""", p)
    conn.commit()
    conn.close()
    print("OK - 34 produits inseres")


def seed_admin_if_missing():
    """Cree le compte admin si absent."""
    conn = get_db()
    admin = conn.execute("SELECT id FROM users WHERE role='admin'").fetchone()
    if not admin:
        conn.execute(
            "INSERT INTO users(name,email,password,phone,role) VALUES (?,?,?,?,?)",
            ("Admin ELS", "admin@els.cd", generate_password_hash("admin123"), "+243970000000", "admin")
        )
        conn.commit()
        print("OK - Admin cree")
    conn.close()

# ============================================================
# CHANGER MOT DE PASSE
# ============================================================
@app.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        check_csrf()
        current = request.form.get("current_password", "")
        new = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        
        if not current or not new or not confirm:
            flash("Tous les champs sont obligatoires", "error")
            return redirect(url_for("change_password"))
        
        if new != confirm:
            flash("Les nouveaux mots de passe ne correspondent pas", "error")
            return redirect(url_for("change_password"))
        
        if len(new) < 8:
            flash("Le mot de passe doit contenir au moins 8 caractères", "error")
            return redirect(url_for("change_password"))
        
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone()
        
        if not user or not check_password_hash(user["password"], current):
            conn.close()
            flash("Mot de passe actuel incorrect", "error")
            return redirect(url_for("change_password"))
        
        conn.execute("UPDATE users SET password=? WHERE id=?",
                     (generate_password_hash(new), session["user_id"]))
        conn.commit()
        conn.close()
        
        flash("Mot de passe modifié avec succès", "success")
        return redirect(url_for("home"))
    
    return render_template("change_password.html")
# ============================================================
# POINT D'ENTREE (TOUJOURS A LA FIN DU FICHIER)
# ============================================================
# ============================================================
# MOT DE PASSE OUBLIÉ + RÉINITIALISATION
# ============================================================
@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        
        if user:
            token = secrets.token_urlsafe(32)
            expires = (datetime.now() + timedelta(hours=1)).isoformat()
            
            # Table pour stocker les tokens
            conn.execute("""CREATE TABLE IF NOT EXISTS password_resets(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                token TEXT UNIQUE NOT NULL,
                expires_at TEXT NOT NULL,
                used INTEGER DEFAULT 0
            )""")
            conn.execute("INSERT INTO password_resets(user_id, token, expires_at) VALUES (?,?,?)",
                         (user["id"], token, expires))
            conn.commit()
            
            reset_link = url_for("reset_password", token=token, _external=True)
            print(f"\n=== LIEN DE RÉINITIALISATION ===\n{reset_link}\n================================\n")
        
        conn.close()
        # Message neutre (ne révèle pas si l'email existe)
        flash("Si un compte existe avec cet email, un lien a été généré.", "success")
        return redirect(url_for("login"))
    
    return render_template("forgot_password.html")


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    conn = get_db()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS password_resets(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            token TEXT UNIQUE NOT NULL,
            expires_at TEXT NOT NULL,
            used INTEGER DEFAULT 0
        )""")
        conn.commit()
        reset = conn.execute("""
            SELECT * FROM password_resets
            WHERE token=? AND used=0 AND expires_at > ?
        """, (token, datetime.now().isoformat())).fetchone()
    except Exception:
        reset = None
    
    if not reset:
        conn.close()
        flash("Lien invalide ou expiré", "error")
        return redirect(url_for("login"))
    
    if request.method == "POST":
        new = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        
        if new != confirm or len(new) < 8:
            flash("Mots de passe invalides (min 8 caractères)", "error")
            conn.close()
            return redirect(url_for("reset_password", token=token))
        
        conn.execute("UPDATE users SET password=? WHERE id=?",
                     (generate_password_hash(new), reset["user_id"]))
        conn.execute("UPDATE password_resets SET used=1 WHERE id=?", (reset["id"],))
        conn.commit()
        conn.close()
        
        flash("Mot de passe réinitialisé. Connectez-vous.", "success")
        return redirect(url_for("login"))
    
    conn.close()
    return render_template("reset_password.html", token=token)
# ============================================================
# INITIALISATION (fonctionne en local ET sur Render)
# ============================================================
with app.app_context():
    init_db()
    seed_products_if_empty()
    seed_admin_if_missing()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5678))
    app.run(debug=False, host="0.0.0.0", port=port, use_reloader=False)