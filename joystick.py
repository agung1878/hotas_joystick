import socket
import json
import pygame
import time

# ====== QGC ExternalControlServer (drone yaw) ======
QGC_HOST = "127.0.0.1"
QGC_PORT = 5764

# ====== Camera TCP (gimbal) ======
CAM_IP, CAM_PORT = "192.168.140.207", 2000
TIMEOUT = 2
RETRY_DURATION = 20  # seconds

# ====== Gimbal RAW Commands ======
RAW = {
    "take_pic":     bytes.fromhex("55 AA DC 11 30 0F 00 00 00 00 00 00 00 00 04 D0 00 00 00 FA"),
    "picrec":       bytes.fromhex("55 AA DC 11 30 0F 00 00 00 00 00 00 00 00 06 10 00 00 00 38"),
    "start_rec":    bytes.fromhex("55 AA DC 05 1C 05 00 1C"),
    "stop_rec":     bytes.fromhex("55 AA DC 05 1C 05 40 5C"),
    "zoom_in":      bytes.fromhex("55 AA DC 11 30 0F 00 00 00 00 00 00 00 00 02 78 00 00 00 54"),
    "zoom_out":     bytes.fromhex("55 AA DC 11 30 0F 00 00 00 00 00 00 00 00 02 38 00 00 00 14"),
    "stop_zoom":    bytes.fromhex("55 AA DC 05 1C 00 40 59"),
    "right":        bytes.fromhex("55 AA DC 11 30 01 07 D0 00 00 00 00 00 00 00 00 00 00 00 F7"),
    "left":         bytes.fromhex("55 AA DC 11 30 01 F8 30 00 00 00 00 00 00 00 00 00 00 00 E8"),
    "up":           bytes.fromhex("55 AA DC 11 30 01 00 00 07 D0 00 00 00 00 00 00 00 00 00 F7"),
    "down":         bytes.fromhex("55 AA DC 11 30 01 00 00 F8 30 00 00 00 00 00 00 00 00 00 E8"),
    "stop":         bytes.fromhex("55 AA DC 11 30 01 00 00 00 00 00 00 00 00 00 00 00 00 00 20"),
    "recenter":     bytes.fromhex("55 AA DC 11 30 04 00 00 00 00 00 00 00 00 00 00 00 00 00 25"),
    "normal_mode":  bytes.fromhex("55 AA DC 11 30 0F 00 00 00 00 00 00 00 00 03 81 00 00 00 AC"),
    "ir_white":     bytes.fromhex("55 AA DC 11 30 0F 00 00 00 00 00 00 00 00 03 82 00 00 00 AF"),
    "ir_black":     bytes.fromhex("55 AA DC 11 30 0F 00 00 00 00 00 00 00 00 03 C2 00 00 00 EF"),
    "ir_red":       bytes.fromhex("55 AA DC 11 30 0F 1F FE 0E 38 00 00 00 00 04 82 00 00 00 7F"),
}


def wrap_tcp(raw: bytes) -> bytes:
    length = len(raw)
    header = bytes([0xEB, 0x90, length])
    cs = sum(raw) & 0xFF
    return header + raw + bytes([cs])


def send_gimbal_cmd(sock, name: str):
    try:
        pkt = wrap_tcp(RAW[name])
        sock.sendall(pkt)
        print(f"[GIMBAL] Sent: {name}")
    except Exception as e:
        print(f"[!!] Gimbal error: {e}")


def try_connect_qgc():
    start = time.time()
    while time.time() - start < RETRY_DURATION:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.connect((QGC_HOST, QGC_PORT))
            print(f"[OK] Connected to QGC at {QGC_HOST}:{QGC_PORT}")
            return sock
        except Exception as e:
            remaining = int(RETRY_DURATION - (time.time() - start))
            print(f"[WAIT] QGC not ready ({e}), retrying... ({remaining}s left)")
            time.sleep(1)
    print("[FAIL] Could not connect to QGC after 20s.")
    return None


def try_connect_camera():
    start = time.time()
    while time.time() - start < RETRY_DURATION:
        try:
            sock = socket.create_connection((CAM_IP, CAM_PORT), timeout=TIMEOUT)
            print(f"[OK] Connected to camera at {CAM_IP}:{CAM_PORT}")
            return sock
        except Exception as e:
            remaining = int(RETRY_DURATION - (time.time() - start))
            print(f"[WAIT] Camera not ready ({e}), retrying... ({remaining}s left)")
            time.sleep(1)
    print("[FAIL] Could not connect to camera after 20s.")
    return None


