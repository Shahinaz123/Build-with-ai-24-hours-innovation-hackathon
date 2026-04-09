import os
import secrets

# ── Flask Configuration ────────────────────────────────────────────────────
SECRET_KEY = os.getenv('SECRET_KEY', secrets.token_hex(32))
UPLOAD_FOLDER = 'static/uploads'

# ── Media Assets ──────────────────────────────────────────────────────────
DEFAULT_VIDEO = "https://www.w3schools.com/html/mov_bbb.mp4"
DEFAULT_IMAGE = "https://images.unsplash.com/photo-1542273917363-3b1817f69a2d?w=640"

# ── AI Configuration ───────────────────────────────────────────────────────
GEMINI_MODEL_NAME = 'gemini-1.5-flash'
GEMINI_SYSTEM_INSTRUCTION = (
    "You are the Smart Forest AI Emergency Controller for a wildlife forest "
    "geo-fencing system in Madhya Pradesh, India. You monitor tourist safety "
    "using real-time GPS, ML anomaly detection, and risk scoring. "
    "Answer officers concisely (under 150 words). Use emojis for clarity. "
    "Always prioritise safety. Never make up data — only use the context given."
)

# ── Demo Data ──────────────────────────────────────────────────────────────
DEMO_NAMES = ["Rahul Verma", "Priya Singh", "Amit Kumar", "Sneha Patel", "Vikram Rao"]

# ── ML Settings ────────────────────────────────────────────────────────────
ML_HOTSPOT_RECALC_INTERVAL = 30  # Recalculate hotspots every N alerts
MAX_ALERT_HISTORY = 200
MAX_HEATMAP_POINTS = 1000
MAX_AI_CHAT_HISTORY = 10
