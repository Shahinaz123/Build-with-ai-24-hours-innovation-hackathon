import requests
import time
import uuid

BASE_URL = "http://127.0.0.1:5000"

def test_multi():
    print("--- Registering Multiple Tourists ---")
    t1_data = {"name": "Alice Smith", "phone": "1112223333", "lat": 22.3380, "lng": 80.6100}
    t2_data = {"name": "Bob Jones", "phone": "4445556666", "lat": 22.3390, "lng": 80.6110}

    r1 = requests.post(f"{BASE_URL}/register", json=t1_data)
    id1 = r1.json().get('tourist_id')
    print(f"Registered Alice: {id1}")

    time.sleep(1)

    r2 = requests.post(f"{BASE_URL}/register", json=t2_data)
    id2 = r2.json().get('tourist_id')
    print(f"Registered Bob: {id2}")

    print("\n--- Waiting 3 seconds before Alice exits ---")
    time.sleep(3)

    print(f"\n--- Alice (ID: {id1}) Exiting ---")
    requests.post(f"{BASE_URL}/exit", json={"id": id1})

    print("\n--- Waiting 2 seconds before Bob exits ---")
    time.sleep(2)

    print(f"\n--- Bob (ID: {id2}) Exiting ---")
    requests.post(f"{BASE_URL}/exit", json={"id": id2})

    print("\n--- Fetching Logs ---")
    logs = requests.get(f"{BASE_URL}/logs").json()
    for log in logs:
        print(f"ID: {log['id']}, Name: {log['name']}, Entry: {log['entry']}, Exit: {log['exit']}")

if __name__ == "__main__":
    test_multi()
