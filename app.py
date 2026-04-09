import sqlite3
import json
import uuid
import os
import math
import datetime
import secrets
import random
from collections import deque
from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from flask_socketio import SocketIO, emit
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from typing import Dict, Any, List, Optional
import threading
import pathlib

# ── Project Modules ────────────────────────────────────────────────────────
from geo_utils import haversine_distance, is_point_in_polygon, get_bearing
from ml_engine import MLEngine
import config

# ── ML Engine Initialization ──────────────────────────────────────────────
ml_engine = MLEngine()
ML_AVAILABLE = True # Assumed available as we provided the files

# ── Google Gemini AI ───────────────────────────────────────────────────────
try:
    from google import genai
    from google.genai import types
    GEMINI_KEY = os.getenv('GEMINI_API_KEY', '')
    if GEMINI_KEY:
        gemini_client = genai.Client(api_key=GEMINI_KEY)
        GEMINI_AVAILABLE = True
        print("[OK] Google Gemini AI connected.")
    else:
        gemini_client = None
        GEMINI_AVAILABLE = False
        print("[WARNING] GEMINI_API_KEY not set. Using rule-based AI fallback.")
except Exception as e:
    gemini_client = None
    GEMINI_AVAILABLE = False
    print(f"[WARNING] Gemini not available ({e}). Using rule-based AI fallback.")

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', secrets.token_hex(32))
socketio = SocketIO(app, cors_allowed_origins="*")

# ── MongoDB (optional – app works without it) ──────────────────────────────
try:
    MONGO_URI = os.getenv("MONGO_URI", "")
    if MONGO_URI and "<username>" not in MONGO_URI:
        from pymongo import MongoClient
        mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=2000)
        db = mongo_client.smart_forest
        alerts_collection = db.alerts
        history_collection = db.location_history
        print("✅ MongoDB Atlas connected.")
    else:
        raise ValueError("No valid MONGO_URI")
except Exception as e:
    print(f"[WARNING] MongoDB not connected ({e}). Using SQLite-only mode.")
    db = None
    alerts_collection = None
    history_collection = None

# ── In-memory state (Optimized with deque) ──────────────────────────────────
active_tourists: Dict[str, Any] = {}               # { tourist_id: {...} }
alert_log = deque(maxlen=config.MAX_ALERT_HISTORY)      # local alert history
location_heatmap = deque(maxlen=config.MAX_HEATMAP_POINTS) # [ [lat, lng, intensity], … ]
_alert_counter: int = 0                 # triggers hotspot recalc every N alerts
ai_latest_report: str = "🌀 Predictive systems online. Forest AI Guardian active."
ai_chat_history = deque(maxlen=config.MAX_AI_CHAT_HISTORY) # List of {'role': 'user'|'model', 'parts': [text]}

# ══════════════════════════════════════════════════════════════════════════
#  AUTH
# ══════════════════════════════════════════════════════════════════════════
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        data = request.json
        username, password = data.get('username'), data.get('password')
        with sqlite3.connect('forest.db') as conn:
            conn.row_factory = sqlite3.Row
            user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
            if user and check_password_hash(user['password_hash'], password):
                session['user_id'] = user['id']
                session['username'] = user['username']
                return jsonify({'status': 'success'})
        return jsonify({'status': 'error', 'message': 'Invalid credentials'}), 401
    return render_template('login.html')


@app.route('/register_officer', methods=['GET', 'POST'])
def register_officer():
    if request.method == 'POST':
        data = request.json
        username, password = data.get('username'), data.get('password')
        if not username or not password:
            return jsonify({'status': 'error', 'message': 'Username and password required'}), 400
        try:
            with sqlite3.connect('forest.db') as conn:
                conn.execute('INSERT INTO users (username, password_hash) VALUES (?, ?)',
                             (username, generate_password_hash(password)))
                conn.commit()
            return jsonify({'status': 'success', 'message': 'Officer account created'})
        except sqlite3.IntegrityError:
            return jsonify({'status': 'error', 'message': 'Username already exists'}), 400
    return render_template('register_officer.html')


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


@app.route('/forgot_password', methods=['POST'])
def forgot_password():
    data = request.json
    username = data.get('username')
    with sqlite3.connect('forest.db') as conn:
        conn.row_factory = sqlite3.Row
        user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        if user:
            token = secrets.token_urlsafe(16)
            conn.execute('UPDATE users SET reset_token = ? WHERE id = ?', (token, user['id']))
            conn.commit()
            return jsonify({'status': 'success', 'token': token})
    return jsonify({'status': 'error', 'message': 'User not found'}), 404


@app.route('/reset_password', methods=['GET', 'POST'])
def reset_password():
    token = request.args.get('token')
    if request.method == 'POST':
        data = request.json
        new_password = data.get('password')
        with sqlite3.connect('forest.db') as conn:
            conn.row_factory = sqlite3.Row
            user = conn.execute('SELECT * FROM users WHERE reset_token = ?', (token,)).fetchone()
            if user:
                conn.execute('UPDATE users SET password_hash = ?, reset_token = NULL WHERE id = ?',
                             (generate_password_hash(new_password), user['id']))
                conn.commit()
                return jsonify({'status': 'success'})
        return jsonify({'status': 'error', 'message': 'Invalid token'}), 400
    return render_template('reset.html', token=token)

# ══════════════════════════════════════════════════════════════════════════
#  MAIN DASHBOARD
# ══════════════════════════════════════════════════════════════════════════
@app.route('/')
@login_required
def index():
    return render_template('index.html')


# ══════════════════════════════════════════════════════════════════════════
#  MEDIA UPLOADS
# ══════════════════════════════════════════════════════════════════════════
UPLOAD_FOLDER = config.UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

DEFAULT_VIDEO = config.DEFAULT_VIDEO
DEFAULT_IMAGE = config.DEFAULT_IMAGE


