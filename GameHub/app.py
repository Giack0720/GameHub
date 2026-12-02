import os
import secrets
import hmac
import smtplib
from email.message import EmailMessage
from functools import wraps
from contextlib import closing

import mysql.connector
from mysql.connector import IntegrityError
from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect, url_for, session, flash, Response, abort, jsonify
from itsdangerous import URLSafeTimedSerializer, SignatureExpired, BadSignature
from werkzeug.security import generate_password_hash, check_password_hash

from database.migrate import run_migrations

load_dotenv()
        
app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or "dev-only-change-this-secret-before-deploying"
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
    MAX_CONTENT_LENGTH=6 * 1024 * 1024,
)

# Collegamento al database MySQL gia esistente in phpMyAdmin.
DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "port": int(os.environ.get("DB_PORT", "3306")),
    "user": os.environ.get("DB_USER", "root"),
    "password": os.environ.get("DB_PASSWORD", ""),
    "database": os.environ.get("DB_NAME", "glamontagna"),
    "charset": "utf8mb4",
}

SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "").strip().lower()

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}


def detect_image_type(data):
    """Rileva il tipo dai byte del file, non dal MIME dichiarato dal browser."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def get_db_connection():
    return mysql.connector.connect(**DB_CONFIG)


@app.before_request
def protect_post_requests():
    """Protezione CSRF per tutti i form che modificano dati."""
    if request.method == "POST":
        sent_token = request.form.get("csrf_token", "")
        saved_token = session.get("csrf_token", "")
        if not sent_token or not saved_token or not hmac.compare_digest(sent_token, saved_token):
            abort(400, description="Token CSRF mancante o non valido. Ricarica la pagina.")


@app.context_processor
def inject_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return {"csrf_token": session["csrf_token"]}


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


def init_db():
    """Usa le tabelle gia presenti: non crea e non cancella il database."""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        if ADMIN_EMAIL:
            cursor.execute(
                "UPDATE users SET role = %s WHERE gmail = %s",
                ("admin", ADMIN_EMAIL),
            )
            conn.commit()
    finally:
        cursor.close()
        conn.close()


def generate_token(email):
    serializer = URLSafeTimedSerializer(app.secret_key)
    return serializer.dumps(email, salt="email-confirmation")


def verify_token(token):
    serializer = URLSafeTimedSerializer(app.secret_key)
    try:
        return serializer.loads(token, salt="email-confirmation", max_age=86400)
    except (SignatureExpired, BadSignature):
        return None


def confirmation_link(email):
    return url_for("verify_email", token=generate_token(email), _external=True)


def print_confirmation_link(email):
    print("\nLINK DI CONFERMA EMAIL:")
    print(confirmation_link(email))


def send_confirmation_email(email):
    if not SMTP_HOST or not SMTP_USER or not SMTP_PASSWORD:
        print_confirmation_link(email)
        return False
    link = confirmation_link(email)

    message = EmailMessage()
    message["Subject"] = "Conferma il tuo account GameHub"
    message["From"] = SMTP_USER
    message["To"] = email
    message.set_content(
        "Benvenuto su GameHub!\n\n"
        "Per attivare il tuo account apri questo link:\n" + link +
        "\n\nIl link scade dopo 24 ore."
    )
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
        server.starttls()
        server.login(SMTP_USER, SMTP_PASSWORD)
        server.send_message(message)
    return True


def login_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Devi effettuare il login.")
            return redirect(url_for("login"))
        return function(*args, **kwargs)
    return wrapper


def admin_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Devi effettuare il login.")
            return redirect(url_for("login"))
        # Rilegge il ruolo dal DB: una revoca dei privilegi ha effetto immediato.
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT role FROM users WHERE id = %s", (session["user_id"],))
            row = cursor.fetchone()
        finally:
            cursor.close()
            conn.close()
        if not row or row[0] != "admin":
            session["role"] = row[0] if row else None
            flash("Non hai i permessi per accedere.")
            return redirect(url_for("home"))
        return function(*args, **kwargs)
    return wrapper


@app.route("/")
def home():
    search = request.args.get("q", "").strip()
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        if search:
            cursor.execute("""
                SELECT g.id, g.name, g.description, g.price,
                       g.image_type, u.username AS uploader,
                       COALESCE(AVG(v.vote), 0) AS average_vote,
                       COUNT(v.id) AS total_votes
                FROM games g
                LEFT JOIN votes v ON v.game_id = g.id
                LEFT JOIN users u ON u.id = g.user_id
                WHERE g.name LIKE %s OR g.description LIKE %s
                GROUP BY g.id, g.name, g.description, g.price, g.image_type, u.username
                ORDER BY g.id DESC
            """, ("%" + search + "%", "%" + search + "%"))
        else:
            cursor.execute("""
                SELECT g.id, g.name, g.description, g.price,
                       g.image_type, u.username AS uploader,
                       COALESCE(AVG(v.vote), 0) AS average_vote,
                       COUNT(v.id) AS total_votes
                FROM games g
                LEFT JOIN votes v ON v.game_id = g.id
                LEFT JOIN users u ON u.id = g.user_id
                GROUP BY g.id, g.name, g.description, g.price, g.image_type, u.username
                ORDER BY g.id DESC
            """)
        games = cursor.fetchall()
    finally:
        cursor.close()
        conn.close()
    return render_template("index.html", games=games, search=search)


@app.route("/game-image/<int:game_id>")
def game_image(game_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT image, image_type FROM games WHERE id = %s", (game_id,))
        row = cursor.fetchone()
    finally:
        cursor.close()
        conn.close()
    if not row or not row[0]:
        abort(404)
    return Response(row[0], mimetype=row[1] or "application/octet-stream")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not username or not email or not password:
            flash("Compila tutti i campi.")
            return redirect(url_for("register"))
        if len(password) < 8:
            flash("La password deve avere almeno 8 caratteri.")
            return redirect(url_for("register"))

        role = "admin" if ADMIN_EMAIL and email == ADMIN_EMAIL else "user"
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("""
                INSERT INTO users (username, gmail, password, role, is_verified)
                VALUES (%s, %s, %s, %s, 0)
            """, (username, email, generate_password_hash(password, method="pbkdf2:sha256"), role))
            conn.commit()
        except IntegrityError:
            conn.rollback()
            flash("Questa email è già registrata.")
            return redirect(url_for("register"))
        finally:
            cursor.close()
            conn.close()

        try:
            sent = send_confirmation_email(email)
            if sent:
                flash("Registrazione completata! Controlla la tua email.")
            else:
                flash("Registrazione completata. Il link di conferma è nel terminale.")
        except Exception:
            app.logger.exception("Invio email di conferma fallito per %s", email)
            print_confirmation_link(email)
            flash(
                "Account creato, ma invio email non riuscito: controlla SMTP_HOST "
                "(es. smtp.gmail.com), SMTP_USER e SMTP_PASSWORD in .env. "
                "Il link di conferma è stampato nel terminale."
            )
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/verify/<token>")
def verify_email(token):
    email = verify_token(token)
    if email is None:
        flash("Link non valido oppure scaduto.")
        return redirect(url_for("login"))
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("UPDATE users SET is_verified = 1 WHERE gmail = %s", (email,))
        conn.commit()
        if cursor.rowcount == 0:
            flash("Account non trovato.")
            return redirect(url_for("register"))
    finally:
        cursor.close()
        conn.close()
    flash("Email confermata! Ora puoi accedere.")
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM users WHERE gmail = %s", (email,))
            user = cursor.fetchone()
        finally:
            cursor.close()
            conn.close()
        if user and check_password_hash(user["password"], password):
            if not user["is_verified"]:
                flash("Devi prima confermare la tua email.")
                return redirect(url_for("login"))
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            flash("Accesso effettuato!")
            return redirect(url_for("home"))
        flash("Email o password non corretti.")
        return redirect(url_for("login"))
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Hai effettuato il logout.")
    return redirect(url_for("home"))


@app.route("/vote/<int:game_id>", methods=["POST"])
@admin_required
def vote_game(game_id):
    try:
        vote = int(request.form.get("vote", "0"))
    except ValueError:
        vote = 0
    if vote < 1 or vote > 10:
        flash("Il voto deve essere compreso tra 1 e 10.")
        return redirect(url_for("home", _anchor="games"))
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT id FROM games WHERE id = %s", (game_id,))
        if cursor.fetchone() is None:
            flash("Videogioco non trovato.")
        else:
            cursor.execute("""
                INSERT INTO votes (user_id, game_id, vote)
                VALUES (%s, %s, %s)
                ON DUPLICATE KEY UPDATE vote = VALUES(vote)
            """, (session["user_id"], game_id, vote))
            conn.commit()
            flash("Il tuo voto è stato salvato.")
    finally:
        cursor.close()
        conn.close()
    return redirect(url_for("home", _anchor="games"))


@app.route("/dashboard")
@admin_required
def dashboard():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT id, username, gmail, role, is_verified FROM users ORDER BY id DESC")
        users = cursor.fetchall()
        cursor.execute("SELECT COUNT(*) AS total FROM users")
        total_users = cursor.fetchone()["total"]
        cursor.execute("SELECT COUNT(*) AS total FROM users WHERE role = 'admin'")
        total_admins = cursor.fetchone()["total"]
        cursor.execute("SELECT COUNT(*) AS total FROM users WHERE is_verified = 1")
        verified_users = cursor.fetchone()["total"]
        cursor.execute("SELECT COUNT(*) AS total FROM votes")
        total_votes = cursor.fetchone()["total"]
        cursor.execute("""
            SELECT g.id, g.name, g.description, g.price, g.image_type,
                   u.username AS uploader,
                   COUNT(v.id) AS total_votes,
                   COALESCE(AVG(v.vote), 0) AS average_vote
            FROM games g
            LEFT JOIN votes v ON v.game_id = g.id
            LEFT JOIN users u ON u.id = g.user_id
            GROUP BY g.id, g.name, g.description, g.price, g.image_type, u.username
            ORDER BY g.id DESC
        """)
        games = cursor.fetchall()
        cursor.execute("""
            SELECT v.id, v.vote, u.username, g.id AS game_id,
                   g.name AS game_name, gu.username AS uploader
            FROM games g
            LEFT JOIN votes v ON v.game_id = g.id
            LEFT JOIN users u ON u.id = v.user_id
            LEFT JOIN users gu ON gu.id = g.user_id
            ORDER BY g.id DESC, v.id DESC
        """)
        votes = cursor.fetchall()
    finally:
        cursor.close()
        conn.close()
    return render_template("dashboard.html", users=users, games=games, votes=votes,
                           total_users=total_users, total_admins=total_admins,
                           verified_users=verified_users, total_votes=total_votes)


@app.route("/admin/live-data")
@admin_required
def live_data():
    """Dati aggiornati per il pannello valutazioni (poll del frontend)."""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT v.id, v.vote, u.username, g.id AS game_id,
                   g.name AS game_name, gu.username AS uploader
            FROM games g
            LEFT JOIN votes v ON v.game_id = g.id
            LEFT JOIN users u ON u.id = v.user_id
            LEFT JOIN users gu ON gu.id = g.user_id
            ORDER BY g.id DESC, v.id DESC
        """)
        ratings = cursor.fetchall()
        cursor.execute("SELECT COUNT(*) AS total FROM games")
        total_games = cursor.fetchone()["total"]
        cursor.execute("SELECT COUNT(*) AS total FROM votes")
        total_votes = cursor.fetchone()["total"]
    finally:
        cursor.close()
        conn.close()
    return jsonify(ratings=ratings, total_games=total_games, total_votes=total_votes)


