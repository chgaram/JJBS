import socket
import threading
import json
import time
import subprocess
import re
import uuid
from datetime import datetime
from PySide6.QtCore import QObject, Signal
import settings

UDP_PORT = 58249
HEARTBEAT_INTERVAL = 30.0
TIMEOUT_INTERVAL = 90.0


class NetworkManager(QObject):
    # --- 기존 Wizet 시그널 ---
    peers_updated = Signal(list)
    draft_status_received = Signal(str, str)
    status_changed = Signal(str)
    schedules_updated = Signal()
    connection_error = Signal(str)
    duplicate_detected = Signal(str, str, str)
    draft_request_received = Signal(str, str, str)
    draft_resolve_received = Signal(str, str)

    # --- 시간외 Wizet 시그널 ---
    overtime_sync_received = Signal(dict)
    overtime_alert_received = Signal(dict)

    def __init__(self, name: str, role: str, port: int = 58250):
        super().__init__()
        self.name = name
        self.role = role
        self.port = port
        self.status = "present"
        self.draft_status = "none"
        self._status_from_schedule = False

        app_settings = settings.load_settings()
        raw_scheds = app_settings.get("schedules", [])
        self.schedules, _sched_changed = settings.prune_expired_schedules(raw_scheds)
        self.peer_schedules_cache = app_settings.get("peer_schedules_cache", {})
        if not isinstance(self.peer_schedules_cache, dict):
            self.peer_schedules_cache = {}
        if _sched_changed:
            settings.save_settings_dict({"schedules": list(self.schedules)})

        self.uuid = str(uuid.uuid4())
        self.peers = {}
        self.running = False
        self.tcp_server = None
        self.udp_sock = None
        self.local_ips = self.get_local_ips()
        self.dynamic_scan_subnets = set(app_settings.get("dynamic_scan_subnets", ["210.93.76", "10.13.210"]))
        self.lock = threading.Lock()
        self.active_tunnels = {}
        self.tunnel_lock = threading.Lock()

    def save_settings_async(self, updates: dict):
        def save_task():
            try:
                settings.save_settings_dict(updates)
            except Exception as e:
                print(f"Async settings save error: {e}")
        threading.Thread(target=save_task, daemon=True).start()

    def get_local_ips(self) -> list:
        ips = []
        try:
            hostname = socket.gethostname()
            for info in socket.getaddrinfo(hostname, None):
                ip = info[4][0]
                if ":" not in ip and not ip.startswith("127.0.0.1") and not ip.startswith("169.254."):
                    if ip not in ips:
                        ips.append(ip)
        except Exception as e:
            print(f"Error getting local IPs: {e}")
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            if ip not in ips and not ip.startswith("127.0.0.1"):
                ips.append(ip)
        except Exception:
            pass
        return ips or ["127.0.0.1"]

    def get_default_gateways(self) -> list:
        gws = []
        try:
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", "Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Select-Object -ExpandProperty NextHop"],
                startupinfo=startupinfo,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=4
            ).decode("utf-8", errors="ignore")
            for line in out.splitlines():
                line = line.strip()
                if re.match(r"^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$", line) and line != "0.0.0.0":
                    if line not in gws:
                        gws.append(line)
        except Exception:
            pass
        return gws

    def get_scan_ips(self) -> list:
        subnets = set()
        for ip in self.local_ips:
            if ip != "127.0.0.1":
                parts = ip.split(".")
                if len(parts) == 4:
                    subnets.add(".".join(parts[:3]))
        for gw in self.get_default_gateways():
            parts = gw.split(".")
            if len(parts) == 4:
                subnets.add(".".join(parts[:3]))
        for s in self.dynamic_scan_subnets:
            if s:
                subnets.add(s)

        try:
            app_settings = settings.load_settings()
            extra = app_settings.get("additional_subnets", "")
            for item in extra.split(","):
                item = item.strip().replace("*", "").split("/")[0]
                if not item:
                    continue
                parts = item.split(".")
                if len(parts) >= 3:
                    subnets.add(".".join(parts[:3]))
        except Exception as e:
            print(f"Error parsing additional subnets: {e}")

        scan_ips = []
        for sub in subnets:
            for host in range(1, 255):
                scan_ips.append(f"{sub}.{host}")
        return scan_ips

    def scan_subnets_async(self):
        def scan_task():
            try:
                ips = self.get_scan_ips()
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                pkt = json.dumps({
                    "type": "query",
                    "name": self.name,
                    "role": self.role,
                    "status": self.status,
                    "draft_status": self.draft_status,
                    "tcp_port": self.port,
                    "schedules": self.schedules,
                    "uuid": self.uuid
                }, ensure_ascii=False).encode("utf-8")
                for ip in ips:
                    if not self.running:
                        break
                    try:
                        s.sendto(pkt, (ip, UDP_PORT))
                    except Exception:
                        pass
                    time.sleep(0.001)
                s.close()
            except Exception as e:
                print(f"Error in background subnet scan: {e}")

        threading.Thread(target=scan_task, daemon=True).start()

    def start(self):
        self.running = True
        self.local_ips = self.get_local_ips()
        self.start_tcp_server()

        self.udp_thread = threading.Thread(target=self.run_udp_listener, daemon=True)
        self.udp_thread.start()

        self.heartbeat_thread = threading.Thread(target=self.run_heartbeat, daemon=True)
        self.heartbeat_thread.start()

        self.cleanup_thread = threading.Thread(target=self.run_peer_cleanup_and_schedule_check, daemon=True)
        self.cleanup_thread.start()

        def startup_discovery():
            time.sleep(0.5)
            self.send_query_broadcast()
            self.scan_subnets_async()

        threading.Thread(target=startup_discovery, daemon=True).start()

    def stop(self):
        self.running = False
        self.send_bye_broadcast()
        with self.tunnel_lock:
            for t in list(self.active_tunnels.values()):
                try:
                    t["socket"].close()
                except Exception:
                    pass
            self.active_tunnels.clear()
        try:
            if self.tcp_server:
                self.tcp_server.close()
        except Exception:
            pass
        try:
            if self.udp_sock:
                self.udp_sock.close()
        except Exception:
            pass

    def start_tcp_server(self):
        for candidate in range(self.port, self.port + 10):
            try:
                srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind(("0.0.0.0", candidate))
                srv.listen(10)
                self.tcp_server = srv
                self.port = candidate
                self.tcp_thread = threading.Thread(target=self.run_tcp_listener, daemon=True)
                self.tcp_thread.start()
                return
            except Exception:
                continue

    def run_tcp_listener(self):
        while self.running and self.tcp_server:
            try:
                client_sock, addr = self.tcp_server.accept()
                threading.Thread(
                    target=self.handle_tcp_client,
                    args=(client_sock, addr),
                    daemon=True
                ).start()
            except Exception:
                if not self.running:
                    break
                time.sleep(0.2)

    def handle_tcp_client(self, client_sock: socket.socket, addr):
        try:
            client_sock.settimeout(4.0)
            chunks = []
            while True:
                data = client_sock.recv(8192)
                if not data:
                    break
                chunks.append(data)
            raw = b"".join(chunks).decode("utf-8", errors="ignore").strip()
            for line in raw.splitlines():
                if not line.strip():
                    continue
                msg = json.loads(line.strip())
                self.process_message(msg, addr[0])
        except Exception:
            pass
        finally:
            try:
                client_sock.close()
            except Exception:
                pass

    def process_message(self, msg: dict, sender_ip: str = ""):
        mtype = msg.get("type", "")

        # 1. 기존 Wizet 기안 상신/검토/결재 액션 처리
        if mtype == "draft_action":
            target_teacher = msg.get("target_teacher", "")
            action = msg.get("action", "")
            if self.role == "teacher" and target_teacher == self.name:
                if action == "submit":
                    self.draft_status = "submitted"
                elif action == "review":
                    self.draft_status = "reviewed"
                elif action == "approve":
                    self.draft_status = "approved"
                else:
                    self.draft_status = "none"
                self.draft_status_received.emit(target_teacher, action)
                self.send_broadcast()
            else:
                with self.lock:
                    if target_teacher in self.peers:
                        if action == "submit":
                            self.peers[target_teacher]["draft_status"] = "submitted"
                        elif action == "review":
                            self.peers[target_teacher]["draft_status"] = "reviewed"
                        elif action == "approve":
                            self.peers[target_teacher]["draft_status"] = "approved"
                        else:
                            self.peers[target_teacher]["draft_status"] = "none"
                self.draft_status_received.emit(target_teacher, action)
                self.peers_updated.emit(self.get_active_peers())

        # 2. 기존 Wizet 기안 요청 수신
        elif mtype == "draft_request":
            target = msg.get("target_teacher", "")
            if target in (self.name, "ALL", "") or settings.normalize_person_name(target) == settings.normalize_person_name(self.name):
                sender_name = msg.get("sender_name", "관리자")
                message = msg.get("message", "")
                timestamp = msg.get("timestamp", datetime.now().strftime("%Y-%m-%d %H:%M"))
                try:
                    app_settings = settings.load_settings()
                    reqs = app_settings.get("draft_requests", [])
                    reqs.append({
                        "sender": sender_name,
                        "message": message,
                        "timestamp": timestamp,
                        "resolved": False
                    })
                    settings.save_settings_dict({"draft_requests": reqs})
                except Exception as e:
                    print(f"Error saving draft request: {e}")
                self.draft_request_received.emit(sender_name, message, timestamp)

        # 3. 기존 Wizet 기안 요청 해결 피드백 수신
        elif mtype == "draft_resolve_feedback":
            if self.role in ("principal", "vice_principal"):
                teacher_name = msg.get("teacher_name", "")
                resolved_msg = msg.get("resolved_message", "")
                self.draft_resolve_received.emit(teacher_name, resolved_msg)

        # 4. 시간외 Wizet 데이터 동기화 수신
        elif mtype == "overtime_sync":
            payload = msg.get("payload", {})
            if payload:
                self.overtime_sync_received.emit(payload)

        # 5. 시간외 Wizet 선택 알림 수신 (이름이 같거나 정규화 이름이 같으면 수신)
        elif mtype == "overtime_alert":
            target = msg.get("target_teacher", "")
            if target in ("ALL", "", self.name) or settings.normalize_person_name(target) == settings.normalize_person_name(self.name):
                self.overtime_alert_received.emit(msg)

    def send_tcp_message(self, ip: str, port: int, msg: dict, peer_name: str = None):
        def send_task():
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(2.5)
                s.connect((ip, port))
                raw = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
                s.sendall(raw)
                s.close()
            except Exception as e:
                print(f"Failed to send TCP message to {ip}:{port} - {e}")

        threading.Thread(target=send_task, daemon=True).start()

    def send_action_to_all(self, target_teacher: str, action: str):
        msg = {
            "type": "draft_action",
            "target_teacher": target_teacher,
            "action": action,
            "sender_name": self.name,
            "sender_role": self.role
        }
        self.process_message(msg)
        with self.lock:
            peers_list = list(self.peers.values())
        for p in peers_list:
            self.send_tcp_message(p["ip"], p["tcp_port"], msg, peer_name=p["name"])

    def send_draft_request(self, target_teacher: str, message: str):
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        msg = {
            "type": "draft_request",
            "sender_name": self.name,
            "target_teacher": target_teacher,
            "message": message,
            "timestamp": timestamp
        }
        with self.lock:
            peer = self.peers.get(target_teacher)
        if peer:
            self.send_tcp_message(peer["ip"], peer["tcp_port"], msg, peer_name=target_teacher)

    def send_resolve_feedback(self, resolved_message: str):
        msg = {
            "type": "draft_resolve_feedback",
            "teacher_name": self.name,
            "resolved_message": resolved_message,
            "action": "submit"
        }
        with self.lock:
            peers_list = list(self.peers.values())
        for p in peers_list:
            if p.get("role") in ("principal", "vice_principal"):
                self.send_tcp_message(p["ip"], p["tcp_port"], msg, peer_name=p["name"])

    def prune_expired_schedules(self, emit_signal: bool = True) -> bool:
        """
        현재 일시 기준으로 이미 지나간 출장·연가 일정을 자동 삭제하고 설정에 반영합니다.
        진행 중이던 스케줄이 종료된 경우 복무 상태도 자동으로 '재석(present)'으로 복귀합니다.
        """
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        changed = False
        cache_changed = False
        with self.lock:
            kept, changed = settings.prune_expired_schedules(self.schedules, now_str=now_str)
            if changed:
                self.schedules = kept
            for pname, pinfo in list(self.peer_schedules_cache.items()):
                if isinstance(pinfo, dict) and isinstance(pinfo.get("schedules"), list):
                    p_kept, p_chg = settings.prune_expired_schedules(pinfo["schedules"], now_str=now_str)
                    if p_chg:
                        pinfo["schedules"] = p_kept
                        cache_changed = True
            sched_snapshot = list(self.schedules)
            cache_snapshot = self.peer_schedules_cache.copy()

        if changed or cache_changed:
            updates = {}
            if changed:
                updates["schedules"] = sched_snapshot
            if cache_changed:
                updates["peer_schedules_cache"] = cache_snapshot
            settings.save_settings_dict(updates)

        active_type = self.check_active_schedule()
        if active_type:
            if self.status != active_type:
                self.status = active_type
                self._status_from_schedule = True
                self.status_changed.emit(self.status)
        elif self._status_from_schedule and self.status in ("trip", "leave"):
            self.status = "present"
            self._status_from_schedule = False
            self.status_changed.emit(self.status)

        if changed and emit_signal:
            self.schedules_updated.emit()
            self.send_broadcast()
        return changed

    def check_active_schedule(self):
        """Check if any saved schedule covers the current time, and return its type."""
        try:
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
            with self.lock:
                scheds = list(self.schedules)
            for sched in scheds:
                if sched.get("start", "") <= now_str < sched.get("end", ""):
                    return sched.get("type")
        except Exception as e:
            print(f"Error checking active schedule: {e}")
        return None

    def add_schedule(self, sched_type: str, start_dt: str, end_dt: str, label: str = ""):
        """Add a new Leave or Trip schedule (max 20) after pruning expired ones and checking conflicts."""
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        # 이미 종료된 과거 일정은 절대 등록하지 않음 (지나간 일정 되살아남 원천 차단)
        if not end_dt or end_dt <= now_str:
            return False, {"expired": True, "start": start_dt, "end": end_dt}

        with self.lock:
            kept, _ = settings.prune_expired_schedules(self.schedules, now_str=now_str)
            self.schedules = kept
            for s in self.schedules:
                if max(start_dt, s.get("start", "")) < min(end_dt, s.get("end", "")):
                    return False, s
            item = {
                "type": sched_type,
                "start": start_dt,
                "end": end_dt
            }
            if label:
                item["label"] = label
            self.schedules.append(item)
            self.schedules.sort(key=lambda x: x.get("start", ""))
            if len(self.schedules) > 20:
                self.schedules = self.schedules[-20:]
            sched_snapshot = list(self.schedules)

        settings.save_settings_dict({"schedules": sched_snapshot})
        settings.add_duty_history_record(sched_type, start_dt, end_dt, label=label)
        self.check_status_and_update()
        self.schedules_updated.emit()
        return True, None

    def remove_schedule(self, idx: int) -> bool:
        with self.lock:
            if idx < 0 or idx >= len(self.schedules):
                return False
            self.schedules.pop(idx)
            kept, _ = settings.prune_expired_schedules(self.schedules)
            self.schedules = kept
            sched_snapshot = list(self.schedules)
        settings.save_settings_dict({"schedules": sched_snapshot})
        self.check_status_and_update()
        self.schedules_updated.emit()
        return True

    def check_status_and_update(self):
        self.prune_expired_schedules(emit_signal=False)
        active_type = self.check_active_schedule()
        if active_type:
            if self.status != active_type:
                self.status = active_type
                self._status_from_schedule = True
                self.status_changed.emit(self.status)
        elif self._status_from_schedule and self.status in ("trip", "leave"):
            self.status = "present"
            self._status_from_schedule = False
            self.status_changed.emit(self.status)
        self.send_broadcast()

    def update_peer_info(self, msg: dict, addr_ip: str):
        peer_uuid = msg.get("uuid")
        peer_name = msg.get("name", "").strip()
        peer_role = msg.get("role", "teacher")
        if not peer_name:
            return

        if peer_uuid and peer_uuid != self.uuid:
            if peer_name == self.name and peer_role == self.role and addr_ip not in self.local_ips:
                self.duplicate_detected.emit(peer_name, peer_role, addr_ip)
                return

        if peer_name == self.name and peer_role == self.role:
            return

        peer_status = msg.get("status", "present")
        peer_draft = msg.get("draft_status", "none")
        peer_port = msg.get("tcp_port", 58250)
        peer_scheds, _ = settings.prune_expired_schedules(msg.get("schedules", []))

        with self.lock:
            self.peers[peer_name] = {
                "name": peer_name,
                "role": peer_role,
                "status": peer_status,
                "draft_status": peer_draft,
                "ip": addr_ip,
                "tcp_port": peer_port,
                "schedules": peer_scheds,
                "last_seen": time.time()
            }
            self.peer_schedules_cache[peer_name] = {
                "role": peer_role,
                "schedules": peer_scheds
            }

        self.save_settings_async({"peer_schedules_cache": self.peer_schedules_cache.copy()})
        self.peers_updated.emit(self.get_active_peers())

    def run_udp_listener(self):
        try:
            self.udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self.udp_sock.bind(("0.0.0.0", UDP_PORT))
        except Exception as e:
            self.connection_error.emit(f"UDP Bind Error: {e}")
            return

        while self.running:
            try:
                data, addr = self.udp_sock.recvfrom(65535)
                sender_ip = addr[0]
                if sender_ip != "127.0.0.1":
                    parts = sender_ip.split(".")
                    if len(parts) == 4:
                        sub = ".".join(parts[:3])
                        if sub not in self.dynamic_scan_subnets:
                            self.dynamic_scan_subnets.add(sub)
                            self.save_settings_async({"dynamic_scan_subnets": list(self.dynamic_scan_subnets)})

                msg = json.loads(data.decode("utf-8", errors="ignore"))
                if msg.get("uuid") == self.uuid:
                    continue

                mtype = msg.get("type", "")
                if mtype in ("hello", "query"):
                    self.update_peer_info(msg, sender_ip)
                    if mtype == "query":
                        self.send_unicast_hello(sender_ip)
                elif mtype == "bye":
                    pname = msg.get("name", "")
                    with self.lock:
                        self.peers.pop(pname, None)
                    self.peers_updated.emit(self.get_active_peers())
                elif mtype in ("overtime_sync", "overtime_alert", "draft_action", "draft_request", "draft_resolve_feedback"):
                    self.process_message(msg, sender_ip)
            except Exception:
                if not self.running:
                    break
                time.sleep(0.05)

    def run_heartbeat(self):
        while self.running:
            self.prune_expired_schedules(emit_signal=True)
            self.send_broadcast()
            time.sleep(HEARTBEAT_INTERVAL)

    def get_broadcast_ips(self) -> list:
        bcasts = ["255.255.255.255"]
        for ip in self.local_ips:
            if ip != "127.0.0.1":
                parts = ip.split(".")
                if len(parts) == 4:
                    bcast = ".".join(parts[:3] + ["255"])
                    if bcast not in bcasts:
                        bcasts.append(bcast)
        for sub in self.dynamic_scan_subnets:
            bcast = f"{sub}.255"
            if bcast not in bcasts:
                bcasts.append(bcast)
        return bcasts

    def send_broadcast(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            pkt = json.dumps({
                "type": "hello",
                "name": self.name,
                "role": self.role,
                "status": self.status,
                "draft_status": self.draft_status,
                "tcp_port": self.port,
                "schedules": self.schedules,
                "uuid": self.uuid
            }, ensure_ascii=False).encode("utf-8")
            for bip in self.get_broadcast_ips():
                try:
                    s.sendto(pkt, (bip, UDP_PORT))
                except Exception:
                    pass
            s.close()
        except Exception as e:
            print(f"Broadcast error: {e}")

    def send_query_broadcast(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            pkt = json.dumps({
                "type": "query",
                "name": self.name,
                "role": self.role,
                "status": self.status,
                "draft_status": self.draft_status,
                "tcp_port": self.port,
                "schedules": self.schedules,
                "uuid": self.uuid
            }, ensure_ascii=False).encode("utf-8")
            for bip in self.get_broadcast_ips():
                try:
                    s.sendto(pkt, (bip, UDP_PORT))
                except Exception:
                    pass
            s.close()
            self.scan_subnets_async()
        except Exception as e:
            print(f"Query broadcast error: {e}")

    def send_unicast_hello(self, target_ip: str):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            pkt = json.dumps({
                "type": "hello",
                "name": self.name,
                "role": self.role,
                "status": self.status,
                "draft_status": self.draft_status,
                "tcp_port": self.port,
                "schedules": self.schedules,
                "uuid": self.uuid
            }, ensure_ascii=False).encode("utf-8")
            s.sendto(pkt, (target_ip, UDP_PORT))
            s.close()
        except Exception:
            pass

    def send_bye_broadcast(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            pkt = json.dumps({
                "type": "bye",
                "name": self.name
            }, ensure_ascii=False).encode("utf-8")
            for bip in self.get_broadcast_ips():
                try:
                    s.sendto(pkt, (bip, UDP_PORT))
                except Exception:
                    pass
            s.close()
        except Exception:
            pass

    def run_peer_cleanup_and_schedule_check(self):
        tick = 0
        while self.running:
            time.sleep(2.0)
            tick += 1
            now = time.time()
            changed = False
            with self.lock:
                for pname, pinfo in list(self.peers.items()):
                    if now - pinfo.get("last_seen", 0) > TIMEOUT_INTERVAL:
                        self.peers.pop(pname, None)
                        changed = True
            if changed:
                self.peers_updated.emit(self.get_active_peers())

            # 매 4초마다 본인의 출장·연가 스케줄 시작/종료 시점을 자동 감지하여 상태 전환 및 브로드캐스트
            if tick % 2 == 0:
                prev_status = self.status
                sched_pruned = self.prune_expired_schedules(emit_signal=True)
                if self.status != prev_status and not sched_pruned:
                    self.send_broadcast()
                    self.schedules_updated.emit()

    def update_status(self, new_status: str):
        self.status = new_status
        self._status_from_schedule = (self.check_active_schedule() == new_status)
        self.send_broadcast()
        self.send_query_broadcast()

    def update_draft_status(self, new_draft_status: str):
        self.draft_status = new_draft_status
        self.send_broadcast()
        self.send_query_broadcast()

    def get_active_peers(self) -> list:
        res = []
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        with self.lock:
            online_names = set()
            for p in self.peers.values():
                online_names.add(p["name"])
                p_status = p["status"]
                p_scheds = p.get("schedules", [])
                sched_text = ""
                for s in p_scheds:
                    st = s.get("start", "")
                    ed = s.get("end", "")
                    if st <= now_str < ed:
                        sched_text = f"{st} ~ {ed}"
                        if p_status == "present":
                            p_status = s.get("type", p_status)
                        break
                res.append({
                    "name": p["name"],
                    "role": p["role"],
                    "status": p_status,
                    "draft_status": p["draft_status"],
                    "schedules": p_scheds,
                    "schedule_text": sched_text,
                    "offline": False
                })

            # 오프라인이지만 현재 연가/출장 스케줄이 적용 중인 교직원 표시 (기존 Wizet 기능)
            try:
                for cname, cinfo in list(self.peer_schedules_cache.items()):
                    if cname == self.name or cname in online_names:
                        continue
                    if not isinstance(cinfo, dict):
                        continue
                    crole = cinfo.get("role", "teacher")
                    cscheds = cinfo.get("schedules", [])
                    for s in cscheds:
                        st = s.get("start", "")
                        ed = s.get("end", "")
                        stype = s.get("type", "leave")
                        if st <= now_str < ed:
                            res.append({
                                "name": cname,
                                "role": crole,
                                "status": stype,
                                "draft_status": "none",
                                "schedules": cscheds,
                                "offline": True,
                                "schedule_text": f"{st} ~ {ed}"
                            })
                            break
            except Exception as e:
                print(f"Error checking offline schedules cache: {e}")
        return res

    # --- 시간외 Wizet 전용 선택 전송 메서드 ---
    def build_overtime_sync_payload(self) -> dict:
        app_settings = settings.load_settings()
        return {
            "annual_budget": app_settings.get("annual_budget", 0),
            "default_hourly_rate": app_settings.get("default_hourly_rate", 0),
            "default_allocated_budget": app_settings.get("default_allocated_budget", 0),
            "staff_rates": app_settings.get("staff_rates", {}),
            "staff_allocated_budgets": app_settings.get("staff_allocated_budgets", {}),
            "overtime_records": app_settings.get("overtime_records", []),
            "sender_name": self.name,
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }

    def send_overtime_to_selected_targets(self, target_names: list, alert_title: str, alert_message: str, is_warning: bool = False):
        """
        관리자가 선택한 교직원(target_names 리스트, 또는 ['ALL'])에게만 시간외 현황 및 알림을 전송합니다.
        무조건 자동 전송하지 않고 관리자의 선택에 의해 호출됩니다.
        """
        if not target_names:
            return

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        payload = self.build_overtime_sync_payload()

        def task():
            with self.lock:
                peers_map = self.peers.copy()

            send_all = "ALL" in target_names
            targets_to_send = ["ALL"] if send_all else target_names

            for tname in targets_to_send:
                pkt = {
                    "type": "overtime_alert",
                    "sender_name": self.name,
                    "target_teacher": tname,
                    "title": alert_title,
                    "message": alert_message,
                    "is_warning": is_warning,
                    "timestamp": timestamp,
                    "uuid": self.uuid,
                    "payload": payload
                }

                # 1) 온라인 피어 매칭 (정확한 이름 또는 정규화 이름 일치)
                matched_peers = []
                for pname, pinfo in peers_map.items():
                    if send_all or pname == tname or settings.normalize_person_name(pname) == settings.normalize_person_name(tname):
                        matched_peers.append(pinfo)

                for mp in matched_peers:
                    self.send_tcp_message(mp["ip"], mp.get("tcp_port", 58250), pkt, peer_name=mp["name"])

                # 2) UDP 브로드캐스트로도 전송 (수신 측에서 본인 이름과 일치할 때만 표시)
                try:
                    raw = json.dumps(pkt, ensure_ascii=False).encode("utf-8")
                    if len(raw) < 60000:
                        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                        for bip in self.get_broadcast_ips():
                            try:
                                s.sendto(raw, (bip, UDP_PORT))
                            except Exception:
                                pass
                        s.close()
                except Exception:
                    pass

        threading.Thread(target=task, daemon=True).start()
