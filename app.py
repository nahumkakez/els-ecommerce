import os
import re
import time
import secrets
from functools import wraps
from datetime import datetime, timedelta

import psycopg2
import psycopg2.extras
from psycopg2 import errors as pg_errors

from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, g, abort, jsonify
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from werkzeug.middleware.proxy_fix import ProxyFix


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "images", "products")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}

DATABASE_URL = os.environ.get("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("La variable d'environnement DATABASE_URL est manquante.")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me-in-production")

app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV") == "production",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)


# ---------------------------------------------------------------------------
# Base de donnees (PostgreSQL)
# ---------------------------------------------------------------------------
def get_db():
    if "db" not in g:
        g.db = psycopg2.connect(DATABASE_URL, cursor_factory=psycopg2.extras.RealDictCursor)
        g.db.autocommit = False
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    conn = psycopg2.connect(DATABASE_URL)
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS products (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT,
            price_retail DOUBLE PRECISION NOT NULL DEFAULT 0,
            price_wholesale DOUBLE PRECISION NOT NULL DEFAULT 0,
            min_wholesale_qty INTEGER NOT NULL DEFAULT 1,
            price_detail DOUBLE PRECISION NOT NULL DEFAULT 0,
            price_gros DOUBLE PRECISION NOT NULL DEFAULT 0,
            image TEXT,
            stock INTEGER NOT NULL DEFAULT 0,
            active INTEGER NOT NULL DEFAULT 1,
            category TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS shops (
            id SERIAL PRIMARY KEY,
            numero TEXT UNIQUE NOT NULL,
            nom TEXT NOT NULL,
            quartier TEXT NOT NULL DEFAULT 'Lubumbashi',
            telephone TEXT,
            actif INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS product_shops (
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
            stock INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (product_id, shop_id)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            shop_id INTEGER REFERENCES shops(id),
            subtotal DOUBLE PRECISION NOT NULL DEFAULT 0,
            discount DOUBLE PRECISION NOT NULL DEFAULT 0,
            delivery_fee DOUBLE PRECISION NOT NULL DEFAULT 0,
            total DOUBLE PRECISION NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'en_attente',
            payment_method TEXT,
            payment_status TEXT NOT NULL DEFAULT 'non_paye',
            payment_phone TEXT,
            delivery_zone TEXT,
            delivery_address TEXT,
            latitude DOUBLE PRECISION,
            longitude DOUBLE PRECISION,
            notes TEXT,
            phone TEXT,
            address TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            validated_at TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS order_items (
            id SERIAL PRIMARY KEY,
            order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
            product_id INTEGER NOT NULL REFERENCES products(id),
            product_name TEXT,
            quantity INTEGER NOT NULL DEFAULT 1,
            unit_price DOUBLE PRECISION NOT NULL DEFAULT 0,
            price_type TEXT,
            line_total DOUBLE PRECISION NOT NULL DEFAULT 0
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS admin_logs (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            details TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.commit()
    conn.close()


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Veuillez vous connecter.", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Veuillez vous connecter.", "error")
            return redirect(url_for("login"))
        db = get_db()
        cur = db.cursor()
        cur.execute("SELECT is_admin FROM users WHERE id=%s", (session["user_id"],))
        user = cur.fetchone()
        if not user or not user["is_admin"]:
            abort(403)
        return f(*args, **kwargs)
    return wrapper


def validate_email(email):
    return re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email or "") is not None


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def log_admin(action, details=""):
    db = get_db()
    cur = db.cursor()
    cur.execute(
        "INSERT INTO admin_logs (user_id, action, details) VALUES (%s, %s, %s)",
        (session.get("user_id"), action, details)
    )
    db.commit()


_attempts = {}
RATE_LIMIT_WINDOW = 900
RATE_LIMIT_MAX = 5


def check_rate_limit(key):
    now = time.time()
    attempts = _attempts.get(key, [])
    attempts = [t for t in attempts if now - t < RATE_LIMIT_WINDOW]
    _attempts[key] = attempts
    return len(attempts) < RATE_LIMIT_MAX


def record_attempt(key):
    _attempts.setdefault(key, []).append(time.time())


def get_cart_count():
    cart = session.get("cart", {})
    if isinstance(cart, dict):
        return sum(cart.values())
    return len(cart)


def get_csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(32)
    return session["_csrf_token"]


def verify_csrf():
    token = request.form.get("_csrf_token") or ""
    expected = session.get("_csrf_token", "")
    if not expected or not secrets.compare_digest(token, expected):
        abort(403)


@app.context_processor
def inject_globals():
    return {
        "cart_count": get_cart_count(),
        "current_year": datetime.now().year,
        "csrf_token": get_csrf_token(),
    }


@app.before_request
def csrf_protect():
    if request.method == "POST":
        if not request.path.startswith("/api/"):
            verify_csrf()


@app.before_request
def force_https():
    if os.environ.get("FLASK_ENV") == "production":
        if not request.is_secure and not request.path.startswith("/static/"):
            url = request.url.replace("http://", "https://", 1)
            return redirect(url, code=301)


@app.after_request
def add_security_headers(response):
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if os.environ.get("FLASK_ENV") == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
    return response


@app.after_request
def add_cache_headers(response):
    if request.path.startswith("/static/"):
        response.cache_control.max_age = 86400
        response.cache_control.public = True
    return response


@app.errorhandler(403)
def forbidden(e):
    return render_template("403.html"), 403


@app.errorhandler(404)
def not_found(e):
    return render_template("404.html"), 404


@app.errorhandler(500)
def server_error(e):
    return render_template("500.html"), 500


# ---------------------------------------------------------------------------
# Authentification
# ---------------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        key = f"login:{request.remote_addr}:{email}"
        if not check_rate_limit(key):
            flash("Trop de tentatives. Reessayez dans 15 minutes.", "error")
            return render_template("login.html")

        db = get_db()
        cur = db.cursor()
        cur.execute("SELECT * FROM users WHERE email=%s", (email,))
        user = cur.fetchone()
        if user and check_password_hash(user["password"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session["is_admin"] = bool(user["is_admin"])
            session.permanent = True
            return redirect(url_for("home"))
        record_attempt(key)
        flash("Email ou mot de passe incorrect.", "error")
    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm") or ""

        if not name or len(name) < 2:
            flash("Nom invalide.", "error")
        elif not validate_email(email):
            flash("Email invalide.", "error")
        elif len(password) < 8:
            flash("Le mot de passe doit contenir au moins 8 caracteres.", "error")
        elif password != confirm:
            flash("Les mots de passe ne correspondent pas.", "error")
        else:
            db = get_db()
            cur = db.cursor()
            try:
                cur.execute(
                    "INSERT INTO users (name, email, password) VALUES (%s, %s, %s)",
                    (name, email, generate_password_hash(password))
                )
                db.commit()
                flash("Compte cree. Connectez-vous.", "success")
                return redirect(url_for("login"))
            except pg_errors.UniqueViolation:
                db.rollback()
                flash("Cet email est deja utilise.", "error")
    return render_template("register.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# Boutique
# ---------------------------------------------------------------------------
@app.route("/")
@login_required
def home():
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT * FROM products ORDER BY name")
    products = cur.fetchall()
    cur.execute("SELECT * FROM shops WHERE actif=1 ORDER BY numero")
    shops = cur.fetchall()
    return render_template("index.html", products=products, shops=shops)


@app.route("/product/<int:pid>")
@login_required
def product_detail(pid):
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT * FROM products WHERE id=%s", (pid,))
    product = cur.fetchone()
    if not product:
        abort(404)
    cur.execute("""
        SELECT s.*, ps.stock
        FROM shops s
        JOIN product_shops ps ON ps.shop_id = s.id
        WHERE ps.product_id = %s AND s.actif = 1
        ORDER BY s.numero
    """, (pid,))
    shops = cur.fetchall()
    return render_template("product_detail.html", product=product, shops=shops)


# ---------------------------------------------------------------------------
# Shops
# ---------------------------------------------------------------------------
@app.route("/shops")
@login_required
def shops():
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT * FROM shops WHERE actif=1 ORDER BY numero")
    all_shops = cur.fetchall()
    return render_template("shops.html", shops=all_shops)


@app.route("/shop/<int:sid>")
@login_required
def shop_detail(sid):
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT * FROM shops WHERE id=%s AND actif=1", (sid,))
    shop = cur.fetchone()
    if not shop:
        abort(404)
    cur.execute("""
        SELECT p.*, ps.stock
        FROM products p
        JOIN product_shops ps ON ps.product_id = p.id
        WHERE ps.shop_id = %s AND ps.stock > 0
        ORDER BY p.name
    """, (sid,))
    products = cur.fetchall()
    return render_template("shop_detail.html", shop=shop, products=products)


@app.route("/api/shops")
@login_required
def api_shops():
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT id, numero, nom, quartier FROM shops WHERE actif=1 ORDER BY numero")
    rows = cur.fetchall()
    return jsonify([dict(r) for r in rows])


# ---------------------------------------------------------------------------
# Panier
# ---------------------------------------------------------------------------
@app.route("/cart")
@login_required
def cart():
    cart = session.get("cart", {})
    items = []
    total = 0.0
    if cart:
        db = get_db()
        cur = db.cursor()
        ids = [int(k) for k in cart.keys()]
        cur.execute("SELECT * FROM products WHERE id = ANY(%s)", (ids,))
        rows = cur.fetchall()
        by_id = {str(r["id"]): r for r in rows}
        for pid_str, qty in cart.items():
            if pid_str in by_id:
                p = by_id[pid_str]
                subtotal = p["price_detail"] * qty
                items.append({
                    "id": p["id"],
                    "name": p["name"],
                    "description": p["description"],
                    "price_detail": p["price_detail"],
                    "image": p["image"],
                    "quantity": qty,
                    "subtotal": subtotal,
                })
                total += subtotal
    return render_template("cart.html", items=items, total=total)


@app.route("/cart/add/<int:pid>", methods=["POST"])
@login_required
def add_to_cart(pid):
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT id FROM products WHERE id=%s", (pid,))
    if not cur.fetchone():
        abort(404)
    cart = session.get("cart", {})
    key = str(pid)
    cart[key] = cart.get(key, 0) + 1
    session["cart"] = cart
    flash("Article ajoute au panier.", "success")
    return redirect(request.referrer or url_for("home"))


@app.route("/cart/update/<int:pid>", methods=["POST"])
@login_required
def update_cart(pid):
    action = request.form.get("action")
    cart = session.get("cart", {})
    key = str(pid)
    if key in cart:
        if action == "increment":
            cart[key] += 1
        elif action == "decrement":
            cart[key] -= 1
            if cart[key] <= 0:
                del cart[key]
    session["cart"] = cart
    return redirect(url_for("cart"))


@app.route("/cart/remove/<int:pid>")
@login_required
def remove_from_cart(pid):
    cart = session.get("cart", {})
    key = str(pid)
    if key in cart:
        del cart[key]
    session["cart"] = cart
    return redirect(url_for("cart"))


# ---------------------------------------------------------------------------
# Commandes
# ---------------------------------------------------------------------------
@app.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    db = get_db()
    cart = session.get("cart", {})
    if not cart:
        flash("Votre panier est vide.", "error")
        return redirect(url_for("cart"))

    cur = db.cursor()
    ids = [int(k) for k in cart.keys()]
    cur.execute("SELECT * FROM products WHERE id = ANY(%s)", (ids,))
    rows = cur.fetchall()
    by_id = {str(r["id"]): r for r in rows}
    items = []
    total = 0.0
    for pid_str, qty in cart.items():
        if pid_str in by_id:
            p = by_id[pid_str]
            items.append({
                "id": p["id"],
                "name": p["name"],
                "description": p["description"],
                "price_detail": p["price_detail"],
                "quantity": qty,
                "subtotal": p["price_detail"] * qty,
            })
            total += p["price_detail"] * qty

    cur.execute("SELECT * FROM shops WHERE actif=1 ORDER BY numero")
    shops = cur.fetchall()

    if request.method == "POST":
        shop_id = request.form.get("shop_id", type=int)
        address = (request.form.get("address") or "").strip()
        phone = (request.form.get("phone") or "").strip()
        latitude = request.form.get("latitude", type=float)
        longitude = request.form.get("longitude", type=float)
        payment_method = request.form.get("payment_method") or "especes"

        if not shop_id:
            flash("Veuillez choisir un shop.", "error")
            return render_template("checkout.html", items=items, total=total, shops=shops)
        cur.execute("SELECT id FROM shops WHERE id=%s AND actif=1", (shop_id,))
        if not cur.fetchone():
            flash("Shop invalide.", "error")
            return render_template("checkout.html", items=items, total=total, shops=shops)

        cur.execute(
            """INSERT INTO orders
               (user_id, shop_id, subtotal, discount, delivery_fee, total,
                status, payment_method, payment_status, payment_phone,
                delivery_zone, delivery_address, latitude, longitude,
                phone, address)
               VALUES (%s, %s, %s, 0, 0, %s, 'en_attente', %s, 'non_paye', %s,
                       %s, %s, %s, %s, %s, %s)
               RETURNING id""",
            (session["user_id"], shop_id, total, total,
             payment_method, phone, "Lubumbashi", address or "",
             latitude, longitude, phone, address or "")
        )
        order_id = cur.fetchone()["id"]
        for item in items:
            cur.execute(
                """INSERT INTO order_items
                   (order_id, product_id, product_name, quantity, unit_price, line_total)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (order_id, item["id"], item["name"], item["quantity"],
                 item["price_detail"], item["subtotal"])
            )
        db.commit()
        session["cart"] = {}
        return redirect(url_for("order_success", oid=order_id))

    return render_template("checkout.html", items=items, total=total, shops=shops)


@app.route("/order/success/<int:oid>")
@login_required
def order_success(oid):
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT * FROM orders WHERE id=%s AND user_id=%s", (oid, session["user_id"]))
    order = cur.fetchone()
    if not order:
        abort(404)
    return render_template("order_success.html", order=order)


@app.route("/my-orders")
@login_required
def my_orders():
    db = get_db()
    cur = db.cursor()
    cur.execute(
        "SELECT * FROM orders WHERE user_id=%s ORDER BY created_at DESC",
        (session["user_id"],)
    )
    orders = cur.fetchall()
    return render_template("my_orders.html", orders=orders)


@app.route("/order/<int:oid>")
@login_required
def order_detail(oid):
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT * FROM orders WHERE id=%s AND user_id=%s", (oid, session["user_id"]))
    order = cur.fetchone()
    if not order:
        abort(404)
    cur.execute("""
        SELECT oi.*, p.name, p.image
        FROM order_items oi
        JOIN products p ON p.id = oi.product_id
        WHERE oi.order_id = %s
    """, (oid,))
    items = cur.fetchall()
    return render_template("order_detail.html", order=order, items=items)


@app.route("/order/<int:oid>/suivi")
@login_required
def order_tracking(oid):
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT * FROM orders WHERE id=%s AND user_id=%s", (oid, session["user_id"]))
    order = cur.fetchone()
    if not order:
        abort(404)
    return render_template("order_tracking.html", order=order)


@app.route("/invoice/<int:oid>")
@login_required
def invoice(oid):
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT * FROM orders WHERE id=%s AND user_id=%s", (oid, session["user_id"]))
    order = cur.fetchone()
    if not order:
        abort(404)
    cur.execute("""
        SELECT oi.*, p.name
        FROM order_items oi
        JOIN products p ON p.id = oi.product_id
        WHERE oi.order_id = %s
    """, (oid,))
    items = cur.fetchall()
    return render_template("invoice.html", order=order, items=items)


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------
@app.route("/admin")
@admin_required
def admin_dashboard():
    db = get_db()
    cur = db.cursor()

    cur.execute("""
        SELECT
            (SELECT COUNT(*) FROM products) AS products,
            (SELECT COUNT(*) FROM shops WHERE actif=1) AS shops,
            (SELECT COUNT(*) FROM orders) AS orders,
            (SELECT COUNT(*) FROM users) AS users
    """)
    row = cur.fetchone()
    stats = {
        "products": row["products"],
        "shops": row["shops"],
        "orders": row["orders"],
        "users": row["users"],
    }

    cur.execute("SELECT status, COUNT(*) AS total FROM orders GROUP BY status")
    orders_by_status = cur.fetchall()

    cur.execute("""
        SELECT s.numero, COUNT(ps.product_id) AS total
        FROM shops s
        LEFT JOIN product_shops ps ON ps.shop_id = s.id
        GROUP BY s.id, s.numero
        ORDER BY total DESC
        LIMIT 8
    """)
    products_by_shop = cur.fetchall()

    cur.execute("""
        SELECT DATE(created_at) AS day, COUNT(*) AS total
        FROM orders
        WHERE created_at >= CURRENT_DATE - INTERVAL '7 days'
        GROUP BY DATE(created_at)
        ORDER BY day
    """)
    orders_last_7 = cur.fetchall()

    cur.execute("SELECT COALESCE(SUM(total), 0) AS revenue FROM orders WHERE status != 'annulee'")
    revenue = cur.fetchone()["revenue"]

    cur.execute("""
        SELECT o.*, u.name AS user_name, s.numero AS shop_numero
        FROM orders o
        JOIN users u ON u.id = o.user_id
        LEFT JOIN shops s ON s.id = o.shop_id
        ORDER BY o.created_at DESC
        LIMIT 5
    """)
    last_orders = cur.fetchall()

    cur.execute("SELECT id, name, stock FROM products WHERE stock < 5 ORDER BY stock ASC LIMIT 10")
    low_stock = cur.fetchall()

    cur.execute("""
        SELECT p.name, SUM(oi.quantity) AS total_qty, SUM(oi.line_total) AS total_revenue
        FROM order_items oi
        JOIN products p ON p.id = oi.product_id
        GROUP BY p.id, p.name
        ORDER BY total_qty DESC
        LIMIT 5
    """)
    top_products = cur.fetchall()

    return render_template(
        "admin/dashboard.html",
        stats=stats,
        orders_by_status=[dict(r) for r in orders_by_status],
        products_by_shop=[dict(r) for r in products_by_shop],
        orders_last_7=[dict(r) for r in orders_last_7],
        revenue=revenue,
        last_orders=last_orders,
        low_stock=low_stock,
        top_products=top_products,
    )


@app.route("/admin/products")
@admin_required
def admin_products():
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT * FROM products ORDER BY name")
    products = cur.fetchall()
    cur.execute("SELECT * FROM shops ORDER BY numero")
    shops = cur.fetchall()
    return render_template("admin/products.html", products=products, shops=shops)


@app.route("/admin/products/add", methods=["POST"])
@admin_required
def admin_add_product():
    name = (request.form.get("name") or "").strip()
    description = (request.form.get("description") or "").strip()
    price_detail = request.form.get("price_detail", type=float)
    price_gros = request.form.get("price_gros", type=float)
    stock = request.form.get("stock", type=int) or 0

    if not name or price_detail is None or price_detail <= 0:
        flash("Donnees produit invalides (prix detail obligatoire).", "error")
        return redirect(url_for("admin_products"))
    if price_gros is None or price_gros <= 0:
        price_gros = price_detail

    image_filename = None
    file = request.files.get("image")
    if file and file.filename:
        if allowed_file(file.filename):
            safe_name = secure_filename(file.filename)
            unique_prefix = str(int(time.time()))
            image_filename = f"{unique_prefix}_{safe_name}"
            os.makedirs(UPLOAD_FOLDER, exist_ok=True)
            file.save(os.path.join(UPLOAD_FOLDER, image_filename))
        else:
            flash("Format d'image non autorise.", "error")
            return redirect(url_for("admin_products"))

    db = get_db()
    cur = db.cursor()
    cur.execute(
        """INSERT INTO products
           (name, description, price_retail, price_wholesale, min_wholesale_qty,
            price_detail, price_gros, image, stock, active)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (name, description, price_detail, price_gros, 1,
         price_detail, price_gros, image_filename, stock, 1)
    )
    db.commit()
    log_admin("product_add", f"name={name}")
    flash("Produit ajoute.", "success")
    return redirect(url_for("admin_products"))


@app.route("/admin/products/delete/<int:pid>")
@admin_required
def admin_delete_product(pid):
    db = get_db()
    cur = db.cursor()
    cur.execute("DELETE FROM products WHERE id=%s", (pid,))
    db.commit()
    log_admin("product_delete", f"id={pid}")
    flash("Produit supprime.", "success")
    return redirect(url_for("admin_products"))


@app.route("/admin/shops")
@admin_required
def admin_shops():
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT * FROM shops ORDER BY numero")
    all_shops = cur.fetchall()
    return render_template("admin/shops.html", shops=all_shops)


@app.route("/admin/shops/<int:sid>/products")
@admin_required
def admin_shop_products(sid):
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT * FROM shops WHERE id=%s", (sid,))
    shop = cur.fetchone()
    if not shop:
        abort(404)
    cur.execute("""
        SELECT p.*, ps.stock AS shop_stock
        FROM products p
        LEFT JOIN product_shops ps
          ON ps.product_id = p.id AND ps.shop_id = %s
        ORDER BY p.name
    """, (sid,))
    products = cur.fetchall()
    return render_template("admin/shop_products.html", shop=shop, products=products)


@app.route("/admin/shops/<int:sid>/products/add", methods=["POST"])
@admin_required
def admin_shop_add_product(sid):
    product_id = request.form.get("product_id", type=int)
    stock = request.form.get("stock", type=int) or 0
    if not product_id or stock < 0:
        flash("Donnees invalides.", "error")
        return redirect(url_for("admin_shop_products", sid=sid))
    db = get_db()
    cur = db.cursor()
    try:
        cur.execute(
            """INSERT INTO product_shops (product_id, shop_id, stock)
               VALUES (%s, %s, %s)
               ON CONFLICT (product_id, shop_id)
               DO UPDATE SET stock = EXCLUDED.stock""",
            (product_id, sid, stock)
        )
        db.commit()
        log_admin("shop_product_add", f"shop={sid} product={product_id} stock={stock}")
        flash("Produit affecte au shop.", "success")
    except Exception:
        db.rollback()
        flash("Erreur lors de l'affectation.", "error")
    return redirect(url_for("admin_shop_products", sid=sid))


@app.route("/admin/shops/<int:sid>/products/remove/<int:pid>")
@admin_required
def admin_shop_remove_product(sid, pid):
    db = get_db()
    cur = db.cursor()
    cur.execute("DELETE FROM product_shops WHERE shop_id=%s AND product_id=%s", (sid, pid))
    db.commit()
    log_admin("shop_product_remove", f"shop={sid} product={pid}")
    flash("Produit retire du shop.", "success")
    return redirect(url_for("admin_shop_products", sid=sid))


@app.route("/admin/orders")
@admin_required
def admin_orders():
    db = get_db()
    cur = db.cursor()
    cur.execute("""
        SELECT o.*, u.name AS user_name, s.numero AS shop_numero
        FROM orders o
        JOIN users u ON u.id = o.user_id
        LEFT JOIN shops s ON s.id = o.shop_id
        ORDER BY o.created_at DESC
    """)
    orders = cur.fetchall()
    return render_template("admin/orders.html", orders=orders)


@app.route("/admin/orders/<int:oid>/status", methods=["POST"])
@admin_required
def admin_order_status(oid):
    status = (request.form.get("status") or "").strip()
    allowed = {"en_attente", "confirmee", "en_preparation", "expediee", "livree", "annulee"}
    if status not in allowed:
        flash("Statut invalide.", "error")
        return redirect(url_for("admin_orders"))
    db = get_db()
    cur = db.cursor()
    cur.execute("UPDATE orders SET status=%s WHERE id=%s", (status, oid))
    db.commit()
    log_admin("order_status", f"order={oid} status={status}")
    flash("Statut mis a jour.", "success")
    return redirect(url_for("admin_orders"))


@app.route("/admin/orders/<int:oid>/confirm-payment", methods=["POST"])
@admin_required
def admin_confirm_payment(oid):
    db = get_db()
    cur = db.cursor()
    cur.execute("UPDATE orders SET payment_status='paye' WHERE id=%s", (oid,))
    db.commit()
    log_admin("order_payment", f"order={oid}")
    flash("Paiement confirme.", "success")
    return redirect(url_for("admin_orders"))


@app.route("/admin/orders/<int:oid>/map")
@admin_required
def admin_order_map(oid):
    db = get_db()
    cur = db.cursor()
    cur.execute("""
        SELECT o.*, u.name AS user_name, s.numero AS shop_numero
        FROM orders o
        JOIN users u ON u.id = o.user_id
        LEFT JOIN shops s ON s.id = o.shop_id
        WHERE o.id = %s
    """, (oid,))
    order = cur.fetchone()
    if not order:
        abort(404)
    return render_template("order_map.html", order=order)


# ---------------------------------------------------------------------------
# Compte
# ---------------------------------------------------------------------------
@app.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        current = request.form.get("current") or ""
        new = request.form.get("new") or ""
        confirm = request.form.get("confirm") or ""
        db = get_db()
        cur = db.cursor()
        cur.execute("SELECT * FROM users WHERE id=%s", (session["user_id"],))
        user = cur.fetchone()
        if not check_password_hash(user["password"], current):
            flash("Mot de passe actuel incorrect.", "error")
        elif len(new) < 8:
            flash("Le nouveau mot de passe doit contenir au moins 8 caracteres.", "error")
        elif new != confirm:
            flash("Les mots de passe ne correspondent pas.", "error")
        else:
            cur.execute(
                "UPDATE users SET password=%s WHERE id=%s",
                (generate_password_hash(new), session["user_id"])
            )
            db.commit()
            flash("Mot de passe mis a jour.", "success")
            return redirect(url_for("home"))
    return render_template("change_password.html")


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        flash("Si l'email existe, un lien de reinitialisation sera envoye.", "success")
        return redirect(url_for("login"))
    return render_template("forgot_password.html")


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    return render_template("reset_password.html", token=token)


# ---------------------------------------------------------------------------
# Init DB au demarrage (necessaire pour Gunicorn/Render)
# ---------------------------------------------------------------------------
with app.app_context():
    init_db()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_ENV") != "production")