@app.route("/admin/add-game", methods=["POST"])
@admin_required
def add_game():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    price_text = request.form.get("price", "").strip()
    image_file = request.files.get("image")
    if not name:
        flash("Inserisci il nome del videogioco.")
        return redirect(url_for("dashboard"))
    try:
        price = float(price_text.replace(",", ".")) if price_text else None
        if price is not None and price < 0:
            raise ValueError
    except ValueError:
        flash("Prezzo non valido.")
        return redirect(url_for("dashboard"))
    image_data, image_type = None, None
    if image_file and image_file.filename:
        image_data = image_file.read()
        image_type = detect_image_type(image_data)
        if not image_type:
            flash("Formato non valido. Usa JPG, PNG, GIF o WEBP.")
            return redirect(url_for("dashboard"))
        if len(image_data) > 5 * 1024 * 1024:
            flash("L'immagine non può superare 5 MB.")
            return redirect(url_for("dashboard"))
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO games (name, description, price, image, image_type, user_id)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (name, description, price, image_data, image_type, session["user_id"]))
        conn.commit()
    finally:
        cursor.close()
        conn.close()
    flash("Videogioco aggiunto correttamente.")
    return redirect(url_for("dashboard"))


@app.route("/admin/edit-game/<int:game_id>", methods=["POST"])
@admin_required
def edit_game(game_id):
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    price_text = request.form.get("price", "").strip()
    image_file = request.files.get("image")
    if not name:
        flash("Il nome del videogioco è obbligatorio.")
        return redirect(url_for("dashboard"))
    try:
        price = float(price_text.replace(",", ".")) if price_text else None
        if price is not None and price < 0:
            raise ValueError
    except ValueError:
        flash("Prezzo non valido.")
        return redirect(url_for("dashboard"))
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        if image_file and image_file.filename:
            image_data = image_file.read()
            image_type = detect_image_type(image_data)
            if not image_type or len(image_data) > 5 * 1024 * 1024:
                flash("Immagine non valida: usa JPG, PNG, GIF o WEBP (massimo 5 MB).")
                return redirect(url_for("dashboard"))
            cursor.execute("""
                UPDATE games SET name=%s, description=%s, price=%s, image=%s, image_type=%s
                WHERE id=%s
            """, (name, description, price, image_data, image_type, game_id))
        else:
            cursor.execute("""
                UPDATE games SET name=%s, description=%s, price=%s WHERE id=%s
            """, (name, description, price, game_id))
        conn.commit()
        if cursor.rowcount == 0:
            flash("Videogioco non trovato o nessuna modifica effettuata.")
        else:
            flash("Videogioco aggiornato correttamente.")
    finally:
        cursor.close()
        conn.close()
    return redirect(url_for("dashboard"))


