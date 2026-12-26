"""Sign up, log in, profiles and access tokens."""
import hashlib
import hmac
import secrets
import time
import uuid

import catalog
import db
import rules

TOKEN_DAYS = 60


def hash_password(password, salt=None):
    """Scramble a password so it can be checked but not read back."""
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}:{digest.hex()}"


def password_matches(password, stored):
    salt = bytes.fromhex(stored.split(":")[0])
    return hmac.compare_digest(hash_password(password, salt), stored)


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def clean_profile(diet, allergens, city, budget, address="", lat=None, lng=None):
    """Check a profile and fill in what's missing."""
    city = city.strip().title()
    if city not in catalog.CITY_CENTRES:
        raise ValueError(f"We don't deliver in '{city}'")
    if budget < 1:
        raise ValueError("Budget must be at least ₹1")
    if lat is None or lng is None:
        lat, lng = catalog.CITY_CENTRES[city]
    return {
        "diet": rules.clean_diet(diet),
        "allergens": ";".join(rules.clean_allergens(allergens)),
        "city": city, "budget": budget,
        "address": address.strip() or f"{city} city centre",
        "lat": lat, "lng": lng,
    }


def create_user(profile, email=None, password=None):
    user = profile | {
        "id": uuid.uuid4().hex, "email": email,
        "password_hash": hash_password(password) if password else None}
    with db.transaction() as conn:
        # Emails must be unique. If this one is taken, nothing is inserted.
        added = conn.execute(
            """INSERT INTO users (id, email, password_hash, diet, allergens,
                                  budget, city, address, lat, lng)
               VALUES (:id, :email, :password_hash, :diet, :allergens,
                       :budget, :city, :address, :lat, :lng)
               ON CONFLICT DO NOTHING""", user)
        if added.rowcount == 0:
            raise ValueError("That email already has an account")
    return user["id"]


def create_token(user_id):
    token = secrets.token_urlsafe(32)
    with db.transaction() as conn:
        conn.execute("INSERT INTO tokens VALUES (?, ?, ?)",
                     (hash_token(token), user_id, time.time() + TOKEN_DAYS * 86400))
    return token


def sign_up(email, password, profile):
    email = email.strip().lower()
    if "@" not in email:
        raise ValueError("Enter a valid email")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    return create_token(create_user(profile, email, password))


def log_in(email, password):
    found = db.query("SELECT * FROM users WHERE email = ?", (email.strip().lower(),))
    # Same message either way, so nobody can find out which emails exist
    if not found or not password_matches(password, found[0]["password_hash"]):
        raise ValueError("Wrong email or password")
    return create_token(found[0]["id"])


def user_from_token(token):
    """Return the user who owns this token, or None."""
    found = db.query(
        """SELECT users.* FROM users JOIN tokens ON tokens.user_id = users.id
           WHERE token_hash = ? AND expires_at > ?""",
        (hash_token(token), time.time()))
    return found[0] if found else None


def user_allergens(user):
    return [a for a in user["allergens"].split(";") if a]


def public_profile(user):
    keys = ("email", "diet", "budget", "city", "address")
    return {k: user[k] for k in keys} | {"allergens": user_allergens(user)}


def update_profile(user, profile):
    with db.transaction() as conn:
        conn.execute(
            """UPDATE users SET diet = :diet, allergens = :allergens,
                      budget = :budget, city = :city, address = :address,
                      lat = :lat, lng = :lng
               WHERE id = :id""", profile | {"id": user["id"]})


def add_allergy(user, allergen):
    """Add an allergy to the profile. Deliberately no way for the AI to remove one."""
    allergens = rules.clean_allergens(user_allergens(user) + [allergen])
    with db.transaction() as conn:
        conn.execute("UPDATE users SET allergens = ? WHERE id = ?",
                     (";".join(allergens), user["id"]))
    return public_profile(user | {"allergens": ";".join(allergens)})