def save_media(files, prefix):
    video_url, image_url = DEFAULT_VIDEO, DEFAULT_IMAGE
    image_path = None
    if 'video' in files:
        fn = f"{prefix}_video_{uuid.uuid4().hex[:8]}.webm"
        files['video'].save(os.path.join(UPLOAD_FOLDER, fn))
        video_url = f"/static/uploads/{fn}"
    if 'image' in files:
        fn = f"{prefix}_image_{uuid.uuid4().hex[:8]}.jpg"
        image_path = os.path.join(UPLOAD_FOLDER, fn)
        files['image'].save(image_path)
        image_url = f"/static/uploads/{fn}"
    return video_url, image_url, image_path


def push_alert(alert_type, info):
    """Store alert in memory + optionally MongoDB."""
    global _alert_counter
    _alert_counter += 1
    record = {**info, "type": alert_type, "timestamp": datetime.datetime.utcnow().isoformat()}
    alert_log.appendleft(record) # Optimized with deque
    if alerts_collection is not None:
        try:
            alerts_collection.insert_one({**record, "timestamp": datetime.datetime.utcnow()})
        except Exception:
            pass


def analyze_alert_with_ai(info, alert_type, image_path):
    if not GEMINI_AVAILABLE or not gemini_client:
        return
    
    try:
        prompt = f"CRITICAL ALERT: {alert_type} triggered for tourist {info.get('id')} at lat {info.get('lat')}, lng {info.get('lng')}."
        if info.get('zone'):
             prompt += f" They are in the {info.get('zone')}."
        
        content = [prompt]
        if image_path and os.path.exists(image_path):
            try:
                img_data = pathlib.Path(image_path).read_bytes()
                content.append(types.Part.from_bytes(data=img_data, mime_type='image/jpeg'))
                content.append("Analyze this exact image from the scene. What do you see? Are there immediate threats (fire, wild animals, injury)?")
            except Exception as e:
                print(f"Failed to read image for AI analysis: {e}")
                
        content.append("Generate a highly concise, 2-sentence Emergency Action Plan for the forest rangers responding to this. Format your response exactly as: '1. [Action 1]. 2. [Action 2].'")
        
        response = gemini_client.models.generate_content(
            model=config.GEMINI_MODEL_NAME,
            contents=content,
            config=types.GenerateContentConfig(
                system_instruction=config.GEMINI_SYSTEM_INSTRUCTION,
            )
        )
        info['ai_advice'] = response.text.replace('\n', ' ').strip()
        
        # Broadcast the updated AI insight
        socketio.emit('ai_alert_update', info)
        
    except Exception as e:
        print(f"Gemini API error during alert analysis: {e}")


@app.route('/sos', methods=['POST'])
def sos_alert():
    data = request.form.to_dict() if request.form else request.json
    video_url, image_url, image_path = save_media(request.files, "sos")
    info = {"id": data.get('id', 'Unknown'),
            "name": data.get('name', 'Unknown'),
            "lat": float(data.get('lat', 0)),
            "lng": float(data.get('lng', 0)),
            "video_url": video_url, "image_url": image_url}
    push_alert("SOS EMERGENCY", info)
    socketio.emit('sos_triggered', info)
    
    # Trigger background AI analysis
    threading.Thread(target=analyze_alert_with_ai, args=(info, "SOS EMERGENCY", image_path)).start()
    
    return jsonify({"status": "success", "video_url": video_url, "image_url": image_url})


@app.route('/immobility', methods=['POST'])
def immobility_alert():
    data = request.form.to_dict() if request.form else request.json
    video_url, image_url, image_path = save_media(request.files, "imm")
    info = {"id": data.get('id', 'Unknown'),
            "name": data.get('name', 'Unknown'),
            "lat": float(data.get('lat', 0)),
            "lng": float(data.get('lng', 0)),
            "video_url": video_url, "image_url": image_url}
    push_alert("IMMOBILITY", info)
    socketio.emit('immobility_triggered', info)
    
    threading.Thread(target=analyze_alert_with_ai, args=(info, "IMMOBILITY", image_path)).start()
    
    return jsonify({"status": "success", "video_url": video_url, "image_url": image_url})


@app.route('/boundary_alert', methods=['POST'])
def boundary_alert():
    data = request.form.to_dict() if request.form else request.json
    video_url, image_url, image_path = save_media(request.files, "bound")
    info = {"id": data.get('id', 'Unknown'),
            "name": data.get('name', 'Unknown'),
            "lat": float(data.get('lat', 0)),
            "lng": float(data.get('lng', 0)),
            "zone": data.get('zone', 'Restricted'),
            "video_url": video_url, "image_url": image_url}
    push_alert("BOUNDARY BREACH", info)
    socketio.emit('boundary_triggered_with_media', info)
    
    threading.Thread(target=analyze_alert_with_ai, args=(info, "BOUNDARY BREACH", image_path)).start()
    
    return jsonify({"status": "success", "video_url": video_url, "image_url": image_url})

