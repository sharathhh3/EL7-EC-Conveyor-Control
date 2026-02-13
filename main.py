import sys
import time
import pysoem
from el7_driver import ConveyorDriver

def get_adapter_guid():
    adapters = pysoem.find_adapters()
    if len(adapters) == 1: return adapters[0].name
    for i, a in enumerate(adapters): print(f"{i}: {a.desc}")
    return adapters[int(input("Adapter Index: "))].name

def run_teach_mode(conveyor):
    print("\n--- TEACH MODE ---")
    print("Controls: [W] Fwd | [S] Back | [Space] Stop | [E] SAVE Position")
    
    current_rpm = 0
    JOG_SPEED = 100 
    
    conveyor.enable_motor()
    
    saved_pos = None
    
    try:
        while True:
            pos = conveyor.get_position()
            print(f"\rCurrent Pos: {pos} | RPM: {current_rpm}    ", end="")
            
            cmd = input("\nCMD >> ").strip().lower()
            
            if cmd == 'w':
                current_rpm = JOG_SPEED
                conveyor.set_velocity(current_rpm)
            elif cmd == 's':
                current_rpm = -JOG_SPEED
                conveyor.set_velocity(current_rpm)
            elif cmd == ' ' or cmd == '':
                current_rpm = 0
                conveyor.set_velocity(0)
            elif cmd == 'e':
                conveyor.set_velocity(0)
                saved_pos = conveyor.get_position()
                print(f"\n\n[SUCCESS] Saved Target Position: {saved_pos}")
                break
            elif cmd == 'q':
                conveyor.set_velocity(0)
                print("\nCancelled.")
                break
    except KeyboardInterrupt:
        conveyor.set_velocity(0)
        
    return saved_pos

def main():
    print("Initializing System...")
    adapter = get_adapter_guid()
    conveyor = ConveyorDriver(adapter)
    
    if not conveyor.start(): sys.exit(1)
    
    home_pos = 0
    target_pos = None
    
    time.sleep(1)
    home_pos = conveyor.get_position()

    try:
        while True:
            telem = conveyor.get_telemetry()
            status = "FAULT" if telem['fault'] else ("ENABLED" if telem['enabled'] else "DISABLED")
            
            print("\n" + "="*45)
            print(f" CONVEYOR CONTROL | Status: {status}")
            print(f" Pos: {telem['pos']} | Mode: {telem['mode']}")
            if target_pos is not None: print(f" [TARGET SAVED]: {target_pos}")
            print("="*45)
            
            print(" [1] Enable System")
            print(" [2] Disable System")
            print(" --- MANUAL CONTROL ---")
            print(" [3] Move FORWARD (Continuous)")
            print(" [4] Move BACKWARD (Continuous)")
            print(" [5] STOP")
            print(" --- AUTOMATION ---")
            print(" [6] TEACH New Target (Manual Jog)")
            print(" [7] GO TO Target (Playback)")
            print(" [8] GO TO Home (0)")
            print(" [9] CYCLE LOOP (Home <-> Target)")
            print(" ------------------")
            print(" [0] Reset Fault / Exit")
            
            choice = input("Select >> ")
            
            if choice == '1': conveyor.enable_motor()
            elif choice == '2': conveyor.disable_motor()
            
            elif choice == '3':
                spd = int(input("Enter Speed (RPM): ") or 100)
                print(f"Moving Forward at {spd} RPM...")
                conveyor.set_velocity(spd)
            elif choice == '4':
                spd = int(input("Enter Speed (RPM): ") or 100)
                print(f"Moving Backward at {spd} RPM...")
                conveyor.set_velocity(-spd)
            elif choice == '5':
                print("Stopping...")
                conveyor.set_velocity(0)
                
            elif choice == '6':
                new_pos = run_teach_mode(conveyor)
                if new_pos is not None: target_pos = new_pos
            
            elif choice == '7':
                if target_pos is None: print("ERROR: No Target Set.")
                else:
                    spd = int(input("Enter Playback Speed (RPM): ") or 200)
                    print(f"Moving to Target at {spd} RPM...")
                    conveyor.move_to_position(target_pos, speed_rpm=spd)
            
            elif choice == '8':
                spd = int(input("Enter Return Speed (RPM): ") or 200)
                print(f"Moving to Home at {spd} RPM...")
                conveyor.move_to_position(home_pos, speed_rpm=spd)
                
            elif choice == '9':
                if target_pos is None: print("ERROR: No Target Set.")
                else:
                    # --- NEW: ASK FOR RPM ---
                    cycle_rpm = int(input("Enter Cycle Speed (RPM): ") or 300)
                    print(f"Cycling Loop at {cycle_rpm} RPM (Ctrl+C to Stop)...")
                    
                    try:
                        while True:
                            # Go Target
                            print(f"-> Going to Target ({cycle_rpm} RPM)...")
                            conveyor.move_to_position(target_pos, speed_rpm=cycle_rpm)
                            while abs(conveyor.get_position() - target_pos) > 500: time.sleep(0.1)
                            time.sleep(0.5)
                            
                            # Go Home
                            print(f"<- Going Home ({cycle_rpm} RPM)...")
                            conveyor.move_to_position(home_pos, speed_rpm=cycle_rpm)
                            while abs(conveyor.get_position() - home_pos) > 500: time.sleep(0.1)
                            time.sleep(0.5)
                            
                    except KeyboardInterrupt:
                        conveyor.set_velocity(0)
            
            elif choice == '0':
                sub = input("[R]eset Fault or [E]xit? ").lower()
                if sub == 'r': conveyor.reset_fault()
                elif sub == 'e': break
            
            time.sleep(0.5)

    except KeyboardInterrupt:
        pass
    finally:
        conveyor.stop_system()

if __name__ == "__main__":
    main()