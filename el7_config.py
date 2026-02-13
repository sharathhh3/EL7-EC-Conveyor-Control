"""
EL7-EC Configuration File
Stores all Object Dictionary indexes, network settings, and safety limits.
"""

# Network Settings
ADAPTER_ID_HINT = "\\Device\\NPF_"  # Partial name to help auto-locate adapter
CYCLE_TIME_NS = 10_000_000          # 10ms cycle time (100Hz)

# Motor Settings (YOU MUST CALIBRATE THIS)
# Check your motor nameplate/manual. Standard Leadshine 23-bit encoder is 8,388,608 counts/rev.
# Lowering this for safety during first tests.
COUNTS_PER_REV = 10000              
MAX_SPEED_RPM = 3000

# Object Dictionary Indexes (From Leadshine XML/Manual)
IDX = {
    'control_word': 0x6040,
    'status_word': 0x6041,
    'modes_of_op': 0x6060,
    'modes_op_disp': 0x6061,
    'actual_pos': 0x6064,
    'target_pos': 0x607A,
    'sync_man_2': 0x1C12,  # RxPDO
    'sync_man_3': 0x1C13,  # TxPDO
    'rx_pdo_map': 0x1600,  # Default Fixed RxPDO
    'tx_pdo_map': 0x1A00,  # Default Fixed TxPDO
}

# Control Commands (CiA402 Standard)
CMD = {
    'shutdown': 0x06,
    'switch_on': 0x07,
    'enable_op': 0x0F,
    'fault_reset': 0x80,
    'halt': 0x010F  # Stop bit set
}

# Status Bits
STATUS_FAULT_BIT = 3
STATUS_OP_ENABLED_BIT = 2  # Simplified check