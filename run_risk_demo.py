from ml_engine import MLEngine

def main():
    print("Initializing Smart Forest AI Model...")
    engine = MLEngine()

    print("\n--- Running AI Risk Scenarios ---")
    
    # Scenario A: Resting in a Safe Zone during the Day
    score_a = engine.calculate_ai_risk(zone_level=0, is_night=False, inactivity_seconds=300, hazard_distance_m=500)
    print(f"Scenario A (Resting at camp in Safe Zone): {score_a}/100") 

    # Scenario B: Stalling in a Buffer/Danger Zone at Night
    score_b = engine.calculate_ai_risk(zone_level=1, is_night=True, inactivity_seconds=120, hazard_distance_m=60)
    print(f"Scenario B (Nighttime buffer zone delay): {score_b}/100")

    # Scenario C: Injury simulation in a Restricted Zone
    score_c = engine.calculate_ai_risk(zone_level=2, is_night=False, inactivity_seconds=180, hazard_distance_m=5)
    print(f"Scenario C (Emergency in Restricted Zone near hazard): {score_c}/100")

if __name__ == '__main__':
    main()
