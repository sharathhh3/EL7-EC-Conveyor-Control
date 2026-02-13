import sys
import struct
import time
import ctypes
import pysoem

# ==============================================================================
# CONFIGURATION CONSTANTS
# ==============================================================================
# Cycle time in nanoseconds (10ms = 10,000,000ns)
# Refer to Manual Section 5.4.8: Default range 250us - 10ms.
CYCLE_TIME_NS = 10_000_000 

# Object Dictionary Indexes (Refer to Manual Section 7.4.4 & XML)
MODES_OF_OPERATION = 0x6060
ACTUAL_POSITION    = 0x6064
SYNC_MANAGER_2     = 0x1C12  # Output (RxPDO) Sync Manager
SYNC_MANAGER_3     = 0x1C13  # Input (TxPDO) Sync Manager

# PDO Mapping Indexes (Refer to Manual Table 7.3)
RXPDO_INDEX        = 0x1600  # Default Fixed RxPDO
TXPDO_INDEX        = 0x1A00  # Default Fixed TxPDO

# CiA402 Control Word Commands (Manual Section 5.4.7)
CMD_SHUTDOWN       = 0x06    # Transition to Ready to Switch On
CMD_SWITCH_ON      = 0x07    # Transition to Switched On
CMD_ENABLE_OP      = 0x0F    # Transition to Operation Enabled
CMD_FAULT_RESET    = 0x80    # Reset Faults

# ==============================================================================
# HELPER FUNCTIONS
# ==============================================================================

def find_network_adapters():
    """Lists available network adapters to help user select the correct GUID."""
    print("\nLooking for network adapters...")
    adapters = pysoem.find_adapters()
    if not adapters:
        print("No adapters found. Ensure Npcap is installed with WinPcap compatibility.")
        sys.exit(1)
    
    for i, adapter in enumerate(adapters):
        print(f"[{i}] {adapter.desc}")
        print(f"    GUID: {adapter.name}")
    
    return adapters

def drive_setup_callback(slave_pos):
    """
    Configuration Hook: Executed during the transition from PREOP to SAFEOP.
    Configures PDO Mappings and Distributed Clocks.
    """
    slave = master.slaves[slave_pos]
    
    print(f"Configuring Slave {slave_pos + 1} ({slave.name})...")

    try:
        # ------------------------------------------------------------------
        # 1. PDO Mapping Configuration (Manual Section 7.4.4)
        # ------------------------------------------------------------------
        # It is strictly recommended to clear the Sync Manager (set count to 0) 
        # before changing mappings.
        
        # --- Map RxPDO (Output to Drive) to SM2 ---
        slave.sdo_write(SYNC_MANAGER_2, 0, struct.pack('B', 0))      # Clear SM2
        slave.sdo_write(SYNC_MANAGER_2, 1, struct.pack('<H', RXPDO_INDEX)) # Map 0x1600
        slave.sdo_write(SYNC_MANAGER_2, 0, struct.pack('B', 1))      # Enable 1 entry

        # --- Map TxPDO (Input from Drive) to SM3 ---
        slave.sdo_write(SYNC_MANAGER_3, 0, struct.pack('B', 0))      # Clear SM3
        slave.sdo_write(SYNC_MANAGER_3, 1, struct.pack('<H', TXPDO_INDEX)) # Map 0x1A00
        slave.sdo_write(SYNC_MANAGER_3, 0, struct.pack('B', 1))      # Enable 1 entry

        # ------------------------------------------------------------------
        # 2. Set Operation Mode (Manual Section 5.3.2)
        # ------------------------------------------------------------------
        # 8 = Cyclic Synchronous Position (CSP)
        slave.sdo_write(MODES_OF_OPERATION, 0, struct.pack('b', 8))
        
        # ------------------------------------------------------------------
        # 3. Distributed Clocks (DC) Configuration (Manual Section 7.2.2)
        # ------------------------------------------------------------------
        # AssignActivate: 0x0300 (DC Sync0) -> Typical for servo drives
        # Cycle Time: 10ms
        slave.config_dc(0x0300, CYCLE_TIME_NS, 0)
        
        print("Configuration successful: PDOs mapped, CSP mode set, DC configured.")

    except pysoem.SdoError as e:
        print(f"Configuration failed: {e}")
        sys.exit(1)

# ==============================================================================
# MAIN EXECUTION
# ==============================================================================

