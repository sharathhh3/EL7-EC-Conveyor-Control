import time
import struct
import threading
import pysoem
import el7_config as cfg

class ConveyorDriver:
    def __init__(self, adapter_name):
        self.adapter_name = adapter_name
        self.master = pysoem.Master()
        self.drive = None
        self._running = False
        self._thread = None
        
        # State Variables
        self.actual_position = 0
        self.target_position = 0
        self.status_word = 0
        self.control_word = 0
        self.enabled = False
        self.faulted = False
        
        # Motion Logic
        self.lock = threading.Lock()
        self.mode = 'VELOCITY' 
        self.velocity_counts_per_tick = 0
        self.target_velocity_rpm = 0
        self.final_destination = 0
        self.position_speed_counts = 0 

    def _config_hook(self, slave_pos):
        """
        Minimal Config Hook - Just sets the Mode.
        """
        slave = self.master.slaves[slave_pos]
        try:
            slave.sdo_write(cfg.IDX['modes_of_op'], 0, struct.pack('b', 8))
        except Exception as e:
            print(f"[Driver] Hook Warning: {e}")

    def start(self):
        print(f"[Driver] Opening Adapter {self.adapter_name}...")
        try:
            self.master.open(self.adapter_name)
        except Exception as e:
            print(f"[Driver] Adapter Error: {e}")
            return False
        
        # 1. DISCOVER SLAVES
        if self.master.config_init() > 0:
            self.drive = self.master.slaves[0]
            print(f"[Driver] Found Drive: {self.drive.name}")
            
            # 2. FORCE INIT (RESET)
            print("[Driver] Forcing INIT State...")
            self.master.state = pysoem.INIT_STATE
            self.master.write_state()
            self.master.state_check(pysoem.INIT_STATE, 50000)
            
            # 3. FORCE PREOP
            print("[Driver] Transitioning to PREOP...")
            self.master.state = pysoem.PREOP_STATE
            self.master.write_state()
            if self.master.state_check(pysoem.PREOP_STATE, 50000) != pysoem.PREOP_STATE:
                print("[Driver] Failed to reach PREOP.")
                return False
            
            # 4. CONFIGURATION (Mapping)
            print("[Driver] Calculating Map...")
            self.master.config_func = self._config_hook
            map_size = self.master.config_map()
            print(f"[Driver] Map Size: {map_size} bytes")
            
            # 5. FORCE SAFEOP
            print("[Driver] Transitioning to SAFEOP...")
            self.master.state = pysoem.SAFEOP_STATE
            self.master.write_state()
            
            for i in range(100):
                self.master.state_check(pysoem.SAFEOP_STATE, 10000)
                if self.master.state == pysoem.SAFEOP_STATE: break
                
            if self.master.state != pysoem.SAFEOP_STATE:
                print(f"[Driver] STUCK. State: {self.drive.state} | AL Status: {hex(self.drive.al_status)}")
                self.master.close()
                return False

            # 6. FORCE OP
            print("[Driver] Transitioning to OP...")
            
            # Send one packet of valid data BEFORE requesting OP
            self.drive.output = struct.pack('<HiH', 0, 0, 0) 
            self.master.send_processdata()
            self.master.receive_processdata(2000)
            
            self.master.state = pysoem.OP_STATE
            self.master.write_state()
            
            for i in range(100):
                self.master.send_processdata() 
                self.master.receive_processdata(2000)
                self.master.state_check(pysoem.OP_STATE, 10000)
                if self.master.state == pysoem.OP_STATE: break
            
            if self.master.state != pysoem.OP_STATE:
                print(f"[Driver] Warning: Drive did not reach OP. State: {self.drive.state}")

            # 7. READ INITIAL POSITION (Offset 5 check)
            self._read_initial_position()

            self._running = True
            self._thread = threading.Thread(target=self._process_loop)
            self._thread.start()
            print("[Driver] System Started Successfully.")
            return True
        else:
            print("[Driver] No slaves found.")
            return False

    def _read_initial_position(self):
        try:
            pos_bytes = self.drive.sdo_read(cfg.IDX['actual_pos'], 0)
            self.actual_position = struct.unpack('<i', pos_bytes)[0]
        except:
            print("[Driver] SDO Read Failed. Using PDO Default.")
            self.actual_position = 0
            
        self.target_position = self.actual_position
        self.final_destination = self.actual_position
        print(f"[Driver] Initial Position: {self.actual_position}")

    def stop_system(self):
        self.set_velocity(0)
        time.sleep(0.5)
        self._running = False
        if self._thread: self._thread.join()
        self.master.state = pysoem.INIT_STATE
        self.master.write_state()
        self.master.close()

    def _process_loop(self):
        while self._running:
            t_start = time.perf_counter_ns()
            self.master.send_processdata()
            self.master.receive_processdata(2000)
            
            if self.drive.input:
                try:
                    # Offset 2: Status
                    self.status_word = struct.unpack_from('<H', self.drive.input, 2)[0]
                    # Offset 5: Position (Matches your Scan)
                    self.actual_position = struct.unpack_from('<i', self.drive.input, 5)[0]
                    
                    # Offset 15: Sensor (Optional - re-enable if confident)
                    # digital_inputs = struct.unpack_from('<I', self.drive.input, 15)[0]
                except: 
                    pass
                
                # Fault Check
                if (self.status_word & (1 << cfg.STATUS_FAULT_BIT)):
                    self.faulted = True
                    self.enabled = False
                else:
                    self.faulted = False

            # --- CONTROL LOGIC ---
            target_ctrl = 0
            
            # Handle Faults
            if self.faulted:
                if self.control_word == 0x80: target_ctrl = 0x80 # Hold Reset
                else: target_ctrl = 0 
                
            # State Machine: Switch On Disabled -> Ready to Switch On -> Switched On -> Op Enabled
            elif (self.status_word & 0x004F) == 0x0040: target_ctrl = 0x06 # Shutdown
            elif (self.status_word & 0x006F) == 0x0021: target_ctrl = 0x07 # Switch On
            elif (self.status_word & 0x006F) == 0x0023:
                if self.enabled: target_ctrl = 0x0F # Enable
                else: target_ctrl = 0x07 # Wait
            elif (self.status_word & 0x006F) == 0x0027:
                if self.enabled: target_ctrl = 0x0F
                else: target_ctrl = 0x07

            # Motion Logic
            if target_ctrl == 0x0F:
                 with self.lock:
                    if self.mode == 'VELOCITY':
                        self.target_position += self.velocity_counts_per_tick
                        self.final_destination = self.target_position 
                    elif self.mode == 'POSITION':
                        diff = self.final_destination - self.target_position
                        step = abs(self.position_speed_counts)
                        if abs(diff) <= step: self.target_position = self.final_destination 
                        else:
                            if diff > 0: self.target_position += step
                            else:        self.target_position -= step

            self.control_word = target_ctrl
            
            # Write Outputs
            self.drive.output = struct.pack('<HiH', self.control_word, int(self.target_position), 0)
            
            elapsed = time.perf_counter_ns() - t_start
            sleep_ns = cfg.CYCLE_TIME_NS - elapsed
            if sleep_ns > 0: time.sleep(sleep_ns / 1e9)

    # --- PUBLIC API (THIS IS THE PART THAT WAS MISSING) ---
    
    def enable_motor(self): 
        self.enabled = True
        print("[Driver] Motor Enabled.")

    def disable_motor(self): 
        self.enabled = False
        self.set_velocity(0)
        print("[Driver] Motor Disabled.")

    def reset_fault(self):
        self.control_word = 0x80 # Trigger Reset
        time.sleep(0.1)
        self.control_word = 0
        self.faulted = False
        print("[Driver] Reset Signal Sent.")

    def set_velocity(self, rpm):
        with self.lock:
            self.mode = 'VELOCITY'
            rpm = max(min(rpm, cfg.MAX_SPEED_RPM), -cfg.MAX_SPEED_RPM)
            self.target_velocity_rpm = rpm
            self.velocity_counts_per_tick = (rpm / 60.0 * cfg.COUNTS_PER_REV) / 100.0

    def move_to_position(self, target_pos, speed_rpm=60):
        with self.lock:
            self.mode = 'POSITION'
            self.final_destination = target_pos
            self.position_speed_counts = (speed_rpm / 60.0 * cfg.COUNTS_PER_REV) / 100.0

    def get_position(self):
        return self.actual_position
        
    def get_telemetry(self):
        return { 
            "rpm": self.target_velocity_rpm, 
            "pos": self.actual_position, 
            "dest": self.final_destination, 
            "status": hex(self.status_word), 
            "fault": self.faulted, 
            "enabled": self.enabled, 
            "mode": self.mode 
        }