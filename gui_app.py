import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import pysoem
import threading
import sys
import io
import time
from el7_driver import ConveyorDriver

# --- REDIRECT PRINTS TO GUI LOG ---
class TextRedirector(io.StringIO):
    def __init__(self, widget):
        self.widget = widget
    def write(self, str_val):
        self.widget.config(state="normal")
        self.widget.insert("end", str_val)
        self.widget.see("end")
        self.widget.config(state="disabled")
    def flush(self): pass

class ConveyorApp:
    def __init__(self, root):
        self.root = root
        self.root.title("EL7-EC Conveyor Control System v2.0")
        self.root.geometry("950x700") 
        
        self.driver = None
        self.target_pos = None
        self.home_offset = 0  # Used to "Zero Out" the display
        self.is_cycling = False
        
        # --- PANED LAYOUT ---
        main_pane = ttk.PanedWindow(root, orient="horizontal")
        main_pane.pack(fill="both", expand=True)
        
        left_frame = ttk.Frame(main_pane)
        main_pane.add(left_frame, weight=3)
        
        right_frame = ttk.LabelFrame(main_pane, text="System Log & Diagnostics")
        main_pane.add(right_frame, weight=2)
        
        self.log_text = scrolledtext.ScrolledText(right_frame, state="disabled", font=("Consolas", 9))
        self.log_text.pack(fill="both", expand=True, padx=5, pady=5)
        
        sys.stdout = TextRedirector(self.log_text)
        sys.stderr = TextRedirector(self.log_text)

        # --- 1. CONNECTION ---
        conn_frame = ttk.LabelFrame(left_frame, text="1. Network Connection", padding=10)
        conn_frame.pack(fill="x", padx=10, pady=5)
        
        try:
            self.adapters = pysoem.find_adapters()
            self.adapter_names = [a.name for a in self.adapters]
            self.adapter_descs = [f"{i}: {a.desc}" for i, a in enumerate(self.adapters)]
        except:
            self.adapter_descs = ["No adapters found"]
            self.adapter_names = []

        self.adapter_combo = ttk.Combobox(conn_frame, values=self.adapter_descs, width=55, state="readonly")
        if self.adapter_descs: self.adapter_combo.current(0)
        self.adapter_combo.pack(side="left", padx=5)
        
        self.btn_connect = ttk.Button(conn_frame, text="INITIALIZE SYSTEM", command=self.start_connection)
        self.btn_connect.pack(side="left", padx=10)

        # --- 2. TELEMETRY ---
        status_frame = ttk.LabelFrame(left_frame, text="2. Live Telemetry", padding=10)
        status_frame.pack(fill="x", padx=10, pady=5)
        
        # Status
        ttk.Label(status_frame, text="Drive Status:").grid(row=0, column=0, sticky="e")
        self.lbl_status = ttk.Label(status_frame, text="OFFLINE", font=("Arial", 11, "bold"), foreground="gray")
        self.lbl_status.grid(row=0, column=1, sticky="w", padx=10)

        # Position (Displaying Logical Position)
        ttk.Label(status_frame, text="Relative Pos:").grid(row=1, column=0, sticky="e")
        self.lbl_pos = ttk.Label(status_frame, text="0", font=("Consolas", 16, "bold"), foreground="black")
        self.lbl_pos.grid(row=1, column=1, sticky="w", padx=10)
        
        self.btn_zero = ttk.Button(status_frame, text="SET AS ZERO", command=self.zero_position, state="disabled")
        self.btn_zero.grid(row=1, column=2, padx=5)

        # Saved Target
        ttk.Label(status_frame, text="Saved Target:").grid(row=0, column=3, sticky="e")
        self.lbl_target = ttk.Label(status_frame, text="None", foreground="blue")
        self.lbl_target.grid(row=0, column=4, sticky="w", padx=10)

        # --- 3. MANUAL CONTROLS ---
        manual_frame = ttk.LabelFrame(left_frame, text="3. Manual Operation & Teaching", padding=10)
        manual_frame.pack(fill="x", padx=10, pady=5)
        
        btn_box = ttk.Frame(manual_frame)
        btn_box.pack(fill="x", pady=5)
        self.btn_enable = ttk.Button(btn_box, text="ENABLE", command=lambda: self.driver.enable_motor(), state="disabled")
        self.btn_enable.pack(side="left", expand=True, fill="x", padx=2)
        self.btn_disable = ttk.Button(btn_box, text="DISABLE", command=lambda: self.driver.disable_motor(), state="disabled")
        self.btn_disable.pack(side="left", expand=True, fill="x", padx=2)
        self.btn_reset = ttk.Button(btn_box, text="RESET FAULT", command=lambda: self.driver.reset_fault(), state="disabled")
        self.btn_reset.pack(side="left", expand=True, fill="x", padx=2)

        jog_box = ttk.Frame(manual_frame)
        jog_box.pack(fill="x", pady=10)
        ttk.Label(jog_box, text="Jog RPM:").pack(side="left")
        self.ent_speed = ttk.Entry(jog_box, width=10)
        self.ent_speed.insert(0, "100")
        self.ent_speed.pack(side="left", padx=5)

        self.btn_fwd = ttk.Button(jog_box, text="FWD >>", command=lambda: self.jog(1), state="disabled")
        self.btn_fwd.pack(side="left", padx=5)
        self.btn_stop = ttk.Button(jog_box, text="STOP", command=self.stop_jog, state="disabled", width=15)
        self.btn_stop.pack(side="left", padx=5)
        self.btn_back = ttk.Button(jog_box, text="<< REV", command=lambda: self.jog(-1), state="disabled")
        self.btn_back.pack(side="left", padx=5)

        self.btn_teach = ttk.Button(manual_frame, text="SAVE CURRENT AS TARGET", command=self.save_target, state="disabled")
        self.btn_teach.pack(fill="x", pady=5)

        # --- 4. AUTOMATION ---
        auto_frame = ttk.LabelFrame(left_frame, text="4. Automation Playback", padding=10)
        auto_frame.pack(fill="x", padx=10, pady=5)
        
        auto_top = ttk.Frame(auto_frame)
        auto_top.pack(fill="x", pady=5)
        ttk.Label(auto_top, text="Cycle RPM:").pack(side="left")
        self.ent_cycle_speed = ttk.Entry(auto_top, width=10)
        self.ent_cycle_speed.insert(0, "300")
        self.ent_cycle_speed.pack(side="left", padx=5)

        auto_btns = ttk.Frame(auto_frame)
        auto_btns.pack(fill="x", pady=5)
        self.btn_go_target = ttk.Button(auto_btns, text="Go Target", command=self.go_target, state="disabled")
        self.btn_go_target.pack(side="left", expand=True, fill="x", padx=2)
        self.btn_go_home = ttk.Button(auto_btns, text="Go Home (0)", command=self.go_home, state="disabled")
        self.btn_go_home.pack(side="left", expand=True, fill="x", padx=2)
        self.btn_cycle = ttk.Button(auto_btns, text="START CYCLE LOOP", command=self.toggle_cycle, state="disabled")
        self.btn_cycle.pack(side="left", expand=True, fill="x", padx=2)

        self.root.after(100, self.update_telemetry)

    def start_connection(self):
        idx = self.adapter_combo.current()
        if idx < 0: return
        adapter_guid = self.adapter_names[idx]
        self.btn_connect.config(text="Connecting...", state="disabled")
        self.driver = ConveyorDriver(adapter_guid)
        threading.Thread(target=self._connect_task, daemon=True).start()

    def _connect_task(self):
        success = self.driver.start()
        self.root.after(0, lambda: self._handle_result(success))

    def _handle_result(self, success):
        if success:
            self.btn_connect.config(text="CONNECTED", state="disabled")
            # Auto-Zero on start
            self.home_offset = self.driver.get_position()
            print(f"System Sync'd. Reference zero set at encoder value: {self.home_offset}")
            for b in [self.btn_enable, self.btn_disable, self.btn_reset, self.btn_fwd, self.btn_back, 
                      self.btn_stop, self.btn_teach, self.btn_go_target, self.btn_go_home, self.btn_cycle, self.btn_zero]:
                b.config(state="normal")
        else:
            self.btn_connect.config(text="INITIALIZE SYSTEM", state="normal")
            messagebox.showerror("Error", "Initialization failed. See log for details.")

    def zero_position(self):
        """Sets the current absolute position as the new relative 0"""
        self.home_offset = self.driver.get_position()
        print(f"Position Zeroed. New Offset: {self.home_offset}")

    def update_telemetry(self):
        if self.driver and self.driver._running:
            try:
                t = self.driver.get_telemetry()
                # Show relative position (Actual - Offset)
                rel_pos = t['pos'] - self.home_offset
                self.lbl_pos.config(text=f"{rel_pos:,}")
                
                if t['fault']: self.lbl_status.config(text="FAULT", foreground="red")
                elif t['enabled']: self.lbl_status.config(text="READY", foreground="green")
                else: self.lbl_status.config(text="DISABLED", foreground="orange")
            except: pass
        self.root.after(100, self.update_telemetry)

    def jog(self, d): 
        try:
            self.driver.set_velocity(int(self.ent_speed.get()) * d)
        except: pass

    def stop_jog(self): 
        self.driver.set_velocity(0)
        if self.is_cycling: self.toggle_cycle()

    def save_target(self):
        # Save absolute position internally
        self.target_pos = self.driver.get_position()
        rel_target = self.target_pos - self.home_offset
        self.lbl_target.config(text=f"{rel_target}")
        print(f"Target Saved (Relative): {rel_target}")

    def go_target(self): 
        if self.target_pos is not None:
            spd = int(self.ent_cycle_speed.get())
            self.driver.move_to_position(self.target_pos, spd)

    def go_home(self): 
        spd = int(self.ent_cycle_speed.get())
        # Go to the absolute position that we defined as home
        self.driver.move_to_position(self.home_offset, spd)

    def toggle_cycle(self):
        self.is_cycling = not self.is_cycling
        if self.is_cycling:
            self.btn_cycle.config(text="STOP CYCLE")
            threading.Thread(target=self._cycle_thread, daemon=True).start()
        else:
            self.btn_cycle.config(text="START CYCLE LOOP")

    def _cycle_thread(self):
        while self.is_cycling:
            rpm = int(self.ent_cycle_speed.get())
            # Go Target
            self.driver.move_to_position(self.target_pos, rpm)
            while abs(self.driver.get_position() - self.target_pos) > 500 and self.is_cycling: time.sleep(0.05)
            if not self.is_cycling: break
            time.sleep(0.5)
            # Go Home
            self.driver.move_to_position(self.home_offset, rpm)
            while abs(self.driver.get_position() - self.home_offset) > 500 and self.is_cycling: time.sleep(0.05)
            if not self.is_cycling: break
            time.sleep(0.5)

    def on_close(self):
        if self.driver: self.driver.stop_system()
        self.root.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    app = ConveyorApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()