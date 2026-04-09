# Smart Forest Geo-Fencing & Emergency Monitoring System

## Core Features
1. **Live GPS Tracking**: True hardware geolocation tracking streaming over WebSockets.
2. **Geofencing**: Server-side point-in-polygon calculations cross-referencing live boundaries dynamically loaded from SQLite.
3. **SOS System**: Manual override trigger broadcasting live coordinates directly to the Dashboard.
4. **Immobility Detection**: Automated movement algorithms identifying potential unconsciousness if a tourist stops for >15 seconds.
5. **MongoDB Cloud Integration**: Ready-to-connect architecture for storing massive amounts of history data and timestamped log events securely to MongoDB Atlas.

## Step 10: Scalability & Future Architecture

### 1. Database Migrations
Currently, boundaries are hardcoded dynamically into an SQLite file, and active alerts save asynchronously to an optional PyMongo MongoDB instance. When ready to scale:
- Swap out SQLite for `PostGIS` (PostgreSQL with Geographic extensions) to handle massive scale polygon calculations over the cloud instead of application memory.
- Host the MongoDB cluster dynamically via AWS DocumentDB or Atlas for deep history logs.

### 2. Machine Learning / AI-Based Risk Prediction
We can pipe the MongoDB historical location data into an AI model (like TensorFlow or Scikit-Learn).
- *Pattern Analysis*: Predict exactly where tourists are likely going to breach boundaries by analyzing historic velocities and trajectories.
- *Time-based prediction*: Knowing the times of day tourists easily get lost.

### 3. Drone Surveillance Integration
We can extend the `flask-socketio` connection. When a `RESTRICTED ZONE BREACH` or `SOS_TRIGGERED` event fires:
- The WebSocket server automatically `POST`s the live `lat/lng` directly to a connected DJI Drone API.
- The drone auto-dispatches to the last known coordinate.

### 4. Hardware Integrations (Wearables & Wildlife Conflict)
Instead of relying strictly on mobile phones (which lose battery and connection):
- Provide tourists with LoRaWAN (Long Range Wide Area Network) wearable bracelets or RFID tags. LoRaWAN operates brilliantly in dense forests without cellular data.
- Attach similar collars to apex predators. The Python backend can run real-time "Distance Calculations" between a tourist marker and a predator marker, firing a brand new "WILDLIFE PROXIMITY ALERT" on the dashboard.

### 5. SMS Fallback System
Integrate **Twilio API**. If a WebSockets ping fails but the tourist has cellular signal:
- The server auto-sends an SMS alert to nearest rangers with a Google Maps pin.
