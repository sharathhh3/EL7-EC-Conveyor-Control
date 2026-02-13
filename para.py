import sys
import struct
import pysoem

# ADAPTER CONFIG
ADAPTER_NAME = r'\Device\NPF_{B6E20B0F-CE3B-47B0-953D-666DBB66BA83}' # Use your actual adapter ID

def force_configure_drive():
    print("Opening adapter...")
    master = pysoem.Master()
    master.open(ADAPTER_NAME)
    
    if master.config_init() > 0:
        slave = master.slaves[0]
        print(f"Found Drive: {slave.name}")
        
        # --- THE FIX ---
        # Parameter Pr4.00 corresponds to Index 0x2400 Subindex 0
        # We write '0' (Invalid) as a 16-bit integer ('<h')
        
        print("Forcing Pr4.00 (DI1) to 0 (Invalid/General Purpose)...")
        try:
            # 0x2400 = Index for Pr4.xx parameters
            # 0 = Subindex
            # struct.pack('<h', 0) = Pack 0 as 2-byte integer
            slave.sdo_write(0x2400, 0, struct.pack('<h', 0))
            print("SUCCESS! Pr4.00 set to 0.")
            
            # Verify it
            read_back = slave.sdo_read(0x2400, 0)
            val = struct.unpack('<h', read_back)[0]
            print(f"Verification Read: Pr4.00 is now {val}")
            
            # SAVE TO EEPROM (Optional, so it remembers after power cycle)
            # Writing '0x65766173' ('save') to 0x1010 sub 1 saves parameters
            print("Saving to EEPROM...")
            slave.sdo_write(0x1010, 1, struct.pack('<I', 0x65766173))
            print("Saved.")
            
        except Exception as e:
            print(f"Error writing parameter: {e}")
            
    else:
        print("No drive found.")
    
    master.close()

if __name__ == "__main__":
    force_configure_drive()