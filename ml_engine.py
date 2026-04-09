import numpy as np
from sklearn.cluster import KMeans
from sklearn.ensemble import IsolationForest
from collections import deque

class MLEngine:
    def __init__(self):
        self.position_history = {}
        self.anomaly_flags = {}
        self.traj_warnings = {}
        self.risk_trends = {}
        self.hotspot_centers = []
        self.update_counters = {}

    def get_history(self, tourist_id):
        if tourist_id not in self.position_history:
            self.position_history[tourist_id] = deque(maxlen=20)
        return self.position_history[tourist_id]

    def predict_trajectory(self, tourist_id, lat, lng, zones):
        """Predict movement and check if it leads to danger zones."""
        history = self.get_history(tourist_id)
        history.append((lat, lng))
        
        if len(history) < 5:
            return None

        # Efficiency: Only predict every 5 pings for this tourist
        self.update_counters[tourist_id] = self.update_counters.get(tourist_id, 0) + 1
        if self.update_counters[tourist_id] % 5 != 0:
            return None

        try:
            x = np.arange(len(history))
            y_lat = [h[0] for h in history]
            y_lng = [h[1] for h in history]
            
            p_lat = np.polyfit(x, y_lat, 1)
            p_lng = np.polyfit(x, y_lng, 1)
            
            # Predict +60 seconds (simulated by +5 indices)
            next_lat = np.polyval(p_lat, len(history) + 5)
            next_lng = np.polyval(p_lng, len(history) + 5)
            
            from geo_utils import is_point_in_polygon
            in_danger = any(is_point_in_polygon(next_lat, next_lng, z['coords']) 
                           for z in zones if z['type'] in ('Danger', 'Restricted'))
            
            self.traj_warnings[tourist_id] = in_danger
            return {
                'prediction': [[float(next_lat), float(next_lng)]],
                'origin': [lat, lng],
                'in_danger': in_danger
            }
        except Exception:
            return None

    def detect_anomaly(self, tourist_id, lat, lng):
        """Use Isolation Forest to find unusual movement patterns."""
        history = self.get_history(tourist_id)
        if len(history) < 10:
            return {'is_anomaly': False, 'score': 0}

        # Efficiency: Only check anomalies every 10 pings
        if self.update_counters.get(tourist_id, 0) % 10 != 0:
            return {'is_anomaly': self.anomaly_flags.get(tourist_id, False), 'score': 0}

        try:
            X = np.array(history)
            clf = IsolationForest(contamination=0.1, random_state=42)
            preds = clf.fit_predict(X)
            score = float(clf.decision_function(X[-1:])[0])
            is_anom = bool(preds[-1] == -1)
            self.anomaly_flags[tourist_id] = is_anom
            return {'is_anomaly': is_anom, 'score': score}
        except Exception:
            return {'is_anomaly': False, 'score': 0}

    def compute_risk_trend(self, tourist_id, current_score):
        """Analyze if risk is escalating or stabilizing."""
        trend_history = self.risk_trends.setdefault(f"{tourist_id}_scores", deque(maxlen=10))
        trend_history.append(current_score)
        
        if len(trend_history) < 5:
            return {'trend': 'STABLE', 'slope': 0}
            
        slope = (trend_history[-1] - trend_history[0]) / len(trend_history)
        trend = 'ESCALATING' if slope > 2 else 'DECREASING' if slope < -2 else 'STABLE'
        self.risk_trends[tourist_id] = trend
        return {'trend': trend, 'slope': float(slope)}

    def cluster_hotspots(self, alert_log):
        """K-Means clustering on alert history."""
        coords = [[a['lat'], a['lng']] for a in alert_log if 'lat' in a and 'lng' in a]
        if len(coords) < 9:
            return self.hotspot_centers

        try:
            X = np.array(coords)
            k = min(3, len(coords))
            km = KMeans(n_clusters=k, random_state=42, n_init=10)
            km.fit(X)
            centers = km.cluster_centers_
            intensity = [np.sum(km.labels_ == i) / len(coords) for i in range(k)]
            
            named = ['Alpha Hotspot', 'Beta Hotspot', 'Gamma Hotspot']
            self.hotspot_centers = [
                {'lat': float(centers[i][0]), 'lng': float(centers[i][1]),
                 'intensity': round(intensity[i], 2),
                 'count': int(intensity[i] * len(coords)),
                 'label': named[i] if i < len(named) else f'Hotspot {i+1}'}
                for i in range(k)
            ]
        except Exception:
            pass
        return self.hotspot_centers

    def calculate_ai_risk(self, zone_level: int, is_night: bool, inactivity_seconds: float, hazard_distance_m: float) -> float:
        """
        Calculates a real-time Risk Score (0-100) based on contextual forest inputs using fuzzy logic.
        """
        risk_score = 0.0
        
        # 1. Base Zone Risk
        zone_base_risks = {0: 5.0, 1: 20.0, 2: 45.0}     
        risk_score += zone_base_risks.get(zone_level, 50.0)
        
        # 2. Time-of-Day modifier
        if is_night:
            risk_score += 15.0
            if zone_level == 2:
                risk_score += 10.0
                
        # 3. Fuzzy Hazard Proximity Rating
        if hazard_distance_m < 15.0:
            hazard_risk = 25.0
        elif hazard_distance_m < 100.0:
            hazard_risk = 25.0 * (1 - (hazard_distance_m - 15) / 85)
        else:
            hazard_risk = 0.0
            
        risk_score += hazard_risk
        
        # 4. Context-Aware Inactivity Penalties
        grace_period = 60.0
        if inactivity_seconds > grace_period:
            excess_inactivity = inactivity_seconds - grace_period
            if zone_level == 0:
                multiplier = 0.02
                max_inactivity_cap = 10.0
            elif zone_level == 1:
                multiplier = 0.10
                max_inactivity_cap = 25.0
            else:
                multiplier = 0.40
                max_inactivity_cap = 40.0
                
            inactivity_penalty = min(excess_inactivity * multiplier, max_inactivity_cap)
            risk_score += inactivity_penalty

        return max(0.0, min(100.0, round(risk_score, 2)))