if __name__ == '__main__':
    # 1. Network Selection
    adapters = find_network_adapters()
    adapter_idx = int(input("\nEnter the index number of the adapter connected to the drive: "))
    adapter_name = adapters[adapter_idx].name

    master = pysoem.Master()
    
    print(f"\nOpening adapter: {adapter_name}")
    master.open(adapter_name)

    # 2. Enumerate Slaves
    if master.config_init() > 0:
        print(f"Found {len(master.slaves)} slave(s).")
        drive = master.slaves[0] # Assuming single drive
        print(f"Drive Info: {drive.man}, ID: {hex(drive.id)}")
    else:
        print("No slaves found.")
        sys.exit(1)

    # 3. Apply Configuration (PDOs, DC, Mode)
    # Register the callback function to run before State SafeOp
    master.config_func = drive_setup_callback
    
    # Calculate PDO size and map logical to physical memory
    master.config_map()

    # 4. Check DC Alignment
    if master.state_check(pysoem.SAFEOP_STATE, 50000) != pysoem.SAFEOP_STATE:
        print("Failed to reach SAFEOP state.")
        master.read_state()
        print(f"Current State: {master.slaves[0].state}")
        sys.exit(1)

    master.config_dc()

    # 5. Safety Logic: Anti-Jump Initialization
    # We must read the ACTUAL position before enabling the servo. 
    # If we send 0 as Target Position when the motor is at 10000, it will jump violently.
    # We use SDO read here because PDOs might not be valid yet in SafeOp.
    try:
        actual_pos_bytes = drive.sdo_read(ACTUAL_POSITION, 0)
        # Unpack as signed 32-bit integer ('<i')
        initial_position = struct.unpack('<i', actual_pos_bytes)[0]
        print(f"SAFETY INIT: Current Motor Position is {initial_position}. Setting as initial target.")
        target_position = initial_position
    except Exception as e:
        print(f"CRITICAL ERROR: Could not read actual position. Aborting. {e}")
        sys.exit(1)

    # 6. Transition to Operational State
    print("Requesting OP State...")
    master.state = pysoem.OP_STATE
    master.write_state()
    
    # Wait for OP state
    tries = 0
    while tries < 40:
        master.state_check(pysoem.OP_STATE, 50000)
        if master.state == pysoem.OP_STATE:
            print("Drive is in OP State. Control Loop Started.")
            break
        tries += 1
        
    if master.state != pysoem.OP_STATE:
        print("Failed to reach OP state.")
        # Check AL Status Code for errors (e.g., Sync Error)
        print(f"AL Status Code: {hex(drive.al_status)}") 
        sys.exit(1)

    # ==============================================================================
    # REAL-TIME CONTROL LOOP
    # ==============================================================================
    try:
        current_angle = 0.0
        
        while True:
            t_start = time.perf_counter_ns()
            
            # --- A. Receive Process Data (TxPDO from Drive) ---
            master.receive_processdata(2000)
            
            # TxPDO Layout 0x1A00 (Based on Manual Table 7.3 & XML):
            # Byte 0-1:   Error Code (0x603F)
            # Byte 2-3:   Status Word (0x6041) <-- Important
            # Byte 4:     Modes of Op Display (0x6061)
            # Byte 5-8:   Following Error (0x60F4)
            # Byte 9-10:  Actual Torque (0x6077)
            # Byte 11-14: Actual Position (0x6064) <-- Important
            # ... and so on.
            
            # Unpack the Input Buffer
            # Format '<' (Little Endian), 'H' (UShort), 'B' (UChar), 'i' (Int), 'h' (Short)
            # Total structure for 0x1A00: Error(H), Status(H), Mode(B), FollowErr(i), Torque(h), ActPos(i) ...
            # Note: struct packing assumes tight packing for EtherCAT usually. 
            
            if drive.input:
                # Decoding offset 2 for Status (UINT16) and offset 11 for Position (INT32)
                status_word = struct.unpack_from('<H', drive.input, 2)[0]
                actual_position = struct.unpack_from('<i', drive.input, 11)[0]
            else:
                status_word = 0
                actual_position = 0

            # --- B. State Machine Logic (CiA402) ---
            # Parse Status Word to determine next Control Word
            control_word = 0
            
            # Bit 3: Fault
            if (status_word & 0x0008): 
                print(f"FAULT DETECTED! Status: {bin(status_word)}")
                control_word = CMD_FAULT_RESET 
            # Not Ready to Switch On (x0xx 0000) -> Shutdown
            elif (status_word & 0x004F) == 0x0000:
                control_word = CMD_SHUTDOWN
            # Switch On Disabled (x1xx 0000) -> Shutdown
            elif (status_word & 0x004F) == 0x0040:
                control_word = CMD_SHUTDOWN
            # Ready to Switch On (x01x 0001) -> Switch On
            elif (status_word & 0x006F) == 0x0021:
                control_word = CMD_SWITCH_ON
            # Switched On (x01x 0011) -> Enable Operation
            elif (status_word & 0x006F) == 0x0023:
                control_word = CMD_ENABLE_OP
            # Operation Enabled (x01x 0111) -> Run Logic
            elif (status_word & 0x006F) == 0x0027:
                control_word = CMD_ENABLE_OP # Keep enabled
                
                # --- C. Generate Motion (Simple Sine Wave Jiggle) ---
                # Only move if enabled to prevent wind-up or jump on enable
                import math
                current_angle += 0.05
                # Jiggle +/- 10000 counts from the INITIAL position
                target_position = initial_position + int(10000 * math.sin(current_angle))

            # --- D. Send Process Data (RxPDO to Drive) ---
            # RxPDO Layout 0x1600 (Based on Manual Table 7.3):
            # Byte 0-1: Control Word (0x6040) - UINT16 ('H')
            # Byte 2-5: Target Position (0x607A) - INT32 ('i')
            # Byte 6-7: Probe Function (0x60B8) - UINT16 ('H')
            
            # Pack data: Little Endian, UShort, Int, UShort
            drive.output = struct.pack('<HiH', control_word, target_position, 0)
            master.send_processdata()

            # --- E. Console Feedback ---
            if (status_word & 0x006F) == 0x0027:
                # Print every ~500ms
                if int(current_angle * 100) % 50 == 0:
                    print(f"OP ENABLED | Target: {target_position} | Actual: {actual_position} | Err: {target_position - actual_position}")
            else:
                print(f"State Machine Init: Status {bin(status_word)} -> Sending Control {hex(control_word)}")

            # --- F. Cycle Timing ---
            # Busy wait to maintain accurate 10ms cycle
            t_end = time.perf_counter_ns()
            elapsed = t_end - t_start
            sleep_ns = CYCLE_TIME_NS - elapsed
            
            if sleep_ns > 0:
                # Convert to seconds for sleep (less precise) or spin wait
                time.sleep(sleep_ns / 1e9) 

    except KeyboardInterrupt:
        print("\nStopping...")
        # Send Shutdown command before exiting
        drive.output = struct.pack('<HiH', CMD_SHUTDOWN, initial_position, 0)
        master.send_processdata()
        master.close()