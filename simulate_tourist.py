import requests
import time
import uuid

BASE_URL = "http://127.0.0.1:5000"

def simulate():
    print("--- Simulating Tourist Registration ---")
    reg_data = {
        "name": "John Doe",
        "phone": "9876543210",
        "lat": 22.3380,
        "lng": 80.6100
    }
    response = requests.post(f"{BASE_URL}/register", json=reg_data)
    if response.status_code == 200:
        tourist_id = response.json().get('tourist_id')
        print(f"Registered with ID: {tourist_id}")
    else:
        print("Registration failed")
        return

    time.sleep(2)

    print("\n--- Simulating Location Updates ---")
    # Simulate movement
    for i in range(3):
        lat = 22.3380 + (i * 0.001)
        lng = 80.6100 + (i * 0.001)
        print(f"Update {i+1}: Lat {lat}, Lng {lng}")
        # Note: location_update is usually via SocketIO, but we can't easily do that here without extra libs
        # However, the boundary_alert endpoint is available for media triggers.
        time.sleep(1)

    print("\n--- Simulating SOS Alert ---")
    sos_data = {
        "id": tourist_id,
        "lat": 22.3410,
        "lng": 80.6130
    }
    # Mocking files
    files = {
        'video': ('test.webm', b'fake-video-content', 'video/webm'),
        'image': ('test.jpg', b'fake-image-content', 'image/jpeg')
    }
    response = requests.post(f"{BASE_URL}/sos", data=sos_data, files=files)
    if response.status_code == 200:
        print("SOS alert sent successfully")
        print(response.json())
    else:
        print("SOS alert failed")

if __name__ == "__main__":
    simulate()