# ====== Init Joystick ======
pygame.init()
pygame.joystick.init()

def get_joystick():
    count = pygame.joystick.get_count()
    if count == 0:
        print("[WARN] Tidak ada joystick terdeteksi. Pastikan joystick terhubung.")
        return None
    js = pygame.joystick.Joystick(0)
    js.init()
    print(f"[OK] Using joystick: {js.get_name()} with {js.get_numaxes()} axes and {js.get_numbuttons()} buttons")
    return js

js = get_joystick()

# ====== Try connections ======
qgc_sock = try_connect_qgc()
cam_sock = try_connect_camera()

# ====== State Tracking ======
last_zooming = None
last_moving = None
video_recording = False

# ====== Main Loop ======
try:
    while True:
        pygame.event.pump()

        # Reconnect joystick jika hilang
        if js is None:
            pygame.joystick.quit()
            pygame.joystick.init()
            js = get_joystick()
            time.sleep(1)
            continue

        # Jika belum terkoneksi, coba lagi
        if qgc_sock is None or cam_sock is None:
            if qgc_sock is None:
                qgc_sock = try_connect_qgc()
            if cam_sock is None:
                cam_sock = try_connect_camera()
            time.sleep(1)
            continue

        # --- Drone yaw (axis 0) ---
        try:
            yaw_val = js.get_axis(0)
            payload = {"command": "joystick_yaw", "value": yaw_val}
            qgc_sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        except Exception as e:
            print(f"[WARN] Lost QGC connection: {e}")
            qgc_sock = None
            continue

        # --- Button actions ---
        try:
            if js.get_button(0):   # Take Photo
                send_gimbal_cmd(cam_sock, "picrec")
                send_gimbal_cmd(cam_sock, "take_pic")
                time.sleep(0.3)

            if js.get_button(5):   # Photo Burst
                send_gimbal_cmd(cam_sock, "picrec")
                send_gimbal_cmd(cam_sock, "take_pic")
                time.sleep(0.3)

            if js.get_button(1):   # Start/Stop Video
                if not video_recording:
                    send_gimbal_cmd(cam_sock, "picrec")
                    send_gimbal_cmd(cam_sock, "start_rec")
                    video_recording = True
                else:
                    send_gimbal_cmd(cam_sock, "stop_rec")
                    video_recording = False
                time.sleep(0.3)

            if js.get_button(3):   # Recenter
                send_gimbal_cmd(cam_sock, "recenter")
                time.sleep(0.3)

            # --- Zoom hold ---
            if js.get_button(6):   # Zoom In
                if last_zooming != "in":
                    send_gimbal_cmd(cam_sock, "zoom_in")
                    last_zooming = "in"
            elif js.get_button(8): # Zoom Out
                if last_zooming != "out":
                    send_gimbal_cmd(cam_sock, "zoom_out")
                    last_zooming = "out"
            else:
                if last_zooming is not None:
                    send_gimbal_cmd(cam_sock, "stop_zoom")
                    last_zooming = None

            # --- Movement hold ---
            if js.get_button(11):  # Move Right
                if last_moving != "right":
                    send_gimbal_cmd(cam_sock, "right")
                    last_moving = "right"
            elif js.get_button(13):# Move Left
                if last_moving != "left":
                    send_gimbal_cmd(cam_sock, "left")
                    last_moving = "left"
            elif js.get_button(10):# Tilt Up
                if last_moving != "up":
                    send_gimbal_cmd(cam_sock, "up")
                    last_moving = "up"
            elif js.get_button(12):# Tilt Down
                if last_moving != "down":
                    send_gimbal_cmd(cam_sock, "down")
                    last_moving = "down"
            elif js.get_button(18):
                    send_gimbal_cmd(cam_sock, "normal_mode")
            elif js.get_button(14):
                    send_gimbal_cmd(cam_sock, "ir_red")
            elif js.get_button(15):
                    send_gimbal_cmd(cam_sock, "ir_white")  
            elif js.get_button(16):
                    send_gimbal_cmd(cam_sock, "ir_black")
            elif js.get_button(17):
                    send_gimbal_cmd(cam_sock, "normal_mode")                          
            else:
                if last_moving is not None:
                    send_gimbal_cmd(cam_sock, "stop")
                    last_moving = None
        except Exception as e:
            print(f"[WARN] Lost camera connection: {e}")
            cam_sock = None

        time.sleep(0.05)  # ~20 Hz

except KeyboardInterrupt:
    print("Stopping...")
finally:
    if qgc_sock:
        qgc_sock.close()
    if cam_sock:
        cam_sock.close()
    pygame.quit()