# ══════════════════════════════════════════════════════════════════════════
#  DATABASE INIT
# ══════════════════════════════════════════════════════════════════════════
def init_db():
    conn = sqlite3.connect('forest.db')
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS zones
                 (id INTEGER PRIMARY KEY, name TEXT, type TEXT, coords TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS tourist_logs
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  tourist_id TEXT, name TEXT, entry_time TEXT, exit_time TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS users
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  username TEXT UNIQUE NOT NULL,
                  password_hash TEXT NOT NULL,
                  reset_token TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS alerts_local
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  tourist_id TEXT, type TEXT, lat REAL, lng REAL,
                  zone TEXT, timestamp TEXT)''')

    # Default admin
    c.execute('SELECT COUNT(*) FROM users')
    if c.fetchone()[0] == 0:
        c.execute('INSERT INTO users (username, password_hash) VALUES (?, ?)',
                  ('admin', generate_password_hash('password123')))

    # Zones
    c.execute("SELECT COUNT(*) FROM zones")
    if c.fetchone()[0] == 0:
        restricted = [[22.3500, 80.6000], [22.3500, 80.6300], [22.3200, 80.6300], [22.3200, 80.6000]]
        safe = [[22.3700, 80.5700], [22.3700, 80.6600], [22.3000, 80.6600], [22.3000, 80.5700]]
        c.execute("INSERT INTO zones (name, type, coords) VALUES (?, ?, ?)",
                  ('Core Tiger Reserve', 'Restricted', json.dumps(restricted)))
        c.execute("INSERT INTO zones (name, type, coords) VALUES (?, ?, ?)",
                  ('Tourist Safe Route', 'Safe', json.dumps(safe)))

    c.execute("SELECT COUNT(*) FROM zones WHERE type='Danger'")
    if c.fetchone()[0] == 0:
        danger_zones = [
            ('Wildlife Hotspot A',   [[22.3600, 80.6050], [22.3600, 80.6150], [22.3520, 80.6150], [22.3520, 80.6050]]),
            ('Cliff Edge Zone',      [[22.3250, 80.6200], [22.3250, 80.6320], [22.3180, 80.6320], [22.3180, 80.6200]]),
            ('Swamp Area',           [[22.3420, 80.5850], [22.3420, 80.5970], [22.3340, 80.5970], [22.3340, 80.5850]]),
            ('Flash Flood Corridor', [[22.3650, 80.5900], [22.3650, 80.5990], [22.3580, 80.5990], [22.3580, 80.5900]]),
            ('Bear Territory',       [[22.3700, 80.6180], [22.3700, 80.6300], [22.3620, 80.6300], [22.3620, 80.6180]]),
            ('Dense Jungle Zone',    [[22.3100, 80.6050], [22.3100, 80.6180], [22.3030, 80.6180], [22.3030, 80.6050]]),
            ('Leopard Corridor',     [[22.3460, 80.6350], [22.3460, 80.6470], [22.3380, 80.6470], [22.3380, 80.6350]]),
        ]
        for name, coords in danger_zones:
            c.execute("INSERT INTO zones (name, type, coords) VALUES (?, ?, ?)",
                      (name, 'Danger', json.dumps(coords)))

    conn.commit()
    conn.close()

# ── Note: Geo Helpers moved to geo_utils.py ────────────────────────────────


def get_zones():
    conn = sqlite3.connect('forest.db')
    c = conn.cursor()
    c.execute("SELECT name, type, coords FROM zones")
    zones = [{"name": r[0], "type": r[1], "coords": json.loads(r[2])} for r in c.fetchall()]
    conn.close()
    return zones


init_db()
forest_zones = get_zones()

# ══════════════════════════════════════════════════════════════════════════
#  AI RISK SCORING ENGINE
# ══════════════════════════════════════════════════════════════════════════
def compute_risk_score(tourist_id, lat, lng):
    """AI-style risk score (0-100) using ML Engine's new fuzzy logic system."""
    reasons = []
    tourist = active_tourists.get(tourist_id, {})

    # 1. Zone mapping
    zone_level = 0 # 0=Safe, 1=Buffer/Danger, 2=Restricted
    for zone in forest_zones:
        if is_point_in_polygon(lat, lng, zone['coords']):
            if zone['type'] == 'Restricted':
                zone_level = 2
                reasons.append(f"Inside {zone['name']}")
            elif zone['type'] == 'Danger':
                zone_level = max(zone_level, 1)
                reasons.append(f"In {zone['name']}")

    # 2. Immobility duration
    inactivity_seconds = 0.0
    last_move = tourist.get('last_move_time')
    if last_move:
        inactivity_seconds = (datetime.datetime.utcnow() - last_move).total_seconds()
        if inactivity_seconds > 60:
            reasons.append(f"Stationary for {int(inactivity_seconds)}s")

    # 3. Distance to nearest hazard
    hazard_distance_m = float('inf')
    for zone in forest_zones:
        if zone['type'] in ('Danger', 'Restricted'):
            for pt in zone['coords']:
                d = haversine_distance(lat, lng, pt[0], pt[1])
                if d < hazard_distance_m:
                    hazard_distance_m = d
    if hazard_distance_m == float('inf'):
        hazard_distance_m = 500.0

    # 4. Night time check
    is_night = datetime.datetime.now().hour >= 18 or datetime.datetime.now().hour < 6
    if is_night:
        reasons.append("Nighttime conditions")

    # 5. Fetch Risk Score from ML Engine's Fuzzy Logic
    score = ml_engine.calculate_ai_risk(zone_level, is_night, inactivity_seconds, hazard_distance_m)

    level = "CRITICAL" if score >= 70 else "HIGH" if score >= 40 else "MODERATE" if score >= 20 else "LOW"
    return {"score": int(score), "level": level, "reasons": list(set(reasons))}


# ══════════════════════════════════════════════════════════════════════════
#  API ENDPOINTS
# ══════════════════════════════════════════════════════════════════════════
@app.route('/zones', methods=['GET'])
@login_required
def get_zones_api():
    return jsonify(get_zones())


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        data = request.json
        tourist_id = f"TR-{uuid.uuid4().hex[:8].upper()}"
        now = datetime.datetime.utcnow()
        active_tourists[tourist_id] = {
            "name": data.get('name'),
            "phone": data.get('phone'),
            "lat": data.get('lat', 22.3380),
            "lng": data.get('lng', 80.6100),
            "origin_lat": data.get('lat', 22.3380),
            "origin_lng": data.get('lng', 80.6100),
            "breached": False,
            "last_move_time": now,
            "last_pos": (data.get('lat', 22.3380), data.get('lng', 80.6100)),
            "alert_count": 0,
            "risk": {"score": 0, "level": "LOW", "reasons": []}
        }
        conn = sqlite3.connect('forest.db')
        conn.execute("INSERT INTO tourist_logs (tourist_id, name, entry_time) VALUES (?, ?, ?)",
                     (tourist_id, data.get('name'), now.strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()
        conn.close()
        socketio.emit('stats_update', _build_stats())
        return jsonify({"status": "success", "tourist_id": tourist_id,
                        "message": "Registration successful. GPS tracking activated."})
    return render_template('register.html')


@app.route('/exit', methods=['POST'])
def exit_forest():
    data = request.json
    tourist_id = data.get('id')
    exit_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect('forest.db')
    conn.execute("UPDATE tourist_logs SET exit_time = ? WHERE tourist_id = ? AND exit_time IS NULL",
                 (exit_time, tourist_id))
    conn.commit()
    conn.close()
    active_tourists.pop(tourist_id, None)
    socketio.emit('tourist_exited', {"id": tourist_id, "exit_time": exit_time})
    socketio.emit('stats_update', _build_stats())
    return jsonify({"status": "success", "message": f"Tourist {tourist_id} has left the forest."})


@app.route('/active_tourists', methods=['GET'])
@login_required
def get_active_tourists():
    result = [{'id': tid, 'name': t.get('name', ''), 'lat': t.get('lat'), 'lng': t.get('lng'),
               'risk': t.get('risk', {})}
              for tid, t in active_tourists.items() if t.get('lat') is not None]
    return jsonify(result)


@app.route('/logs', methods=['GET'])
@login_required
def get_logs():
    conn = sqlite3.connect('forest.db')
    c = conn.cursor()
    c.execute("SELECT tourist_id, name, entry_time, exit_time FROM tourist_logs ORDER BY entry_time DESC LIMIT 50")
    logs = [{"id": r[0], "name": r[1], "entry": r[2], "exit": r[3] or "Active"} for r in c.fetchall()]
    conn.close()
    return jsonify(logs)


@app.route('/stats', methods=['GET'])
@login_required
def get_stats():
    return jsonify(_build_stats())


def _build_stats():
    conn = sqlite3.connect('forest.db')
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM tourist_logs")
    total_visits = c.fetchone()[0]
    conn.close()
    sos_count = sum(1 for a in alert_log if a['type'] == 'SOS EMERGENCY')
    danger_count = sum(1 for a in alert_log if 'DANGER' in a['type'])
    critical_tourists = [tid for tid, t in active_tourists.items()
                         if t.get('risk', {}).get('score', 0) >= 70]
    return {
        "active": len(active_tourists),
        "total_visits": total_visits,
        "sos_count": sos_count,
        "danger_alerts": danger_count,
        "total_alerts": len(alert_log),
        "critical_count": len(critical_tourists),
    }


@app.route('/heatmap_data', methods=['GET'])
@login_required
def get_heatmap_data():
    """Return recent location points for heatmap visualisation."""
    points = list(location_heatmap)
    return jsonify(points[-500:])


@app.route('/risk/<tourist_id>', methods=['GET'])
@login_required
def get_risk(tourist_id):
    t = active_tourists.get(tourist_id)
    if not t:
        return jsonify({"error": "not found"}), 404
    return jsonify(t.get('risk', {}))


# ══════════════════════════════════════════════════════════════════════════
#  DEMO MODE  – sends simulated tourists into danger zones for judges
# ══════════════════════════════════════════════════════════════════════════
DEMO_NAMES = config.DEMO_NAMES

@app.route('/demo_start', methods=['POST'])
@login_required
def demo_start():
    """Register 3 demo tourists and simulate movements + alerts."""
    import threading

    demo_ids = []
    for i in range(3):
        tid = f"DEMO-{uuid.uuid4().hex[:6].upper()}"
        name = DEMO_NAMES[i % len(DEMO_NAMES)]
        start_lat = 22.3380 + random.uniform(-0.01, 0.01)
        start_lng = 80.6100 + random.uniform(-0.01, 0.01)
        now = datetime.datetime.utcnow()
        active_tourists[tid] = {
            "name": name, "phone": "9999999999",
            "lat": start_lat, "lng": start_lng,
            "origin_lat": start_lat, "origin_lng": start_lng,
            "breached": False, "last_move_time": now,
            "last_pos": (start_lat, start_lng),
            "alert_count": 0, "risk": {"score": 0, "level": "LOW", "reasons": []},
            "is_demo": True
        }
        conn = sqlite3.connect('forest.db')
        conn.execute("INSERT INTO tourist_logs (tourist_id, name, entry_time) VALUES (?, ?, ?)",
                     (tid, name, now.strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()
        conn.close()
        demo_ids.append(tid)

    socketio.emit('stats_update', _build_stats())

    def run_demo():
        # Step 1 – broadcast initial positions (all starting in "Tourist Safe Route")
        # Centroid of Safe Route is approx 22.3350, 80.6150
        for tid in demo_ids:
            t = active_tourists.get(tid)
            if t:
                socketio.emit('tourist_moved', {'id': tid, 'name': t['name'],
                                                'lat': t['lat'], 'lng': t['lng'], 'risk': t['risk']})
        import time; time.sleep(2)

        # Step 2 – Tourist 0: Transition from Safe Zone to Core Tiger Reserve (Restricted Zone)
        if demo_ids:
            tid = demo_ids[0]
            if tid in active_tourists:
                # Move to the edge
                handle_location_update({'id': tid, 'lat': 22.3450, 'lng': 80.6100})
                time.sleep(2)
                
                # Enter Restricted Zone (Core Tiger Reserve)
                handle_location_update({'id': tid, 'lat': 22.3350, 'lng': 80.6150})
        time.sleep(2)

        # Step 3 – Tourist 1: Enters a Danger zone (Wildlife Hotspot A)
        if len(demo_ids) >= 2:
            tid = demo_ids[1]
            if tid in active_tourists:
                # Enter Danger Zone (Should NOT trigger an alert under new logic)
                handle_location_update({'id': tid, 'lat': 22.3560, 'lng': 80.6100})
        time.sleep(2)

        # Step 4 – Tourist 2: Triggers a manual SOS from Safe Zone
        if len(demo_ids) >= 3:
            tid = demo_ids[2]
            t = active_tourists.get(tid)
            if t:
                risk = {"score": 90, "level": "CRITICAL", "reasons": ["Manual SOS triggered"]}
                t['risk'] = risk
                info = {"id": tid, "lat": t['lat'], "lng": t['lng'],
                        "video_url": DEFAULT_VIDEO, "image_url": DEFAULT_IMAGE, "risk": risk}
        socketio.emit('stats_update', _build_stats())
        socketio.emit('heatmap_update', list(location_heatmap))

    threading.Thread(target=run_demo, daemon=True).start()
    return jsonify({"status": "success", "demo_ids": demo_ids, "message": "Demo started!"})


# ══════════════════════════════════════════════════════════════════════════
#  ML ENGINE
# ══════════════════════════════════════════════════════════════════════════
import numpy as np
from collections import deque
from sklearn.ensemble import IsolationForest
from sklearn.cluster import KMeans
from google import genai
from typing import List, Dict, Any

# ── Note: ML State handled by ml_engine instance ──────────────────────────
ml_hotspot_centers = []   # Still used locally for caching if needed, but ml_engine.hotspots is preferred

ML_AVAILABLE = True
try:
    # Test if numpy and sklearn are working
    _ = np.array([1, 2, 3])
    _ = IsolationForest()
    _ = KMeans()
except Exception:
    ML_AVAILABLE = False
    print("WARNING: NumPy/Scikit-learn not available. ML features will be disabled.")

GEMINI_AVAILABLE = False
try:
    gemini_client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY", ""))
    GEMINI_AVAILABLE = True
except Exception as e:
    print(f"WARNING: Gemini API not configured or accessible. AI Assistant will use rule-based responses. Error: {e}")


# ── Note: ML logic moved to ml_engine.py ───────────────────────────────────
def predict_trajectory(tourist_id, lat, lng):
    return ml_engine.predict_trajectory(tourist_id, lat, lng, forest_zones)

def detect_movement_anomaly(tourist_id, lat, lng):
    return ml_engine.detect_movement_anomaly(tourist_id, lat, lng)

def compute_risk_trend(tourist_id, current_score):
    return ml_engine.compute_risk_trend(tourist_id, current_score)

def get_safe_exit(lat, lng):
    return ml_engine.get_safe_exit(lat, lng, forest_zones)

def cluster_danger_hotspots():
    return ml_engine.cluster_danger_hotspots(alert_log)


# ══════════════════════════════════════════════════════════════════════════
#  AI ASSISTANT ENDPOINTS
# ══════════════════════════════════════════════════════════════════════════
def _ai_situation_data():
    """Build a rich data dictionary for AI analysis."""
    tourists = list(active_tourists.items())
    critical = [(tid, t) for tid, t in tourists if t.get('risk', {}).get('score', 0) >= 70]
    high     = [(tid, t) for tid, t in tourists if 40 <= t.get('risk', {}).get('score', 0) < 70]
    moderate = [(tid, t) for tid, t in tourists if 20 <= t.get('risk', {}).get('score', 0) < 40]
    low      = [(tid, t) for tid, t in tourists if t.get('risk', {}).get('score', 0) < 20]

    recent_alerts: List[Dict[str, Any]] = list(alert_log)[:15]
    sos_alerts: List[Dict[str, Any]] = [a for a in recent_alerts if 'SOS' in a.get('type', '')]
    danger_alerts: List[Dict[str, Any]] = [a for a in recent_alerts if 'ZONE' in a.get('type', '') or 'DANGER' in a.get('type', '')]
    breached_zones: List[str] = list({a.get('zone', '') for a in list(alert_log)[:50] if a.get('zone')})

    return {
        "total": len(tourists),
        "critical": critical,
        "high": high,
        "moderate": moderate,
        "low": low,
        "sos_alerts": sos_alerts,
        "danger_alerts": danger_alerts,
        "breached_zones": breached_zones,
        "total_alerts": len(alert_log),
    }


def _build_ai_response(query: str) -> str:
    """Rule-based AI assistant that answers questions about live forest data."""
    q = query.lower().strip()
    d = _ai_situation_data()

    # ── Situation report ───────────────────────────────────────────────────
    if any(k in q for k in ['situation', 'report', 'status', 'summary', 'overview', 'update']):
        lines = [f"🌲 **Forest Situation Report — {datetime.datetime.now().strftime('%H:%M')}**\n"]
        lines.append(f"**Active Tourists:** {d['total']}")
        lines.append(f"**🔴 Critical Risk:** {len(d['critical'])} tourist(s)")
        lines.append(f"**🟠 High Risk:** {len(d['high'])} tourist(s)")
        lines.append(f"**🟡 Moderate Risk:** {len(d['moderate'])} tourist(s)")
        lines.append(f"**🟢 Low Risk:** {len(d['low'])} tourist(s)")
        lines.append(f"**Total Alerts:** {d['total_alerts']}")
        if d['sos_alerts']:
            lines.append(f"\n⚠️ **Active SOS:** {len(d['sos_alerts'])} emergency(s) logged")
        if d['breached_zones']:
            lines.append(f"**Breached Zones:** {', '.join(d['breached_zones'][:3])}")
        if d['total'] == 0:
            lines.append("\n✅ No tourists currently active in the forest.")
        return "\n".join(lines)

    # ── Who is at risk / critical ──────────────────────────────────────────
    if any(k in q for k in ['risk', 'critical', 'danger', 'unsafe', 'who is at']):
        if not d['critical'] and not d['high']:
            return "✅ No tourists are currently at high or critical risk. All active tourists are in safe zones."
        lines = ["⚠️ **Tourists Requiring Attention:**\n"]
        for tid, t in d['critical']:
            reasons = ', '.join(t.get('risk', {}).get('reasons', []))
            lines.append(f"🔴 **{t.get('name', tid)}** ({tid}) — CRITICAL ({t['risk']['score']}/100)\n   ↳ {reasons}")
        for tid, t in d['high']:
            reasons = ', '.join(t.get('risk', {}).get('reasons', []))
            lines.append(f"🟠 **{t.get('name', tid)}** ({tid}) — HIGH ({t['risk']['score']}/100)\n   ↳ {reasons}")
        return "\n".join(lines)

    # ── SOS ────────────────────────────────────────────────────────────────
    if any(k in q for k in ['sos', 'emergency', 'help', 'mayday']):
        if not d['sos_alerts']:
            return "✅ No SOS emergencies have been logged in this session. All tourists are accounted for."
        lines = [f"🆘 **{len(d['sos_alerts'])} SOS Alert(s) Logged:**\n"]
        for a in d['sos_alerts'][:5]:
            lines.append(f"• Tourist **{a.get('id', '?')}** at ({a.get('lat', 0):.4f}, {a.get('lng', 0):.4f})")
        return "\n".join(lines)

    # ── Active tourists ────────────────────────────────────────────────────
    if any(k in q for k in ['active', 'how many', 'count', 'total tourist', 'list tourist']):
        if d['total'] == 0:
            return "📭 No tourists are currently active inside the forest."
        lines = [f"👥 **{d['total']} Active Tourist(s):**\n"]
        for tid, t in list(active_tourists.items())[:8]:
            risk = t.get('risk', {})
            level = risk.get('level', 'LOW')
            score = risk.get('score', 0)
            emoji = {'CRITICAL': '🔴', 'HIGH': '🟠', 'MODERATE': '🟡', 'LOW': '🟢'}.get(level, '⚪')
            lines.append(f"{emoji} **{t.get('name', tid)}** — {level} ({score}/100)")
        return "\n".join(lines)

    # ── Zones ──────────────────────────────────────────────────────────────
    if any(k in q for k in ['zone', 'area', 'boundary', 'breach', 'restricted']):
        danger_zones = [z['name'] for z in forest_zones if z['type'] == 'Danger']
        restricted   = [z['name'] for z in forest_zones if z['type'] == 'Restricted']
        lines = ["🗺️ **Zone Intelligence:**\n"]
        lines.append(f"**Restricted Zones:** {', '.join(restricted) if restricted else 'None'}")
        lines.append(f"**Danger Zones ({len(danger_zones)}):** {', '.join(danger_zones[:4])}{'...' if len(danger_zones) > 4 else ''}")
        if d['breached_zones']:
            lines.append(f"\n🚨 **Recently Breached:** {', '.join(d['breached_zones'][:3])}")
        else:
            lines.append("\n✅ No zone breaches recorded this session.")
        return "\n".join(lines)

    # ── Immobility ─────────────────────────────────────────────────────────
    if any(k in q for k in ['stationary', 'immobil', 'still', 'not moving', 'stuck']):
        log_list = list(alert_log)
        immobility = [a for a in log_list[:30] if 'IMMOBIL' in a.get('type', '')]
        if not immobility:
            return "✅ No immobility alerts have been detected. All tourists appear to be moving normally."
        lines = [f"⏸️ **{len(immobility)} Immobility Alert(s):**\n"]
        for a in immobility[:4]:
            lines.append(f"• Tourist **{a.get('id', '?')}** flagged at ({a.get('lat', 0):.4f}, {a.get('lng', 0):.4f})")
        return "\n".join(lines)

    # ── Recommend / what should I do ──────────────────────────────────────
    if any(k in q for k in ['recommend', 'should i', 'what do', 'action', 'next step']):
        if len(d['critical']) > 0:
            return (f"🚨 **Immediate Action Required!**\n\n"
                    f"There are **{len(d['critical'])} CRITICAL** risk tourists. "
                    f"Dispatch a field team immediately. "
                    f"Prioritise: **{d['critical'][0][1].get('name', d['critical'][0][0])}** "
                    f"(Score: {d['critical'][0][1]['risk']['score']}/100).\n\n"
                    f"Evacuate via the nearest Safe Route and alert medical standby.")
        elif len(d['sos_alerts']) > 0:
            return "🆘 **Respond to active SOS** — dispatch rescue team to the last known SOS coordinates immediately."
        elif len(d['high']) > 0:
            return (f"⚠️ **Monitor closely:** {len(d['high'])} HIGH risk tourist(s) detected. "
                    f"Contact them via radio and prepare a standby response team.")
        else:
            return "✅ **Situation nominal.** Continue routine monitoring. No immediate action required."

    # ── Help / what can you do ─────────────────────────────────────────────
    if any(k in q for k in ['help', 'can you', 'what can', 'capabilities', 'hi', 'hello']):
        return ("👋 Hi! I'm the **Smart Forest AI Assistant**.\n\n"
                "I can answer questions like:\n"
                "• **\"Who is at risk?\"** — tourists in danger\n"
                "• **\"Situation report\"** — full forest overview\n"
                "• **\"Any SOS alerts?\"** — emergency status\n"
                "• **\"How many tourists?\"** — active count\n"
                "• **\"Tell me about zones\"** — zone breach info\n"
                "• **\"What should I do?\"** — recommended action\n\n"
                "Ask me anything about the forest!")

    # ── Fallback ────────────────────────────────────────────────────────────
    return (f"🤖 I analysed the current forest data ({d['total']} active tourists, "
            f"{d['total_alerts']} total alerts) but couldn't match your query precisely.\n\n"
            f"Try: *\"situation report\"*, *\"who is at risk?\"*, or *\"any SOS?\"*")


@app.route('/ai_chat', methods=['POST'])
@login_required
def ai_chat():
    data = request.json or {}
    query = data.get('query', '').strip()
    if not query:
        return jsonify({'reply': 'Please ask me a question about the forest.'}), 400

    # Build rich live-data context for Gemini
    d = _ai_situation_data()
    anomalies    = [tid for tid, flag in ml_engine.anomaly_flags.items() if flag]
    traj_warns   = [tid for tid, warn in ml_engine.traj_warnings.items() if warn]
    trend_esc    = [tid for tid, tr in ml_engine.risk_trends.items() if tr == 'ESCALATING']
    hotspots     = ml_engine.hotspots

    crit_names  = ', '.join(t.get('name', tid) for tid, t in d['critical']) or 'None'
    sos_alerts  = d['sos_alerts']
    sos_coords  = '; '.join(f"({a['lat']:.4f},{a['lng']:.4f})" for a in sos_alerts[:3])
    zone_list   = ', '.join(f"{z['name']} ({z['type']})" for z in forest_zones[:6])
    hot_str     = '; '.join(f"{h['label']} ({h['lat']:.4f},{h['lng']:.4f}) {int(h['intensity']*100)}%"
                            for h in hotspots) or 'Not enough data yet'

    context = f"""LIVE FOREST DATA ({datetime.datetime.now().strftime('%H:%M IST')}):
- Active Tourists: {d['total']}
- CRITICAL Risk: {len(d['critical'])} ({crit_names})
- HIGH Risk: {len(d['high'])}, MODERATE: {len(d['moderate'])}, LOW: {len(d['low'])}
- Total Alerts: {d['total_alerts']}
- SOS Alerts: {len(d['sos_alerts'])} {('at ' + sos_coords) if sos_coords else ''}
- Breached Zones: {', '.join(d['breached_zones'][:4]) or 'None'}
- ML Anomaly Detected: {anomalies or 'None'}
- Trajectory Warnings (predicted breach): {traj_warns or 'None'}
- Risk Escalating for: {trend_esc or 'None'}
- K-Means Danger Hotspots: {hot_str}
- ML Available: {ML_AVAILABLE}
FOREST ZONES: {zone_list}

CONVERSATION HISTORY:
{[f"{m['role']}: {m['parts']}" for m in ai_chat_history]}

OFFICER QUESTION: {query}"""

    if GEMINI_AVAILABLE and gemini_client:
        global ai_latest_report
        try:
            resp = gemini_client.models.generate_content(
                model=config.GEMINI_MODEL_NAME,
                contents=context
            )
            reply = resp.text
            # Update history
            ai_chat_history.append({'role': 'user', 'parts': [query]})
            ai_chat_history.append({'role': 'model', 'parts': [reply]})
        except Exception as ge:
            print(f'Gemini error: {ge}')
            reply = _build_ai_response(query)   # fallback
    else:
        reply = _build_ai_response(query)

    return jsonify({'reply': reply, 'timestamp': datetime.datetime.now().strftime('%H:%M'),
                    'engine': 'gemini' if GEMINI_AVAILABLE else 'rule-based'})


# ── AI Periodic Situation Reporter ──────────────────────────────────────────
def ai_periodic_assessment_loop():
    """Background thread that runs Gemini frequently at first, then every 5 mins."""
    global ai_latest_report
    runs = 0
    while True:
        try:
            # Faster initially (30s) for demo, then 5 mins
            wait_time = 30 if runs < 5 else 300
            time.sleep(wait_time)
            runs += 1
            if not GEMINI_AVAILABLE or not gemini_client:
                continue
            
            d = _ai_situation_data()
            if d['total'] == 0:
                ai_latest_report = "🌲 Forest is quiet. No active tourists currently tracked."
                socketio.emit('ai_ticker_update', {'report': ai_latest_report})
                continue

            # Context for periodic assessment
            anomalies = [tid for tid, flag in ml_engine.anomaly_flags.items() if flag]
            hotspots  = ml_engine.hotspots
            context = f"PERIODIC FOREST ASSESSMENT REQUEST:\nData: {d}\nAnomalies: {anomalies}\nHotspots: {hotspots}\nEvaluate the current strategic safety level and provide a 1-sentence command for the officer on duty."
            
            resp = gemini_client.models.generate_content(
                model=config.GEMINI_MODEL_NAME,
                contents=context
            )
            ai_latest_report = resp.text.strip().replace('\n', ' ')
            socketio.emit('ai_ticker_update', {'report': ai_latest_report})
            print(f"DEBUG AI Reporter: {ai_latest_report}")
        except Exception as e:
            print(f"AI Reporter Error: {e}")
            time.sleep(60)

import threading
import time
threading.Thread(target=ai_periodic_assessment_loop, daemon=True).start()


@app.route('/ai_summary', methods=['GET'])
@login_required
def ai_summary():
    d = _ai_situation_data()
    # Enriched with ML insights
    ml_data = {
        'anomalies': [tid for tid, flag in ml_engine.anomaly_flags.items() if flag],
        'traj_warnings': [tid for tid, warn in ml_engine.traj_warnings.items() if warn],
        'escalating': [tid for tid, trend in ml_engine.risk_trends.items() if trend == 'ESCALATING'],
        'hotspots': ml_engine.hotspots
    }
    return jsonify({**d, 'ml': ml_data})


@app.route('/ml_hotspots', methods=['GET'])
@login_required
def ml_hotspots():
    """Returns K-Means clustered danger hotspots."""
    return jsonify({'hotspots': cluster_danger_hotspots()})


# ══════════════════════════════════════════════════════════════════════════
#  WEBSOCKET EVENTS
# ══════════════════════════════════════════════════════════════════════════
@socketio.on('connect')
def handle_connect():
    print("Dashboard connected.")
    for tid, tdata in active_tourists.items():
        socketio.emit('tourist_moved', {
            'id': tid, 'name': tdata.get('name', ''),
            'lat': tdata['lat'], 'lng': tdata['lng'],
            'risk': tdata.get('risk', {})
        })
    emit('stats_update', _build_stats())
    socketio.emit('heatmap_update', list(location_heatmap))


@socketio.on('location_update')
def handle_location_update(data):
    global _alert_counter
    from flask_socketio import join_room
    tourist_id = data.get('id')
    if tourist_id not in active_tourists:
        return

    try:
        join_room(tourist_id)
    except RuntimeError:
        pass
    lat, lng = data.get('lat'), data.get('lng')
    t = active_tourists[tourist_id]
    prev_lat, prev_lng = t.get('last_pos', (lat, lng))
    dist_moved = haversine_distance(prev_lat, prev_lng, lat, lng)

    # Update position
    t['lat'], t['lng'] = lat, lng
    if dist_moved > 2:
        t['last_move_time'] = datetime.datetime.utcnow()
        t['last_pos'] = (lat, lng)

    # Heatmap
    location_heatmap.append([lat, lng, 0.3])
    if len(location_heatmap) > 1000:
        location_heatmap.pop(0)

    # AI Risk Score
    risk = compute_risk_score(tourist_id, lat, lng)
    t['risk'] = risk

    # ── ML ENGINE CALLS ────────────────────────────────────────────────
    # 1. Trajectory Prediction
    traj = predict_trajectory(tourist_id, lat, lng)
    if traj:
        traj_payload = {**traj, 'id': tourist_id, 'name': t.get('name', tourist_id)}
        socketio.emit('trajectory_prediction', traj_payload)
        if traj['in_danger']:
            socketio.emit('ml_insight', {
                'type': 'TRAJECTORY_WARNING',
                'id': tourist_id, 'name': t.get('name', tourist_id),
                'message': f"📈 {t.get('name', tourist_id)} predicted to enter a danger zone in ~45 seconds!",
                'severity': 'HIGH'
            })

    # 2. Anomaly Detection (Isolation Forest)
    anomaly = detect_movement_anomaly(tourist_id, lat, lng)
    if anomaly['is_anomaly']:
        socketio.emit('movement_anomaly', {
            'id': tourist_id, 'name': t.get('name', tourist_id),
            'lat': lat, 'lng': lng, 'score': anomaly['score']
        })
        socketio.emit('ml_insight', {
            'type': 'ANOMALY',
            'id': tourist_id, 'name': t.get('name', tourist_id),
            'message': f"🔴 Anomalous movement: {t.get('name', tourist_id)} (Isolation Forest score: {anomaly['score']})",
            'severity': 'MODERATE'
        })

    # 3. Risk Trend Analysis
    trend_data = compute_risk_trend(tourist_id, risk['score'])
    t['risk_trend'] = trend_data['trend']
    if trend_data['trend'] == 'ESCALATING':
        socketio.emit('risk_escalating', {
            'id': tourist_id, 'name': t.get('name', tourist_id),
            'score': risk['score'], 'slope': trend_data['slope']
        })
        socketio.emit('ml_insight', {
            'type': 'ESCALATION',
            'id': tourist_id, 'name': t.get('name', tourist_id),
            'message': f"📉 Risk ESCALATING for {t.get('name', tourist_id)} (+{trend_data['slope']:.1f} pts/min). Score: {risk['score']}/100",
            'severity': 'HIGH'
        })

    # 4. Safe Exit Route (when risk >= HIGH)
    if risk['score'] >= 40:
        safe_exit = get_safe_exit(lat, lng)
        if safe_exit:
            t['safe_exit'] = safe_exit
            socketio.emit('safe_exit_route', {
                'id': tourist_id, 'name': t.get('name', tourist_id),
                **safe_exit
            })

    # 5. K-Means Hotspot Recalculation (every N alerts)
    if _alert_counter > 0 and _alert_counter % config.ML_HOTSPOT_RECALC_INTERVAL == 0:
        hotspots = cluster_danger_hotspots()
        if hotspots:
            socketio.emit('hotspot_update', hotspots)
    # ── END ML ENGINE ───────────────────────────────────────────────────

    # Store location in MongoDB
    if history_collection is not None:
        try:
            history_collection.insert_one({"tourist_id": tourist_id, "lat": lat, "lng": lng,
                                           "timestamp": datetime.datetime.utcnow()})
        except Exception:
            pass

    # Zone checks
    in_restricted_zone = False
    for zone in forest_zones:
        if zone['type'] == 'Restricted' and is_point_in_polygon(lat, lng, zone['coords']):
            in_restricted_zone = True
            if not t.get('breached'):
                t['breached'] = True
                alert_data = {'id': tourist_id,
                              'name': t.get('name', tourist_id),
                              'lat': lat, 'lng': lng,
                              'zone': zone['name'], 'type': zone['type'], 'risk': risk}
                push_alert(f"ZONE ALERT: {zone['type']}", alert_data)
                
                # AI Advice injection
                ai_advice = "Monitor GPS drift and prepare for extraction."
                if GEMINI_AVAILABLE:
                    # Quick heuristic for speed (real Gemini would be too slow here for every ping)
                    if risk['score'] > 70:
                        ai_advice = "🚨 CRITICAL: Deploy ground team to coordinates immediately. High risk of wildlife encounter."
                    elif risk['score'] > 40:
                        ai_advice = "⚠️ WARNING: Advise tourist to return via Safe Exit route. Increasing risk level."
                
                alert_data['ai_advice'] = ai_advice
                socketio.emit('danger_zone_alert', alert_data)
                socketio.emit('capture_media', alert_data, room=tourist_id)
                location_heatmap.append([lat, lng, 0.9])
                _alert_counter += 1
                # Recalculate hotspots immediately after breach
                if _alert_counter % 30 == 0:
                    hotspots = cluster_danger_hotspots()
                    if hotspots:
                        socketio.emit('hotspot_update', hotspots)
            break
            
    if not in_restricted_zone:
        t['breached'] = False

    socketio.emit('tourist_moved', {
        'id': tourist_id, 'name': t.get('name', ''),
        'lat': lat, 'lng': lng, 'risk': risk,
        'trend': t.get('risk_trend', 'STABLE'),
        'anomaly': ml_engine.anomaly_flags.get(tourist_id, False),
        'traj_warning': ml_engine.traj_warnings.get(tourist_id, False)
    })
    if len(location_heatmap) % 10 == 0:
        points = list(location_heatmap)
        socketio.emit('heatmap_update', points[-500:])


if __name__ == '__main__':
    socketio.run(app, debug=True, host='127.0.0.1', port=5000)