@app.route("/admin/delete-game/<int:game_id>", methods=["POST"])
@admin_required
def delete_game(game_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("DELETE FROM votes WHERE game_id = %s", (game_id,))
        cursor.execute("DELETE FROM games WHERE id = %s", (game_id,))
        conn.commit()
        if cursor.rowcount == 0:
            flash("Videogioco non trovato.")
        else:
            flash("Videogioco eliminato correttamente.")
    finally:
        cursor.close()
        conn.close()
    return redirect(url_for("dashboard"))


@app.route("/admin/delete-vote/<int:vote_id>", methods=["POST"])
@admin_required
def delete_vote(vote_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("DELETE FROM votes WHERE id = %s", (vote_id,))
        conn.commit()
        flash("Valutazione eliminata." if cursor.rowcount else "Valutazione non trovata.")
    finally:
        cursor.close()
        conn.close()
    return redirect(url_for("dashboard"))


@app.route("/admin/change-role/<int:user_id>", methods=["POST"])
@admin_required
def change_role(user_id):
    new_role = request.form.get("role")
    if new_role not in ["user", "admin"]:
        flash("Ruolo non valido.")
        return redirect(url_for("dashboard"))
    if user_id == session["user_id"] and new_role != "admin":
        flash("Non puoi rimuovere il tuo ruolo amministratore.")
        return redirect(url_for("dashboard"))
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT role FROM users WHERE id = %s", (user_id,))
        target = cursor.fetchone()
        if not target:
            flash("Utente non trovato.")
            return redirect(url_for("dashboard"))
        if target["role"] == "admin" and new_role == "user":
            cursor.execute("SELECT COUNT(*) AS total FROM users WHERE role = 'admin'")
            if cursor.fetchone()["total"] <= 1:
                flash("Deve rimanere almeno un amministratore.")
                return redirect(url_for("dashboard"))
        cursor.execute("UPDATE users SET role = %s WHERE id = %s", (new_role, user_id))
        conn.commit()
    finally:
        cursor.close()
        conn.close()
    flash("Ruolo aggiornato correttamente.")
    return redirect(url_for("dashboard"))


@app.route("/admin/delete-user/<int:user_id>", methods=["POST"])
@admin_required
def delete_user(user_id):
    if user_id == session["user_id"]:
        flash("Non puoi eliminare il tuo account dalla dashboard.")
        return redirect(url_for("dashboard"))
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT role FROM users WHERE id = %s", (user_id,))
        user = cursor.fetchone()
        if not user:
            flash("Utente non trovato.")
            return redirect(url_for("dashboard"))
        if user["role"] == "admin":
            cursor.execute("SELECT COUNT(*) AS total FROM users WHERE role = 'admin'")
            if cursor.fetchone()["total"] <= 1:
                flash("Non puoi eliminare l'ultimo amministratore.")
                return redirect(url_for("dashboard"))
        cursor.execute("DELETE FROM votes WHERE user_id = %s", (user_id,))
        cursor.execute("UPDATE games SET user_id = NULL WHERE user_id = %s", (user_id,))
        cursor.execute("DELETE FROM users WHERE id = %s", (user_id,))
        conn.commit()
    finally:
        cursor.close()
        conn.close()
    flash("Utente eliminato correttamente.")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    try:
        run_migrations()
        init_db()
    except (mysql.connector.Error, ValueError, RuntimeError) as error:
        print("Errore di setup del database:", error)
        print(
            "Compila .env (DB_HOST/DB_PORT/DB_USER/DB_PASSWORD/DB_NAME), "
            "verifica che MySQL sia raggiungibile e che le tabelle abbiano "
            "le colonne richieste da database/schema.sql."
        )
        raise SystemExit(1)
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1", host="127.0.0.1", port=5000)
