from __future__ import annotations

import os
import time
from typing import Any, Dict, Optional
import base64
import json
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
import jwt
from sqlalchemy import func

from db import init_db, get_session
from models import Base, Plant, User, Pet, UserStats, Achievement, UserAchievement, RewardItem, Purchase, UserItemUse, FriendRequest, Post, Comment, PostLike, UserPostBan, PetPhoto


JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me")
JWT_ALG = "HS256"
JWT_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days
PLANT_ID_API_KEY = os.getenv("PLANT_ID_API_KEY")  # optional
print(f"Plant.id API Key loaded: {'Yes' if PLANT_ID_API_KEY else 'No'}")
if PLANT_ID_API_KEY:
    print(f"API Key starts with: {PLANT_ID_API_KEY[:10]}...")


def create_token(user_id: int, email: str) -> str:
	payload = {
		"sub": str(user_id),
		"email": email,
		"iat": int(time.time()),
		"exp": int(time.time()) + JWT_TTL_SECONDS,
	}
	return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


def decode_token(token: str) -> Optional[Dict[str, Any]]:
	try:
		return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
	except Exception:
		return None


def get_auth_user() -> Optional[Dict[str, Any]]:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    token = header.split(" ", 1)[1]
    payload = decode_token(token)
    return payload


def create_app() -> Flask:
    app = Flask(__name__)
    CORS(app)
    init_db(Base)

    # Achievement specifications (progress is stored as percent 0..100)
    # 5 Easy, 5 Medium, 5 Hard
    ACHIEVEMENT_SPECS = {
        # Easy
        "first_pet": {"title": "First Adoption", "desc": "Adopt your first pet", "points": 50, "coins": 50, "target": 1, "kind": "event:first_pet"},
        "care_10": {"title": "Getting Started", "desc": "Perform 10 total care actions", "points": 60, "coins": 60, "target": 10, "kind": "counter:care"},
        "water_1": {"title": "First Watering", "desc": "Water a pet 1 time", "points": 30, "coins": 30, "target": 1, "kind": "counter:water"},
        "feed_1": {"title": "Snack Time", "desc": "Feed a pet 1 time", "points": 30, "coins": 30, "target": 1, "kind": "counter:feed"},
        "sun_1": {"title": "Sun Kiss", "desc": "Give sunlight 1 time", "points": 30, "coins": 30, "target": 1, "kind": "counter:sun"},
        # Medium
        "water_20": {"title": "Hydrator", "desc": "Water pets 20 times", "points": 120, "coins": 120, "target": 20, "kind": "counter:water"},
        "feed_10": {"title": "Feeder", "desc": "Feed pets 10 times", "points": 120, "coins": 120, "target": 10, "kind": "counter:feed"},
        "sun_10": {"title": "Sun Chaser", "desc": "Give sunlight 10 times", "points": 120, "coins": 120, "target": 10, "kind": "counter:sun"},
        "pet_level_5": {"title": "Budding Caretaker", "desc": "Raise any pet to level 5", "points": 150, "coins": 150, "target": 5, "kind": "level:max"},
        "care_50": {"title": "Routine Keeper", "desc": "Perform 50 total care actions", "points": 150, "coins": 150, "target": 50, "kind": "counter:care"},
        # Hard
        "water_100": {"title": "Rainmaker", "desc": "Water pets 100 times", "points": 400, "coins": 300, "target": 100, "kind": "counter:water"},
        "pet_level_10": {"title": "Pet Master", "desc": "Raise any pet to level 10", "points": 300, "coins": 300, "target": 10, "kind": "level:max"},
        "pet_level_15": {"title": "Legendary Gardener", "desc": "Raise any pet to level 15", "points": 600, "coins": 600, "target": 15, "kind": "level:max"},
        "five_pets": {"title": "Pet Parent", "desc": "Adopt 5 pets", "points": 200, "coins": 200, "target": 5, "kind": "counter:pets"},
        "care_200": {"title": "Caretaking Pro", "desc": "Perform 200 total care actions", "points": 600, "coins": 600, "target": 200, "kind": "counter:care"},
    }

    def percent_for(count: int, target: int) -> int:
        if target <= 0:
            return 100
        return min(100, int((count * 100) / target))

    def upsert_user_achievement(session, uid: int, ach: Achievement) -> UserAchievement:
        ua = (
            session.query(UserAchievement)
            .filter(UserAchievement.user_id == uid, UserAchievement.achievement_id == ach.id)
            .first()
        )
        if not ua:
            ua = UserAchievement(user_id=uid, achievement_id=ach.id, progress=0)
            session.add(ua)
            session.flush()
        return ua

    def update_progress_percent(session, uid: int, key: str, to_percent: int) -> None:
        spec = ACHIEVEMENT_SPECS.get(key)
        if not spec:
            return
        ach = session.query(Achievement).filter(Achievement.key == key).first()
        if not ach:
            return
        ua = upsert_user_achievement(session, uid, ach)
        newp = max(ua.progress or 0, min(100, int(to_percent)))
        if newp != ua.progress:
            ua.progress = newp
            session.add(ua)

    def bump_counter(session, uid: int, kind: str, delta: int = 1) -> None:
        # kind in {"care","water","feed","sun"}
        # For counter achievements, we approximate counts via percent bump by 100/target per action.
        for key, spec in ACHIEVEMENT_SPECS.items():
            sk = spec.get("kind", "")
            if sk == f"counter:{kind}":
                ach = session.query(Achievement).filter(Achievement.key == key).first()
                if not ach:
                    continue
                ua = upsert_user_achievement(session, uid, ach)
                target = int(spec.get("target", 1))
                step = max(1, int((delta * 100) / max(1, target)))
                ua.progress = min(100, (ua.progress or 0) + step)
                session.add(ua)

    def sync_level_based(session, uid: int) -> None:
        # Set progress based on user's max pet level
        max_level = session.query(func.max(Pet.level)).filter(Pet.user_id == uid).scalar() or 1
        for key, spec in ACHIEVEMENT_SPECS.items():
            if spec.get("kind") == "level:max":
                target = int(spec.get("target", 1))
                update_progress_percent(session, uid, key, percent_for(max_level, target))

    def sync_pet_count(session, uid: int) -> None:
        count = session.query(Pet).filter(Pet.user_id == uid).count()
        # first_pet is binary
        update_progress_percent(session, uid, "first_pet", 100 if count >= 1 else 0)
        # five_pets is proportional
        update_progress_percent(session, uid, "five_pets", percent_for(count, ACHIEVEMENT_SPECS["five_pets"]["target"]))

    # Safe Manila timezone helper (Windows may miss tzdata)
    def get_manila_tz():
        try:
            from zoneinfo import ZoneInfo
            return ZoneInfo("Asia/Manila")
        except Exception:
            # Fallback: fixed UTC+8 offset
            from datetime import timezone, timedelta
            return timezone(timedelta(hours=8))

    def seed_defaults() -> None:
        with get_session() as session:
            # Seed Achievements: ensure each spec exists or create it
            for key, spec in ACHIEVEMENT_SPECS.items():
                exists = session.query(Achievement).filter(Achievement.key == key).first()
                if not exists:
                    session.add(Achievement(
                        key=key,
                        title=spec["title"],
                        description=spec["desc"],
                        points_reward=spec["points"],
                        coins_reward=spec["coins"],
                    ))
            # Seed Shop Items
            if session.query(RewardItem).count() == 0:
                items = [
                    RewardItem(name="Plant Food", description="Add fertilizer to your collection", price_coins=200, effect_key="plant_food"),
                    RewardItem(name="Extra Pet Slot", description="Get one extra slot to raise a pet", price_coins=1000, effect_key="extra_slot"),
                    RewardItem(name="Growth Booster", description="Double EXP (1-Day)", price_coins=600, effect_key="xp_boost_1d"),
                    RewardItem(name="Mystery Seed Pack", description="Receive a random rare plant or seed", price_coins=1200, effect_key="mystery_pack"),
                ]
                for it in items: session.add(it)

    seed_defaults()

    # --- Static uploads dir ---
    UPLOAD_DIR = os.path.join(os.path.dirname(__file__), 'uploads')
    os.makedirs(UPLOAD_DIR, exist_ok=True)

    @app.get('/uploads/<path:filename>')
    def uploads(filename: str):
        return send_from_directory(UPLOAD_DIR, filename)

    @app.post('/upload')
    def upload_image():
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        image_base64 = (data.get('image_base64') or '').strip()
        if not image_base64:
            return jsonify({"error": "image_base64_required"}), 400
        try:
            import base64, uuid
            raw = base64.b64decode(image_base64)
            name = f"img_{uuid.uuid4().hex}.png"
            path = os.path.join(UPLOAD_DIR, name)
            with open(path, 'wb') as f:
                f.write(raw)
            base = request.host_url.rstrip('/')
            return jsonify({"image_url": f"{base}/uploads/{name}"})
        except Exception as e:
            return jsonify({"error": "upload_failed", "detail": str(e)}), 500

    @app.get('/pets/<int:pet_id>/photos')
    def list_pet_photos(pet_id: int):
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            pet = session.get(Pet, pet_id)
            if not pet:
                return jsonify({"error": "not_found"}), 404
            if pet.user_id != int(auth['sub']):
                return jsonify({"error": "forbidden"}), 403
            photos = session.query(PetPhoto).filter(PetPhoto.pet_id == pet_id).order_by(PetPhoto.id.desc()).all()
            return jsonify([p.to_dict() for p in photos])

    @app.post('/pets/<int:pet_id>/photos')
    def add_pet_photo(pet_id: int):
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        image_url = (data.get('image_url') or '').strip()
        caption = (data.get('caption') or '').strip() or None
        if not image_url:
            return jsonify({"error": "image_url_required"}), 400
        with get_session() as session:
            pet = session.get(Pet, pet_id)
            if not pet:
                return jsonify({"error": "not_found"}), 404
            if pet.user_id != int(auth['sub']):
                return jsonify({"error": "forbidden"}), 403
            photo = PetPhoto(pet_id=pet_id, image_url=image_url, caption=caption)
            session.add(photo)
            session.flush()
            return jsonify(photo.to_dict()), 201

    def is_banned(session, uid: int):
        from datetime import datetime, timedelta
        tz = get_manila_tz()
        now = datetime.now(tz)
        ban = (
            session.query(UserPostBan)
            .filter(UserPostBan.user_id == uid, UserPostBan.banned_until > now)
            .order_by(UserPostBan.banned_until.desc())
            .first()
        )
        return ban

    def ban_user(session, uid: int, reason: str, hours: int = 1):
        from datetime import datetime, timedelta
        tz = get_manila_tz()
        until = datetime.now(tz) + timedelta(hours=hours)
        ban = UserPostBan(user_id=uid, banned_until=until, reason=reason)
        session.add(ban)
        session.flush()
        return ban

    BAD_WORDS = set([
        # English
        "fuck","shit","bitch","asshole","bastard","slut","whore","dick","pussy","cunt",
        "fuckyou","wtf","stf","son of my bitch",
        # Tagalog/Slang variants
        "puta","putangina","potangina","potangina mo","tangina","tangina mo","tangina-mo","tangena","pota",
        "gago","gago ka","gago kaba",
        "pukenginamo","kingenamo",
        "bobo","bobo kaba",
        "tanga","tanga kaba",
        "inamo","pakyu",
        # Misc per user request
        "8080","negga",
    ])

    def contains_bad_words(text: str) -> bool:
        t = (text or "").lower()
        for w in BAD_WORDS:
            if w in t:
                return True
        return False

    @app.get("/health")
    def health() -> Any:
        return {"status": "ok"}

    # --- Auth ---
    @app.post("/auth/register")
    def register():
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        username = (data.get("username") or "").strip()
        email = (data.get("email") or "").strip().lower()
        password = (data.get("password") or "")
        if not username or not email or not password:
            return jsonify({"error": "username_email_password_required"}), 400
        with get_session() as session:
            exists_user = session.query(User).filter((User.email == email) | (User.username == username)).first()
            if exists_user:
                return jsonify({"error": "username_or_email_taken"}), 409
            user = User(username=username, email=email)
            user.set_password(password)
            session.add(user)
            session.flush()
            # create default stats row
            existing_stats = session.get(UserStats, user.id)
            if not existing_stats:
                session.add(UserStats(user_id=user.id, points=0, coins=0, level=1))
            token = create_token(user.id, user.email)
            return jsonify({"token": token, "user": user.to_dict()}), 201

    @app.post("/auth/login")
    def login():
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        identifier = (data.get("email") or data.get("username") or "").strip()
        password = (data.get("password") or "")
        if not identifier or not password:
            return jsonify({"error": "identifier_and_password_required"}), 400
        with get_session() as session:
            user: Optional[User] = (
                session.query(User)
                .filter((User.email == identifier.lower()) | (User.username == identifier))
                .first()
            )
            if not user or not user.verify_password(password):
                return jsonify({"error": "invalid_credentials"}), 401
            token = create_token(user.id, user.email)
            return jsonify({"token": token, "user": user.to_dict()})

    # --- Me (auth required) ---
    @app.get("/me")
    def get_me():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            user = session.get(User, int(auth["sub"]))
            if not user:
                return jsonify({"error": "not_found"}), 404
            return jsonify(user.to_dict())

    # --- Stats (auth required) ---
    @app.get("/stats")
    def get_stats():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            uid = int(auth["sub"])
            stats = session.get(UserStats, uid)
            if not stats:
                stats = UserStats(user_id=uid)
                session.add(stats)
            # Normalize None values to avoid SQLAlchemy boolean compare errors
            stats.level = stats.level or 1
            stats.points = stats.points or 0
            # compute rank safely using COALESCE
            level_col = func.coalesce(UserStats.level, 1)
            points_col = func.coalesce(UserStats.points, 0)
            higher = (
                session.query(UserStats)
                .filter((level_col > stats.level) | ((level_col == stats.level) & (points_col > stats.points)))
                .count()
            )
            rank = higher + 1
            data = stats.to_dict() | {"rank": rank}
            return jsonify(data)

    @app.post("/stats/earn")
    def earn_stats():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        add_points = int(data.get("points") or 0)
        add_coins = int(data.get("coins") or 0)
        with get_session() as session:
            uid = int(auth["sub"])
            stats = session.get(UserStats, uid) or UserStats(user_id=uid)
            stats.points = max(0, (stats.points or 0) + add_points)
            stats.coins = max(0, (stats.coins or 0) + add_coins)
            # simple leveling: 1 level per 500 points
            stats.level = max(1, 1 + (stats.points // 500))
            session.add(stats)
            return jsonify(stats.to_dict())

    # --- Achievements (auth required) ---
    @app.get("/achievements")
    def list_achievements():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            uid = int(auth["sub"])
            achs = session.query(Achievement).all()
            ua = { (ua.achievement_id): ua for ua in session.query(UserAchievement).filter(UserAchievement.user_id==uid).all() }
            def pack(a: Achievement):
                item = a.to_dict()
                ua_row = ua.get(a.id)
                item["completed_at"] = ua_row.completed_at.isoformat() if ua_row and ua_row.completed_at else None
                item["progress"] = ua_row.progress if ua_row else 0
                return item
            return jsonify([pack(a) for a in achs])

    @app.post("/achievements/claim")
    def claim_achievement():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        key = (data.get("key") or "").strip()
        if not key:
            return jsonify({"error": "key_required"}), 400
        from datetime import datetime as dt
        with get_session() as session:
            uid = int(auth["sub"])
            ach = session.query(Achievement).filter(Achievement.key == key).first()
            if not ach:
                return jsonify({"error": "not_found"}), 404
            ua = session.query(UserAchievement).filter(UserAchievement.user_id == uid, UserAchievement.achievement_id == ach.id).first()
            if ua and ua.completed_at:
                return jsonify({"error": "already_claimed"}), 409
            # validate completion conditions
            spec = ACHIEVEMENT_SPECS.get(key)
            ok = False
            if spec:
                # Ensure latest progress synced for dynamic specs
                sync_level_based(session, uid)
                sync_pet_count(session, uid)
                ua = upsert_user_achievement(session, uid, ach)
                ok = (ua.progress or 0) >= 100
            else:
                # Fallback for any legacy keys
                if key == "pet_level_10":
                    p = session.query(Pet).filter(Pet.user_id == uid).order_by(Pet.level.desc()).first()
                    ok = bool(p and p.level >= 10)
            if not ok:
                return jsonify({"error": "requirements_not_met"}), 400
            if not ua:
                ua = UserAchievement(user_id=uid, achievement_id=ach.id, progress=100)
            ua.completed_at = dt.utcnow()
            session.add(ua)
            # reward
            stats = session.get(UserStats, uid) or UserStats(user_id=uid)
            stats.points = (stats.points or 0) + (ach.points_reward or 0)
            stats.coins = (stats.coins or 0) + (ach.coins_reward or 0)
            stats.level = max(1, 1 + (stats.points // 500))
            session.add(stats)
            return jsonify({"achievement": ach.to_dict(), "stats": stats.to_dict()})

    # --- Reward Shop (auth required) ---
    @app.get("/shop/items")
    def list_shop_items():
        # public list
        with get_session() as session:
            items = session.query(RewardItem).all()
            return jsonify([i.to_dict() for i in items])

    @app.post("/shop/purchase")
    def purchase_item():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        item_id = int(data.get("item_id") or 0)
        if not item_id:
            return jsonify({"error": "item_id_required"}), 400
        with get_session() as session:
            uid = int(auth["sub"])
            item = session.get(RewardItem, item_id)
            if not item:
                return jsonify({"error": "not_found"}), 404
            stats = session.get(UserStats, uid) or UserStats(user_id=uid)
            price = item.price_coins or 0
            if (stats.coins or 0) < price:
                return jsonify({"error": "insufficient_coins"}), 400
            stats.coins -= price
            session.add(stats)
            purchase = Purchase(user_id=uid, item_id=item.id)
            session.add(purchase)
            return jsonify({"purchase": purchase.to_dict(), "stats": stats.to_dict()})

    # --- Leaderboard (auth optional) ---
    @app.get("/leaderboard")
    def leaderboard():
        with get_session() as session:
            rows = (
                session.query(User.username, User.id, UserStats.level, UserStats.points)
                .join(UserStats, UserStats.user_id == User.id)
                .order_by(UserStats.level.desc(), UserStats.points.desc(), User.username.asc())
                .all()
            )
            data = [
                {"user_id": r.id, "username": r.username, "level": r.level or 1, "points": r.points or 0}
                for r in rows
            ]
            return jsonify(data)

    @app.put("/me")
    def update_me():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        with get_session() as session:
            user = session.get(User, int(auth["sub"]))
            if not user:
                return jsonify({"error": "not_found"}), 404
            if "username" in data:
                new_name = (data.get("username") or "").strip()
                if not new_name:
                    return jsonify({"error": "username_required"}), 400
                # check uniqueness
                exists = session.query(User).filter(User.username == new_name, User.id != user.id).first()
                if exists:
                    return jsonify({"error": "username_taken"}), 409
                user.username = new_name
            if "avatar_url" in data:
                user.avatar_url = (data.get("avatar_url") or None)
            session.add(user)
            return jsonify(user.to_dict())

    # --- Plants (auth required) ---
    @app.get("/plants")
    def list_plants():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            plants = session.query(Plant).order_by(Plant.id.desc()).all()
            return jsonify([p.to_dict() for p in plants])

    @app.post("/plants")
    def create_plant():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        name = (data.get("name") or "").strip()
        if not name:
            return jsonify({"error": "name is required"}), 400
        plant = Plant(
            name=name,
            species=(data.get("species") or None),
            notes=(data.get("notes") or None),
        )
        with get_session() as session:
            session.add(plant)
            session.flush()
            return jsonify(plant.to_dict()), 201

    @app.get("/plants/<int:plant_id>")
    def get_plant(plant_id: int):
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            plant = session.get(Plant, plant_id)
            if not plant:
                return jsonify({"error": "not_found"}), 404
            return jsonify(plant.to_dict())

    @app.put("/plants/<int:plant_id>")
    def update_plant(plant_id: int):
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        with get_session() as session:
            plant = session.get(Plant, plant_id)
            if not plant:
                return jsonify({"error": "not_found"}), 404
            if "name" in data:
                name = (data.get("name") or "").strip()
                if not name:
                    return jsonify({"error": "name is required"}), 400
                plant.name = name
            if "species" in data:
                plant.species = data.get("species") or None
            if "notes" in data:
                plant.notes = data.get("notes") or None
            session.add(plant)
            return jsonify(plant.to_dict())

    @app.delete("/plants/<int:plant_id>")
    def delete_plant(plant_id: int):
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            plant = session.get(Plant, plant_id)
            if not plant:
                return jsonify({"error": "not_found"}), 404
            session.delete(plant)
            return ("", 204)

    # --- Pets (auth required) ---
    @app.get("/pets")
    def list_pets():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            pets = (
                session.query(Pet)
                .filter(Pet.user_id == int(auth["sub"]))
                .order_by(Pet.id.desc())
                .all()
            )
            return jsonify([p.to_dict() for p in pets])

    @app.post("/pets")
    def create_pet():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        name = (data.get("name") or "").strip() or "Unknown Plant"
        kind = (data.get("kind") or "leafy").strip()
        with get_session() as session:
            existing = session.query(Pet).filter(Pet.user_id == int(auth["sub"])).count()
            max_level = session.query(func.max(Pet.level)).filter(Pet.user_id == int(auth["sub"])).scalar() or 1
            # Extra slots from purchases
            extra_slots = session.query(Purchase).join(RewardItem, RewardItem.id == Purchase.item_id).filter(
                Purchase.user_id == int(auth["sub"]), RewardItem.effect_key == "extra_slot"
            ).count()
            slots = 3 + (1 if max_level >= 10 else 0) + (1 if max_level >= 15 else 0) + extra_slots
            if existing >= slots:
                return jsonify({"error": "slot_limit_reached", "slots": slots}), 403
            # Prevent duplicates: if same name (case-insensitive) and kind exists for this user, return it
            dup = (
                session.query(Pet)
                .filter(
                    Pet.user_id == int(auth["sub"]),
                    func.lower(Pet.name) == func.lower(name),
                    Pet.kind == kind,
                )
                .first()
            )
            if dup:
                # Also ensure achievements sync still run
                uid = int(auth["sub"]) 
                sync_pet_count(session, uid)
                return jsonify(dup.to_dict()), 200
            pet = Pet(user_id=int(auth["sub"]), name=name, kind=kind)
            session.add(pet)
            session.flush()
            # Sync pet count achievements
            uid = int(auth["sub"])
            sync_pet_count(session, uid)
            return jsonify(pet.to_dict()), 201

    @app.put("/pets/<int:pet_id>/care")
    def care_pet(pet_id: int):
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        action = (data.get("action") or "").strip()  # feed | water | sun
        if action not in ("feed", "water", "sun"):
            return jsonify({"error": "invalid_action"}), 400
        from datetime import datetime
        from zoneinfo import ZoneInfo
        # Use Manila timezone (UTC+8) for daily reset
        manila_tz = get_manila_tz()
        today = datetime.now(manila_tz).strftime("%Y%m%d")
        with get_session() as session:
            pet = session.get(Pet, pet_id)
            if not pet or pet.user_id != int(auth["sub"]):
                return jsonify({"error": "not_found"}), 404
            if pet.last_reset_yyyymmdd != today:
                pet.feed_used = 0; pet.water_used = 0; pet.sun_used = 0; pet.last_reset_yyyymmdd = today
            limits = {"feed": 1, "water": 3, "sun": 2}
            used = {"feed": pet.feed_used, "water": pet.water_used, "sun": pet.sun_used}
            if used[action] >= limits[action]:
                return jsonify({"error": "daily_limit_reached", "action": action, "used": used[action], "limit": limits[action]}), 429
            # Apply base effects and XP per action
            base_xp = 0
            if action == "feed":
                pet.hunger = max(0, pet.hunger - 20); pet.happiness = min(100, pet.happiness + 5); pet.feed_used += 1; base_xp = 60
            elif action == "water":
                pet.water = min(100, pet.water + 20); pet.happiness = min(100, pet.happiness + 5); pet.water_used += 1; base_xp = 25
            elif action == "sun":
                pet.sunlight = min(100, pet.sunlight + 20); pet.happiness = min(100, pet.happiness + 5); pet.sun_used += 1; base_xp = 25
            # Check for active XP booster (1 day)
            from datetime import datetime, timedelta
            # Use Manila timezone for XP booster check
            manila_now = datetime.now(manila_tz)
            boost_active = (
                session.query(UserItemUse)
                .filter(
                    UserItemUse.user_id == pet.user_id,
                    UserItemUse.effect_key == "xp_boost_1d",
                    UserItemUse.used_at >= (manila_now - timedelta(days=1)),
                )
                .count() > 0
            )
            applied_xp = base_xp * (2 if boost_active else 1)
            pet.xp += applied_xp
            while pet.level < 15 and pet.xp >= (pet.level * 100):
                pet.level += 1
            session.add(pet)
            # Update achievement counters
            uid = pet.user_id
            bump_counter(session, uid, "care", 1)
            if action in ("water", "feed", "sun"):
                bump_counter(session, uid, action, 1)
            # Sync level-based achievements after potential level ups
            sync_level_based(session, uid)
            return jsonify(pet.to_dict())

    @app.delete("/pets/<int:pet_id>")
    def delete_pet(pet_id: int):
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            pet = session.get(Pet, pet_id)
            if not pet or pet.user_id != int(auth["sub"]):
                return jsonify({"error": "not_found"}), 404
            session.delete(pet)
            # After delete, resync pet count achievements
            sync_pet_count(session, int(auth["sub"]))
            return ("", 204)

    # Simple helper route to fetch a known cactus image and return base64 (to avoid client-side 403s)
    @app.get("/test-cactus")
    def test_cactus():
        try:
            url = "https://upload.wikimedia.org/wikipedia/commons/4/41/Echinocactus_grusonii_2.jpg"
            req = Request(url, headers={"User-Agent": "PlantGo/1.0"})
            with urlopen(req, timeout=20) as resp:
                content = resp.read()
                b64 = base64.b64encode(content).decode("ascii")
            return jsonify({"image_base64": b64})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.post("/identify")
    def identify():
        # auth optional for demo; enable if desired
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        image_b64 = data.get("image_base64")
        if not image_b64:
            return jsonify({"error": "image_base64_required"}), 400

        # If a Plant.id API key is configured, call the Plant.id API
        if PLANT_ID_API_KEY:
            try:
                payload = {
                    "api_key": PLANT_ID_API_KEY,
                    "images": [image_b64],
                    "modifiers": ["crops_medium"],
                    "plant_language": "en",
                    "plant_details": ["common_names", "name_authority", "wiki_description", "taxonomy"],
                }
                req = Request(
                    url="https://api.plant.id/v2/identify",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req, timeout=20) as resp:
                    resp_text = resp.read().decode("utf-8")
                    resp_json = json.loads(resp_text)
                    # Determine top suggestion
                    suggestions = resp_json.get("suggestions") or []
                    best = suggestions[0] if suggestions else None
                    prob = float(best.get("probability", 0)) if best else 0.0
                    plant_details = best.get("plant_details", {}) if best else {}
                    common_names = plant_details.get("common_names") or []
                    common_name = None
                    if isinstance(common_names, list) and len(common_names) > 0:
                        common_name = common_names[0]
                    # Fallbacks if common name missing
                    if not common_name:
                        common_name = best.get("plant_name") or plant_details.get("name_authority") or "Unknown Plant"

                    # Infer kind from taxonomy or name
                    taxonomy = plant_details.get("taxonomy") or {}
                    family = (taxonomy.get("family") or "").lower()
                    genus = (taxonomy.get("genus") or "").lower()
                    name_lc = (common_name or "").lower()
                    kind = "leafy"
                    if "cactaceae" in family or any(k in name_lc for k in ["cactus", "aloe", "succulent", "agave", "spine", "spiky"]):
                        kind = "cacty"
                    elif any(k in name_lc for k in ["lily", "rose", "orchid", "daisy", "bloom", "flower", "hibiscus", "tulip", "sunflower", "bougain"]):
                        kind = "bloomie"
                    elif "pterid" in family or "fern" in name_lc or "frond" in name_lc:
                        kind = "ferny"
                    elif any(k in name_lc for k in ["lotus", "water", "aquatic", "pond", "marsh", "reed"]):
                        kind = "aquie"

                    is_plant = bool(prob >= 0.15 or len(suggestions) > 0)
                    # Simple log for debugging during dev
                    print(f"identify: prob={prob:.2f} name={common_name!r} kind={kind} suggestions={len(suggestions)}")
                    return jsonify({
                        "isPlant": is_plant,
                        "commonName": common_name,
                        "kind": kind,
                    })
            except (HTTPError, URLError) as e:
                print(f"identify: Plant.id request failed: {e}")
            except Exception as e:
                print(f"identify: unexpected error: {e}")

        # Fallback heuristic if no API key or API call failed
        is_plant = len(image_b64) > 1000
        common_name = "Unknown Plant" if is_plant else None
        return jsonify({"isPlant": bool(is_plant), "commonName": common_name})

    # --- Inventory (auth required) ---
    @app.get("/inventory")
    def get_inventory():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            uid = int(auth["sub"])
            items = session.query(RewardItem).all()
            result = []
            for it in items:
                bought = session.query(Purchase).filter(Purchase.user_id == uid, Purchase.item_id == it.id).count()
                used = 0
                if it.effect_key in ("plant_food", "xp_boost_1d"):
                    used = session.query(UserItemUse).filter(UserItemUse.user_id == uid, UserItemUse.effect_key == it.effect_key).count()
                qty = max(0, bought - used) if it.effect_key in ("plant_food", "xp_boost_1d") else bought
                result.append(it.to_dict() | {"quantity": qty})
            # Active effects
            from datetime import datetime, timedelta
            from zoneinfo import ZoneInfo
            # Use Manila timezone for XP booster check
            manila_tz = get_manila_tz()
            # Use Manila timezone for XP booster check
            manila_tz = get_manila_tz()
            manila_now = datetime.now(manila_tz)
            active_boost = (
                session.query(UserItemUse)
                .filter(UserItemUse.user_id == uid, UserItemUse.effect_key == "xp_boost_1d", UserItemUse.used_at >= (manila_now - timedelta(days=1)))
                .order_by(UserItemUse.used_at.desc())
                .first()
            )
            active_until = None
            if active_boost:
                active_until = (active_boost.used_at + timedelta(days=1)).isoformat()
            # Extra slots count
            extra_slots = session.query(Purchase).join(RewardItem, RewardItem.id == Purchase.item_id).filter(
                Purchase.user_id == uid, RewardItem.effect_key == "extra_slot"
            ).count()
            return jsonify({"items": result, "active": {"xp_boost_1d_until": active_until}, "extra_slots": extra_slots})

    # --- Community Posts / Friends-only visibility ---
    def get_friend_ids(session, uid: int):
        accepted = session.query(FriendRequest).filter(
            FriendRequest.status == "accepted",
            ((FriendRequest.from_user_id == uid) | (FriendRequest.to_user_id == uid)),
        ).all()
        ids = set()
        for fr in accepted:
            if fr.from_user_id == uid:
                ids.add(fr.to_user_id)
            else:
                ids.add(fr.from_user_id)
        return ids

    @app.get("/posts")
    def list_posts():
        # Query params: type=threads|showcase|all, scope=public|friends (friends requires auth)
        p_type = (request.args.get("type") or "all").strip().lower()
        scope = (request.args.get("scope") or "public").strip().lower()
        with get_session() as session:
            query = session.query(Post)
            if p_type in ("threads", "thread"):
                query = query.filter(Post.type == "threads")
            elif p_type == "showcase":
                query = query.filter(Post.type == "showcase")
            # scope filtering
            if scope == "friends":
                auth = get_auth_user()
                if not auth:
                    return jsonify({"error": "unauthorized"}), 401
                uid = int(auth["sub"])
                friend_ids = get_friend_ids(session, uid)
                allowed = list(friend_ids | {uid})
                if not allowed:
                    return jsonify([])
                query = query.filter(Post.user_id.in_(allowed))
            else:
                # Public scope: do not expose showcase posts
                if p_type == "showcase":
                    return jsonify([])
                if p_type == "all":
                    query = query.filter(Post.type != "showcase")
            posts = query.order_by(Post.id.desc()).all()
            # enrich with counts and liked_by_me if available
            auth_opt = get_auth_user()
            uid_opt = int(auth_opt["sub"]) if auth_opt else None
            def pack(p: Post):
                likes = session.query(PostLike).filter(PostLike.post_id == p.id).count()
                comments = session.query(Comment).filter(Comment.post_id == p.id).count()
                user = session.get(User, p.user_id)
                liked_by_me = False
                if uid_opt:
                    liked_by_me = session.query(PostLike).filter(PostLike.post_id == p.id, PostLike.user_id == uid_opt).count() > 0
                return p.to_dict() | {"likes": likes, "comments": comments, "user": user.to_dict() if user else None, "liked_by_me": liked_by_me}
            return jsonify([pack(p) for p in posts])

    @app.post("/posts")
    def create_post():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        p_type = (data.get("type") or "").strip().lower()
        content = (data.get("content") or "").strip()
        image_url = (data.get("image_url") or None)
        if p_type not in ("threads", "thread", "showcase"):
            return jsonify({"error": "invalid_type"}), 400
        if p_type in ("threads", "thread") and image_url:
            return jsonify({"error": "threads_cannot_have_images"}), 400
        with get_session() as session:
            uid = int(auth["sub"])
            ban = is_banned(session, uid)
            if ban:
                return jsonify({"error": "posting_banned", "ban_until": ban.banned_until.isoformat()}), 403
            if contains_bad_words(content or "") or contains_bad_words(image_url or ""):
                b = ban_user(session, uid, "inappropriate_content", hours=1)
                return jsonify({"error": "inappropriate_content", "ban_until": b.banned_until.isoformat()}), 403
            user = session.get(User, uid)
            if not user:
                return jsonify({"error": "not_found"}), 404
            post = Post(
                user_id=uid,
                type="threads" if p_type in ("threads", "thread") else "showcase",
                content=content,
                image_url=image_url if p_type == "showcase" else None,
            )
            session.add(post)
            session.flush()
            return jsonify(post.to_dict()), 201

    @app.post("/posts/<int:post_id>/like")
    def like_post(post_id: int):
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            uid = int(auth["sub"])
            post = session.get(Post, post_id)
            if not post:
                return jsonify({"error": "not_found"}), 404
            existing = session.query(PostLike).filter(PostLike.post_id == post_id, PostLike.user_id == uid).first()
            if existing:
                session.delete(existing)
                action = "unliked"
            else:
                session.add(PostLike(post_id=post_id, user_id=uid))
                action = "liked"
            likes = session.query(PostLike).filter(PostLike.post_id == post_id).count()
            return jsonify({"status": action, "likes": likes})

    @app.get("/posts/<int:post_id>/comments")
    def get_comments(post_id: int):
        with get_session() as session:
            post = session.get(Post, post_id)
            if not post:
                return jsonify({"error": "not_found"}), 404
            cmts = session.query(Comment).filter(Comment.post_id == post_id).order_by(Comment.id.asc()).all()
            def pack(c: Comment):
                user = session.get(User, c.user_id)
                return c.to_dict() | {"user": user.to_dict() if user else None}
            return jsonify([pack(c) for c in cmts])

    @app.post("/posts/<int:post_id>/comments")
    def add_comment(post_id: int):
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        content = (data.get("content") or "").strip()
        if not content:
            return jsonify({"error": "content_required"}), 400
        with get_session() as session:
            post = session.get(Post, post_id)
            if not post:
                return jsonify({"error": "not_found"}), 404
            uid = int(auth["sub"])
            ban = is_banned(session, uid)
            if ban:
                return jsonify({"error": "posting_banned", "ban_until": ban.banned_until.isoformat()}), 403
            if contains_bad_words(content):
                b = ban_user(session, uid, "inappropriate_content", hours=1)
                return jsonify({"error": "inappropriate_content", "ban_until": b.banned_until.isoformat()}), 403
            c = Comment(post_id=post_id, user_id=uid, content=content)
            session.add(c)
            session.flush()
            user = session.get(User, c.user_id)
            return jsonify(c.to_dict() | {"user": user.to_dict() if user else None}), 201

    @app.delete("/posts/<int:post_id>")
    def delete_post(post_id: int):
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            uid = int(auth["sub"])
            post = session.get(Post, post_id)
            if not post:
                return jsonify({"error": "not_found"}), 404
            if post.user_id != uid:
                return jsonify({"error": "forbidden"}), 403
            # Delete related likes and comments first
            session.query(PostLike).filter(PostLike.post_id == post_id).delete()
            session.query(Comment).filter(Comment.post_id == post_id).delete()
            session.delete(post)
            return ("", 204)

    @app.post("/inventory/use")
    def use_item():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        effect_key = (data.get("effect_key") or "").strip()
        if not effect_key:
            return jsonify({"error": "effect_key_required"}), 400
        with get_session() as session:
            uid = int(auth["sub"])
            item = session.query(RewardItem).filter(RewardItem.effect_key == effect_key).first()
            if not item:
                return jsonify({"error": "not_found"}), 404
            bought = session.query(Purchase).filter(Purchase.user_id == uid, Purchase.item_id == item.id).count()
            used = session.query(UserItemUse).filter(UserItemUse.user_id == uid, UserItemUse.effect_key == effect_key).count()
            remaining = bought - used
            from datetime import datetime, timedelta
            if effect_key == "plant_food":
                if remaining <= 0:
                    return jsonify({"error": "no_item_available"}), 400
                pet_id = int(data.get("pet_id") or 0)
                if not pet_id:
                    return jsonify({"error": "pet_id_required"}), 400
                pet = session.get(Pet, pet_id)
                if not pet or pet.user_id != uid:
                    return jsonify({"error": "not_found"}), 404
                # Apply buff: +100 XP and +10 happiness
                pet.xp += 100
                pet.happiness = min(100, (pet.happiness or 0) + 10)
                while pet.level < 15 and pet.xp >= (pet.level * 100):
                    pet.level += 1
                session.add(pet)
                session.add(UserItemUse(user_id=uid, effect_key=effect_key))
                return jsonify({"pet": pet.to_dict()})
            elif effect_key == "xp_boost_1d":
                if remaining <= 0:
                    return jsonify({"error": "no_item_available"}), 400
                # Start/refresh booster; each use consumes one and sets timer from now
                use = UserItemUse(user_id=uid, effect_key=effect_key)
                session.add(use)
                session.flush()
                until = (use.used_at + timedelta(days=1)).isoformat() if use.used_at else None
                return jsonify({"active_until": until})
            else:
                return jsonify({"error": "effect_not_usable"}), 400

    # --- Users (auth required) ---
    @app.get("/users/<int:user_id>")
    def get_user(user_id: int):
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            user = session.get(User, user_id)
            if not user:
                return jsonify({"error": "not_found"}), 404
            return jsonify(user.to_dict())

    # --- Friends (auth required) ---
    @app.post("/friends/request")
    def send_friend_request():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        data: Dict[str, Any] = request.get_json(silent=True) or {}
        to_user_id = int(data.get("to_user_id") or 0)
        if not to_user_id:
            return jsonify({"error": "to_user_id_required"}), 400
        from_user_id = int(auth["sub"])
        if from_user_id == to_user_id:
            return jsonify({"error": "cannot_friend_yourself"}), 400
        with get_session() as session:
            # Check if target user exists
            target_user = session.get(User, to_user_id)
            if not target_user:
                return jsonify({"error": "user_not_found"}), 404
            # Check if request already exists
            existing = session.query(FriendRequest).filter(
                FriendRequest.from_user_id == from_user_id,
                FriendRequest.to_user_id == to_user_id
            ).first()
            if existing:
                return jsonify({"error": "request_already_sent"}), 409
            # Check reverse request
            reverse = session.query(FriendRequest).filter(
                FriendRequest.from_user_id == to_user_id,
                FriendRequest.to_user_id == from_user_id
            ).first()
            if reverse:
                return jsonify({"error": "reverse_request_exists"}), 409
            # Create new request
            request_obj = FriendRequest(from_user_id=from_user_id, to_user_id=to_user_id)
            session.add(request_obj)
            session.flush()
            return jsonify({"request": request_obj.to_dict()}), 201

    @app.get("/friends/requests")
    def get_friend_requests():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            uid = int(auth["sub"])
            # Get incoming requests
            incoming = session.query(FriendRequest, User.username, User.avatar_url).join(
                User, FriendRequest.from_user_id == User.id
            ).filter(
                FriendRequest.to_user_id == uid,
                FriendRequest.status == "pending"
            ).all()
            # Get outgoing requests
            outgoing = session.query(FriendRequest, User.username, User.avatar_url).join(
                User, FriendRequest.to_user_id == User.id
            ).filter(
                FriendRequest.from_user_id == uid,
                FriendRequest.status == "pending"
            ).all()
            def format_request(req, username, avatar_url, direction):
                return {
                    "id": req.id,
                    "from_user_id": req.from_user_id,
                    "to_user_id": req.to_user_id,
                    "from_username": username if direction == "incoming" else None,
                    "to_username": username if direction == "outgoing" else None,
                    "from_avatar_url": avatar_url if direction == "incoming" else None,
                    "to_avatar_url": avatar_url if direction == "outgoing" else None,
                    "status": req.status,
                    "created_at": req.created_at.isoformat() if req.created_at else None,
                }
            incoming_formatted = [format_request(req, username, avatar_url, "incoming") for req, username, avatar_url in incoming]
            outgoing_formatted = [format_request(req, username, avatar_url, "outgoing") for req, username, avatar_url in outgoing]
            return jsonify({
                "incoming": incoming_formatted,
                "outgoing": outgoing_formatted
            })

    @app.post("/friends/accept/<int:request_id>")
    def accept_friend_request(request_id: int):
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            uid = int(auth["sub"])
            request_obj = session.query(FriendRequest).filter(
                FriendRequest.id == request_id,
                FriendRequest.to_user_id == uid,
                FriendRequest.status == "pending"
            ).first()
            if not request_obj:
                return jsonify({"error": "not_found"}), 404
            request_obj.status = "accepted"
            session.add(request_obj)
            return jsonify({"request": request_obj.to_dict()})

    @app.post("/friends/reject/<int:request_id>")
    def reject_friend_request(request_id: int):
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            uid = int(auth["sub"])
            request_obj = session.query(FriendRequest).filter(
                FriendRequest.id == request_id,
                FriendRequest.to_user_id == uid,
                FriendRequest.status == "pending"
            ).first()
            if not request_obj:
                return jsonify({"error": "not_found"}), 404
            request_obj.status = "rejected"
            session.add(request_obj)
            return jsonify({"request": request_obj.to_dict()})

    @app.get("/friends")
    def list_friends():
        auth = get_auth_user()
        if not auth:
            return jsonify({"error": "unauthorized"}), 401
        with get_session() as session:
            uid = int(auth["sub"])
            # All accepted relationships where current user is either side
            relationships = session.query(FriendRequest).filter(
                FriendRequest.status == "accepted",
                ((FriendRequest.from_user_id == uid) | (FriendRequest.to_user_id == uid))
            ).all()
            friend_ids = []
            for r in relationships:
                fid = r.to_user_id if r.from_user_id == uid else r.from_user_id
                friend_ids.append(fid)
            if not friend_ids:
                return jsonify([])
            users = session.query(User).filter(User.id.in_(friend_ids)).all()
            return jsonify([u.to_dict() for u in users])

    return app


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app = create_app()
    app.run(host="0.0.0.0", port=port, debug=True)
