# -*- coding: utf-8 -*-
# HEARYOU v2.0.0 — МОНОФАЙЛ для Pydroid 3 (и ПК).
# v2.0.0 «РЕЖИМ ТЕЛЕФОННОЙ ЛИНИИ»: голос БЕЗ прерываний, как в звонке по
# номеру телефона. Четыре технологии:
#   1. HY-FEC  — каждый пакет несёт копию кадров предыдущего: потеря пакета
#                восстанавливается у пира беззвучно (дыры в звуке нет).
#   2. HY-DTX  — детектор тишины (VAD): в паузах голос не передаётся, только
#                пульс 0.4 с. Трафик в паузах падает ~в 10 раз — публичные
#                брокеры перестают душить поток.
#   3. HY-FAST — переподключение к ретранслятору 1 с вместо 3 с.
#   4. HY-БАР  — индикатор «запаса связи» в карточке звонка: сколько звука
#                лежит в джиттер-буфере (пока бар зелёный, краткие сбои сети
#                не слышны вовсе).
# Весь проект в одном файле: сеть (librats + MQTT-ретранслятор), звонки,
# интерфейс Kivy. На Pydroid 3 просто открой этот файл и нажми ▶.
# На ПК тоже можно запускать напрямую. Ошибки пишутся в ~/hearyou_error.txt.

import array
import asyncio
import base64
import collections
import fractions
import hashlib
from hashlib import md5
import hmac
import importlib
import io
import json
import os
import select
import queue
import re
import socket
import struct
import sys
import threading
import time
import traceback
import wave
import zlib

from kivy.animation import Animation
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import (Color, Ellipse, Line, Rectangle,
                           RoundedRectangle)
from kivy.metrics import dp
from kivy.properties import ListProperty
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.core.image import Image as CoreImage
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.uix.togglebutton import ToggleButton
from kivy.uix.widget import Widget


# ----------------------------------------------------------------------
# КОНСТАНТЫ И УТИЛИТЫ
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — общие константы, пути и утилиты. Обновляется редко.


VERSION = "3.1.3"

PROTO = "hearyou/v1"
NICK_RE = re.compile(r"^[a-z0-9_-]{3,20}$")
BASE_PORT = 48160
IP_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
HUNT_TIMEOUT = 300.0
HUNT_POLL = 2.0
HUNT_DIAL_EVERY = 15.0
DEDUPE_SEC = 120.0
ADDR_RE = re.compile(r"^([A-Za-z0-9._-]+):(\d{1,5})$")

HOME = os.path.expanduser("~")
CONFIG_PATH = os.path.join(HOME, "hearyou.json")
PEERS_PATH = os.path.join(HOME, "hearyou_peers.json")
AVATAR_PATH = os.path.join(HOME, "hearyou_avatar.jpg")
HISTORY_PATH = os.path.join(HOME, "hearyou_history.json")
IDENT_DIR = os.path.join(HOME, ".hearyou_id")
VOICE_DIR = os.path.join(HOME, "hearyou_voice")

# v2.7.0: голосовые сообщения (ГС)
VM_PREFIX = "\U0001f399"       # эмодзи-маркер ГС в истории
VM_RATE = 8000                 # ГС храним/шлём как 8 кГц моно int16
VM_MAX_SEC = 60.0              # максимум записи, сек
VM_MIN_SEC = 0.7               # короче — выбрасываем
VM_RELAY_LIMIT = 900000        # предел base64-размера для реле
VM_BARS = 28                   # столбиков в волне ГС (как в Telegram)
VM_BAR_ON = (1, 1, 1, 0.95)    # проигранная часть волны
VM_BAR_OFF = (1, 1, 1, 0.32)   # непроигранная часть волны

ACCENT = (0.4863, 0.4196, 0.9412, 1.0)   # #7C6BF0 фиолетовый primary
OK = "#4ade80"                           # GREEN #4ADE80 (success/online)
BAD = "#f87171"                          # RED #F87171 (danger)
WARN = "#fbbf24"                         # WARN #FBBF24 (нестабильно)
MUTED = "#8a92a2"                        # TXT_MUTED #8A92A2
FG = "#e7eaef"                           # TXT #E7EAEF


# ---------------------------------------------------------------- утилиты

def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:
        return default


def save_json(path, data):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        pass


def esc(text):
    return (str(text).replace("&", "&amp;")
            .replace("[", "&bl;").replace("]", "&br;"))


# Kivy без emoji-шрифта: квадраты вместо эмодзи. Заменяем частые на текстовые
# смайлы, остальные убираем, чтобы вместо них не рисовались пустые квадраты.
_EMOJI_MAP = {
    "\U0001F600": ":-)", "\U0001F601": ":-D", "\U0001F602": ":-D",
    "\U0001F603": ":-)", "\U0001F604": ":-)", "\U0001F605": ":-)",
    "\U0001F606": ":-D", "\U0001F609": ";-)", "\U0001F60A": ":-)",
    "\U0001F60C": ":-)", "\U0001F60D": "<3", "\U0001F60F": ":-)",
    "\U0001F612": ":-|", "\U0001F614": ":-(", "\U0001F618": ":-*",
    "\U0001F621": ">:-( ", "\U0001F622": ":'(", "\U0001F625": ":-(",
    "\U0001F62D": ":'(", "\U0001F632": ":-O", "\U0001F634": "zZZ",
    "\U0001F60E": "8-)", "\U0001F44D": "+1", "\U0001F44E": "-1",
    "\U0001F44B": "hi", "\U0001F64F": "+1", "\u2764": "<3",
}


def clean_text(text):
    if not text:
        return text
    out = []
    for ch in text:
        rep = _EMOJI_MAP.get(ch)
        if rep is not None:
            out.append(rep)
            continue
        o = ord(ch)
        if (0x1F000 <= o <= 0x1FAFF or 0x2600 <= o <= 0x27BF
                or 0x2B00 <= o <= 0x2BFF
                or o in (0xFE0F, 0x200D, 0x20E3)):
            continue
        out.append(ch)
    return "".join(out)


def short_id(pid):
    return pid[:8] if pid else ""


def short_path(path):
    if os.name != "nt":
        return path
    try:
        os.makedirs(path, exist_ok=True)
        import ctypes
        buf = ctypes.create_unicode_buffer(512)
        if ctypes.windll.kernel32.GetShortPathNameW(path, buf, 512) and buf.value:
            return buf.value
    except Exception:
        pass
    return path

# ----------------------------------------------------------------------
# MQTT-РЕТРАНСЛЯТОР (путь как у Linda)
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — MQTT-ретранслятор («путь как у Linda»): свой мини-клиент
# MQTT 3.1.1 поверх TCP без внешних зависимостей + E2E-шифрование комнат.


MQTT_BROKERS = [("broker.emqx.io", 1883), ("broker.hivemq.com", 1883),
                ("test.mosquitto.org", 1883)]
MQTT_PREFIX = "hearyou-v1"


# ---------------------------------------------------------------- крипто

def _pair(a, b):
    return "|".join(sorted([a or "", b or ""]))


def room_id(a, b):
    return hashlib.sha256(("hyv1|" + _pair(a, b)).encode("utf-8")).hexdigest()[:20]


def room_key(a, b):
    return hashlib.sha256(("hykey|" + _pair(a, b)).encode("utf-8")).digest()


def stream_xor(key, data):
    out = bytearray(len(data))
    ctr = 0
    i = 0
    while i < len(data):
        block = hmac.new(key, struct.pack(">Q", ctr), hashlib.sha256).digest()
        chunk = data[i:i + 32]
        for j, byte in enumerate(chunk):
            out[i + j] = byte ^ block[j]
        i += 32
        ctr += 1
    return bytes(out)


# ---------------------------------------------------------------- MQTT 3.1.1

def _varint(n):
    out = bytearray()
    while True:
        d = n % 128
        n //= 128
        if n:
            d |= 0x80
        out.append(d)
        if not n:
            break
    return bytes(out)


class MiniMqtt:
    """Мини-клиент MQTT 3.1.1: CONNECT/SUBSCRIBE/PUBLISH/PUBACK/PINGREQ,
    переподключение по кругу к списку брокеров, пересылка пакетов в handler."""

    def __init__(self, handler):
        self.handler = handler
        self.connected = False
        self.stopped = False
        self.subs = []
        self.sock = None
        self._mid = 0
        self._pub_drops = 0
        self._lock = threading.Lock()
        threading.Thread(target=self._loop, daemon=True).start()

    # --- публичное ---

    def subscribe(self, topic):
        if topic not in self.subs:
            self.subs.append(topic)
        if self.connected:
            try:
                self._send_subscribe(topic)
            except Exception:
                pass

    def publish(self, topic, payload, qos=0):
        with self._lock:
            if not self.connected or self.sock is None:
                raise RuntimeError("нет связи с ретранслятором")
            body = struct.pack(">H", len(topic)) + topic.encode("utf-8")
            flags = 0
            if qos:
                self._mid = (self._mid + 1) & 0xFFFF
                body += struct.pack(">H", self._mid)
                flags = qos << 1
            body += payload
            try:
                if not self._send_or_skip(_packet(3, flags, body)):
                    self._pub_drops += 1
                    return
            except OSError:
                # v1.8.0: сбой отправки (таймаут = сеть притормозила). sendall мог
                # отправить пакет ЧАСТИЧНО — дальше поток MQTT был бы испорчен и
                # соединение тихо умирало (звук пропадал, keepalive не проходил).
                # Рвём соединение явно: pump-цикл сразу переподключится к брокеру.
                self._drop()
                raise RuntimeError("ретранслятор потерян, переподключаемся")

    def _send_or_skip(self, data, timeout=0.1):
        """Отправка с бюджетом 0.1 с: если сокет не готов — кадр выбрасывается,
        соединение и поток не блокируются (sendall на медленной сети вешал
        отправку и рвал звук секундными паузами)."""
        s = self.sock
        if s is None:
            return False
        deadline = time.time() + timeout
        view = memoryview(data)
        while view:
            left = deadline - time.time()
            if left <= 0:
                return False
            _, w, _ = select.select([], [s], [], left)
            if not w:
                return False
            try:
                n = s.send(view)
            except (socket.timeout, BlockingIOError):
                # частичная запись уже возможна — поток повреждён
                raise
            view = view[n:]
        return True

    def _drop(self):
        self.connected = False
        sock = self.sock
        self.sock = None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    # --- внутреннее ---

    def _send_subscribe(self, topic):
        self._mid = (self._mid + 1) & 0xFFFF
        body = struct.pack(">H", self._mid)
        t = topic.encode("utf-8")
        body += struct.pack(">H", len(t)) + t + b"\x00"
        self.sock.sendall(_packet(8, 2, body))

    def _connect(self, host, port):
        s = socket.create_connection((host, port), timeout=10)
        cid = ("hy-" + os.urandom(6).hex()).encode("utf-8")
        # имя протокола "MQTT", уровень 4, флаги 0, keepalive 60
        body = struct.pack(">H", 4) + b"MQTT" + bytes([4, 0])
        body += struct.pack(">H", 60)
        body += struct.pack(">H", len(cid)) + cid
        s.sendall(_packet(1, 0, body))
        s.settimeout(1.0)
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                t, _fl, p = self._read_packet(s)
            except socket.timeout:
                continue
            if t == 2 and len(p) >= 2 and p[1] == 0:
                return s
            if t is not None:
                raise ConnectionError("ретранслятор отклонил подключение")
        raise ConnectionError("таймаут подключения к ретранслятору")

    def _read_packet(self, s):
        h = self._recv_exact(s, 1)
        t = h[0] >> 4
        flags = h[0] & 0x0F
        mult = 1
        rl = 0
        while True:
            b = self._recv_exact(s, 1)[0]
            rl += (b & 127) * mult
            if not (b & 128):
                break
            mult *= 128
        payload = self._recv_exact(s, rl) if rl else b""
        return t, flags, payload

    @staticmethod
    def _recv_exact(s, n):
        buf = b""
        while len(buf) < n:
            chunk = s.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("ретранслятор закрыл соединение")
            buf += chunk
        return buf

    def _loop(self):
        brokers = list(MQTT_BROKERS)
        try:
            custom = str((load_json(CONFIG_PATH, {}) or {})
                         .get("mqtt_broker") or "").strip()
            if custom and ":" in custom:
                _h, _p = custom.rsplit(":", 1)
                brokers.insert(0, (_h.strip(), int(_p)))
        except Exception:
            pass
        while not self.stopped:
            for host, port in brokers:
                if self.stopped:
                    return
                try:
                    s = self._connect(host, port)
                except Exception:
                    # v2.0.0 HY-FAST: 1 с вместо 3 с — дыра в голосе при сбое
                    # брокера втрое короче
                    time.sleep(1.0)
                    continue
                self.sock = s
                self.connected = True
                try:
                    for topic in list(self.subs):
                        self._send_subscribe(topic)
                    last_ping = time.time()
                    while not self.stopped:
                        if time.time() - last_ping > 30:
                            s.sendall(_packet(12, 0, b""))
                            last_ping = time.time()
                        try:
                            t, fl, p = self._read_packet(s)
                        except socket.timeout:
                            continue
                        if t == 3:                      # PUBLISH
                            try:
                                tl = struct.unpack(">H", p[:2])[0]
                                topic = p[2:2 + tl].decode("utf-8", "ignore")
                                qos = (fl >> 1) & 0x03
                                off = 2 + tl + (2 if qos else 0)
                                self.handler(topic, p[off:])
                            except Exception:
                                pass
                        # 4=PUBACK, 13=PINGRESP — игнорируем
                except Exception:
                    pass
                self.connected = False
                self._drop()
                if not self.stopped:
                    # v2.0.0 HY-FAST: переподключаемся через 1 с — джиттер-буфер
                    # (300 мс+) + FEC часто полностью закрывают паузу
                    time.sleep(1.0)


def _packet(type_, flags, body):
    return bytes([(type_ << 4) | flags]) + _varint(len(body)) + body

# ----------------------------------------------------------------------
# СЕССИИ И ИСТОРИЯ
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — сессии чатов и хранение истории.




# ---------------------------------------------------------------- сессия чата

class Session:
    def __init__(self, backend, peer_id, nick=None):
        self.backend = backend
        self.peer_id = peer_id
        self.nick = nick or ("id:" + short_id(peer_id))
        self.online = False
        self.last_mode = ""
        self.unread = 0
        self.last_active = 0.0
        self.messages = load_history_entry(peer_id)

    @property
    def key(self):
        return self.peer_id

    def preview(self):
        for row in reversed(self.messages):
            try:
                text = row[0]
            except Exception:
                continue
            return clean_text(text).replace("\n", " ")[:40]
        return "нет сообщений"

    def add_local(self, text, mine, system=False, ts=None):
        self.messages.append([text, mine, system, ts if ts is not None else time.time()])
        self.last_active = time.time()
        trim_history(self.messages)
        save_history_entry(self.peer_id, self.messages)

    def add_remote(self, text, ts=None):
        self.messages.append([text, False, False, ts if ts is not None else time.time()])
        self.last_active = time.time()
        trim_history(self.messages)
        save_history_entry(self.peer_id, self.messages)


def load_history_entry(key):
    hist = load_json(HISTORY_PATH, {})
    out = []
    try:
        for row in hist.get(key, []):
            if (isinstance(row, list) and len(row) in (3, 4)
                    and isinstance(row[0], str) and isinstance(row[1], bool)
                    and isinstance(row[2], bool)):
                if len(row) == 3:
                    out.append([row[0], row[1], row[2], 0.0])
                else:
                    out.append(row)
    except Exception:
        pass
    return out


def save_history_entry(key, messages):
    hist = load_json(HISTORY_PATH, {})
    hist[key] = messages
    if len(hist) > 200:
        keep = sorted(hist.items(), key=lambda kv: -len(kv[1]))[:200]
        hist = dict(keep)
    save_json(HISTORY_PATH, hist)


def trim_history(messages):
    if len(messages) > 500:
        del messages[:len(messages) - 500]

# ----------------------------------------------------------------------
# ЗВУК: захват/воспроизведение + HD Voice (16 кГц PCM)
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU v1.9.0 — звук для звонков: захват/воспроизведение; v2.1 — HD Voice
# (16 кГц, сырой int16 PCM, без кодека).
#
#   ПК:      pip install sounddevice
#   Android: pyjnius уже есть в Pydroid 3; дай Pydroid доступ к микрофону
#            в настройках Android.
#
# ГЛАВНОЕ ИЗМЕНЕНИЕ v1.9.0 («как по телефону, без прерываний»):
# воспроизведение больше НИКОГДА не останавливается и не ждёт сеть.
# Есть непрерывный выход (_VoiceOut):
#   • сеть кладёт голос в очередь (push), плеер тянет кадры строго по такту;
#   • если кадр не успел прибыть — НЕ тишина и НЕ пауза, а PLC: последний
#     кадр повторяется с затуханием (до 4 кадров = 80 мс), потом мягкая
#     тишина; слух воспринимает это как «шум ветка», а не как провал;
#   • джиттер-буфер АДАПТИВНЫЙ: после каждого провала запас растёт
#     (+2 кадра, до 800 мс), после ~8 с ровной сети — уменьшается на кадр
#     (до 300 мс), чтобы задержка не разгонялась бесконечно;
#   • захват тоже непрерывный (callback на ПК, фоновый поток на Android),
#     read() выдаёт ровно один кадр 20 мс — такт отправки не плавает.


RATE = 16000             # Гц, моно (HD Voice: широкополосный звук)
CHUNK = 320              # сэмплов в чанке = 20 мс
BYTES_PER_CHUNK = CHUNK * 2
FRAME = BYTES_PER_CHUNK  # кадр звука в БАЙТАХ: 640 байт = 320 сэмплов = 20 мс

JITTER_PRIME = 15        # кадров (300 мс) до старта звука — запас под TCP-«пилу»
JITTER_MAX = 40          # кадров (800 мс) максимум в очереди: больше — разговор
                         # превращается в радиосвязь с запаздыванием

# v2.0.0 «РЕЖИМ ТЕЛЕФОННОЙ ЛИНИИ» — HY-DTX (детектор тишины):
VAD_RMS = 50             # порог RMS: ниже — тишина, голос не передаём.
                         # 320 глушл микрофоны Android в Pydroid (тихий вход),
                         # из-за чего вместо голоса уходил пульс тишины {"v": 0}
VAD_HOLD = 0.3           # сколько секунд держать «речь» после всплеска
DTX_PERIOD = 0.4         # пульс тишины в паузе (с) — кормит сторож связи

# v2.4.0 «ВЕБКА В ЗВОНКЕ»: JPEG-кадры поверх канала «video» (тот же E2E-транспорт, что и голос)
VID_W = 320              # ширина кадра
VID_H = 240              # высота кадра
VID_Q = 55               # качество JPEG: прямой P2P
VID_Q_MQTT = 40          # качество JPEG: через MQTT-релей (экономия трафика)
VID_FPS_P2P = 12         # кадров/с: прямой P2P
VID_FPS_MQTT = 5         # кадров/с: через релей


class AudioError(Exception):
    pass


def _fade(pcm, n):
    """повтор кадра с затуханием 0.8^n (packet loss concealment)."""
    if n <= 1:
        return pcm
    k = 0.8 ** n
    out = array.array("h", pcm)
    for i, v in enumerate(out):
        v = int(v * k)
        out[i] = -32768 if v < -32768 else (32767 if v > 32767 else v)
    return out.tobytes()


def is_phone():
    try:
        return min(Window.width, Window.height) < dp(520)
    except Exception:
        return False


def _ver_ge(v, base):
    try:
        a = tuple(int(x) for x in str(v).split(".")[:3])
        b = tuple(int(x) for x in str(base).split("."))
        return a >= b
    except Exception:
        return False


def _up2(pcm):
    """интерполяция x2 (дублирование сэмплов): 8000 -> 16000 Гц (Android)."""
    n = len(pcm) // 2
    if not n:
        return pcm
    smp = struct.unpack("<%dh" % n, pcm)
    out = []
    for v in smp:
        out.append(v)
        out.append(v)
    return struct.pack("<%dh" % (n * 2), *out)


def _down2(pcm):
    """децимация x2 (усреднение пар): 16000 -> 8000 Гц (Android)."""
    n = len(pcm) // 2
    if n < 2:
        return pcm
    smp = struct.unpack("<%dh" % n, pcm)
    out = [(smp[i] + smp[i + 1]) // 2 for i in range(0, n - 1, 2)]
    return struct.pack("<%dh" % len(out), *out)


# --------------------------------- v2.6.0: DSP-фильтры студийного качества

class HighPassFilter:
    """Однополюсный ФВЧ ~100 Гц: убирает гул сети/ветра/прикосновений."""

    def __init__(self, rate=16000, cutoff=100.0):
        # alpha = RC/(RC+dt): при cutoff=100 Гц, rate=16 кГц -> ~0.962.
        # (коэффициент вида 1/(1+rate/2*pi*fc) — это ФНЧ, он бы ослабил
        # и речь: 1 кГц тон 8000 -> ~120)
        self.alpha = 1.0 / (1.0 + (2.0 * 3.14159265 * cutoff) / rate)
        self.last_in = 0.0
        self.last_out = 0.0

    def process(self, pcm_bytes):
        n = len(pcm_bytes) // 2
        if not n:
            return pcm_bytes
        samples = struct.unpack("<%dh" % n, pcm_bytes)
        out = []
        for x in samples:
            y = self.alpha * (self.last_out + x - self.last_in)
            self.last_in = x
            self.last_out = y
            out.append(max(-32768, min(32767, int(y))))
        return struct.pack("<%dh" % n, *out)


class AGC:
    """Автоусиление: тихий микрофон догоняет громкий (target RMS ~3000)."""

    def __init__(self, target_rms=3000, max_gain=4.0):
        self.target_rms = target_rms
        self.max_gain = max_gain
        self.gain = 1.0

    def process(self, pcm_bytes):
        n = len(pcm_bytes) // 2
        if not n:
            return pcm_bytes
        samples = struct.unpack("<%dh" % n, pcm_bytes)
        rms = (sum(x * x for x in samples) / n) ** 0.5
        if rms > 10:
            desired_gain = self.target_rms / rms
            self.gain = 0.9 * self.gain + 0.1 * min(desired_gain,
                                                    self.max_gain)
        out = [max(-32768, min(32767, int(x * self.gain))) for x in samples]
        return struct.pack("<%dh" % n, *out)


def soft_clip(pcm_bytes):
    """Мягкий клиппинг: громкие пики хрипят меньше, чем жёсткое срезание."""
    n = len(pcm_bytes) // 2
    if not n:
        return pcm_bytes
    samples = struct.unpack("<%dh" % n, pcm_bytes)
    out = []
    for x in samples:
        v = x / 32768.0
        if v > 0.7:
            v = 0.7 + (v - 0.7) * 0.3
        elif v < -0.7:
            v = -0.7 + (v + 0.7) * 0.3
        out.append(int(v * 32768.0))
    return struct.pack("<%dh" % n, *out)


# --------------------------------- v2.7.0: голосовые сообщения (ГС)

def vm_marker(dur):
    """Текст-маркер ГС в истории: '🎙 0:07'."""
    try:
        d = int(round(float(dur)))
    except Exception:
        d = 0
    return VM_PREFIX + " %d:%02d" % (d // 60, d % 60)


def vm_path(ts):
    """Файл ГС на диске: ~/hearyou_voice/<ts_мс>.wav."""
    return os.path.join(VOICE_DIR, "%d.wav" % int(round(float(ts) * 1000.0)))


def vm_save_wav(pcm, ts):
    """Сохраняем 8 кГц моно int16 в wav, чтобы ГС играл после перезапуска."""
    path = vm_path(ts)
    try:
        os.makedirs(VOICE_DIR, exist_ok=True)
        w = wave.open(path, "wb")
        try:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(VM_RATE)
            w.writeframes(pcm)
        finally:
            w.close()
    except Exception:
        return ""
    return path


def vm_waveform(pcm, n=VM_BARS):
    """Волна ГС: n нормированных высот столбиков (0.14..1.0) из PCM 8 кГц."""
    m = len(pcm) // 2
    if m <= 0 or n <= 0:
        return None
    smp = array.array("h", pcm[:m * 2])
    if sys.byteorder == "big":
        smp.byteswap()
    per = max(1, m // n)
    out = []
    for i in range(n):
        chunk = smp[i * per:(i + 1) * per]
        if len(chunk) > 400:
            chunk = chunk[::len(chunk) // 400 + 1]
        if not chunk:
            out.append(0.0)
            continue
        acc = 0
        for x in chunk:
            acc += x * x
        out.append((acc / len(chunk)) ** 0.5)
    mx = max(out) or 1.0
    return [max(0.14, min(1.0, v / mx)) for v in out]


def vm_fallback_wave(ts, n=VM_BARS):
    """Волна без файла (пока ГС не докачался): детерминированная из ts."""
    seed = int(abs(float(ts) * 1000.0)) & 0x7FFFFFFF
    out = []
    for _ in range(n):
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        out.append(0.25 + (seed % 70) / 100.0)
    return out


def vm_load_wave(path, n=VM_BARS):
    """Реальная волна из wav-файла ГС; None если файла/звука нет."""
    try:
        w = wave.open(path, "rb")
        try:
            pcm = w.readframes(w.getnframes())
        finally:
            w.close()
    except Exception:
        return None
    return vm_waveform(pcm, n)


def vm_record_worker(st):
    """Запись ГС с микрофона в st["pcm"] (8 кГц моно int16).

    st["stop"] = True — сигнал остановки. ПК: sounddevice InputStream;
    Android: pyjnius AudioRecord (16 кГц, при отказе 8 кГц) — как в звонке.
    """
    pcm = bytearray()
    t0 = time.time()
    try:
        import sounddevice as sd
    except Exception:
        sd = None
    if sd is not None:
        q = collections.deque()

        def _cb(indata, frames, t, status):
            q.append(bytes(indata))

        try:
            stream = sd.InputStream(samplerate=RATE, channels=1,
                                    dtype="int16", blocksize=RATE // 10,
                                    callback=_cb)
            stream.start()
        except Exception as e:
            st["err"] = "ПК: микрофон не открылся: " + str(e)[:100]
            st["pcm"] = b""
            st["dur"] = time.time() - t0
            return
        while not st["stop"] and time.time() - t0 < VM_MAX_SEC:
            try:
                raw = q.popleft()
            except IndexError:
                time.sleep(0.01)
                continue
            pcm += _down2(raw)
        try:
            stream.stop()
            stream.close()
        except Exception:
            pass
    else:
        # Android (Pydroid/Termux): AudioRecord через pyjnius
        try:
            autoclass, jarray = _jni()
            jb = _JavaBytes(autoclass, jarray)
            AudioRecord = autoclass("android.media.AudioRecord")
            AudioFormat = autoclass("android.media.AudioFormat")
            try:
                AudioSource = autoclass(
                    "android.media.MediaRecorder$AudioSource")
                mic_src = AudioSource.VOICE_COMMUNICATION
            except Exception:
                mic_src = 7
            ch = AudioFormat.CHANNEL_IN_MONO
            fmt = AudioFormat.ENCODING_PCM_16BIT
            rate = RATE
            minb = 0
            for r in (RATE, RATE // 2):
                try:
                    minb = AudioRecord.getMinBufferSize(r, ch, fmt)
                except Exception:
                    minb = 0
                if minb > 0:
                    rate = r
                    break
            if minb <= 0:
                raise AudioError("minBufferSize <= 0")
            rec = AudioRecord(mic_src, rate, ch, fmt, max(minb, FRAME * 4))
            if rec.getState() != 1:
                raise AudioError(
                    "AudioRecord не инициализирован (нет разрешения?)")
            rec.startRecording()
            n = FRAME if rate == RATE else FRAME // 2
            buf = jb.make(n)
            while not st["stop"] and time.time() - t0 < VM_MAX_SEC:
                try:
                    got = rec.read(buf, 0, n, 0)
                except Exception:
                    time.sleep(0.02)
                    continue
                if got <= 0:
                    time.sleep(0.01)
                    continue
                raw = jb.captured(buf, got)
                if rate == RATE:
                    raw = _down2(raw)
                pcm += raw
            try:
                rec.stop()
                rec.release()
            except Exception:
                pass
        except Exception as e:
            st["err"] = "Микрофон недоступен: " + str(e)[:100]
    st["pcm"] = bytes(pcm)
    st["dur"] = time.time() - t0


def vm_play_worker(st):
    """Проигрывание wav-файла ГС в отдельном потоке. st["stop"] — прервать."""
    path = st["path"]
    try:
        w = wave.open(path, "rb")
        try:
            rate = w.getframerate()
            frames = w.readframes(w.getnframes())
        finally:
            w.close()
    except Exception as e:
        st["err"] = "Не удалось открыть ГС: " + str(e)[:80]
        return
    try:
        import sounddevice as sd
    except Exception:
        sd = None
    if sd is not None:
        try:
            stream = sd.OutputStream(samplerate=rate, channels=1,
                                     dtype="int16", blocksize=rate // 10)
            stream.start()
            off = 0
            step = rate // 10 * 2
            total = max(len(frames), 1)
            while off < len(frames) and not st["stop"]:
                stream.write(frames[off:off + step])
                off += step
                st["pos"] = min(1.0, off / total)
            if off >= len(frames):
                st["pos"] = 1.0
            stream.stop()
            stream.close()
        except Exception as e:
            st["err"] = "Ошибка вывода звука: " + str(e)[:80]
        return
    # Android: AudioTrack (STREAM_MUSIC) — как выход звонка
    try:
        autoclass, jarray = _jni()
        jb = _JavaBytes(autoclass, jarray)
        AudioTrack = autoclass("android.media.AudioTrack")
        AudioFormat = autoclass("android.media.AudioFormat")
        ch = AudioFormat.CHANNEL_OUT_MONO
        fmt = AudioFormat.ENCODING_PCM_16BIT
        minb = AudioTrack.getMinBufferSize(rate, ch, fmt)
        track = AudioTrack(3, rate, ch, fmt, max(minb, FRAME * 4), 1)
        track.play()
        off = 0
        total = max(len(frames), 1)
        while off < len(frames) and not st["stop"]:
            chunk = frames[off:off + FRAME]
            track.write(jb.playable(chunk), 0, len(chunk))
            off += FRAME
            st["pos"] = min(1.0, off / total)
        if off >= len(frames):
            st["pos"] = 1.0
        track.stop()
        track.release()
    except Exception as e:
        st["err"] = "Ошибка вывода звука: " + str(e)[:80]


# ------------------------------------------------- v2.0.0: HY-DTX / HY-FEC

def _rms_int16(pcm):
    """v2.0.0: RMS int16-сигнала — детектор тишины (VAD) для HY-DTX.

    Чистый Python без numpy: 320-1280 сэмплов на такт, стоимость < 0.05 мс."""
    n = len(pcm) // 2
    if not n:
        return 0
    acc = 0
    for x in array.array("h", pcm):
        acc += x * x
    return int((acc / float(n)) ** 0.5)


def voice_rx_plan(rx_seq, value):
    """v2.0.0: план воспроизведения одного входящего голосового пакета.

    Возвращает (new_seq, blobs):
      blobs — список PCM-кадров В ПРАВИЛЬНОМ ПОРЯДКЕ: сначала кадры
      потерянного такта, восстановленные из FEC-копии "p" (HY-FEC), потом
      текущие кадры "b". Пусто/None — играть нечего (пульс тишины HY-DTX,
      дубликат QoS1, устаревший пакет после переподключения).

    Пакеты БЕЗ поля "s" (собеседник старее v2.0) играются как раньше —
    полная совместимость в обе стороны."""
    if not isinstance(value, dict):
        return rx_seq, None
    try:
        cur = base64.b64decode(str(value.get("b") or ""))
    except Exception:
        cur = b""
    if cur and value.get("z") == 1:
        # v2.6.0: HD Voice по MQTT — кадр сжат zlib, распаковываем здесь
        try:
            cur = zlib.decompress(cur)
        except Exception:
            pass
    raw_s = value.get("s")
    if raw_s is None:
        # старый собеседник: пакет без номера — просто играем
        return rx_seq, ([cur] if cur else None)
    try:
        s = int(raw_s)
    except Exception:
        return rx_seq, ([cur] if cur else None)
    if s <= rx_seq:
        # дубликат QoS1 или пакет, уже сыгранный до переподключения
        return rx_seq, None
    if s == rx_seq + 2 and value.get("p"):
        # ровно один такт потерялся — бесшовно восстанавливаем из FEC-копии
        try:
            prev = base64.b64decode(str(value["p"]))
        except Exception:
            prev = b""
        if prev and value.get("z") == 1:
            try:
                prev = zlib.decompress(prev)
            except Exception:
                pass
        if prev:
            blobs = [prev] + ([cur] if cur else [])
            return s, blobs
    return s, ([cur] if cur else None)


# ---------------------------------------------------------------- выход звука

class _VoiceOut:
    """НЕПРЕРЫВНЫЙ выход: сеть подкидывает кадры (push), плеер тянет ровно
    по такту (pull/next_frame) — и никогда не ждёт и не останавливается.

    • push(pcm): pcm (байты int16, любой размер кратности кадру) режется на
      кадры FRAME и кладётся в очередь; переполнение (JITTER_MAX) —
      выбрасываем САМЫЕ СТАРЫЕ кадры (поздние бесполезны, задержку копить
      нельзя).
    • next_frame(): кадр из очереди, а если он не успел прибыть — PLC:
      последний кадр с затуханием (до 4 кадров), затем тишина. Каждый
      провал увеличивает целевой запас (+2 кадра), 400 кадров ровной сети
      подряд уменьшают его на кадр — задержка подстраивается сама.
    • pull(need): ровно need байт (для колбэков PortAudio с произвольным
      размером блока), остаток хранится до следующего вызова — ни один
      сэмпл не выбрасывается.
    """

    def __init__(self):
        self.q = collections.deque()
        self.target = JITTER_PRIME
        self._last = b"\x00" * FRAME
        self._rem = b""
        self._plc = 0
        self._good = 0
        # v1.9.0: диагностика прерывистости — попадает в ~/hearyou_diag.txt
        self.diag = {"underruns": 0, "plc_ms": 0, "dropped": 0,
                     "max_depth": 0, "target": JITTER_PRIME}

    def push(self, pcm):
        i = 0
        n = len(pcm)
        while i + FRAME <= n:
            self.q.append(pcm[i:i + FRAME])
            i += FRAME
        if i < n:
            tail = pcm[i:]
            self.q.append(tail + b"\x00" * (FRAME - len(tail)))
        while len(self.q) > JITTER_MAX:
            self.q.popleft()
            self.diag["dropped"] += 1
        if len(self.q) > self.diag["max_depth"]:
            self.diag["max_depth"] = len(self.q)

    def next_frame(self):
        if self.q:
            self._good += 1
            if self._good >= 400 and self.target > JITTER_PRIME:
                self.target -= 1
                self._good = 0
            f = self.q.popleft()
            self._last = f
            self._plc = 0
            return f
        # провал: кадр не успел — маскируем, НЕ останавливая поток
        self._good = 0
        self.diag["underruns"] += 1
        if self.target < JITTER_MAX:
            self.target = min(JITTER_MAX, self.target + 2)
        self.diag["target"] = self.target
        if self._plc < 4:
            f = _fade(self._last, self._plc + 1)
            self.diag["plc_ms"] += 20
            self._plc += 1
            return f
        return b"\x00" * FRAME

    def pull(self, need):
        buf = self._rem
        while len(buf) < need:
            buf += self.next_frame()
        self._rem = buf[need:]
        return buf[:need]


# ---------------------------------------------------------------- вход звука

class _MicBuf:
    """Вход: сырые блоки захвата (переменной длины) → read() выдаёт РОВНО
    один кадр FRAME (20 мс). Хвост кадра хранится до следующего вызова —
    данные capture'а никогда не выбрасываются посередине.
    read() ждёт не дольше 1 с, затем подставляет тишину: такт отправки
    (_mic_loop) не ломается даже если захват на мгновение замолчал."""

    def __init__(self):
        self._in_q = collections.deque()
        self._in_buf = b""

    def _push_in(self, raw):
        if raw:
            self._in_q.append(raw)

    def read(self):
        deadline = time.time() + 1.0
        buf = self._in_buf
        while len(buf) < FRAME:
            try:
                buf += self._in_q.popleft()
            except IndexError:
                if time.time() >= deadline:
                    break
                time.sleep(0.004)
        self._in_buf = buf[FRAME:]
        if len(buf) >= FRAME:
            return buf[:FRAME]
        return b"\x00" * FRAME          # тишина вместо ошибки — такт цел

    def try_read(self):
        buf = self._in_buf
        while len(buf) < FRAME:
            try:
                buf += self._in_q.popleft()
            except IndexError:
                self._in_buf = b""
                return None
        self._in_buf = buf[FRAME:]
        return buf[:FRAME]


# ---------------------------------------------------------------- ПК: sounddevice

class _SDAudio(_MicBuf):
    """ПК: sounddevice в callback-режиме с жёсткой привязкой к устройствам.

    v2.0.1: исправлена ошибка «Error querying device -1» — когда в Windows не
    назначено устройство по умолчанию, RawInputStream/RawOutputStream падают
    при попытке открыть «-1». Порядок выбора устройства:
      1) устройство из настроек (экран «Настройки» → «Связь»); если выбранное
         устройство занято или не поддерживает 16000 Гц — откат на дефолт;
      2) устройство по умолчанию (для систем, где оно назначено);
      3) перебор всех устройств нужного направления.
    v1.9.0: колбэки PortAudio НИКОГДА не блокируются и не ходят в Python-
    очереди с ожиданием — захват сам складывает данные, воспроизведение
    само забирает из _VoiceOut (pull(need) переклеивает произвольные блоки
    в кадры FRAME без потерь).
    """

    DEVICE_IN = None     # индекс из настроек; None — устройство по умолчанию
    DEVICE_OUT = None

    @classmethod
    def apply_settings(cls, config):
        ad = (config or {}).get("audio_devices") or {}

        def _idx(v):
            try:
                v = int(v)
            except Exception:
                return None
            return v if v >= 0 else None

        cls.DEVICE_IN = _idx(ad.get("in", -1))
        cls.DEVICE_OUT = _idx(ad.get("out", -1))

    def __init__(self):
        import sounddevice as sd
        _MicBuf.__init__(self)
        self._out = _VoiceOut()
        self.diag = self._out.diag
        self._in = self._open_input(sd)
        self._out_s = self._open_output(sd)
        self._in.start()
        self._out_s.start()

    @staticmethod
    def _devices(sd, direction):
        out = []
        try:
            for i, info in enumerate(sd.query_devices()):
                if direction == "in" and info.get("max_input_channels", 0) > 0:
                    out.append(i)
                elif direction == "out" and info.get("max_output_channels", 0) > 0:
                    out.append(i)
        except Exception:
            pass
        return out

    @staticmethod
    def _mk_stream(sd, cls, device, rate, cb, blocksize):
        return cls(samplerate=rate, blocksize=blocksize, channels=1,
                   dtype="int16", device=device, callback=cb)

    def _open_input(self, sd):
        scan = self._devices(sd, "in")
        err = None
        cand = ([self.DEVICE_IN] if self.DEVICE_IN is not None else []) + \
               [None] + [d for d in scan if d != self.DEVICE_IN]
        for dev in cand:
            try:
                return self._mk_stream(sd, sd.RawInputStream, dev, RATE,
                                       self._in_cb, CHUNK)
            except Exception as e:
                err = e
                print("Ошибка открытия МИКРОФОНА (устройство %s): %s" % (dev, e))
        raise AudioError("Не удалось открыть микрофон: %s" % err)

    def _open_output(self, sd):
        scan = self._devices(sd, "out")
        err = None
        cand = ([self.DEVICE_OUT] if self.DEVICE_OUT is not None else []) + \
               [None] + [d for d in scan if d != self.DEVICE_OUT]
        for dev in cand:
            try:
                return self._mk_stream(sd, sd.RawOutputStream, dev, RATE,
                                       self._out_cb, CHUNK)
            except Exception as e:
                err = e
                print("Ошибка открытия ДИНАМИКОВ (устройство %s): %s" % (dev, e))
        raise AudioError("Не удалось открыть динамики: %s" % err)

    def _in_cb(self, indata, frames, time_info, status):
        if frames > 0:
            self._push_in(bytes(indata))

    def _out_cb(self, outdata, frames, time_info, status):
        outdata[:] = self._out.pull(frames * 2)

    def play(self, pcm):
        self._out.push(pcm)

    def close(self):
        for s in (self._in, self._out_s):
            try:
                s.stop()
                s.close()
            except Exception:
                pass

# ---------------------------------------------------------------- Android: pyjnius

_JNI_CACHE = {}


def _jni():
    """Лениво грузим pyjnius БЕЗ статических импортов (jnius есть только
    внутри Pydroid 3, поэтому на ПК PyCharm ругался «Unresolved reference»
    на строки `from jnius import ...` — теперь таких строк нет вообще).

    pyjnius >= 1.6 прячет класс jarray: его нет в __all__ модуля jnius.jnius,
    поэтому `from jnius import jarray` падает (ровно та ошибка, что была на
    телефоне: «cannot import name 'jarray' from 'jnius'»). Достаём jarray
    напрямую из скомпилированного модуля; если и это не сработало — вернём
    None, и байтовые буферы сделаем через java.lang.reflect.

    Возвращает (autoclass, jarray|None). Бросает исключение, если pyjnius
    недоступен совсем (не Android).
    """
    if "autoclass" in _JNI_CACHE:
        return _JNI_CACHE["autoclass"], _JNI_CACHE["jarray"]
    j = importlib.import_module("jnius")
    autoclass = j.autoclass
    try:
        jarray = importlib.import_module("jnius.jnius").jarray
    except Exception:
        jarray = getattr(j, "jarray", None)   # старые pyjnius
    _JNI_CACHE["autoclass"] = autoclass
    _JNI_CACHE["jarray"] = jarray
    return autoclass, jarray


class _JavaBytes:
    """Буферы byte[] для AudioRecord/AudioTrack без привязки к версии pyjnius.

    С jarray:   jarray("b")(n) — java-массив, rec.read() пишет прямо в него.
    Без jarray: массив создаём через java.lang.reflect.Array.newInstance,
                а данные забираем копией через java.util.Arrays.copyOf.
    """

    def __init__(self, autoclass, jarray):
        self._jarray = jarray
        self._Refl = self._ByteCls = self._Arrays = None
        if jarray is None:
            Byte = autoclass("java.lang.Byte")
            self._Refl = autoclass("java.lang.reflect.Array")
            self._ByteCls = Byte.TYPE
            self._Arrays = autoclass("java.util.Arrays")

    def make(self, n):
        if self._jarray is not None:
            return self._jarray("b")(n)
        return self._Refl.newInstance(self._ByteCls, n)

    def captured(self, buf, got):
        """bytes из буфера после rec.read(buf, 0, n, 0)."""
        if self._jarray is not None:
            return bytes((x & 0xFF) for x in buf[:got])
        raw = self._Arrays.copyOf(buf, got)
        if isinstance(raw, (bytes, bytearray)):
            return bytes(raw)
        return bytes((x & 0xFF) for x in raw)

    def playable(self, data):
        """аргумент для track.write(...); bytes pyjnius сам конвертирует в byte[]."""
        if self._jarray is None:
            return data
        arr = self._jarray("b")(len(data))
        for i, b in enumerate(data):
            arr[i] = b - 256 if b > 127 else b
        return arr


def _android_perm_hint():
    """Android 6.0+: проверяем RECORD_AUDIO и просим его, если нет.

    Возвращает None, если разрешение есть/неизвестно (пробуем микрофон как есть),
    или текст-подсказку, если разрешения точно нет (мы уже показали системный
    диалог или показать его не смогли).

    ВАЖНО: даже без разрешения звонок не ломается — воспроизведение (слышать
    собеседника) работает, а микрофон подключится после «Разрешить» благодаря
    авто-повтору в звонке.
    """
    perm = "android.permission.RECORD_AUDIO"
    activity = None
    # Pydroid 3 — это НЕ Kivy-активити org.kivy.android.PythonActivity,
    # поэтому пробуем несколько известных вариантов:
    for cls, attr in (("org.kivy.android.PythonActivity", "mActivity"),
                      ("ru.iiec.pydroid3.PydroidActivity", "mActivity"),
                      ("ru.iiec.pydroid3.MainActivity", "mActivity")):
        try:
            autoclass, _ja = _jni()
            activity = getattr(autoclass(cls), attr, None)
        except Exception:
            activity = None
        if activity is not None:
            break
    if activity is None:
        # не нашли активити — проверить/запросить нечем, пробуем микрофон как есть
        return None
    try:
        if activity.checkSelfPermission(perm) == 0:
            return None   # разрешение есть
    except Exception:
        return None   # старый Android (< 6.0) — разрешения выдаются при установке
    # Проверяем, заявлено ли RECORD_AUDIO в манифесте приложения. Android
    # молча отклоняет запрос разрешения, которого НЕТ в манифесте: ни диалога,
    # ни переключателя «Микрофон» в настройках. У самого Pydroid 3 записи
    # аудио в манифесте нет — её добавляет плагин IIEC с Google Play.
    declared = None
    try:
        pm = activity.getPackageManager()
        GET_PERMISSIONS = 0x00000040   # PackageManager.GET_PERMISSIONS
        pi = pm.getPackageInfo(activity.getPackageName(), GET_PERMISSIONS)
        req = pi.requestedPermissions
        if req is not None:
            declared = perm in list(req)
    except Exception:
        declared = None
    if declared is False:
        return ("Микрофон недоступен: у Pydroid 3 нет разрешения на запись аудио. "
                "Установи из Google Play бесплатный «Pydroid permissions plugin» "
                "(разработчик IIEC), перезапусти Pydroid 3 и снова позвони — "
                "появится окно «Разрешить микрофон». Слышать собеседника можно и сейчас")
    # разрешение в манифесте есть, но не выдано — показываем системный диалог
    # (Android запомнит ответ, и в настройках приложения появится переключатель)
    try:
        activity.requestPermissions([perm], 4242)
    except Exception:
        pass
    return ("Нужно разрешение на микрофон: нажми «Разрешить» в окне Android. "
            "Звук подключится сам, звонок можно не завершать")


class _AndroidAudio(_MicBuf):
    """Микрофон+звук через pyjnius. Если микрофон недоступен (нет разрешения) —
    НЕ падаем: работаем в режиме «слышу, но не говорю», а ретрай-цикл звонка
    подключит микрофон, как только пользователь нажмёт «Разрешить».

    v1.9.0: воспроизведение — НЕПРЕРЫВНЫЙ поток. Отдельный поток тянет из
    _VoiceOut ровно по кадру 20 мс и пишет в AudioTrack (режим стриминга,
    write() сам держит такт). Поток НИКОГДА не останавливается и не копится
    заново: если сеть задержала кадры — PLC внутри _VoiceOut маскирует провал,
    и звук не «проваливается» после каждой паузы."""

    def __init__(self):
        autoclass, jarray = _jni()
        self._jb = _JavaBytes(autoclass, jarray)
        self._run = True
        _MicBuf.__init__(self)
        self._out = _VoiceOut()
        self.diag = self._out.diag
        self.mic_error = _android_perm_hint()
        AudioRecord = autoclass("android.media.AudioRecord")
        AudioTrack = autoclass("android.media.AudioTrack")
        AudioFormat = autoclass("android.media.AudioFormat")
        # AudioSource достаём ОТДЕЛЬНЫМ классом: обращение
        # MediaRecorder.AudioSource.MIC на части версий pyjnius падает с
        # «no attribute mNativeMediaRecorder» (jnius разворачивает ВСЕ
        # статические поля класса, включая приватные). Внутренний класс
        # MediaRecorder$AudioSource это обходит. VOICE_COMMUNICATION == 7:
        # в отличие от MIC (6) не включает агрессивное подавление,
        # которое глушит голос в VoIP-звонках на части телефонов.
        try:
            AudioSource = autoclass("android.media.MediaRecorder$AudioSource")
            mic_src = AudioSource.VOICE_COMMUNICATION
        except Exception:
            mic_src = 7   # MediaRecorder.AudioSource.VOICE_COMMUNICATION
        ch_in = AudioFormat.CHANNEL_IN_MONO
        ch_out = AudioFormat.CHANNEL_OUT_MONO
        fmt = AudioFormat.ENCODING_PCM_16BIT
        # --- вывод (критично: без него не услышим собеседника) ---
        # HD Voice: пробуем 16000 Гц; старые устройства открываем на 8000 Гц
        # с интерполяцией x2 в _play_loop — протокол и второй абонент не меняются.
        self._out_rate = RATE
        min_out = 0
        for r in (RATE, RATE // 2):
            try:
                min_out = AudioTrack.getMinBufferSize(r, ch_out, fmt)
            except Exception:
                min_out = 0
            if min_out > 0:
                self._out_rate = r
                break
        if min_out <= 0:
            raise AudioError("Android: аудиовыход недоступен (minBufferSize)")
        # STREAM_MUSIC=3 — громкость медиа (STREAM_VOICE_CALL часто на нуле).
        # Пытаемся дважды: со стандартным и с увеличенным буфером (часть
        # устройств с Mali не стартует с буфером впритык).
        track = None
        for buf in (max(min_out, FRAME * 4), min_out * 4):
            try:
                t = AudioTrack(3, self._out_rate, ch_out, fmt, buf, 1)
            except Exception:
                continue
            if t.getState() == 1:   # STATE_INITIALIZED
                track = t
                break
        if track is None:
            raise AudioError("Android: аудиовыход не инициализирован")
        self._track = track
        # Строгая проверка getPlayState() ненадёжна: на части устройств она
        # возвращает не PLAYSTATE_PLAYING сразу после play() (или даже вообще
        # не меняется), хотя write() работает нормально. Поэтому: пробуем
        # play() дважды и судим о выводе по ФАКТИЧЕСКОЙ записи в трек.
        try:
            self._track.play()
        except Exception:
            time.sleep(0.05)
            try:
                self._track.play()
            except Exception:
                pass
        ok_out = True
        try:
            # короткий пробный кадр (20 мс тишины = 640 байт): в буфер
            # >= 3200 байт помещается без блокировки; если write вернул
            # ошибку — вывод действительно мёртв
            probe = bytes(FRAME)
            w = self._track.write(probe, 0, len(probe))
            if isinstance(w, int) and w < 0:
                ok_out = False
        except Exception:
            ok_out = False
        if not ok_out:
            raise AudioError("Android: вывод звука не работает (write)")
        # --- захват микрофона (не критичен: попробуем ещё раз позже) ---
        self._rec = None
        self._in_rate = RATE
        try:
            min_in = 0
            for r in (RATE, RATE // 2):
                try:
                    min_in = AudioRecord.getMinBufferSize(r, ch_in, fmt)
                except Exception:
                    min_in = 0
                if min_in > 0:
                    self._in_rate = r
                    break
            if min_in <= 0:
                raise AudioError("minBufferSize <= 0")
            rec = AudioRecord(mic_src, self._in_rate, ch_in,
                              fmt, max(min_in, FRAME * 4))
            if rec.getState() != 1:   # STATE_UNINITIALIZED
                raise AudioError("AudioRecord не инициализирован "
                                 "(нет разрешения?)")
            rec.startRecording()
            if rec.getRecordingState() != 3:   # RECORDSTATE_RECORDING
                raise AudioError("запись не запустилась (нет разрешения?)")
            self._rec = rec
            self.mic_error = None
        except Exception as e:
            self._rec = None
            hint = self.mic_error or ""
            self.mic_error = ((hint + " " if hint else "")
                              + "Микрофон сейчас недоступен: " + str(e)[:80])
        if self._rec is not None:
            threading.Thread(target=self._capture_loop, daemon=True).start()
        threading.Thread(target=self._play_loop, daemon=True).start()

    def _capture_loop(self):
        # читаем ровно один кадр 20 мс за раз: read() у AudioRecord считает
        # БАЙТЫ, и кадр отправки совпадает с кадром захвата — без
        # «полускоростного» голоса и лишней переклейки.
        # Если запись открыта на 8000 Гц — читаем вдвое меньше байт (те же
        # 20 мс) и интерполируем x2 до 16000 Гц (_up2).
        jb = self._jb
        n = FRAME if self._in_rate == RATE else FRAME // 2
        buf = jb.make(n)
        while self._run:
            try:
                got = self._rec.read(buf, 0, n, 0)   # 0 = READ_BLOCKING
            except Exception:
                time.sleep(0.05)
                continue
            if got <= 0:
                time.sleep(0.01)
                continue
            try:
                raw = jb.captured(buf, got)
                if self._in_rate != RATE:
                    raw = _up2(raw)
                self._push_in(raw)
            except Exception:
                time.sleep(0.01)

    def _play_loop(self):
        # НЕПРЕРЫВНОЕ воспроизведение: тянем из _VoiceOut кадр за кадром.
        # pull() мгновенно выдаёт либо реальный кадр, либо PLC/тишину, поэтому
        # поток никогда не ждёт сеть; write() в стриминговом AudioTrack сам
        # держит такт 20 мс, упираясь в свой внутренний буфер.
        # Если трек открыт на 8000 Гц — децимируем x2 (_down2) перед write().
        jb = self._jb
        while self._run:
            try:
                pcm = self._out.pull(FRAME)
                if self._out_rate != RATE:
                    pcm = _down2(pcm)
                self._track.write(jb.playable(pcm), 0, len(pcm))
            except Exception:
                time.sleep(0.02)

    def read(self):
        if self._rec is None:
            # микрофона нет — цикл звонка в это время шлёт keepalive и ждёт
            # ретрай: как только разрешение дадут, микрофон подключится
            raise AudioError(self.mic_error or "Микрофон недоступен")
        return _MicBuf.read(self)

    def play(self, pcm):
        self._out.push(pcm)

    def close(self):
        self._run = False
        try:
            if self._rec is not None:
                self._rec.stop()
                self._rec.release()
        except Exception:
            pass
        try:
            self._track.stop()
            self._track.release()
        except Exception:
            pass


# ---------------------------------------------------------------- выбор бэкенда

def get_audio():
    try:
        import sounddevice  # noqa: F401
    except Exception:
        sounddevice = None
    if sounddevice is not None:
        try:
            return _SDAudio()
        except Exception as e:
            # sounddevice есть, но звук не открылся (микрофон занят/нет устройства)
            raise AudioError("ПК: звук не открылся: " + str(e)[:140])
    try:
        _jni()
        jnius_ok = True
    except Exception:
        jnius_ok = False
    if jnius_ok:
        try:
            return _AndroidAudio()
        except AudioError:
            raise          # точная причина — покажем её в карточке звонка
        except Exception as e:
            raise AudioError("Android: аудио не открылось: " + str(e)[:140])
    raise AudioError("Нет звука. ПК: pip install sounddevice. "
                     "Android: разреши Pydroid 3 доступ к микрофону "
                     "в настройках Android")
# ----------------------------------------------------------------------
# ДИЗАЙН-СИСТЕМА
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — дизайн-система: палитра, скруглённые кнопки, поля, аватары,
# статусы, пузыри сообщений. Все визуальные примитивы собраны здесь.




# ---------------------------------------------------------------- палитра

# v2.8.0: редизайн — нейтральная тёмная база + фиолетовый primary
BG = (0.0706, 0.0784, 0.0941, 1)      # #121418 фон окна
SURFACE = (0.098, 0.1098, 0.1333, 1)  # #191C22 шапка, панель ввода, drawer
CARD = (0.1216, 0.1373, 0.1686, 1)    # #1F232B карточки, строки списка чатов
FIELD = (0.1451, 0.1647, 0.2039, 1)   # #252A34 поля ввода в покое
FIELD_FOCUS = (0.1765, 0.2, 0.251, 1)  # #2D3340 поле в фокусе
ICON_BG = (0.1529, 0.1725, 0.2118, 1)  # #272C36 круглые кнопки-иконки
ACCENT_BTN = (0.4863, 0.4196, 0.9412, 1)   # #7C6BF0 primary (фиолетовый)
ACCENT_HOVER = (0.5451, 0.4863, 0.9647, 1)  # #8B7CF6 нажатие на primary
GREEN_BTN = (0.2902, 0.8706, 0.502, 1)     # #4ADE80 позвонить / ответить
RED_BTN = (0.9725, 0.4431, 0.4431, 1)      # #F87171 завершить / удалить
GRAY_BTN = (0.2275, 0.2549, 0.3137, 1)     # #3A4150 mute, второстепенные
ROW = (1, 1, 1, 0.03)                 # #FFFFFF08 строка списка
ROW_ACTIVE = (0.1373, 0.1608, 0.2902, 1)   # #23294A выбранный чат
ONLINE_DOT = (0.2902, 0.8706, 0.502, 1)    # #4ADE80 точка «в сети»
OFFLINE_DOT = (0.4196, 0.4471, 0.502, 1)   # #6B7280 точка «не в сети»
TXT = (0.9059, 0.9176, 0.9373, 1)     # #E7EAEF основной текст
TXT_MUTED = (0.5412, 0.5725, 0.6353, 1)    # #8A92A2 превью, подписи
HINT_COL = (0.3529, 0.3843, 0.4471, 1)     # #5A6272 плейсхолдеры
BUBBLE_MINE = (0.4275, 0.3608, 0.9608, 1)  # #6D5CF5 фон своего пузыря
BUBBLE_THEIR = (0.149, 0.1686, 0.2118, 1)  # #262B36 фон чужого пузыря
BUBBLE_TIME_MINE = (1, 1, 1, 0.70)         # время в своём
BUBBLE_TIME_THEIR = (0.5412, 0.5725, 0.6353, 1)  # время в чужом


# ---------------------------------------------------------------- поля/кнопки

class HintInput(TextInput):
    """TextInput со СВОЕЙ подсказкой вместо родного hint_text.

    Родной hint_text в Kivy+SDL2 на части систем (в том числе Windows)
    рисуется одним символом «?» вместо текста — подсказка просто не
    доезжает до текстуры. Обычный Label тот же текст печатает нормально,
    поэтому подсказку рисуем сами: Label-ребёнок, который виден только
    когда поле пустое и не в фокусе.
    """

    def __init__(self, **kw):
        hint = kw.pop("hint_text", "") or ""
        super(HintInput, self).__init__(**kw)
        self.hint_text = ""  # родную подсказку отключаем совсем
        self._hint_lbl = Label(text=hint, halign="left", valign="middle",
                               color=HINT_COL, font_size=self.font_size,
                               size_hint=(None, None),
                               size=(self.width, self.height))
        self.add_widget(self._hint_lbl)
        self.bind(pos=self._hint_sync, size=self._hint_sync,
                  text=self._hint_show, focus=self._hint_show,
                  font_size=self._hint_font)
        self._hint_sync()
        self._hint_show()

    def _hint_sync(self, *a):
        # padding у TextInput всегда разворачивается в 4 значения
        px, pt, pr, pb = (list(self.padding) + [0, 0, 0, 0])[:4]
        self._hint_lbl.size = (max(self.width - px - pr, dp(10)),
                               max(self.height - pt - pb, dp(10)))
        self._hint_lbl.pos = (self.x + px, self.y + pb)
        self._hint_lbl.text_size = (self._hint_lbl.width, None)

    def _hint_show(self, *a):
        self._hint_lbl.opacity = 1 if (not self.text and not self.focus) else 0

    def _hint_font(self, *a):
        self._hint_lbl.font_size = self.font_size
        self._hint_sync()


def styled_input(**kw):
    """Поле ввода со скруглённым фоном и подсветкой при фокусе."""
    kw.setdefault("multiline", False)
    kw.setdefault("font_size", dp(15))
    kw.setdefault("background_normal", "")
    kw.setdefault("background_active", "")
    kw.setdefault("background_disabled_normal", "")
    kw.setdefault("background_color", (0, 0, 0, 0))
    kw.setdefault("foreground_color", TXT)
    kw.setdefault("cursor_color", ACCENT_BTN)
    kw.setdefault("hint_text_color", HINT_COL)
    kw.setdefault("padding", [dp(14), dp(12)])
    kw.setdefault("write_tab", False)
    ti = HintInput(**kw)
    with ti.canvas.before:
        ti._bg_col = Color(*FIELD)
        ti._bg = RoundedRectangle(pos=ti.pos, size=ti.size,
                                  radius=[dp(12)] * 4)
        # v3.1.0: ВАЖНО. Текст рисуется прямоугольниками с текстурой БЕЗ своей
        # Color-инструкции (в Kivy 2.3.x foreground_color в коде отрисовки не
        # используется). Последний активный Color в canvas.before окрашивает и
        # текстуру текста: без этого Color текст умножался на цвет поля
        # (FIELD) и становился невидимым. Держим Color(foreground) последним.
        ti._fg_col = Color(*ti.foreground_color)
    ti.bind(pos=lambda i, p: setattr(i._bg, "pos", p),
            size=lambda i, s: setattr(i._bg, "size", s),
            foreground_color=lambda i, c: setattr(i._fg_col, "rgba", c))

    def _focus(i, val):
        i._bg_col.rgba = FIELD_FOCUS if val else FIELD
    ti.bind(focus=_focus)
    return ti


class RoundButton(Button):
    """Кнопка со скруглённым фоном.

    ВАЖНО: у Kivy-кнопки есть своя белая текстура-подложка, которую она
    рисует ПОВЕРХ canvas.before и красит через background_color. Поэтому
    родная background_color всегда прозрачная, а видимый цвет живёт в
    свойстве fill — иначе получается белый квадрат с невидимым текстом.
    """

    fill = ListProperty(ACCENT_BTN)

    def __init__(self, radius=12, **kw):
        kw["background_color"] = (1, 1, 1, 0)
        super(RoundButton, self).__init__(**kw)
        self.background_normal = ""
        self.background_down = ""
        self.background_disabled_normal = ""
        r = [dp(radius)] * 4
        with self.canvas.before:
            self._bg_col = Color(*self.fill)
            self._bg = RoundedRectangle(pos=self.pos, size=self.size,
                                        radius=r)
        self._hover = False
        # v2.8.1: hover-подсветка только на ПК (на телефоне мыши нет)
        try:
            if not is_phone():
                Window.bind(mouse_pos=self._on_mouse_pos)
        except Exception:
            pass
        self.bind(pos=lambda i, p: setattr(self._bg, "pos", p),
                  size=lambda i, s: setattr(self._bg, "size", s),
                  fill=self._apply_fill,
                  state=lambda i, s: self._apply_fill())

    def _on_mouse_pos(self, win, pos):
        if self.parent is None or self.disabled:
            return
        try:
            inside = self.collide_point(*self.to_widget(pos[0], pos[1],
                                                        relative=True))
        except Exception:
            return
        if inside != self._hover:
            self._hover = inside
            self._apply_fill()

    def _apply_fill(self, *a):
        c = self.fill
        if self.state == "down":
            # v2.8.0: нажатие светлеет (ACCENT_HOVER), а не темнеет
            self._bg_col.rgba = (min(1.0, c[0] * 1.12 + 0.03),
                                 min(1.0, c[1] * 1.12 + 0.03),
                                 min(1.0, c[2] * 1.12 + 0.03), c[3])
        elif getattr(self, "_hover", False) and not self.disabled:
            # v2.8.1: лёгкая подсветка при наведении мыши (ПК)
            self._bg_col.rgba = (min(1.0, c[0] * 1.06 + 0.02),
                                 min(1.0, c[1] * 1.06 + 0.02),
                                 min(1.0, c[2] * 1.06 + 0.02), c[3])
        else:
            self._bg_col.rgba = (c[0], c[1], c[2], c[3])


def styled_button(text, color, **kw):
    kw.setdefault("color", (1, 1, 1, 1))
    kw.setdefault("bold", True)
    kw.setdefault("font_size", dp(14))
    return RoundButton(text=text, fill=color, **kw)


def icon_button(text, color=ICON_BG, width=None, font=None):
    """Круглая кнопка-иконка для шапки."""
    kw = dict(size_hint=(None, 1), width=dp(48), font_size=dp(20),
              radius=dp(15), fill=color)
    if width:
        kw["width"] = dp(width)
    if font:
        kw["font_size"] = dp(font)
    return RoundButton(text=text, **kw)


def gear_button(size=48):
    """Круглая кнопка настроек. Текст надежнее кастомных линий на Android:
    векторный рендер через Line в Pydroid 3 не отрисовывается, а «...»
    гарантированно есть в любом шрифте."""
    b = icon_button("...", width=size, font=20)
    b.size_hint_y = None
    b.height = dp(size)
    return b


# ---------------------------------------------------------------- подписи

def status_label():
    lb = Label(markup=True, halign="left", valign="middle",
               color=TXT_MUTED, font_size=dp(12), size_hint_y=None)
    lb.bind(width=lambda i, w: setattr(i, "text_size", (w, None)),
            texture_size=lambda i, ts: setattr(
                i, "height", max(ts[1], dp(14)) + dp(2)))
    return lb


def hint_label(text):
    lb = Label(markup=True, halign="center", valign="middle",
               color=TXT_MUTED, font_size=dp(13), text=text)
    lb.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
    return lb


def divider():
    """Тонкая линия-разделитель."""
    w = Widget(size_hint=(1, None), height=dp(1))
    with w.canvas:
        Color(1, 1, 1, 0.05)
        w._ln = Rectangle(pos=w.pos, size=w.size)
    w.bind(pos=lambda i, p: setattr(i._ln, "pos", p),
           size=lambda i, s: setattr(i._ln, "size", s))
    return w


# ---------------------------------------------------------------- аватары

AV_COLORS = [(0.4863, 0.4196, 0.9412, 1),   # #7C6BF0 violet (primary)
             (0.0549, 0.6471, 0.9137, 1),   # #0EA5E9 sky
             (0.9608, 0.6196, 0.0431, 1),   # #F59E0B amber
             (0.9255, 0.2824, 0.6, 1),      # #EC4899 pink
             (0.0784, 0.7216, 0.651, 1),    # #14B8A6 teal
             (0.9765, 0.451, 0.0863, 1)]    # #F97316 orange


def nick_color(nick):
    if not nick:
        return AV_COLORS[0]
    return AV_COLORS[int(md5(nick.encode("utf-8")).hexdigest(), 16) % len(AV_COLORS)]


def avatar_label(nick, d, online=None):
    """Кружок-аватар с первой буквой ника.

    online=None — без точки, True/False — точка «в сети» внизу справа.
    Позиция круга привязана к виджету (иначе Kivy рисует его в углу).
    """
    root = FloatLayout(size_hint=(None, None), size=(d, d))
    dd = max(d * 0.26, dp(11))
    with root.canvas:
        _av_col = Color(*nick_color(nick))
        circ = Ellipse(size=(d, d), pos=root.pos)
        dot = None
        if online is not None:
            Color(*(ONLINE_DOT if online else OFFLINE_DOT))
            dot = Ellipse(size=(dd, dd))
    root._av_col = _av_col  # v3.0.0: цвет можно менять извне (свой аватар)

    def _sync(i, _v=None):
        circ.pos = i.pos
        if dot is not None:
            dot.pos = (i.x + d - dd * 0.82, i.y - dd * 0.18)
    root.bind(pos=_sync, size=_sync)

    # v3.1.1: pos_hint обязателен — без него метка остаётся в (0,0) ОКНА,
    # а не внутри кружка (FloatLayout двигает детей только по pos_hint).
    lb = Label(text=(nick or "")[:1].upper(), bold=True,
               color=(1, 1, 1, 1), font_size=int(d * 0.42),
               size_hint=(1, 1), pos_hint={"x": 0, "y": 0})
    root.add_widget(lb)
    return root


def photo_avatar(core, d, online=None):
    """v3.1.0: круглая фото-аватарка из CoreImage (+ точка online как в avatar_label)."""
    root = FloatLayout(size_hint=(None, None), size=(d, d))
    tex = getattr(core, "texture", None)
    dd = max(d * 0.26, dp(11))
    with root.canvas:
        _av_col = Color(*AV_COLORS[0])
        if tex is not None:
            circ = Ellipse(texture=tex, size=(d, d), pos=root.pos)
        else:
            circ = Ellipse(size=(d, d), pos=root.pos)
        dot = None
        if online is not None:
            Color(*(ONLINE_DOT if online else OFFLINE_DOT))
            dot = Ellipse(size=(dd, dd))
    root._av_col = _av_col

    def _sync(i, _v=None):
        circ.pos = i.pos
        if dot is not None:
            dot.pos = (i.x + d - dd * 0.82, i.y - dd * 0.18)
    root.bind(pos=_sync, size=_sync)
    return root


def _avatar_square_jpeg(path, size=256, quality=85):
    """v3.1.0: квадратный JPEG для аватара (центр-кроп). Без PIL — сырой файл."""
    try:
        import PIL.Image as PILImage
    except Exception:
        PILImage = None
    if PILImage is not None:
        im = PILImage.open(path).convert("RGB")
        w, h = im.size
        side = min(w, h)
        im = im.crop(((w - side) // 2, (h - side) // 2,
                      (w + side) // 2, (h + side) // 2)).resize((size, size))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=quality)
        return buf.getvalue()
    if not str(path).lower().endswith((".jpg", ".jpeg")):
        raise RuntimeError("для этого формата нужен Pillow")
    with open(path, "rb") as f:
        return f.read()


def my_prof_payload():
    """v3.1.0: своё фото+описание для синхронизации профиля с пиром."""
    bio = str(load_json(CONFIG_PATH, {}).get("bio") or "")[:600]
    av = b""
    try:
        with open(AVATAR_PATH, "rb") as f:
            av = f.read(200000)
    except Exception:
        av = b""
    if len(av) > 120000:
        av = b""
    return {"h": md5(bio.encode("utf-8") + av).hexdigest(),
            "bio": bio,
            "av": base64.b64encode(av).decode("ascii") if av else ""}


def card_bg(w, radius=(14,), color=CARD):
    """Скруглённая тёмная подложка под карточку."""
    with w.canvas.before:
        Color(*color)
        w._bg_rect = RoundedRectangle(pos=w.pos, size=w.size,
                                      radius=[dp(r) for r in radius])
    w.bind(pos=lambda i, p: setattr(i._bg_rect, "pos", p),
           size=lambda i, s: setattr(i._bg_rect, "size", s))


# ---------------------------------------------------------------- затемнение

class Scrim(Widget):
    """Полупрозрачная заглушка на весь экран; тап по ней вызывает cb."""

    def __init__(self, cb=None, **kw):
        super(Scrim, self).__init__(**kw)
        self.cb = cb
        with self.canvas:
            Color(0, 0, 0, 0.55)
            self._rect = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=lambda i, p: setattr(i._rect, "pos", p),
                  size=lambda i, s: setattr(i._rect, "size", s))

    def on_touch_down(self, touch):
        # v3.1.3: прокрутка колеса мыши в Kivy приходит как touch
        # (is_mouse_scrolling, button=scrollup/scrolldown) — раньше она
        # закрывала модальные окна («Настройки», «Установить фото»).
        if getattr(touch, "is_mouse_scrolling", False):
            return False
        if self.cb and self.collide_point(*touch.pos):
            self.cb()
            return True
        return super(Scrim, self).on_touch_down(touch)


# ---------------------------------------------------------------- пузыри

class BubbleRow(BoxLayout):
    """Строка сообщения: пузырь с текстом и временем.

    Пузырь растёт до 72% ширины окна, потом текст переносится.
    Хвостик пузыря зависит от стороны (моё/чужое).
    """

    def __init__(self, text, mine, ts=0.0, grouped=False, **kw):
        super(BubbleRow, self).__init__(
            orientation="vertical", size_hint_y=None,
            padding=[dp(10), 0 if grouped else dp(2)], **kw)
        self.mine = mine
        self.voice_ts = (float(ts)
                         if ts and str(text or "").startswith(VM_PREFIX)
                         else None)
        body = esc(clean_text(text or ""))
        when = ""
        if ts:
            try:
                when = time.strftime("%H:%M", time.localtime(ts))
            except Exception:
                when = ""

        bg = BUBBLE_MINE if mine else BUBBLE_THEIR
        fg = (1, 1, 1, 1) if mine else TXT
        tc = BUBBLE_TIME_MINE if mine else BUBBLE_TIME_THEIR
        radius = ([dp(18), dp(18), dp(18), dp(5)] if mine
                  else [dp(18), dp(18), dp(5), dp(18)])

        self._vm_bars = []
        self._vm_btn = None
        self._vm_ev = None
        if self.voice_ts is not None:
            self._lb = None
        else:
            self._lb = Label(text=body, markup=True, color=fg, halign="left",
                             valign="middle", font_size=dp(15),
                             size_hint=(None, None), size=(dp(30), dp(20)))
            self._lb.bind(texture_size=self._fit)

        self._tl = Label(text=when, markup=True,
                         color=tc, font_size=dp(10),
                         halign="right", valign="middle",
                         size_hint=(1, None), height=dp(14))
        self._tl.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))

        if self.voice_ts is not None:
            # v2.7.1: ГС в стиле Telegram — play/pause + волна + длительность
            bw = min(max(Window.width * 0.72 - dp(80), dp(170)), dp(250))
            self.bubble = BoxLayout(orientation="vertical",
                                    size_hint=(None, None),
                                    size=(bw, dp(54)),
                                    padding=[dp(10), dp(6)], spacing=dp(2))
            with self.bubble.canvas.before:
                Color(*bg)
                self._rect = RoundedRectangle(pos=self.bubble.pos,
                                              size=self.bubble.size,
                                              radius=radius)
            rect = self._rect
            self.bubble.bind(pos=lambda i, p: setattr(rect, "pos", p),
                             size=lambda i, s: setattr(rect, "size", s))
            vrow = BoxLayout(orientation="horizontal", spacing=dp(8))
            self._vm_btn = RoundButton(
                text="\u25b6", font_size=dp(14), color=(1, 1, 1, 1),
                fill=(1, 1, 1, 0.20), size_hint=(None, 1), width=dp(34),
                radius=dp(11))
            self._vm_btn.bind(on_release=self._vm_toggle)
            vrow.add_widget(self._vm_btn)
            wf = BoxLayout(orientation="horizontal", spacing=dp(2))
            heights = (vm_load_wave(vm_path(self.voice_ts))
                       or vm_fallback_wave(self.voice_ts))
            for h in heights:
                b = Widget(size_hint=(1, 1))
                b.size_hint_y = max(0.14, float(h))
                with b.canvas.before:
                    col = Color(*VM_BAR_OFF)
                    r = RoundedRectangle(pos=b.pos, size=b.size,
                                         radius=[dp(1)])
                b.bind(pos=lambda i, p, rr=r: setattr(rr, "pos", p),
                       size=lambda i, s, rr=r: setattr(rr, "size", s))
                wf.add_widget(b)
                self._vm_bars.append(col)
            vrow.add_widget(wf)
            dur = ""
            try:
                dur = str(text or "").split()[-1]
            except Exception:
                dur = ""
            vrow.add_widget(Label(text=dur, color=fg, bold=True,
                                  font_size=dp(11), size_hint=(None, 1),
                                  width=dp(36), halign="right",
                                  valign="middle"))
            self.bubble.add_widget(vrow)
            self.bubble.add_widget(self._tl)
        else:
            self.bubble = BoxLayout(orientation="vertical",
                                    size_hint=(None, None),
                                    size=(dp(60), dp(50)),
                                    padding=[dp(12), dp(6)])
            with self.bubble.canvas.before:
                Color(*bg)
                self._rect = RoundedRectangle(pos=self.bubble.pos,
                                              size=self.bubble.size,
                                              radius=radius)
            rect = self._rect
            self.bubble.bind(pos=lambda i, p: setattr(rect, "pos", p),
                             size=lambda i, s: setattr(rect, "size", s))
            self.bubble.add_widget(self._lb)
            self.bubble.add_widget(self._tl)

        row = BoxLayout(size_hint_y=None, height=self.bubble.height)
        if mine:
            row.add_widget(Widget())
        row.add_widget(self.bubble)
        if not mine:
            row.add_widget(Widget())
        self.add_widget(row)
        self.bubble.bind(size=lambda i, s: setattr(row, "height", s[1]))
        self.bind(width=self._rewrap)

    # подгон ширины текста под texture_size
    def _fit(self, i, ts):
        if self.voice_ts is not None:
            return
        # v2.9.0: ориентируемся на реальную ширину колонки чата, не окна
        base = self.width if self.width > dp(150) else Window.width
        frac = 0.8 if Window.width > Window.height else 0.72
        maxw = max(base * frac - dp(24), dp(60))
        w = min(max(ts[0], dp(30)), maxw)
        i.size = (w, max(ts[1], dp(18)))

    # при изменении ширины окна — пересчитать перенос строк
    def _rewrap(self, *a):
        if self.voice_ts is not None or self._lb is None:
            return
        self._lb.text_size = (None, None)

    def on_touch_down(self, touch):
        # v2.7.1: тап по пузырю ГС — play/pause (кнопка обрабатывает себя)
        if (self.voice_ts is not None
                and self.bubble.collide_point(*touch.pos)):
            if (self._vm_btn is not None
                    and self._vm_btn.collide_point(*touch.pos)):
                return super(BubbleRow, self).on_touch_down(touch)
            self._vm_toggle()
            return True
        return super(BubbleRow, self).on_touch_down(touch)

    def _vm_toggle(self, *a):
        try:
            app = App.get_running_app()
            if app is None:
                return
            pl = getattr(app, "_vm_play", None)
            if pl is not None and pl.get("ts") == self.voice_ts:
                app.stop_voice_play()
                self._vm_update()
                return
            if app.play_voice_msg(self.voice_ts):
                self._vm_ensure_tick()
                self._vm_update()
        except Exception:
            pass

    def _vm_ensure_tick(self):
        if self._vm_ev is None:
            self._vm_ev = Clock.schedule_interval(self._vm_update, 0.08)

    def _vm_update(self, dt=None):
        """Прокраска волны по прогрессу из app._vm_play."""
        playing = False
        pos = 0.0
        try:
            app = App.get_running_app()
            pl = getattr(app, "_vm_play", None) if app else None
            if pl is not None and pl.get("ts") == self.voice_ts:
                pos = float(pl["st"].get("pos") or 0.0)
                playing = 0.0 < pos < 1.0
        except Exception:
            playing = False
        if self._vm_btn is not None:
            self._vm_btn.text = "\u23f8" if playing else "\u25b6"
        k = int(round(pos * len(self._vm_bars))) if playing else 0
        for i, col in enumerate(self._vm_bars):
            col.rgba = VM_BAR_ON if i < k else VM_BAR_OFF
        if not playing and self._vm_ev is not None:
            self._vm_ev.cancel()
            self._vm_ev = None

# ----------------------------------------------------------------------
# СЕТЬ: очередь событий
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — очередь событий сеть → UI (потокобезопасно).


class BusMixin:
    def post(self, fn, *args):
        self.q.put((fn, args))

    def drain(self, dt):
        while True:
            try:
                fn, args = self.q.get_nowait()
            except queue.Empty:
                return
            try:
                fn(*args)
            except Exception:
                traceback.print_exc()

# ----------------------------------------------------------------------
# СЕТЬ: librats-узел (здесь IMPORT_ERROR)
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — узел librats: старт, колбэки, hello/msg. Здесь же IMPORT_ERROR.


try:
    from librats_py import RatsNode, LogLevel, set_log_level
    IMPORT_ERROR = ""
except Exception as _e:
    IMPORT_ERROR = repr(_e)


class NodeMixin:
    # ---------------------------------------------------------------- запуск
    def start(self):
        threading.Thread(target=self._node_thread, daemon=True).start()
        threading.Thread(target=self._public_ip_loop, daemon=True).start()
        threading.Thread(target=self._mqtt_pump_loop, daemon=True).start()
        threading.Thread(target=self._presence_loop, daemon=True).start()

    def _node_thread(self):
        try:
            os.makedirs(IDENT_DIR, exist_ok=True)
            data_dir = short_path(IDENT_DIR)
            self.node = RatsNode(listen_port=BASE_PORT, protocol=PROTO,
                                 data_dir=data_dir, max_peers=64)
            set_log_level(LogLevel.WARN)
            node = self.node
            node.enable_json()
            node.enable_peer_exchange()
            node.enable_reconnect_lost(30000)
            node.on_peer_connected(self._cb_connected)
            node.on_peer_disconnected(self._cb_disconnected)
            node.on_dial_failed(self._cb_dial_failed)
            node.on_json("hello", self._cb_hello)
            node.on_json("msg", self._cb_msg)
            node.on_json("voice_msg", self._cb_voice_msg)
            node.on_json("call", self._cb_call)
            node.on_json("voice", self._cb_voice)
            node.on_json("video", self._cb_video)
            node.on_json("webrtc", self._cb_webrtc)
            node.on_json("prof", self._cb_prof)
            node.start()
            self.my_port = node.listen_port
            self.ready = True
            self.post(self.app.on_node_ready)
            self._hello_retry_loop()
        except Exception:
            err = traceback.format_exc()
            print(err)
            self.post(self.app.on_node_failed, err)

    def _public_ip_loop(self):
        import urllib.request
        while not self.stopped:
            ip = ""
            for url in ("https://api.ipify.org", "https://ifconfig.me"):
                try:
                    with urllib.request.urlopen(url, timeout=6) as r:
                        cand = r.read(64).decode("utf-8", "ignore").strip()
                        if IP_RE.match(cand):
                            ip = cand
                            break
                except Exception:
                    ip = ""
            if ip and ip != self.public_ip:
                self.public_ip = ip
                self.post(self.app._refresh_addr)
            time.sleep(60.0 if ip else 5.0)

    def _hello_retry_loop(self):
        # первые ~30 секунд дублируем hello всем подключенным пирам,
        # чтобы точно обменялись адресами/никами
        for _ in range(10):
            if self.stopped:
                return
            try:
                if self.node is not None:
                    hello = {"nick": self.my_nick, "id": self.own_id(),
                             "addr": self.my_addr()}
                    for pid in list(self.node.peer_ids):
                        try:
                            self.node.send_json(pid, "hello", hello)
                        except Exception:
                            pass
            except Exception:
                pass
            time.sleep(3.0)

    # ---------------------------------------------------------------- данные
    def own_id(self):
        try:
            return self.node.local_id
        except Exception:
            return ""

    def my_addr(self):
        port = self.my_port or BASE_PORT
        if self.public_ip:
            return self.public_ip + ":" + str(port)
        try:
            import socket
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect(("8.8.8.8", 80))
                ip = s.getsockname()[0]
            finally:
                s.close()
            if ip:
                return ip + ":" + str(port)
        except Exception:
            pass
        return "127.0.0.1:" + str(port)

    def nat_line(self):
        try:
            nm = self.node.nat_mapping
        except Exception:
            nm = None
        if nm:
            return "NAT: порт проброшен"
        if self.public_ip:
            return "NAT: внешний IP найден"
        return "NAT: без проброса — поможет ретранслятор"

    # ---------------------------------------------------------------- колбэки
    def _send_hello(self, pid):
        try:
            self.node.send_json(pid, "hello", {
                "nick": self.my_nick, "id": self.own_id(),
                "addr": self.my_addr()})
        except Exception:
            pass

    def _cb_connected(self, pid):
        try:
            info = self.node.peer_info(pid)
            addr = getattr(info, "address", "") or ""
        except Exception:
            addr = ""
        self._send_hello(pid)
        sess = self._ensure_session(pid, self._nick_from_peers(pid))
        if addr and ":" in addr:
            self._remember_peer(sess.nick, addr, pid)
        if not sess.online:
            sess.online = True
            sess.last_mode = "p2p"
            self.post(self.app.on_peer_online, pid)
        self._maybe_send_prof(pid)

    def _cb_disconnected(self, pid, reason=None):
        self.on_call_peer_gone(pid)
        sess = self.sessions.get(pid)
        if sess is not None and sess.online:
            sess.online = False
            self.post(self.app.on_peer_offline, pid)

    def _cb_dial_failed(self, address):
        self.post(self.app.on_dial_failed, str(address))

    def _cb_hello(self, pid, value):
        try:
            nick = str((value or {}).get("nick") or "").strip().lower()[:32]
            addr = str((value or {}).get("addr") or "")
        except Exception:
            nick, addr = "", ""
        if nick:
            self._remember_peer(nick, addr, pid)
        sess = self._ensure_session(pid, nick)
        # прямой контакт вместо релея: объединяем чаты
        if nick:
            rk = "mqtt:" + nick
            if rk in self.sessions and rk != pid:
                merged = self.sessions.pop(rk)
                seen = set(map(tuple, sess.messages))
                for m in merged.messages:
                    if tuple(m) not in seen:
                        sess.messages.append(m)
                trim = False
                if len(sess.messages) > 500:
                    del sess.messages[:len(sess.messages) - 500]
                    trim = True
                if trim or merged.messages:
                    save_history_entry(pid, sess.messages)
                self.post(self.app.on_chat_merged, rk, pid)
        if not sess.online:
            sess.online = True
            sess.last_mode = "p2p"
            self.post(self.app.on_peer_online, pid)
        self._helloed = True
        self._maybe_send_prof(pid)

    def _cb_msg(self, pid, value):
        try:
            mid = str((value or {}).get("id") or "")
            text = str((value or {}).get("text") or "")
            ts = float((value or {}).get("ts") or time.time())
        except Exception:
            return
        if not text:
            return
        now = time.time()
        if mid:
            if mid in self._seen_ids and now - self._seen_ids[mid] < DEDUPE_SEC:
                return
            self._seen_ids[mid] = now
            if len(self._seen_ids) > 2000:
                self._seen_ids = {}
        sess = self._ensure_session(pid, self._nick_from_peers(pid))
        sess.add_remote(text, ts)
        self.post(self.app.on_new_msg, sess.key, text, False, ts)

    def _cb_voice_msg(self, pid, value):
        """v2.7.0: приём голосового сообщения."""
        try:
            mid = str((value or {}).get("id") or "")
            ts = float((value or {}).get("ts") or time.time())
            dur = float((value or {}).get("dur") or 0.0)
        except Exception:
            return
        now = time.time()
        if mid:
            if mid in self._seen_ids and now - self._seen_ids[mid] < DEDUPE_SEC:
                return
            self._seen_ids[mid] = now
            if len(self._seen_ids) > 2000:
                self._seen_ids = {}
        try:
            pcm = base64.b64decode(str((value or {}).get("b") or ""))
        except Exception:
            return
        if not pcm:
            return
        if (value or {}).get("z") == 1:
            try:
                pcm = zlib.decompress(pcm)
            except Exception:
                pass
        if not pcm:
            return
        sess = self._ensure_session(pid, self._nick_from_peers(pid))
        vm_save_wav(pcm, ts)
        if dur <= 0:
            dur = len(pcm) / float(VM_RATE)
        marker = vm_marker(dur)
        sess.add_remote(marker, ts)
        self.post(self.app.on_new_msg, sess.key, marker, False, ts)

# ----------------------------------------------------------------------
# СЕТЬ: ретранслятор
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — ретранслятор MQTT (путь как у Linda): presence / want / room.



class RelayMixin:
    # ---------------------------------------------------------------- статус
    def mqtt_line(self):
        if self.mqtt is not None and self.mqtt.connected:
            return "Ретранслятор: подключен"
        return "Ретранслятор: подключение…"

    # ---------------------------------------------------------------- поток
    def _mqtt_pump_loop(self):
        try:
            self.mqtt = MiniMqtt(self._mqtt_handler)
        except Exception:
            traceback.print_exc()

    def _presence_loop(self):
        # публикуем presence регулярно: пиры, которые подключились к
        # ретранслятору позже, всё равно нас увидят
        while not self.stopped:
            time.sleep(45.0)
            if self.stopped:
                return
            try:
                self._mqtt_publish_presence()
            except Exception:
                pass

    # ---------------------------------------------------------------- топики
    def _mqtt_publish_presence(self):
        if self.mqtt is None or not self.my_nick:
            return
        topic = MQTT_PREFIX + "/who/" + self.my_nick
        if topic not in self._rooms_sub:
            self._rooms_sub.add(topic)
            self.mqtt.subscribe(topic)
        # слушаем и «меня ищут»
        wtopic = MQTT_PREFIX + "/want/" + self.my_nick
        if wtopic not in self._rooms_sub:
            self._rooms_sub.add(wtopic)
            self.mqtt.subscribe(wtopic)
        payload = json.dumps({"nick": self.my_nick, "id": self.own_id(),
                              "addr": self.my_addr()}).encode("utf-8")
        try:
            self.mqtt.publish(topic, payload, qos=0)
        except Exception:
            pass

    def _mqtt_ensure_room(self, other_nick):
        if self.mqtt is None or not self.my_nick or not other_nick:
            return
        topic = MQTT_PREFIX + "/room/" + room_id(self.my_nick, other_nick)
        if topic not in self._rooms_sub:
            self._rooms_sub.add(topic)
            self.mqtt.subscribe(topic)

    # ---------------------------------------------------------------- обработка
    def _mqtt_handler(self, topic, payload):
        try:
            if topic.startswith(MQTT_PREFIX + "/who/"):
                nick = topic.rsplit("/", 1)[1]
                self._cb_mqtt_presence(nick, json.loads(payload.decode("utf-8")))
            elif topic.startswith(MQTT_PREFIX + "/want/"):
                nick = topic.rsplit("/", 1)[1]
                self._cb_mqtt_want(nick, json.loads(payload.decode("utf-8")))
            elif topic.startswith(MQTT_PREFIX + "/room/"):
                self._cb_mqtt_relay(json.loads(payload.decode("utf-8")))
        except Exception:
            traceback.print_exc()

    def _cb_mqtt_presence(self, nick, data):
        try:
            pid = str((data or {}).get("id") or "")
            addr = str((data or {}).get("addr") or "")
        except Exception:
            return
        if not nick:
            return
        # проверка ника на экране регистрации
        st = getattr(self.app, "_nick_state", None)
        if st and st.get("nick") == nick and not st.get("done"):
            st["done"] = True
            if pid and pid == self.own_id():
                self.post(self.app.set_nick_status,
                          "Ник «" + nick + "» — это ты", "warn")
            else:
                self.post(self.app.set_nick_status,
                          "Ник «" + nick + "» уже занят", "bad")
            return
        if pid and pid == self.own_id():
            return
        # интересен ли нам этот пир?
        want = bool(self.hunt and self.hunt.get("nick") == nick)
        known = nick in load_json(PEERS_PATH, {})
        have = ("mqtt:" + nick) in self.sessions
        if not (want or known or have):
            return
        self._remember_peer(nick, addr if ADDR_RE.match(addr) else "", "")
        self._mqtt_ensure_room(nick)
        sess = self._ensure_session("mqtt:" + nick, nick)
        if not sess.online:
            sess.online = True
            sess.last_mode = "relay"
            self.post(self.app.on_hunt_found, nick, True)

    def _cb_mqtt_want(self, nick, data):
        try:
            f = str((data or {}).get("f") or "")
        except Exception:
            f = ""
        if not f or f == self.my_nick:
            return
        if nick != self.my_nick:
            return
        # нас ищут — отвечаем presence и открываем комнату
        self._mqtt_publish_presence()
        self._remember_peer(f, "", "")
        self._mqtt_ensure_room(f)
        sess = self._ensure_session("mqtt:" + f, f)
        if not sess.online:
            sess.online = True
            sess.last_mode = "relay"
            self.post(self.app.on_hunt_found, f, True)

    def _cb_mqtt_relay(self, env):
        try:
            f = str((env or {}).get("f") or "")
            t = str((env or {}).get("t") or "")
            mid = str((env or {}).get("id") or "")
            raw = base64.b64decode(str((env or {}).get("b") or ""))
        except Exception:
            return
        if not f or t != self.my_nick or f == self.my_nick:
            return
        rk = room_key(self.my_nick, f)
        try:
            payload = json.loads(stream_xor(rk, raw).decode("utf-8"))
        except Exception:
            return
        kind = str((payload or {}).get("kind") or "msg")
        # звонки и голос идут тем же E2E-каналом, что и сообщения
        if kind in ("call", "voice", "webrtc", "video", "voice_msg", "prof"):
            self._remember_peer(f, "", "")
            self._mqtt_ensure_room(f)
            sess = self._ensure_session("mqtt:" + f, f)
            if not sess.online:
                sess.online = True
                sess.last_mode = "relay"
            self._maybe_send_prof("mqtt:" + f)
            if kind == "call":
                self._cb_call("mqtt:" + f, payload)
            elif kind == "webrtc":
                self._cb_webrtc("mqtt:" + f, payload)
            elif kind == "video":
                self._cb_video("mqtt:" + f, payload)
            elif kind == "prof":
                self._cb_prof("mqtt:" + f, payload)
            elif kind == "voice_msg":
                self._cb_voice_msg("mqtt:" + f, payload)
            else:
                self._cb_voice("mqtt:" + f, payload)
            return
        # сообщение (kind=="msg" или поле kind отсутствует — старые версии)
        text = str((payload or {}).get("text") or "")
        if not text:
            return
        ts = float((payload or {}).get("ts") or time.time())
        now = time.time()
        if mid:
            if mid in self._seen_ids and now - self._seen_ids[mid] < DEDUPE_SEC:
                return
            self._seen_ids[mid] = now
            if len(self._seen_ids) > 2000:
                self._seen_ids = {}
        self._remember_peer(f, "", "")
        self._mqtt_ensure_room(f)
        sess = self._ensure_session("mqtt:" + f, f)
        if not sess.online:
            sess.online = True
            sess.last_mode = "relay"
        self._maybe_send_prof("mqtt:" + f)
        sess.add_remote(text, ts)
        self.post(self.app.on_new_msg, sess.key, text, False, ts)

    # ---------------------------------------------------------------- отправка
    def send_peer(self, key, channel, payload, qos=1):
        """Отправка JSON пиру: напрямую (librats) или через ретранслятор (E2E).

        Для ретранслятора channel превращается в поле kind внутри зашифрованного
        пакета — получатель маршрутизирует его в msg/call/voice/webrtc.
        """
        if key.startswith("mqtt:"):
            if self.mqtt is None:
                raise RuntimeError("нет связи с ретранслятором")
            nick = key[5:]
            body = dict(payload)
            body["kind"] = channel
            rk = room_key(self.my_nick, nick)
            env = {"f": self.my_nick, "t": nick,
                   "b": base64.b64encode(
                       stream_xor(rk, json.dumps(body).encode("utf-8"))
                   ).decode("ascii")}
            self.mqtt.publish(
                MQTT_PREFIX + "/room/" + room_id(self.my_nick, nick),
                json.dumps(env).encode("utf-8"), qos=qos)
        else:
            self.node.send_json(key, channel, payload)

# ----------------------------------------------------------------------
# СЕТЬ: сессии
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — сессии чатов: поиск по нику, память о пирах, статус сети.



class SessionsMixin:
    def _nick_from_peers(self, pid):
        peers = load_json(PEERS_PATH, {})
        for nick, e in peers.items():
            try:
                if str((e or {}).get("id") or "") == pid:
                    return nick
            except Exception:
                continue
        return ""

    def _remember_peer(self, nick, addr, pid):
        if not nick:
            return
        peers = load_json(PEERS_PATH, {})
        e = peers.get(nick) or {}
        if pid:
            e["id"] = pid
        if addr:
            e["addr"] = addr
        e["ts"] = time.time()
        peers[nick] = e
        save_json(PEERS_PATH, peers)

    # ------------------ v3.1.0: синхронизация профиля (фото + описание)
    def _prof_nick_for(self, pid):
        nick = self._nick_from_peers(pid)
        if not nick and pid.startswith("mqtt:"):
            nick = pid[5:]
        if not nick and pid in self.sessions:
            sn = self.sessions[pid].nick
            if sn and not sn.startswith("id:"):
                nick = sn
        return nick

    def _maybe_send_prof(self, key):
        """Отправить свой профиль пиру, если он ещё не с нашей версией."""
        try:
            if getattr(self, "node", None) is None and not key.startswith("mqtt:"):
                return
            pl = my_prof_payload()
            nick = self._prof_nick_for(key)
            if not nick:
                return
            peers = load_json(PEERS_PATH, {})
            e = peers.get(nick) or {}
            if e.get("ph_out") == pl["h"]:
                return
            e["ph_out"] = pl["h"]
            peers[nick] = e
            save_json(PEERS_PATH, peers)
            self.send_peer(key, "prof", pl, qos=0)
        except Exception:
            pass

    def _cb_prof(self, pid, value):
        """Принят профиль пира: фото + описание. Сохраняем, если изменились."""
        try:
            h = str((value or {}).get("h") or "")
            bio = str((value or {}).get("bio") or "")[:600]
            av = str((value or {}).get("av") or "")
        except Exception:
            return
        if not h or not pid:
            return
        nick = self._prof_nick_for(pid)
        if not nick:
            return
        peers = load_json(PEERS_PATH, {})
        e = peers.get(nick) or {}
        if e.get("ph") == h and e.get("pbio") == bio and e.get("pav") == av:
            return
        e["ph"] = h
        e["pbio"] = bio
        e["pav"] = av
        peers[nick] = e
        save_json(PEERS_PATH, peers)
        self.post(self.app.on_prof_updated, pid)

    def push_my_prof(self):
        """Профиль изменился — сразу выслать всем подключённым пирам."""
        try:
            for k, s in list(self.sessions.items()):
                if getattr(s, "online", False):
                    self._maybe_send_prof(k)
        except Exception:
            pass

    def _ensure_session(self, key, nick=None):
        sess = self.sessions.get(key)
        if sess is None:
            sess = Session(self, key, nick)
            if nick and key.startswith("mqtt:"):
                # relay-сессия может узнать ник позже — ключ уже mqtt:<nick>
                pass
            self.sessions[key] = sess
            self.post(self.app.on_chat_added, key)
        elif nick and sess.nick != nick and not sess.nick.startswith("id:"):
            sess.nick = nick
            self.post(self.app.on_chat_renamed, key)
        elif nick and sess.nick.startswith("id:"):
            sess.nick = nick
            self.post(self.app.on_chat_renamed, key)
        return sess

    def restore_sessions(self):
        """Восстановить чаты в боковой панели из сохранённой истории."""
        hist = load_json(HISTORY_PATH, {})
        for key, rows in list(hist.items()):
            if (not key or key in self.sessions
                    or not isinstance(rows, list) or not rows):
                continue
            nick = key[5:] if key.startswith("mqtt:") \
                else self._nick_from_peers(key)
            try:
                sess = Session(self, key, nick or None)
            except Exception:
                continue
            try:
                last = rows[-1]
                if isinstance(last, list) and len(last) == 4:
                    sess.last_active = float(last[3]) or sess.last_active
            except Exception:
                pass
            self.sessions[key] = sess

    def find_by_nick(self, nick):
        nick = (nick or "").strip().lower()
        for sess in self.sessions.values():
            if sess.nick == nick:
                return sess
        return None

    def net_line(self):
        direct = sum(1 for k, s in self.sessions.items()
                     if s.online and not k.startswith("mqtt:"))
        relay = sum(1 for k, s in self.sessions.items()
                    if s.online and k.startswith("mqtt:"))
        parts = []
        if direct:
            parts.append("прямых: " + str(direct))
        if relay:
            parts.append("через ретранслятор: " + str(relay))
        return "Соединения: " + (", ".join(parts) if parts else "нет активных")

# ----------------------------------------------------------------------
# СЕТЬ: поиск пиров
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — поиск пира: по нику (через want/presence) и по известным адресам.




class HunterMixin:
    # ---------------------------------------------------------------- адрес
    def _dial(self, host, port):
        if self.node is None:
            return False
        try:
            self.node.connect(host, port)
            self.node.add_reconnect(host, port)
            return True
        except Exception:
            return False

    def connect_to(self, text):
        text = (text or "").strip().lower()
        if not text:
            return ""
        m = ADDR_RE.match(text)
        if m:
            host, port = m.group(1), int(m.group(2))
            if self._dial(host, port):
                self._remember_peer("", text, "")
                return "Подключаюсь к " + text + "…"
            return "Не удалось подключиться к " + text
        if not NICK_RE.match(text):
            return "Нужен ник (a-z0-9_-, 3-20) или IP:PORT"
        if self.find_by_nick(text) is not None:
            self.start_hunt(text)
            return "Ищу «" + text + "» через ретранслятор…"
        self.start_hunt(text)
        return "Ищу «" + text + "»…"

    # ---------------------------------------------------------------- звонок
    def _dial_known(self, nick):
        for key, e in load_json(PEERS_PATH, {}).items():
            if key != nick:
                continue
            addr = str((e or {}).get("addr") or "")
            m = ADDR_RE.match(addr)
            if m:
                self._dial(m.group(1), int(m.group(2)))

    def _dial_all_known(self):
        for key, e in load_json(PEERS_PATH, {}).items():
            addr = str((e or {}).get("addr") or "")
            m = ADDR_RE.match(addr)
            if m:
                self._dial(m.group(1), int(m.group(2)))

    # ---------------------------------------------------------------- hunt
    def start_hunt(self, nick):
        self.stop_hunt()
        self.hunt = {"nick": nick, "t0": time.time(), "last_dial": 0.0,
                     "mqtt": False}
        # подписка на presence искомого пира (ответ на want придёт туда)
        if self.mqtt is not None:
            t = MQTT_PREFIX + "/who/" + nick
            if t not in self._rooms_sub:
                self._rooms_sub.add(t)
                try:
                    self.mqtt.subscribe(t)
                except Exception:
                    pass
        self.hunt_timer = Clock.schedule_interval(self._hunt_tick, HUNT_POLL)
        self._hunt_tick(0)

    def _hunt_tick(self, dt):
        h = self.hunt
        if not h:
            return
        nick = h["nick"]
        if time.time() - h["t0"] > HUNT_TIMEOUT:
            self.stop_hunt()
            self.post(self.app.on_hunt_found, nick, False)
            return
        # want шлём на каждом тике: если у пира ретранслятор
        # переподключился между тиками — запрос не потеряется
        if self.mqtt is not None and self.mqtt.connected:
            try:
                self.mqtt.publish(MQTT_PREFIX + "/want/" + nick,
                                  json.dumps({"f": self.my_nick}).encode("utf-8"),
                                  qos=1)
                h["mqtt"] = True
            except Exception:
                pass
        if time.time() - h["last_dial"] > HUNT_DIAL_EVERY:
            h["last_dial"] = time.time()
            self._dial_known(nick)
            self._dial_all_known()

    def stop_hunt(self):
        if self.hunt_timer is not None:
            try:
                self.hunt_timer.cancel()
            except Exception:
                pass
            self.hunt_timer = None
        self.hunt = None

# ----------------------------------------------------------------------
# СЕТЬ: отправка сообщений
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — отправка сообщений (напрямую или через ретранслятор) и удаление чатов.



class MessagingMixin:
    def send_text(self, key, text):
        sess = self.sessions.get(key)
        if sess is None:
            return
        text = (text or "").strip()
        if not text:
            return
        if not sess.online:
            self.post(self.app.set_conn,
                      "Собеседник не подключён — писать нельзя", "warn")
            return
        mid = os.urandom(8).hex()
        payload = {"id": mid, "text": text, "ts": time.time()}
        sent = False
        if sess.online and self.node is not None and not key.startswith("mqtt:"):
            try:
                self.node.send_json(key, "msg", payload)
                sent = True
                sess.last_mode = "p2p"
                self.last_send_mode = "p2p"
            except Exception:
                sent = False
        if not sent and key.startswith("mqtt:"):
            try:
                self.send_peer(key, "msg", payload, qos=1)
                sent = True
                sess.last_mode = "relay"
                self.last_send_mode = "relay"
            except Exception:
                self.post(self.app.set_conn,
                          "Нет связи с ретранслятором", "bad")
                return
        if sent:
            sess.add_local(text, True, ts=payload["ts"])
            self.post(self.app.on_new_msg, key, text, True, payload["ts"])

    def send_voice_msg(self, key, pcm, dur):
        """v2.7.0: отправка голосового сообщения (8 кГц моно int16)."""
        sess = self.sessions.get(key)
        if sess is None:
            return False
        if not sess.online:
            self.post(self.app.set_conn,
                      "Собеседник не подключён — ГС не отправить", "warn")
            return False
        if not pcm:
            return False
        ts = time.time()
        b64 = base64.b64encode(zlib.compress(pcm, 6)).decode("ascii")
        if key.startswith("mqtt:") and len(b64) > VM_RELAY_LIMIT:
            self.post(self.app.set_conn,
                      "ГС слишком длинное для реле — сократи запись", "warn")
            return False
        payload = {"id": os.urandom(8).hex(), "ts": ts,
                   "dur": round(float(dur), 1), "rate": VM_RATE,
                   "z": 1, "b": b64}
        marker = vm_marker(dur)
        sent = False
        if self.node is not None and not key.startswith("mqtt:"):
            try:
                self.node.send_json(key, "voice_msg", payload)
                sent = True
                sess.last_mode = "p2p"
                self.last_send_mode = "p2p"
            except Exception:
                sent = False
        if not sent and key.startswith("mqtt:"):
            try:
                self.send_peer(key, "voice_msg", payload, qos=1)
                sent = True
                sess.last_mode = "relay"
                self.last_send_mode = "relay"
            except Exception:
                self.post(self.app.set_conn,
                          "Нет связи с ретранслятором", "bad")
                return False
        if sent:
            vm_save_wav(pcm, ts)
            sess.add_local(marker, True, ts=ts)
            self.post(self.app.on_new_msg, key, marker, True, ts)
        return sent

    def delete_session(self, key):
        sess = self.sessions.pop(key, None)
        if sess is not None:
            sess.messages = []
        hist = load_json(HISTORY_PATH, {})
        if key in hist:
            hist.pop(key, None)
            save_json(HISTORY_PATH, hist)
        if self.call is not None and self.call.get("key") == key:
            self.hangup()
        self.post(self.app.on_chat_removed, key)

# ----------------------------------------------------------------------
# СЕТЬ: WebRTC-транспорт звука (aiortc: Opus + DTLS-SRTP)
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — WebRTC (aiortc) поверх существующего сигналинга librats/MQTT.
# Канал "webrtc": {a: "offer"/"answer"/"candidate", id: cid, sdp/candidate}.
# aiortc делает non-trickle ICE: все кандидаты уже внутри SDP после
# setLocalDescription, поэтому candidate-сообщения — резерв.
# Стратегия: WebRTC включается только если ОБЕ стороны сообщили "wrtc": 1
# (в invite/accept). Пока connectionState != "connected", call["wrtc_on"]
# остаётся False и классический PCM-транспорт работает параллельно —
# обрыва звука и двойного воспроизведения нет. Если aiortc не установлен
# (Android/Pydroid) — звонок полностью идёт по PCM-транспорту.


_WRTC_LOOP = None
_WRTC_LOCK = threading.Lock()


def _wrtc_available():
    """aiortc доступен? Ленивый импорт, результат кэшируется."""
    global _WRTC_LOOP
    with _WRTC_LOCK:
        try:
            import aiortc  # noqa: F401
            import av      # noqa: F401
            return True
        except Exception:
            return False


def _wrtc_get_loop():
    """Свой event-loop для aiortc (один на процесс, daemon-поток)."""
    global _WRTC_LOOP
    with _WRTC_LOCK:
        if _WRTC_LOOP is None or _WRTC_LOOP.is_closed():
            _WRTC_LOOP = asyncio.new_event_loop()
            threading.Thread(target=_WRTC_LOOP.run_forever,
                             daemon=True).start()
        return _WRTC_LOOP


class _WebRTCSession:
    """Один RTCPeerConnection на звонок.

    Микрофон -> MicTrack (aiortc кодирует в Opus, шифрует DTLS-SRTP),
    удалённый трек -> существующий _VoiceOut (audio.play) без изменений.
    """

    def __init__(self, be, call, initiator):
        from aiortc import (RTCConfiguration, RTCIceServer,
                            RTCPeerConnection, MediaStreamTrack)
        import av
        self.be = be
        self.call = call
        self.initiator = initiator
        self.loop = _wrtc_get_loop()
        self.answered = False
        self.closed = False
        self.pc = RTCPeerConnection(RTCConfiguration(
            iceServers=[RTCIceServer(urls=["stun:stun.l.google.com:19302"])]))
        self.q = asyncio.Queue(maxsize=40)

        class MicTrack(MediaStreamTrack):
            kind = "audio"

            def __init__(self, q):
                super().__init__()
                self.q = q
                self._pts = 0

            async def recv(self):
                data = await self.q.get()
                samples = len(data) // 2
                frame = av.AudioFrame(format="s16", layout="mono",
                                      samples=samples)
                frame.sample_rate = RATE
                frame.pts = self._pts
                frame.time_base = fractions.Fraction(1, RATE)
                self._pts += samples
                frame.planes[0].update(data)
                return frame

        self.track = MicTrack(self.q)
        # v2.6.0: Opus 64 кбит/с + inband FEC + minptime 10 (как в Telegram)
        try:
            from aiortc import RTCRtpSender
            capabilities = RTCRtpSender.getCapabilities("audio")
            for codec in capabilities.codecs:
                if codec.name == "opus":
                    codec.parameters.update(
                        {"minptime": "10", "useinbandfec": "1",
                         "maxaveragebitrate": "64000"})
        except Exception:
            pass
        try:
            transceiver = self.pc.addTransceiver("audio",
                                                 direction="sendrecv")
            transceiver.sender.replaceTrack(self.track)
        except Exception:
            self.pc.addTrack(self.track)

        @self.pc.on("connectionstatechange")
        async def _on_state():
            st = self.pc.connectionState
            call = self.call
            call.setdefault("diag", {})["wrtc"] = st
            if st == "connected":
                call["wrtc_on"] = True
                self.be.post(self.be.app.on_call_status,
                             "WebRTC: соединено (Opus + шифрование)", "good")
            elif st in ("failed", "closed"):
                call["wrtc_on"] = False

        @self.pc.on("track")
        async def _on_track(track):
            await self._player(track)

    async def _player(self, track):
        import av
        rs = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        while True:
            try:
                frame = await track.recv()
            except Exception:
                break
            call = self.call
            if call is None or call.get("stop"):
                break
            for out in rs.resample(frame):
                pcm = bytes(out.planes[0])
                if not pcm:
                    continue
                call["last_rx"] = time.time()
                audio = call.get("audio")
                if audio is not None:
                    try:
                        audio.play(pcm)
                    except Exception:
                        pass

    def active(self):
        try:
            return self.pc.connectionState == "connected"
        except Exception:
            return False

    def feed(self, pcm):
        if self.closed or self.q.qsize() >= 40:
            return
        try:
            self.loop.call_soon_threadsafe(self.q.put_nowait, pcm)
        except Exception:
            pass

    def _send(self, payload):
        self.be._signal_wrtc(self.call, payload)

    def connect(self):
        async def _go():
            offer = await self.pc.createOffer()
            await self.pc.setLocalDescription(offer)
            self._send({"a": "offer", "id": self.call.get("id"),
                        "sdp": self.pc.localDescription.sdp})
        asyncio.run_coroutine_threadsafe(_go(), self.loop)

    def accept_offer(self, sdp):
        async def _go():
            from aiortc import RTCSessionDescription
            await self.pc.setRemoteDescription(
                RTCSessionDescription(sdp=sdp, type="offer"))
            answer = await self.pc.createAnswer()
            await self.pc.setLocalDescription(answer)
            self._send({"a": "answer", "id": self.call.get("id"),
                        "sdp": self.pc.localDescription.sdp})
        asyncio.run_coroutine_threadsafe(_go(), self.loop)

    def accept_answer(self, sdp):
        if self.answered:
            return
        self.answered = True

        async def _go():
            from aiortc import RTCSessionDescription
            await self.pc.setRemoteDescription(
                RTCSessionDescription(sdp=sdp, type="answer"))
        asyncio.run_coroutine_threadsafe(_go(), self.loop)

    def add_candidate(self, c):
        async def _go():
            try:
                from aiortc.sdp import candidate_from_sdp
                cand = candidate_from_sdp(c)
                cand.sdpMid = "0"
                cand.sdpMLineIndex = 0
                await self.pc.addIceCandidate(cand)
            except Exception:
                pass
        asyncio.run_coroutine_threadsafe(_go(), self.loop)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.call["wrtc_on"] = False

        async def _go():
            try:
                await self.pc.close()
            except Exception:
                pass
        try:
            asyncio.run_coroutine_threadsafe(_go(), self.loop)
        except Exception:
            pass


# ----------------------------------------------------------------------
# СЕТЬ: звонки (сигналинг + звук)
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — голосовые звонки (сигналинг + звук) поверх прямого P2P и ретранслятора.
# Сигналинг: JSON-канал "call" {a: invite/accept/reject/end, id: cid}.
# Звук: JSON-канал "voice" {b: base64(PCM/zlib)} или {ka: 1} (контроль живости).
# WebRTC: JSON-канал "webrtc" {a: offer/answer/candidate, id, sdp} — сигналинг aiortc.
# Надёжность:
#   * end/reject/accept дублируются через 1 с (потеря пакета больше не вешает карточку);
#   * сторожевой поток: гудок дольше RING_TIMEOUT — «Нет ответа», в активном звонке
#     нет пакетов дольше LOST_TIMEOUT — «Связь потеряна»;
#   * keepalive шлёт СТОРОЖ (каждые 3 с), а не только микрофонный цикл: даже если
#     звук вообще не открылся (нет разрешения/нет sounddevice), звонок не рвётся;
#   * если звук не открылся — авто-повтор каждые 5 с: дал разрешение посреди звонка
#     (или поставил sounddevice) — звук подключится сам, без перезвона.


RING_TIMEOUT = 45.0     # сколько секунд ждём ответа на гудок
LOST_TIMEOUT = 10.0     # тишина от пира в активном звонке => связь потеряна


class CallMixin:
    # ---------------------------------------------------------------- исходящий
    def call_peer(self, key):
        sess = self.sessions.get(key)
        if sess is None:
            return
        if self.call is not None:
            self.post(self.app.on_call_status, "Уже идёт звонок", "warn")
            return
        if key.startswith("mqtt:"):
            # звонок через ретранслятор — нужен только брокер
            if self.mqtt is None or not self.mqtt.connected:
                self.post(self.app.on_call_status,
                          "Нет связи с ретранслятором", "bad")
                return
        elif self.node is None or not self.ready:
            self.post(self.app.on_call_status, "Сеть ещё не готова", "bad")
            return
        if not sess.online:
            self.post(self.app.on_call_status,
                      "Собеседник не в сети", "bad")
            return
        cid = os.urandom(6).hex()
        wrtc_cap = _wrtc_available()
        self.call = {"key": key, "id": cid, "state": "out", "audio": None,
                     "mute": False, "started": 0.0, "stop": False,
                     "created": time.time(), "last_rx": time.time(),
                     "wrtc_cap": wrtc_cap, "wrtc_on": False,
                     "diag": {}}
        try:
            self._signal(key, {"a": "invite", "id": cid, "rate": RATE,
                               "ver": VERSION,
                               "wrtc": 1 if wrtc_cap else 0})
        except Exception as e:
            self.call = None
            self.post(self.app.on_call_status,
                      "Не удалось отправить вызов: " + str(e), "bad")
            return
        self._start_watch(cid)
        self.post(self.app.on_call_outgoing, key, cid)

    # ---------------------------------------------------------------- ответы
    def _signal(self, key, payload):
        """Сигналинг с автоповтором: конец/отказ/приём не должны теряться."""
        def attempt(n):
            try:
                self.send_peer(key, "call", payload)
            except Exception:
                if n + 1 < 3:
                    t = threading.Timer(1.0, attempt, (n + 1,))
                    t.daemon = True
                    t.start()
        attempt(0)

    def accept_call(self):
        call = self.call
        if call is None or call["state"] != "in":
            return
        try:
            self._signal(call["key"], {"a": "accept", "id": call["id"],
                                       "ver": VERSION,
                                       "wrtc": 1 if _wrtc_available() else 0})
        except Exception:
            key = call["key"]
            self._cleanup_call()
            self.post(self.app.on_call_ended, key, "Ошибка соединения")
            return
        call["state"] = "active"
        call["started"] = time.time()
        call["last_rx"] = time.time()
        self._start_audio()
        self.post(self.app.on_call_active, call["key"], call["id"])

    def reject_call(self, busy=False):
        call = self.call
        if call is None:
            return
        try:
            self._signal(call["key"], {"a": "reject", "id": call["id"],
                                       "busy": bool(busy)})
        except Exception:
            pass
        key = call["key"]
        self._cleanup_call()
        self.post(self.app.on_call_ended, key, "Отклонено")

    def hangup(self):
        call = self.call
        if call is None:
            return
        try:
            self._signal(call["key"], {"a": "end", "id": call["id"]})
        except Exception:
            pass
        key = call["key"]
        self._cleanup_call()
        self.post(self.app.on_call_ended, key, "Вызов завершён")

    def toggle_mute(self):
        call = self.call
        if call is None:
            return False
        call["mute"] = not call["mute"]
        return call["mute"]

    # ---------------------------------------------------------------- сторож
    def _start_watch(self, cid):
        threading.Thread(target=self._watch_loop, args=(cid,),
                         daemon=True).start()

    def _watch_loop(self, cid):
        ka_t = 0.0
        while True:
            call = self.call
            if call is None or call.get("id") != cid:
                return
            st = call.get("state")
            now = time.time()
            # keepalive независимо от аудио: даже если микрофон не открылся,
            # пир должен видеть живой звонок, иначе его сторож убьёт звонок
            if st == "active" and now >= ka_t:
                ka_t = now + 3.0
                # v1.8.0: раз в 3 с снимаем метрики пути librats (только прямой
                # P2P) — в диагностике видно, где затыкается сеть
                if not call["key"].startswith("mqtt:"):
                    try:
                        ps = self.node.path_stats(call["key"])
                        if ps is not None:
                            d = call.setdefault("diag", {})
                            d["srtt_ms"] = round(ps.srtt_us / 1000.0, 1)
                            d["queued_bytes"] = ps.queued_bytes
                            d["live_expired"] = ps.live_expired
                            d["loss"] = round(ps.loss, 3)
                    except Exception:
                        pass
                try:
                    self.send_peer(call["key"], "voice", {"ka": 1}, qos=0)
                except Exception:
                    pass
            if st == "out" and now - call["created"] > RING_TIMEOUT:
                try:
                    self._signal(call["key"], {"a": "end", "id": cid})
                except Exception:
                    pass
                key = call["key"]
                self._cleanup_call()
                self.post(self.app.on_call_ended, key, "Нет ответа")
                return
            if st == "in" and now - call["created"] > RING_TIMEOUT:
                try:
                    self._signal(call["key"], {"a": "reject", "id": cid})
                except Exception:
                    pass
                key = call["key"]
                self._cleanup_call()
                self.post(self.app.on_call_ended, key, "Пропущенный вызов")
                return
            if st == "active" and now - call.get("last_rx", now) > LOST_TIMEOUT:
                key = call["key"]
                self._cleanup_call()
                self.post(self.app.on_call_ended, key, "Связь потеряна")
                return
            time.sleep(1.0)

    # ---------------------------------------------------------------- звук
    def _start_audio(self):
        call = self.call
        if call is None or call.get("audio") is not None:
            return
        try:
            audio = get_audio()
        except AudioError as e:
            self.post(self.app.on_call_status, str(e), "bad")
            threading.Thread(target=self._audio_retry_loop, daemon=True).start()
            return
        except Exception as e:
            self.post(self.app.on_call_status, "Аудио: " + repr(e), "bad")
            threading.Thread(target=self._audio_retry_loop, daemon=True).start()
            return
        call["audio"] = audio
        call.setdefault("tx_q", collections.deque())
        threading.Thread(target=self._sender_loop, args=(call,),
                         daemon=True).start()
        threading.Thread(target=self._mic_loop, args=(audio,),
                         daemon=True).start()

    def _audio_retry_loop(self):
        """Пока звонок жив, а звука нет — пробуем открыть аудио каждые 5 с.

        Так звонок не умирает из-за микрофона: дал разрешение посреди звонка
        или доустановил sounddevice — звук подключится сам."""
        n = 0
        while True:
            call = self.call
            if call is None or call.get("audio") is not None \
                    or call.get("stop"):
                return
            time.sleep(5.0)
            call = self.call
            if call is None or call.get("audio") is not None \
                    or call.get("stop"):
                return
            try:
                audio = get_audio()
            except Exception as e:
                n += 1
                if n % 3 == 0:   # напоминаем раз в ~15 с, не мельтим
                    self.post(self.app.on_call_status, str(e)[:160], "bad")
                continue
            call = self.call
            if call is None or call.get("audio") is not None \
                    or call.get("stop"):
                try:
                    audio.close()
                except Exception:
                    pass
                return
            call["audio"] = audio
            call.setdefault("tx_q", collections.deque())
            self.post(self.app.on_call_status, "Звук подключился", "ok")
            threading.Thread(target=self._sender_loop, args=(call,),
                             daemon=True).start()
            threading.Thread(target=self._mic_loop, args=(audio,),
                             daemon=True).start()
            return

    def _send_voice(self, call, kind, payload):
        """v1.8.0: отправка голоса с учётом транспорта.

        Прямой P2P: перед каждым пакетом спрашиваем librats peer_writable() —
        если очередь пира переполнена (SLOW_CONSUMER на пороге), кадр
        выбрасываем: лучше дыра в 50 мс, чем растущая очередь из
        устаревших кадров (эффект «одной секунды с опозданием»).

        Ретранслятор (MQTT): голос всегда QoS 0. QoS 1 ждёт PUBACK от брокера —
        TCP-сокет блокируется, звук отстаёт и рвётся; голосовые кадры дешевле
        выбросить, чем подтверждать. Подписка на комнату остаётся QoS 0,
        поэтому дублей и так не будет."""
        key = call["key"]
        voice = "b" in (payload or {})
        if voice and not key.startswith("mqtt:"):
            node = self.node
            if node is not None:
                try:
                    if not node.peer_writable(key):
                        d = call.setdefault("diag", {})
                        d["not_writable"] = d.get("not_writable", 0) + 1
                        return
                except Exception:
                    pass
        self.send_peer(key, "voice", payload, qos=0)

    def _tx(self, call, kind, payload):
        """Отправка голосового пакета БЕЗ блокировки микрофонного цикла.

        Сеть (особенно ретранслятор MQTT) иногда притормаживает: если слать
        прямо из цикла захвата, отправка блокирует чтение микрофона, чанки
        пропадают и слова «съедаются» (привет -> ивет). Поэтому кладём пакет
        в очередь, а отдельный поток-отправитель шлёт их неспеша.
        """
        q = call.get("tx_q")
        if q is None:
            return
        while len(q) > 10:      # 10 кадров = 500 мс: при заторе сети выбрасываем
            q.popleft()         # старые кадры сразу, не копим секунды задержки
        q.append((kind, payload))

    def _sender_loop(self, call):
        # отдельный поток: забирает пакеты из tx_q и шлёт пиру.
        # v1.8.0: меряем время отправки и сбои — попадает в hearyou_diag.txt
        d = call.setdefault("diag", {})
        while True:
            c = self.call
            if c is None or c.get("stop") or c is not call:
                return
            try:
                kind, payload = call["tx_q"].popleft()
            except (IndexError, KeyError):
                time.sleep(0.005)
                continue
            t0 = time.time()
            try:
                self._send_voice(call, kind, payload)
            except Exception:
                d["send_err"] = d.get("send_err", 0) + 1
            ms = (time.time() - t0) * 1000.0
            d["send_n"] = d.get("send_n", 0) + 1
            d["send_ms_sum"] = d.get("send_ms_sum", 0.0) + ms
            if ms > d.get("send_ms_max", 0.0):
                d["send_ms_max"] = round(ms, 1)

    def _mic_loop(self, audio):
        # Такт строго 50 мс на чанк; отправка идёт через отдельный поток
        # (_sender_loop), поэтому блокировка сети не рвёт захват микрофона.
        # v2.0.0 «РЕЖИМ ТЕЛЕФОННОЙ ЛИНИИ»:
        #   HY-DTX: детектор тишины (VAD). Пока собеседник молчит — голос НЕ
        #           передаём, только пульс каждые DTX_PERIOD. Публичные брокеры
        #           перестают душить постоянный поток, паузы почти бесплатны.
        #   HY-FEC: каждый пакет несёт кадры текущего такта ("b") и копию
        #           кадров предыдущего ("p"). Потеря одного пакета подряд
        #           восстанавливается у пира БЕЗ звука-дыры.
        chunk_time = CHUNK / float(RATE)
        next_t = time.time()
        ka_t = 0.0
        fails = 0
        # v2.6.0: DSP-обработка голоса (ФВЧ + AGC + soft-clip)
        hpf = HighPassFilter()
        agc = AGC()
        while True:
            call = self.call
            if call is None or call.get("stop"):
                return
            d = call.setdefault("diag", {})
            pcm = None
            err = None
            try:
                pcm = audio.read()
                fails = 0
            except Exception as e:
                err = e
            now = time.time()
            if now > next_t + 0.06:
                d["late_ticks"] = d.get("late_ticks", 0) + 1
            n_chunks = 1
            if pcm is not None:
                chunks = [pcm]
                while len(chunks) < 4:
                    try:
                        extra = audio.try_read()
                    except Exception:
                        break
                    if extra is None:
                        break
                    chunks.append(extra)
                n_chunks = len(chunks)
                w = call.get("wrtc")
                if not call.get("mute") and w is not None and w.active():
                    # WebRTC-транспорт: кадры уходят в Opus-энкодер aiortc
                    w.feed(b"".join(chunks))
                    d["wrtc_sent"] = d.get("wrtc_sent", 0) + 1
                    if n_chunks > d.get("batch_max", 0):
                        d["batch_max"] = n_chunks
                elif not call.get("mute"):
                    joined = b"".join(chunks)
                    # --- HY-DTX: говорим или тишина? ---
                    rms = _rms_int16(joined)
                    _floor = call.get("vad_floor", 0.0)
                    _thr = max(VAD_RMS, min(_floor * 4.0, 300.0))
                    hold = now < call.get("vad_until", 0.0)
                    if rms >= _thr or hold:
                        if not hold:
                            call["vad_until"] = now + VAD_HOLD
                        # v2.6.0: DSP ПОСЛЕ VAD-решения (до AGC шум тихий —
                        # HY-DTX работает; в пакет уходит чистый голос)
                        joined = hpf.process(joined)
                        joined = agc.process(joined)
                        joined = soft_clip(joined)
                        # --- HY-FEC: текущий такт + копия предыдущего ---
                        seq = call.setdefault("tx_seq", 0)
                        call["tx_seq"] = seq + 1
                        _low = (bool(call.get("lowrate"))
                                and _ver_ge(call.get("peer_ver"), "2.3"))
                        _pcm = _down2(joined) if _low else joined
                        if call["key"].startswith("mqtt:"):
                            # HD Voice: сырой 16 кГц PCM (~43 КБ/с base64)
                            # душит публичный брокер — сжимаем zlib (level=1).
                            pkt = {"s": seq, "z": 1,
                                   "b": base64.b64encode(
                                       zlib.compress(_pcm, 1)).decode("ascii")}
                        else:
                            pkt = {"s": seq,
                                   "b": base64.b64encode(_pcm).decode("ascii")}
                        if _low:
                            pkt["r"] = 8000
                        # HY-FEC только для прямого P2P: в TCP (MQTT) пакеты не
                        # теряются и идут по порядку, а копия удваивает пакет
                        # и забивает публичный брокер.
                        if not call["key"].startswith("mqtt:"):
                            prev = call.get("prev_b")
                            if prev:
                                pkt["p"] = prev
                        call["prev_b"] = pkt["b"]
                        d["sent_packets"] = d.get("sent_packets", 0) + 1
                        d["sent_chunks"] = d.get("sent_chunks", 0) + n_chunks
                        if n_chunks > d.get("batch_max", 0):
                            d["batch_max"] = n_chunks
                        self._tx(call, "voice", pkt)
                    elif now >= call.get("dtx_next", 0.0):
                        # пауза: пульс тишины вместо голосового пакета;
                        # заодно обновляем оценку шума (адаптивный VAD)
                        _nf = _floor * 0.85 + rms * 0.15 if _floor else float(rms)
                        call["vad_floor"] = min(_nf, 150.0)
                        call["dtx_next"] = now + DTX_PERIOD
                        seq = call.setdefault("tx_seq", 0)
                        call["tx_seq"] = seq + 1
                        call["prev_b"] = None   # копию молчания не шлём
                        d["dtx_pings"] = d.get("dtx_pings", 0) + 1
                        self._tx(call, "voice", {"v": 0, "s": seq})
                elif now >= ka_t:
                    # микрофон выключен (mute) — keepalive, чтобы у пира не
                    # сработал сторож «Связь потеряна»
                    ka_t = now + 1.0
                    call["prev_b"] = None
                    self._tx(call, "voice", {"ka": 1})
            elif now >= ka_t:
                # микрофон молчит/читается с ошибкой — keepalive
                ka_t = now + 1.0
                self._tx(call, "voice", {"ka": 1})
            if err is not None:
                fails += 1
                # показываем проблему один раз сразу и потом раз в ~8 секунд
                if fails == 8 or fails % 160 == 0:
                    self.post(self.app.on_call_status,
                              "Микрофон не работает: " + repr(err)[:120],
                              "bad")
            next_t += chunk_time * n_chunks
            delay = next_t - time.time()
            if delay > 0:
                time.sleep(delay)
            else:
                next_t = time.time()  # не успеваем — начинаем такт заново


    # ---------------------------------------------------------------- приём
    def _cb_call(self, pid, value):
        try:
            act = str((value or {}).get("a") or "")
            cid = str((value or {}).get("id") or "")
        except Exception:
            return
        call = self.call
        if act == "invite":
            if call is not None:
                if call.get("id") == cid:
                    # v1.8.0: дубль invite уже идущего звонка — игнорируем,
                    # иначе авто-"занят" на свой же звонок обрывает его
                    return
                # занят — авто-отказ
                try:
                    self._signal(pid, {"a": "reject", "id": cid, "busy": True})
                except Exception:
                    pass
                return
            sess = self._ensure_session(pid, self._nick_from_peers(pid))
            sess.online = True
            self.call = {"key": pid, "id": cid, "state": "in", "audio": None,
                         "mute": False, "started": 0.0, "stop": False,
                         "created": time.time(), "last_rx": time.time(),
                         "wrtc_cap": _wrtc_available(), "wrtc_on": False,
                         "diag": {}}
            self.call["peer_ver"] = str((value or {}).get("ver") or "")
            self._start_watch(cid)
            self.post(self.app.on_call_incoming, pid, cid)
        elif act == "accept":
            if call and call.get("id") == cid and call.get("state") == "out":
                call["peer_ver"] = str((value or {}).get("ver") or "")
                call["state"] = "active"
                call["started"] = time.time()
                call["last_rx"] = time.time()
                self._start_audio()
                if call.get("wrtc_cap") and (value or {}).get("wrtc"):
                    self._wrtc_start(call, True)
                self.post(self.app.on_call_active, call["key"], cid)
        elif act == "reject":
            if call and call.get("id") == cid:
                busy = bool((value or {}).get("busy"))
                key = call["key"]
                self._cleanup_call()
                self.post(self.app.on_call_ended, key,
                          "Абонент занят" if busy else "Вызов отклонён")
        elif act == "video":
            # v2.6.7: собеседник включил/выключил свою камеру
            if call and call.get("id") == cid:
                self.post(self.app.on_peer_video,
                          bool((value or {}).get("on")))
        elif act == "end":
            # закрываем даже если id не совпал — карточка не должна виснуть
            if call and (call.get("id") == cid or call.get("key") == pid):
                key = call["key"]
                self._cleanup_call()
                self.post(self.app.on_call_ended, key, "Вызов завершён")

    def _net_adapt(self, call, seq):
        # v2.3.0: адаптивное качество — доля потерь по номерам пакетов;
        # >12% потерь и пир v2.3+ -> 8 кГц, <3% -> обратно 16 кГц
        gap = seq - call.get("adapt_seq", -1) - 1
        call["adapt_seq"] = seq
        now = time.time()
        if gap > 0:
            call["loss_n"] = call.get("loss_n", 0) + gap
        call["rx_n"] = call.get("rx_n", 0) + 1
        t0 = call.get("adapt_t")
        if t0 is None:
            call["adapt_t"] = now
            return
        if now - t0 < 5.0:
            return
        got = call.get("rx_n", 0)
        lost = call.get("loss_n", 0)
        ratio = lost / float(lost + got) if (lost + got) else 0.0
        call["loss_n"] = 0
        call["rx_n"] = 0
        call["adapt_t"] = now
        call.setdefault("diag", {})["loss_pct"] = round(ratio * 100.0, 1)
        low = bool(call.get("lowrate"))
        if not low and ratio > 0.12 and _ver_ge(call.get("peer_ver"), "2.3"):
            call["lowrate"] = True
            self.post(self.app.on_call_status,
                      "Сеть слабая: 8 кГц для стабильности", "warn")
        elif low and ratio < 0.03:
            call["lowrate"] = False
            self.post(self.app.on_call_status,
                      "Сеть ок: обратно 16 кГц", "ok")

    def _call_pid_match(self, pid):
        """Совпадает ли отправитель пакета с текущим звонком (P2P id или mqtt:ник)."""
        call = self.call
        if call is None:
            return False
        c_key = str(call.get("key", ""))
        if c_key == pid:
            return True
        if c_key.startswith("mqtt:"):
            return c_key[5:] == self._nick_from_peers(pid)
        if str(pid).startswith("mqtt:"):
            return str(pid)[5:] == self._nick_from_peers(c_key)
        return False

    def _cb_voice(self, pid, value):
        call = self.call
        if call is None or not self._call_pid_match(pid):
            return
        # любой пакет от пира (в т.ч. keepalive и пульс тишины HY-DTX) —
        # признак живого звонка
        call["last_rx"] = time.time()
        if call.get("wrtc_on") and (value or {}).get("b"):
            # WebRTC уже несёт голос — старые PCM-дубли подавляем,
            # keepalive/DTX-пульсы продолжают обновлять last_rx
            return
        if call["state"] != "active":
            return
        audio = call.get("audio")
        if audio is None:
            return
        # v2.0.0: порядок кадров, FEC-восстановление и дедупликацию QoS1
        # считает чистая функция voice_rx_plan (проверяется тестами)
        rate8 = (value or {}).get("r") == 8000   # v2.3.0: адаптивное 8 кГц
        new_seq, blobs = voice_rx_plan(call.get("rx_seq", -1), value)
        call["rx_seq"] = new_seq
        self._net_adapt(call, new_seq)
        if not blobs:
            return
        try:
            if len(blobs) > 1:
                # HY-FEC: пакет потерялся, но его кадры приехали копией в
                # следующем пакете — дыры в звуке НЕ БУДЕТ
                d = call.setdefault("diag", {})
                d["fec_recovered"] = d.get("fec_recovered", 0) + 1
            for bl in blobs:
                if bl:
                    if rate8:
                        bl = _up2(bl)
                    audio.play(bl)   # bl — уже сырой PCM int16 (HD Voice)
        except Exception:
            pass

    # ------------------------------------------------------------- v2.4.0 видео
    def _vid_relay_allowed(self):
        """v2.6.3: видео через MQTT-реле разрешено только явной настройкой."""
        try:
            return bool(load_json(CONFIG_PATH, {}).get("vid_relay"))
        except Exception:
            return False

    def toggle_camera(self):
        """Вкл/выкл вебку в активном звонке. True — камера запущена."""
        call = self.call
        if call is None or call.get("state") != "active":
            return False
        if str(call.get("key", "")).startswith("mqtt:") \
                and not self._vid_relay_allowed():
            self.post(self.app.on_call_status,
                      "Видео через реле выключено — включи в настройках связи",
                      "warn")
            return False
        if str(call.get("key", "")).startswith("mqtt:"):
            self.post(self.app.on_call_status,
                      "Реле-видео: 5 кадров/с — на свой риск", "warn")
        th = call.get("cam_thread")
        if th is not None and th.is_alive():
            self._stop_camera()
            try:   # v2.6.7: сообщить собеседнику, что камера выключена
                self._signal(call["key"], {"a": "video",
                                           "id": call.get("id"), "on": 0})
            except Exception:
                pass
            return False
        call["cam_stop"] = False
        th = threading.Thread(target=self._cam_loop, args=(call,), daemon=True)
        call["cam_thread"] = th
        th.start()
        try:   # v2.6.7: сообщить собеседнику, что камера включена
            self._signal(call["key"], {"a": "video",
                                       "id": call.get("id"), "on": 1})
        except Exception:
            pass
        return True

    def _stop_camera(self):
        call = self.call
        if call is not None:
            call["cam_stop"] = True
        self.post(self.app.on_video_state, False)

    def _cam_loop(self, call):
        try:
            from kivy.utils import platform as _plat
        except Exception:
            _plat = ""
        try:
            if _plat == "android":
                self._cam_loop_android(call)
            else:
                self._cam_loop_cv2(call)
        finally:
            call["cam_on"] = False
            self.post(self.app.on_video_state, False)

    def _send_video(self, call, seq, jpeg, mqtt):
        if mqtt and not self._vid_relay_allowed():
            d = call.setdefault("diag", {})
            d["vid_tx_blocked"] = d.get("vid_tx_blocked", 0) + 1
            if d["vid_tx_blocked"] == 1:
                self.post(self.app.on_call_status,
                          "Видео не уходит: включи «Видео через ретранслятор» "
                          "в настройках", "warn")
            return
        if not mqtt:
            node = self.node
            if node is not None:
                try:
                    if not node.peer_writable(call["key"]):
                        return
                except Exception:
                    pass
        try:
            self.send_peer(call["key"], "video",
                           {"s": seq,
                            "b": base64.b64encode(jpeg).decode("ascii")},
                           qos=0)
        except Exception:
            d = call.setdefault("diag", {})
            d["vid_send_err"] = d.get("vid_send_err", 0) + 1

    def _cam_loop_cv2(self, call):
        try:
            import cv2
        except Exception:
            self.post(self.app.on_call_status,
                      "Нет OpenCV: pip install opencv-python", "bad")
            return
        cap = None
        try:
            for idx in (0, 1, -1):
                for be_name, be in (
                        ("DSHOW", getattr(cv2, "CAP_DSHOW", 700)),
                        ("MSMF", getattr(cv2, "CAP_MSMF", 1400)),
                        ("ANY", getattr(cv2, "CAP_ANY", 0))):
                    try:
                        cap = cv2.VideoCapture(idx, be)
                        opened = cap.isOpened()
                        got = opened and cap.read()[0]
                        print("[CAM] idx=%d %s: open=%s frame=%s"
                              % (idx, be_name, opened, got))
                        if got:
                            break
                        cap.release()
                        cap = None
                    except Exception as e:
                        print("[CAM] idx=%d %s: исключение %r"
                              % (idx, be_name, e))
                        cap = None
                if cap is not None:
                    break
            if cap is None:
                print("[CAM] НЕ УДАЛОСЬ ОТКРЫТЬ НИ ОДНУ КОМБИНАЦИЮ.")
                print("[CAM] 1) Параметры Windows > Конфиденциальность > Камера > доступ для классических приложений")
                print("[CAM] 2) закрой приложения с камерой (Zoom/Discord/браузер)")
                print("[CAM] 3) пришли мне все строки [CAM] из консоли")
                try:
                    backs = cv2.videoio_registry.getCameraBackends()
                    print("[CAM] бэкенды камеры в сборке OpenCV: %s"
                          % [str(b) for b in backs])
                except Exception as _e:
                    print("[CAM] registry недоступен: %r" % _e)
                try:
                    info = cv2.getBuildInformation()
                    for ln in info.splitlines():
                        s = ln.strip()
                        if s.startswith("Video I/O:") or "FFMPEG" in s:
                            print("[CAM] сборка:", s)
                except Exception:
                    pass
                self.post(self.app.on_call_status,
                          "Камера не открылась (занята или нет доступа)",
                          "bad")
                return
            mqtt = str(call.get("key", "")).startswith("mqtt:")
            interval = 1.0 / (VID_FPS_MQTT if mqtt else VID_FPS_P2P)
            q = VID_Q_MQTT if mqtt else VID_Q
            seq = 0
            t0 = 0.0
            while (call is self.call and not call.get("stop")
                   and not call.get("cam_stop")):
                if time.time() - t0 < interval:
                    time.sleep(0.01)
                    continue
                t0 = time.time()
                ok, frame = cap.read()
                if not ok:
                    time.sleep(0.05)
                    continue
                try:
                    frame = cv2.resize(frame, (VID_W, VID_H))
                    ok2, enc = cv2.imencode(
                        ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), q])
                    if ok2:
                        seq += 1
                        self._send_video(call, seq, enc.tobytes(), mqtt)
                except Exception:
                    time.sleep(0.05)
        except Exception:
            d = call.setdefault("diag", {})
            d["cam_err"] = d.get("cam_err", 0) + 1
        finally:
            try:
                if cap is not None:
                    cap.release()
            except Exception:
                pass

    def _cam_loop_android(self, call):
        """Захват камеры Android (pyjnius, Camera1): NV21 -> JPEG -> канал video."""
        cam = None
        try:
            from jnius import autoclass, PythonJavaClass, java_method

            class _PrevCb(PythonJavaClass):
                __javainterfaces__ = ["android/hardware/Camera$PreviewCallback"]
                __javacontext__ = "app"

                def __init__(self):
                    super(_PrevCb, self).__init__()
                    self.frames = collections.deque(maxlen=2)

                @java_method("([BLandroid/hardware/Camera;)V")
                def onPreviewFrame(self, data, camera):
                    self.frames.append(data)

            Camera = autoclass("android.hardware.Camera")
            CameraInfo = autoclass("android.hardware.Camera$CameraInfo")
            ImageFormat = autoclass("android.graphics.ImageFormat")
            YuvImage = autoclass("android.graphics.YuvImage")
            Rect = autoclass("android.graphics.Rect")
            SurfaceTexture = autoclass("android.graphics.SurfaceTexture")
            Baos = autoclass("java.io.ByteArrayOutputStream")
            PILImage = None
            try:
                import PIL.Image as PILImage
            except Exception:
                pass
            cam_id = 0
            front = False
            try:
                n = Camera.getNumberOfCameras()
                for i in range(n):
                    info = CameraInfo()
                    Camera.getCameraInfo(i, info)
                    if info.facing == CameraInfo.CAMERA_FACING_FRONT:
                        cam_id = i
                        front = True
                        break
            except Exception:
                pass
            cam = Camera.open(cam_id)
            pr = cam.getParameters()
            best = None
            try:
                for s in pr.getSupportedPreviewSizes():
                    w, h = s.width, s.height
                    if best is None or abs(w * h - VID_W * VID_H) < \
                            abs(best[0] * best[1] - VID_W * VID_H):
                        best = (w, h)
            except Exception:
                pass
            if best:
                pr.setPreviewSize(best[0], best[1])
            try:
                pr.setPreviewFormat(ImageFormat.NV21)
            except Exception:
                pass
            cam.setParameters(pr)
            try:
                cam.setPreviewTexture(SurfaceTexture(0))
            except Exception:
                pass
            cb = _PrevCb()
            cam.setPreviewCallbackWithBuffer(cb)
            buf_sz = (best[0] * best[1] * 3 // 2) if best \
                else (VID_W * VID_H * 3 // 2)
            cam.addCallbackBuffer(bytearray(buf_sz))
            cam.startPreview()
            mqtt = str(call.get("key", "")).startswith("mqtt:")
            interval = 1.0 / (VID_FPS_MQTT if mqtt else VID_FPS_P2P)
            q = VID_Q_MQTT if mqtt else VID_Q
            seq = 0
            t0 = 0.0
            while (call is self.call and not call.get("stop")
                   and not call.get("cam_stop")):
                if time.time() - t0 < interval or not cb.frames:
                    time.sleep(0.01)
                    continue
                t0 = time.time()
                data = cb.frames.popleft()
                try:
                    cam.addCallbackBuffer(data)
                except Exception:
                    pass
                if not best:
                    continue
                w, h = best
                try:
                    yuv = YuvImage(data, ImageFormat.NV21, w, h, None)
                    baos = Baos()
                    yuv.compressToJpeg(Rect(0, 0, w, h), q, baos)
                    jpeg = bytes(baos.toByteArray())
                    if len(jpeg) < 100:
                        continue
                    if PILImage is not None:
                        try:
                            im = PILImage.open(io.BytesIO(jpeg))
                            im = im.transpose(PILImage.ROTATE_270)
                            if front:
                                im = im.transpose(PILImage.FLIP_LEFT_RIGHT)
                            ob = io.BytesIO()
                            im.save(ob, "JPEG", quality=q)
                            jpeg = ob.getvalue()
                        except Exception:
                            pass
                    seq += 1
                    self._send_video(call, seq, jpeg, mqtt)
                except Exception:
                    time.sleep(0.05)
        except Exception:
            self.post(self.app.on_call_status,
                      "Камера Android не открылась (нет доступа?)", "bad")
            d = call.setdefault("diag", {})
            d["cam_err"] = d.get("cam_err", 0) + 1
        finally:
            try:
                if cam is not None:
                    cam.stopPreview()
                    cam.release()
            except Exception:
                pass

    def _cb_video(self, pid, value):
        if not self._call_pid_match(pid):
            return
        call = self.call
        if call is None or call.get("state") != "active":
            return
        b = str((value or {}).get("b") or "")
        if not b:
            return
        try:
            jpeg = base64.b64decode(b)
        except Exception:
            return
        if not jpeg:
            return
        call["last_rx"] = time.time()
        d = call.setdefault("diag", {})
        d["vid_rx"] = d.get("vid_rx", 0) + 1
        if d["vid_rx"] == 1:
            print("[VID] первый кадр от собеседника: %d байт" % len(jpeg))
            self.post(self.app.on_call_status,
                      "Собеседник включил видео", "ok")
        elif d["vid_rx"] % 100 == 0:
            print("[VID] принято кадров: %d" % d["vid_rx"])
        self.post(self.app.on_video_frame, jpeg)


    # ---------------------------------------------------------------- WebRTC
    def _signal_wrtc(self, call, payload):
        """Сигналинг WebRTC по каналу "webrtc" с автоповтором (как _signal)."""
        def attempt(n):
            c = self.call
            if c is None or c.get("id") != call.get("id"):
                return
            try:
                self.send_peer(c["key"], "webrtc", payload, qos=1)
            except Exception:
                if n + 1 < 3:
                    t = threading.Timer(1.0, attempt, (n + 1,))
                    t.daemon = True
                    t.start()
        attempt(0)

    def _wrtc_start(self, call, initiator):
        """Создать RTCPeerConnection; при неудаче звонок продолжается по PCM."""
        if call.get("wrtc") is not None or not _wrtc_available():
            return
        try:
            w = _WebRTCSession(self, call, initiator)
            call["wrtc"] = w
            call.setdefault("diag", {})["wrtc"] = "starting"
            if initiator:
                w.connect()
        except Exception as e:
            call["wrtc"] = None
            call.setdefault("diag", {})["wrtc_err"] = repr(e)[:80]

    def _cb_webrtc(self, pid, value):
        call = self.call
        if call is None:
            return
        c_key = str(call.get("key", ""))
        if c_key != pid:
            # мягкая проверка ключа (P2P <-> MQTT-релей), как в _cb_voice
            if c_key.startswith("mqtt:"):
                if c_key[5:] != self._nick_from_peers(pid):
                    return
            elif str(pid).startswith("mqtt:"):
                if str(pid)[5:] != self._nick_from_peers(c_key):
                    return
            else:
                return
        value = value or {}
        call["last_rx"] = time.time()
        a = str(value.get("a") or "")
        if a == "offer":
            if call.get("wrtc") is None:
                self._wrtc_start(call, False)
            w = call.get("wrtc")
            if w is not None:
                w.accept_offer(str(value.get("sdp") or ""))
        elif a == "answer":
            w = call.get("wrtc")
            if w is not None:
                w.accept_answer(str(value.get("sdp") or ""))
        elif a == "candidate":
            w = call.get("wrtc")
            if w is not None:
                w.add_candidate(str(value.get("candidate") or ""))

    # ---------------------------------------------------------------- очистка
    def _write_diag(self, call):
        """v1.8.0: по окончании звонка дописываем счётчики в ~/hearyou_diag.txt.

        По этому файлу видно, ГДЕ рвётся голос: неуспевающие такты (late_ticks),
        переполненный пир (not_writable), сбои отправки (send_err/send_ms_max),
        дыры воспроизведения (underruns/max_gap_ms) и метрики сети (srtt/loss)."""
        try:
            d = call.get("diag") or {}
            lines = ["=== звонок " + time.strftime("%Y-%m-%d %H:%M:%S") + " ===",
                     "версия: " + VERSION,
                     "транспорт: " + ("ретранслятор"
                                      if str(call.get("key", "")).startswith("mqtt:")
                                      else "прямой P2P")]
            for k in sorted(d):
                v = d[k]
                if k == "send_ms_sum" and d.get("send_n"):
                    v = "%s (avg %.1f ms)" % (round(v, 1), v / d["send_n"])
                lines.append("  %s: %s" % (k, v))
            ad = getattr(call.get("audio"), "diag", None)
            if ad:
                lines.append("  -- аудио --")
                for k in sorted(ad):
                    lines.append("  %s: %s" % (k, ad[k]))
            with open(os.path.join(os.path.expanduser("~"),
                                   "hearyou_diag.txt"),
                      "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception:
            pass

    def _cleanup_call(self):
        call = self.call
        self.call = None
        if call is not None:
            call["stop"] = True
            self._stop_camera()
            w = call.get("wrtc")
            if w is not None:
                try:
                    w.close()
                except Exception:
                    pass
            self._write_diag(call)
            audio = call.get("audio")
            if audio is not None:
                try:
                    audio.close()
                except Exception:
                    pass

    def on_call_peer_gone(self, pid):
        call = self.call
        if call is not None and call.get("key") == pid:
            self._cleanup_call()
            self.post(self.app.on_call_ended, pid, "Соединение потеряно")

# ----------------------------------------------------------------------
# СЕТЬ: сборка Backend
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — Backend: сборка всех сетевых миксинов в один объект.



class Backend(BusMixin, NodeMixin, RelayMixin, SessionsMixin,
              HunterMixin, MessagingMixin, CallMixin):
    def __init__(self, app):
        self.app = app
        self.node = None
        self.ready = False
        self.my_port = 0
        self.my_nick = ""
        self.q = queue.Queue()
        self.sessions = {}
        self.hunt = None
        self.hunt_timer = None
        self._helloed = False
        self._seen_ids = {}
        self.public_ip = ""
        self.mqtt = None
        self._rooms_sub = set()
        self.last_send_mode = ""
        self.stopped = False
        self.call = None

    def shutdown(self):
        self.stopped = True
        self.stop_hunt()
        self._cleanup_call()
        try:
            if self.node is not None:
                self.node.stop()
                self.node.destroy()
        except Exception:
            pass
        try:
            if self.mqtt is not None:
                self.mqtt.stopped = True
                self.mqtt._drop()
        except Exception:
            pass

# ----------------------------------------------------------------------
# UI: экран регистрации
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — экран регистрации: ввод ника, проверка (свободен/занят), вход.




class RegScreenMixin:
    def build_reg_screen(self):
        root = AnchorLayout(anchor_x="center", anchor_y="center")

        card = BoxLayout(orientation="vertical", size_hint=(None, None),
                         width=min(dp(352), Window.width - dp(32)),
                         padding=[dp(24), dp(24)],
                         spacing=dp(12))
        card_bg(card, radius=(20,), color=CARD)
        card.bind(minimum_height=card.setter("height"))

        # ---- логотип
        logo_holder = AnchorLayout(size_hint=(1, None), height=dp(84))
        logo_holder.add_widget(avatar_label("H", dp(78)))
        card.add_widget(logo_holder)

        ttl = Label(markup=True,
                    text="[b][color=" + FG + "][size="
                         + str(int(dp(24))) + "]HEARYOU[/size][/color][/b]",
                    halign="center", valign="middle", size_hint=(1, None),
                    height=dp(30))
        ttl.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        card.add_widget(ttl)

        sub = status_label()
        sub.halign = "center"
        sub.text = "[color=" + MUTED + \
            "]P2P-мессенджер: чат и звонки без сервера[/color]"
        sub.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        card.add_widget(sub)

        card.add_widget(BoxLayout(size_hint=(1, None), height=dp(8)))

        # ---- ник
        self.nick_input = styled_input(hint_text="придумай ник (a-z, 0-9)",
                                       size_hint_y=None, height=dp(48))
        self.nick_input.font_size = dp(16)
        self.nick_input.bind(text=self.on_nick_text)
        card.add_widget(self.nick_input)

        self.nick_status = status_label()
        self.nick_status.text = "Придумай ник и нажми «Продолжить»"
        card.add_widget(self.nick_status)

        card.add_widget(BoxLayout(size_hint=(1, None), height=dp(4)))

        # ---- кнопки
        go = styled_button("Продолжить", ACCENT_BTN,
                           size_hint=(1, None), height=dp(50),
                           font_size=dp(15), radius=dp(14))
        go.bind(on_release=lambda i: self.try_continue())
        card.add_widget(go)

        check = styled_button("Проверить, свободен ли ник",
                              GRAY_BTN,
                              size_hint=(1, None), height=dp(44),
                              font_size=dp(13), radius=dp(12))
        check.color = TXT
        check.bind(on_release=lambda i: self.do_check())
        card.add_widget(check)

        card.add_widget(BoxLayout(size_hint=(1, None), height=dp(4)))
        card.add_widget(divider())

        foot = status_label()
        foot.halign = "center"
        foot.text = "[color=" + MUTED + "]v" + VERSION + \
            " · librats + MQTT-ретранслятор[/color]"
        foot.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        card.add_widget(foot)

        root.add_widget(card)
        return root

    # ---------------------------------------------------------------- логика
    def on_nick_text(self, instance, value):
        nick = value.strip().lower()
        if nick != value:
            instance.text = nick
            return
        if not nick:
            self.set_nick_status("Придумай ник и нажми «Продолжить»", "")
        elif not NICK_RE.match(nick):
            self.set_nick_status("3-20 символов: a-z, 0-9, _ , -", "bad")
        else:
            self.set_nick_status("Ник выглядит нормально", "ok")

    def set_nick_status(self, text, kind=""):
        color = {"ok": OK, "bad": BAD, "warn": WARN}.get(kind, MUTED)
        self.nick_status.text = "[color=" + color + "]" + esc(text) + "[/color]"

    def do_check(self):
        nick = self.nick_input.text.strip().lower()
        if not NICK_RE.match(nick):
            self.set_nick_status("Ник: 3-20 символов a-z, 0-9, _ , -", "bad")
            return
        if self.backend.mqtt is None or not self.backend.mqtt.connected:
            self.set_nick_status("Ретранслятор ещё подключается…", "warn")
            return
        self._nick_state = {"nick": nick, "done": False}
        try:
            self.backend.mqtt.publish(
                MQTT_PREFIX + "/want/" + nick,
                json.dumps({"f": self.backend.my_nick or ""}).encode("utf-8"),
                qos=1)
        except Exception:
            pass
        self.set_nick_status("Проверяю ник «" + nick + "»…", "")
        Clock.schedule_once(self._nick_check_done, 3.0)

    def _nick_check_done(self, dt):
        st = self._nick_state
        if st and not st.get("done"):
            st["done"] = True
            self.set_nick_status("Ник «" + st["nick"] + "» свободен", "ok")

    def try_continue(self):
        nick = self.nick_input.text.strip().lower()
        if not NICK_RE.match(nick):
            self.set_nick_status("Ник: 3-20 символов a-z, 0-9, _ , -", "bad")
            return
        st = self._nick_state
        if st and st.get("nick") == nick and st.get("done") \
                and "занят" in self.nick_status.text:
            self.set_nick_status("Ник занят — выбери другой", "bad")
            return
        be = self.backend
        be.my_nick = nick
        cfg_all = load_json(CONFIG_PATH, {})
        cfg_all["nick"] = nick
        save_json(CONFIG_PATH, cfg_all)
        self._nick_state = None
        self.set_nick_status("Запускаю сеть…", "ok")
        # сеть могла уже быть готова (стартует при запуске приложения) —
        # тогда сразу в чат; иначе ждём готовности в _wait_node
        if be.ready:
            self.on_registered()
        elif self.sm.current != "chat":
            Clock.schedule_interval(self._wait_node, 0.5)

    def _wait_node(self, dt):
        # ждём готовности сети после регистрации ника
        if self.sm.current == "chat":
            return False
        if self.backend.ready and self.backend.my_nick:
            self.on_registered()
            return False
        return True

# ----------------------------------------------------------------------
# UI: главный экран
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — главный экран: шапка (меню, аватар пира, имя, статус, звонок,
# новый чат), лента сообщений, панель ввода.



class _RootFL(FloatLayout):
    """v2.9.0: свайп вправо на телефоне возвращает из переписки к чатам."""

    def __init__(self, app=None, **kw):
        super(_RootFL, self).__init__(**kw)
        self.app = app

    def on_touch_move(self, touch):
        app = self.app
        if (app is not None
                and not getattr(touch, "is_mouse_scrolling", True)
                and not app.modal_open and not app.call_open
                and is_phone()
                and getattr(app, "_chat_page_open", False)):
            tot_dx = touch.sx - getattr(touch, "ox", touch.sx)
            tot_dy = touch.sy - getattr(touch, "oy", touch.sy)
            if tot_dx > 0.12 and abs(tot_dy) < abs(tot_dx) * 0.8:
                app.close_chat_page()
                return True
        return super(_RootFL, self).on_touch_move(touch)


class LogScroll(ScrollView):
    """v2.8.1: тап по ленте убирает клавиатуру (поведение мессенджеров),
    при этом тап честно доходит до пузырей и кнопок ГС."""

    app = None

    def on_touch_down(self, touch):
        app = self.app
        if (app is not None
                and not getattr(touch, "is_mouse_scrolling", False)):
            ti = getattr(app, "msg_input", None)
            if ti is not None and ti.focus:
                ti.focus = False
        return super(LogScroll, self).on_touch_down(touch)


class _CoverVL(BoxLayout):
    """v2.9.2: завеса «выбери чат» — пока чат не выбран, закрывает правую
    панель целиком и перехватывает все касания (ни звонка, ни ввода)."""

    def on_touch_down(self, touch):
        if self.disabled:
            return super(_CoverVL, self).on_touch_down(touch)
        if self.collide_point(*touch.pos):
            return True
        return super(_CoverVL, self).on_touch_down(touch)


class ChatScreenMixin:
    def build_chat_screen(self):
        root = _RootFL(self)
        self.chat_root = root
        phone = is_phone()

        # v2.9.0: страница переписки (шапка + лента + ввод).
        # ПК — стоит справа от постоянного сайдбара;
        # телефон — выезжает справа поверх списка чатов.
        # v2.9.2: обёртка — настоящая переписка + завеса «выбери чат»
        conv_wrap = FloatLayout(size_hint=(None, 1))
        self.conv_page = conv_wrap
        # v3.1.1: БАГ-ФИКС. FloatLayout позиционирует детей ТОЛЬКО по pos_hint;
        # без {"x": 0, "y": 0} main оставался в (0,0) ОКНА, пока conv_wrap
        # уезжал на x=280 — весь диалог рендерился под сайндбаром.
        main = BoxLayout(orientation="vertical", pos_hint={"x": 0, "y": 0})
        conv_wrap.add_widget(main)
        if phone:
            conv_wrap.pos = (Window.width, 0)

        # ---- шапка (тёмная панель с тонкой нижней границей)
        header = BoxLayout(size_hint=(1, None),
                           height=dp(60) if is_phone() else dp(64),
                           padding=[dp(8), dp(6)], spacing=dp(8))
        with header.canvas.before:
            Color(*SURFACE)
            self._hdr_bg = Rectangle(pos=header.pos, size=header.size)
            Color(1, 1, 1, 0.05)
            self._hdr_ln = Rectangle(pos=(header.x, header.y),
                                     size=(header.width, dp(1)))
        header.bind(
            pos=lambda i, p: (setattr(self._hdr_bg, "pos", p),
                              setattr(self._hdr_ln, "pos", (p[0], p[1]))),
            size=lambda i, s: (setattr(self._hdr_bg, "size", s),
                               setattr(self._hdr_ln, "size", (s[0], dp(1)))))

        # v2.9.0: телефон — «назад» к списку чатов; ПК — сайдбар и так виден
        if phone:
            back = icon_button("\u2190")
            back.bind(on_release=lambda i: self.close_chat_page())
            header.add_widget(back)
        else:
            # v3.0.0: ПК — показать/скрыть панель чатов
            burger = icon_button("\u2261")
            burger.bind(on_release=lambda i: self.toggle_sidebar())
            header.add_widget(burger)

        # аватар активного чата (обновляется из update_title)
        self.header_av_holder = AnchorLayout(size_hint=(None, 1), width=dp(44))
        header.add_widget(self.header_av_holder)

        # имя + статус соединения (как в Telegram)
        tblock = BoxLayout(orientation="vertical", size_hint=(1, 1),
                           spacing=dp(1))
        self.chat_title = Label(markup=True, halign="left", valign="middle",
                                text="[b]HEARYOU[/b]", color=TXT,
                                font_size=dp(17), size_hint=(1, 1))
        # v3.1.1: text_size=(w, h) — valign центрирует заголовок по высоте шапки
        self.chat_title.bind(size=lambda i, s: setattr(i, "text_size", s))
        self.conn_label = status_label()
        self.conn_label.text = "Подключение…"
        tblock.add_widget(self.chat_title)
        tblock.add_widget(self.conn_label)
        header.add_widget(tblock)

        call_btn = icon_button("Звонок", GREEN_BTN,
                               width=dp(78) if is_phone() else dp(96),
                               font=dp(13) if is_phone() else dp(14))
        call_btn.bind(on_release=lambda i: self.start_call())
        header.add_widget(call_btn)
        # v3.0.0: шестерёнка настроек в шапке диалога
        hdr_gear = gear_button(48)
        hdr_gear.bind(on_release=lambda i: self.open_audio_settings())
        header.add_widget(hdr_gear)
        main.add_widget(header)

        # ---- лента сообщений (FloatLayout: скролл + плашка «новые»)
        # v2.8.1: автоскролл только когда пользователь у нижнего края,
        # иначе показываем плашку «Новые сообщения» (как в Telegram)
        # v3.1.1: pos_hint — иначе scroll остаётся в (0,0) окна при переносе
        # msg_area (лента уезжала вниз под панель ввода).
        scroll = LogScroll(bar_width=dp(4), do_scroll_x=False,
                           bar_color=(1, 1, 1, 0.15),
                           pos_hint={"x": 0, "y": 0})
        scroll.app = self
        self.msg_scroll = scroll
        scroll.bind(scroll_y=self._on_log_scroll)
        self.log_grid = GridLayout(cols=1, size_hint_y=None, spacing=dp(3),
                                   padding=[dp(10), dp(10)])
        self.log_grid.bind(minimum_height=self.log_grid.setter("height"))
        scroll.add_widget(self.log_grid)
        msg_area = FloatLayout()
        msg_area.add_widget(scroll)
        chip = styled_button("\u25bc Новые сообщения", ACCENT_BTN,
                             size_hint=(None, None), size=(dp(200), dp(38)),
                             font_size=dp(13), radius=dp(19))
        chip.pos_hint = {"center_x": 0.5, "y": 0.015}
        chip.opacity = 0
        chip.disabled = True
        chip.bind(on_release=lambda i: self._jump_bottom())
        msg_area.add_widget(chip)
        self._new_msg_chip = chip
        self._chip_on = False
        main.add_widget(msg_area)

        # ---- панель ввода
        input_row = BoxLayout(size_hint=(1, None), height=dp(62),
                              padding=[dp(10), dp(7)], spacing=dp(8))
        with input_row.canvas.before:
            Color(*SURFACE)
            self._inp_bg = Rectangle(pos=input_row.pos, size=input_row.size)
            Color(1, 1, 1, 0.05)
            self._inp_ln = Rectangle(pos=(input_row.x, input_row.top),
                                     size=(input_row.width, dp(1)))
        input_row.bind(
            pos=lambda i, p: (setattr(self._inp_bg, "pos", p),
                              setattr(self._inp_ln, "pos",
                                      (p[0], p[1] + i.height - dp(1)))),
            size=lambda i, s: (setattr(self._inp_bg, "size", s),
                               setattr(self._inp_ln, "size", (s[0], dp(1)))))

        # v2.7.0: кнопка ГС — зажми и говори
        vm_btn = icon_button("\U0001f399", GREEN_BTN, width=dp(48))
        vm_btn.bind(on_press=lambda i: self.start_voice_rec())
        vm_btn.bind(on_release=lambda i: self.stop_voice_rec())
        self._vm_mic_btn = vm_btn
        input_row.add_widget(vm_btn)

        # подсказка — только ASCII (без «…»): на части систем глиф «…» в
        # TextInput рисуется как «?»; font_size задаём сразу при создании
        self.msg_input = styled_input(hint_text="Сообщение...",
                                      font_size=dp(16))
        self.msg_input.bind(on_text_validate=lambda i: self.try_send())
        self.msg_input.text = ""
        input_row.add_widget(self.msg_input)

        send = icon_button("»", ACCENT_BTN, width=dp(48))
        send.bind(on_release=lambda i: self.try_send())
        self.send_btn = send
        input_row.add_widget(send)
        main.add_widget(input_row)

        # v2.3.0: адаптация к софт-клавиатуре и изменению размера окна
        try:
            Window.bind(keyboard_height=self._on_kb_height)
        except Exception:
            pass
        Window.bind(size=self._on_win_resize)

        root.add_widget(conv_wrap)  # v2.9.3 hotfix: main уже внутри conv_wrap

        # ---- модалка (состояние)
        self.modal_open = False
        self.modal_status = None
        self._modal_widgets = []
        self.menu_key = None

        # ---- поле ника/адреса пира (живёт без родителя, использует модалка)
        self.peer_input = styled_input(hint_text="ник или IP:PORT",
                                       size_hint_y=None, height=dp(48))
        self.peer_input.bind(on_text_validate=lambda i: self.try_connect())

        # ---- v2.9.2: завеса «выбери чат» — видна, пока нет выбранного чата
        veil = _CoverVL(orientation="vertical",
                        pos_hint={"x": 0, "y": 0})
        with veil.canvas:
            Color(*BG)
            veil._bg = Rectangle(pos=veil.pos, size=veil.size)
        veil.bind(pos=lambda i, p: setattr(i._bg, "pos", p),
                  size=lambda i, s: setattr(i._bg, "size", s))
        vcenter = AnchorLayout()
        vbox = BoxLayout(orientation="vertical", size_hint=(None, None),
                         size=(dp(300), dp(150)), spacing=dp(14))
        vav = AnchorLayout(size_hint=(1, None), height=dp(76))
        vav.add_widget(avatar_label("HY", dp(76)))
        vlb = hint_label(
            ("Выбери чат слева или создай новый\n"
             "кнопкой «+ Новый чат»") if not phone
            else "Выбери чат в списке или создай новый\nкнопкой «+»")
        # v3.1.1: иначе блок «аватар + подсказка» прибивался к низу vbox
        vlb.size_hint_y = 1
        vlb.bind(size=lambda i, s: setattr(i, "text_size", s))
        vbox.add_widget(vav)
        vbox.add_widget(vlb)
        vcenter.add_widget(vbox)
        veil.add_widget(vcenter)
        conv_wrap.add_widget(veil)
        self._nochat_veil = veil

        # ---- v2.9.0: страница чатов (сайдбар)
        self._build_sidebar(root, phone)

        # ---- геометрия страниц
        if phone:
            root.bind(size=self._pages_sync, pos=self._pages_sync)
            Clock.schedule_once(self._pages_sync, 0)
        else:
            root.bind(size=self._pc_sync, pos=self._pc_sync)
            Clock.schedule_once(self._pc_sync, 0)
        return root

    def _on_kb_height(self, win, h):
        # софт-клавиатура появилась: below_target уже поднимает окно,
        # мы только возвращаем фокус ленты на последние сообщения
        if h and self._near_bottom():
            Clock.schedule_once(self._scroll_bottom, 0.15)

    def _on_win_resize(self, *a):
        Clock.schedule_once(self._rewrap_bubbles, 0.12)

    def _rewrap_bubbles(self, dt):
        grid = getattr(self, "log_grid", None)
        if grid is None:
            return
        for ch in list(grid.children):
            if hasattr(ch, "_rewrap"):
                ch._rewrap()

# ----------------------------------------------------------------------
# UI: лента сообщений
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — лента чата: пузыри, заголовок с аватаром, кнопка отправки,
# красивые пустые состояния.



class ChatViewMixin:
    # ---------------------------------------------------------------- пусто
    def _empty_state(self, text):
        box = BoxLayout(orientation="vertical", size_hint_y=None,
                        height=dp(210), spacing=dp(14), padding=[0, dp(30)])
        box.is_stub = True
        top = AnchorLayout(size_hint=(1, None), height=dp(80))
        top.add_widget(avatar_label("HY", dp(76)))
        box.add_widget(top)
        lb = hint_label(text)
        # v3.1.1: подпись занимает остаток высоты и центрируется
        lb.size_hint_y = 1
        lb.bind(size=lambda i, s: setattr(i, "text_size", s))
        box.add_widget(lb)
        return box

    def _date_divider(self, ts):
        txt = ""
        try:
            lt = time.localtime(ts)
            now = time.localtime()
            yd = time.localtime(time.mktime(now) - 86400.0)
            if (lt.tm_year, lt.tm_yday) == (now.tm_year, now.tm_yday):
                txt = "Сегодня"
            elif (lt.tm_year, lt.tm_yday) == (yd.tm_year, yd.tm_yday):
                txt = "Вчера"
            else:
                txt = time.strftime("%d.%m.%Y", lt)
        except Exception:
            txt = ""
        lbl = hint_label(txt)
        lbl.size_hint_y = None
        lbl.height = dp(26)
        return lbl

    def rebuild_messages(self):
        grid = self.log_grid
        grid.clear_widgets()
        sess = self.backend.sessions.get(self.active_key) \
            if self.active_key else None
        if sess is None:
            # v2.9.1: текст по платформе (бургера больше нет)
            grid.add_widget(self._empty_state(
                ("Выбери чат слева или создай новый\n"
                 "кнопкой «+ Новый чат»") if not is_phone()
                else "Выбери чат в списке или создай новый\nкнопкой «+»"))
            return
        if not sess.messages:
            grid.add_widget(self._empty_state(
                "Здесь пока тихо — напиши первым"))
            return
        prev_day = None
        prev_mine = None
        for row in sess.messages:
            text, mine, _system, ts = (row + [0.0])[:4]
            day = None
            if ts:
                try:
                    _lt = time.localtime(ts)
                    day = (_lt.tm_year, _lt.tm_yday)
                except Exception:
                    day = None
            if day is not None and day != prev_day:
                grid.add_widget(self._date_divider(ts))
                prev_day = day
                prev_mine = None
            grouped = (prev_mine == mine and not _system)
            grid.add_widget(BubbleRow(text, mine, ts, grouped=grouped))
            prev_mine = None if _system else mine
        Clock.schedule_once(self._scroll_bottom, 0.05)

    def add_bubble_now(self, key, text, mine, ts):
        if self.active_key != key:
            return
        grid = self.log_grid
        # убрать заглушку «нет сообщений»
        if len(grid.children) == 1 and getattr(grid.children[0],
                                               "is_stub", False):
            grid.clear_widgets()
        grouped = False
        sess = self.backend.sessions.get(self.active_key) \
            if self.active_key else None
        if sess is not None and len(sess.messages) >= 2:
            prev = sess.messages[-2]
            try:
                grouped = (bool(prev[1]) == bool(mine) and not prev[2])
            except Exception:
                grouped = False
        grid.add_widget(BubbleRow(text, mine, ts, grouped=grouped))
        # v2.8.1: свои сообщения и «почти у нижнего края» — едем вниз,
        # иначе не выкидываем пользователя из истории и показываем плашку
        if mine or self._near_bottom():
            Clock.schedule_once(self._scroll_bottom, 0.05)
        else:
            self._show_new_chip()

    def _scroll_bottom(self, dt):
        self._hide_new_chip()
        try:
            self.log_grid.parent.scroll_y = 0.0
        except Exception:
            pass

    # ------------------- v2.8.1: умный автоскролл и плашка «новые»
    def _near_bottom(self):
        sv = getattr(self, "msg_scroll", None)
        try:
            return sv is None or sv.scroll_y <= 0.08
        except Exception:
            return True

    def _on_log_scroll(self, sv, val):
        if val <= 0.05:
            self._hide_new_chip()

    def _show_new_chip(self):
        chip = getattr(self, "_new_msg_chip", None)
        if chip is None or getattr(self, "_chip_on", False):
            return
        self._chip_on = True
        chip.disabled = False
        Animation(opacity=1, d=0.15).start(chip)

    def _hide_new_chip(self, *a):
        chip = getattr(self, "_new_msg_chip", None)
        if chip is None or not getattr(self, "_chip_on", False):
            return
        self._chip_on = False
        chip.disabled = True
        Animation(opacity=0, d=0.15).start(chip)

    def _jump_bottom(self, *a):
        self._hide_new_chip()
        self._scroll_bottom(0)

    # ---------------------------------------------------------------- шапка
    def _update_header_avatar(self, sess):
        holder = getattr(self, "header_av_holder", None)
        if holder is None:
            return
        holder.clear_widgets()
        if sess is not None:
            holder.add_widget(
                avatar_label(sess.nick, dp(38), online=sess.online))

    def update_title(self):
        be = self.backend
        sess = be.sessions.get(self.active_key) if self.active_key else None
        if sess is None:
            self.chat_title.text = "[b]HEARYOU[/b]"
        else:
            dot = "[color=" + OK + "]●[/color] " if sess.online \
                else "[color=" + MUTED + "]●[/color] "
            self.chat_title.text = dot + "[b][color=" + FG + "]" \
                                   + esc(sess.nick) + "[/color][/b]"
        self._update_header_avatar(sess)

    def update_send_btn(self):
        be = self.backend
        sess = be.sessions.get(self.active_key) if self.active_key else None
        ok = sess is not None and sess.online
        # v2.9.2: чат не выбран — справа завеса, никакого ввода и звонка
        veil = getattr(self, "_nochat_veil", None)
        if veil is not None:
            veil.opacity = 0 if ok else 1
            veil.disabled = bool(ok)
        self.send_btn.disabled = not ok
        self.send_btn.fill = ACCENT_BTN if ok \
            else (0.1529, 0.1725, 0.2118, 1)
        self.send_btn.color = (1, 1, 1, 1) if ok else (1, 1, 1, 0.35)
        try:
            self.msg_input.disabled = not ok
            self.msg_input.hint_text = ("Сообщение..."
                                        if ok else "Собеседник не подключён")
        except AttributeError:
            pass
        try:
            self._vm_mic_btn.disabled = not ok
        except AttributeError:
            pass

# ----------------------------------------------------------------------
# UI: действия пользователя
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — действия пользователя: подключение, отправка, статус-строка.



class ComposeMixin:
    def set_conn(self, text, kind=""):
        color = {"ok": OK, "bad": BAD, "warn": WARN}.get(kind, MUTED)
        self.conn_label.text = "[color=" + color + "]" + esc(text) + "[/color]"
        if self.modal_open and self.modal_status is not None:
            self.modal_status.text = self.conn_label.text

    def copy_addr(self):
        from kivy.core.clipboard import Clipboard
        be = self.backend
        addr = self.my_addr or be.my_addr()
        self.my_addr = addr
        if addr:
            Clipboard.copy(addr)
            self.set_conn("Адрес скопирован: " + addr, "ok")
        else:
            self.set_conn("Адрес пока неизвестен", "warn")

    def try_connect(self):
        text = self.peer_input.text if self.peer_input else ""
        if not text.strip():
            self.set_conn("Введи ник или IP:PORT", "warn")
            return
        res = self.backend.connect_to(text)
        if res:
            self.set_conn(res, "warn")
            if ADDR_RE.match(text.strip().lower()):
                # прямой dial по адресу при NAT часто не проходит —
                # через 25 сек подскажем путь через ретранслятор
                Clock.schedule_once(
                    lambda dt: self._addr_dial_check(text), 25.0)

    def _addr_dial_check(self, text):
        try:
            be = self.backend
            if not any(s.online for s in be.sessions.values()):
                self.set_conn("Напрямую не вышло (NAT). Открой «+ Новый чат» "
                              "и введи НИК собеседника — свяжу через ретранслятор", "warn")
        except Exception:
            pass

    def try_send(self):
        text = self.msg_input.text.strip()
        if not text:
            return
        if not self.active_key:
            # молча не выходим: объясняем, почему ничего не ушло
            # (иначе набранный текст навсегда застревает в поле)
            self.set_conn("Сначала выбери чат (≡) или создай новый «+»", "warn")
            return
        sess = self.backend.sessions.get(self.active_key)
        if sess is None or not sess.online:
            self.set_conn("Собеседник не подключён — писать нельзя", "warn")
            return
        self.msg_input.text = ""
        self.backend.send_text(self.active_key, text)

    # ------------------------------------------------ v2.7.0: ГС

    def start_voice_rec(self, *a):
        """Зажали кнопку ГС — пошла запись."""
        if getattr(self, "_vm_rec", None) is not None:
            return
        key = self.active_key
        sess = self.backend.sessions.get(key) if key else None
        if sess is None or not sess.online:
            self.set_conn("Собеседник не подключён — ГС не записать", "warn")
            return
        st = {"stop": False, "pcm": b"", "dur": 0.0, "err": "",
              "key": key, "t0": time.time(), "thr": None}
        thr = threading.Thread(target=vm_record_worker, args=(st,),
                               daemon=True)
        st["thr"] = thr
        self._vm_rec = st
        thr.start()
        self._vm_mic_btn.text = "\u23f9"
        self._vm_tick_ev = Clock.schedule_interval(self._vm_tick, 0.3)

    def _vm_tick(self, dt):
        st = getattr(self, "_vm_rec", None)
        if st is None:
            return
        btn = getattr(self, "_vm_mic_btn", None)
        if btn is not None:
            btn.text = "%d c" % int(time.time() - st["t0"])

    def stop_voice_rec(self, *a):
        """Отпустили кнопку — стоп записи и отправка."""
        st = getattr(self, "_vm_rec", None)
        if st is None:
            return
        self._vm_rec = None
        ev = getattr(self, "_vm_tick_ev", None)
        if ev is not None:
            ev.cancel()
        btn = getattr(self, "_vm_mic_btn", None)
        if btn is not None:
            btn.text = "\U0001f399"
        st["stop"] = True
        thr = st.get("thr")
        if thr is not None:
            thr.join(timeout=2.0)
        pcm = st.get("pcm") or b""
        dur = st.get("dur") or (time.time() - st["t0"])
        if st.get("err"):
            self.set_conn(st["err"], "bad")
            return
        if not pcm or dur < VM_MIN_SEC:
            self.set_conn("Слишком коротко — ГС не отправлено", "warn")
            return
        # DSP как в звонке: чистим гул, выравниваем громкость, мягкий клип
        try:
            pcm = HighPassFilter(rate=VM_RATE, cutoff=80.0).process(pcm)
            pcm = AGC().process(pcm)
            pcm = soft_clip(pcm)
        except Exception:
            pass
        self.backend.send_voice_msg(st["key"], pcm, dur)

    def play_voice_msg(self, ts):
        """Играем ГС с диска. Возвращает True, если воспроизведение начато."""
        prev = getattr(self, "_vm_play", None)
        if prev is not None:
            prev["st"]["stop"] = True
            thr = prev.get("thr")
            if thr is not None:
                thr.join(timeout=1.0)
            self._vm_play = None
        path = vm_path(ts)
        if not os.path.exists(path):
            self.set_conn("Файл ГС не найден на этом устройстве", "warn")
            return False
        st = {"stop": False, "path": path, "err": "", "pos": 0.0, "thr": None}
        thr = threading.Thread(target=vm_play_worker, args=(st,),
                               daemon=True)
        st["thr"] = thr
        self._vm_play = {"ts": ts, "st": st, "thr": thr}
        thr.start()
        return True

    def stop_voice_play(self):
        """Остановить текущее воспроизведение ГС (если играет)."""
        prev = getattr(self, "_vm_play", None)
        if prev is None:
            return False
        prev["st"]["stop"] = True
        thr = prev.get("thr")
        if thr is not None:
            thr.join(timeout=1.0)
        self._vm_play = None
        return True

# ----------------------------------------------------------------------
# UI: выдвижная панель
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — выдвижная панель: профиль, список чатов, новый чат.



class DrawerMixin:
    def _build_sidebar(self, root, phone):
        """v2.9.0: панель чатов. ПК — всегда видна слева (280dp),
        телефон — отдельный экран на всю ширину."""
        w = root.width if phone else dp(280)
        self._sb_w = w
        d = BoxLayout(orientation="vertical", size_hint=(None, 1), width=w,
                      pos=(0, 0), padding=[dp(12), dp(12)], spacing=dp(10))
        with d.canvas.before:
            Color(*SURFACE)
            self._drawer_bg = Rectangle(pos=d.pos, size=d.size)
            Color(1, 1, 1, 0.06)
            self._drawer_ln = Rectangle(pos=(w - dp(1), 0), size=(dp(1), 1))
        d.bind(pos=lambda i, p: (setattr(self._drawer_bg, "pos", p),
                                 setattr(self._drawer_ln, "pos",
                                         (p[0] + i.width - dp(1), p[1]))),
               size=lambda i, s: (setattr(self._drawer_bg, "size", s),
                                  setattr(self._drawer_ln, "size",
                                          (dp(1), s[1]))))
        self.drawer = d

        # ---- v3.0.0: минимум — свой аватар (тап -> профиль) и кнопка «+»
        top = BoxLayout(size_hint=(1, None), height=dp(52), spacing=dp(10))
        av = avatar_label("", dp(48))
        av.pos_hint = {"center_y": 0.5}
        try:
            av._av_col.rgba = self._my_acolor()
        except Exception:
            pass
        self._drawer_av = av
        self.drawer_avatar = av.children[0]

        def _open_prof(w, touch):
            if w.collide_point(*touch.pos):
                self.open_profile_screen()
                return True
            return False
        av.bind(on_touch_down=_open_prof)
        top.add_widget(av)
        top.add_widget(Widget(size_hint=(1, 1)))
        plus = icon_button("+", ACCENT_BTN, font=26)
        plus.size_hint_y = None
        plus.height = dp(48)
        plus.bind(on_release=lambda i: self.new_chat())
        self.new_chat_btn = plus
        top.add_widget(plus)
        d.add_widget(top)

        d.add_widget(divider())

        # ---- список чатов
        cap = status_label()
        cap.text = "[b]ЧАТЫ[/b]"
        cap.color = TXT_MUTED
        d.add_widget(cap)
        scroll = ScrollView(do_scroll_x=False, bar_width=dp(3),
                            bar_color=(1, 1, 1, 0.15))
        self.chat_list_grid = GridLayout(cols=1, size_hint_y=None,
                                         spacing=dp(4), padding=[0, dp(2)])
        self.chat_list_grid.bind(minimum_height=self.chat_list_grid.setter(
            "height"))
        scroll.add_widget(self.chat_list_grid)
        d.add_widget(scroll)

        root.add_widget(d)

    # ---------------------------------------------------------------- открыть/закрыть
    # ------------------- v2.9.0: навигация «список чатов ↔ переписка»
    def open_chat_page(self, *a):
        """Телефон: показать переписку (страница выезжает справа)."""
        if not is_phone() or self._chat_page_open:
            return
        self._chat_page_open = True
        r = self.chat_root
        Animation(x=r.x, d=0.18, t="out_quad").start(self.conv_page)

    def close_chat_page(self, *a):
        """Телефон: вернуться к списку чатов."""
        if not is_phone() or not self._chat_page_open:
            return
        self._chat_page_open = False
        try:
            self.msg_input.focus = False
        except Exception:
            pass
        r = self.chat_root
        Animation(x=r.x + r.width, d=0.18, t="out_quad").start(self.conv_page)

    # --------------------------------------- v3.0.0: панель, профиль, аватар
    def toggle_sidebar(self, *a):
        """ПК: показать/скрыть панель чатов."""
        if is_phone() or getattr(self, "chat_root", None) is None:
            return
        self._sb_visible = not getattr(self, "_sb_visible", True)
        self._pc_sync()

    def _my_acolor(self):
        """Цвет своего аватара: сохранённый выбор или по хешу ника."""
        try:
            idx = int(load_json(CONFIG_PATH, {}).get("avatar_color", -1))
        except Exception:
            idx = -1
        if 0 <= idx < len(AV_COLORS):
            return AV_COLORS[idx]
        try:
            return nick_color(self.backend.my_nick or "")
        except Exception:
            return AV_COLORS[0]

    def _pick_acolor(self, idx):
        """Выбор цвета аватара в профиле — применяется сразу."""
        cfg = load_json(CONFIG_PATH, {})
        cfg["avatar_color"] = int(idx)
        save_json(CONFIG_PATH, cfg)
        for w in (getattr(self, "_prof_av", None),
                  getattr(self, "_drawer_av", None)):
            try:
                w._av_col.rgba = AV_COLORS[int(idx)]
            except Exception:
                pass
        try:
            self.backend.push_my_prof()
        except Exception:
            pass

    # ------------------ v3.1.0: фото-аватар (выбор файла, применение, кэш)
    def _load_my_avatar(self):
        self._my_avatar = None
        try:
            cfg = load_json(CONFIG_PATH, {})
            if cfg.get("avatar_photo") and os.path.isfile(AVATAR_PATH):
                self._my_avatar = CoreImage(AVATAR_PATH)
        except Exception:
            self._my_avatar = None

    def _swap_av_widget(self, old, new):
        if old is None or new is None:
            return
        p = old.parent
        if p is None:
            return
        ph = old.pos_hint
        p.remove_widget(old)
        if ph:
            new.pos_hint = dict(ph)
        p.add_widget(new)

    def _apply_my_avatar_widgets(self):
        core = getattr(self, "_my_avatar", None)
        prof = getattr(self, "_prof_av", None)
        if prof is not None:
            if core is not None:
                new = photo_avatar(core, dp(92))
            else:
                new = avatar_label(self.backend.my_nick or "", dp(92))
                try:
                    new._av_col.rgba = self._my_acolor()
                except Exception:
                    pass

            def _tap(w, touch):
                if w.collide_point(*touch.pos):
                    self._open_avatar_picker()
                    return True
                return False
            new.bind(on_touch_down=_tap)
            self._swap_av_widget(prof, new)
            self._prof_av = new
        dav = getattr(self, "_drawer_av", None)
        if dav is not None:
            if core is not None:
                new = photo_avatar(core, dp(48))
            else:
                new = avatar_label(self.backend.my_nick or "", dp(48))
                try:
                    new._av_col.rgba = self._my_acolor()
                except Exception:
                    pass

            def _tap2(w, touch):
                if w.collide_point(*touch.pos):
                    self.open_profile_screen()
                    return True
                return False
            new.bind(on_touch_down=_tap2)
            self._swap_av_widget(dav, new)
            self._drawer_av = new

    def _open_avatar_picker(self):
        """Выбор файла фото (ПК: домашняя папка/Pictures; Android: DCIM и т.п.)."""
        if self.modal_open:
            return
        start = os.path.expanduser("~")
        for cand in (os.path.expanduser("~/Pictures"),
                     "/storage/emulated/0/DCIM/Camera",
                     "/storage/emulated/0/Pictures",
                     "/storage/emulated/0/Download",
                     "/storage/emulated/0",
                     os.path.expanduser("~/DCIM")):
            if cand and os.path.isdir(cand):
                start = cand
                break
        try:
            from kivy.uix.filechooser import FileChooserListView
        except Exception:
            self.set_conn("Не удалось открыть выбор файлов", "bad")
            return
        fc = FileChooserListView(path=start, size_hint=(1, None),
                                 height=dp(300),
                                 filters=["*.jpg", "*.jpeg", "*.png",
                                          "*.webp", "*.bmp"])
        # v3.1.3: навигация — «вверх», «домой» и выбор диска (ПК) / быстрые
        # папки (Android). Без неё из домашней папки не добраться до других
        # дисков, а подняться выше стартовой папки вообще невозможно.
        def _go(p):
            try:
                if p and os.path.isdir(p):
                    fc.path = p
            except Exception:
                pass

        nav = BoxLayout(size_hint=(None, 1), spacing=dp(6))
        nav.bind(minimum_width=nav.setter("width"))
        hnav = ScrollView(size_hint=(1, None), height=dp(36),
                          do_scroll_y=False, bar_width=dp(2))
        hnav.add_widget(nav)
        nav.add_widget(self._nav_btn("\u2191", GRAY_BTN, lambda i: _go(
            os.path.dirname(os.path.normpath(str(fc.path))))))
        nav.add_widget(self._nav_btn("\U0001f3e0", GRAY_BTN,
                                     lambda i: _go(os.path.expanduser("~"))))
        places = []
        try:
            if hasattr(os, "listdrives"):
                places = [d for d in os.listdrives() if os.path.isdir(d)]
        except Exception:
            places = []
        if not places and not is_phone():
            places = [chr(c) + ":\\" for c in range(65, 91)
                      if os.path.isdir(chr(c) + ":\\")]
        if not places:
            places = [d for d in ("/storage/emulated/0/DCIM/Camera",
                                  "/storage/emulated/0/Pictures",
                                  "/storage/emulated/0/Download",
                                  "/storage/emulated/0")
                      if os.path.isdir(d)]
        for dr in places:
            short = dr.rstrip("\\/")
            if len(short) == 2 and short[1] == ":":
                label = short            # «C:», «D:», …
            else:
                label = os.path.basename(short) or short
            nav.add_widget(self._nav_btn(label, FIELD,
                                         lambda i, q=dr: _go(q)))
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        row.add_widget(self._modal_btn("Выбрать", ACCENT_BTN,
                                       lambda i: self._pick_avatar_file(fc)))
        row.add_widget(self._modal_btn("Закрыть", GRAY_BTN,
                                       lambda i: self.close_modal()))
        self._show_modal("Установить фото", [hnav, fc, row])

    def _pick_avatar_file(self, fc):
        sel = list(getattr(fc, "selection", []) or [])
        if not sel:
            self.set_conn("Файл не выбран", "warn")
            return
        self._set_avatar_photo(sel[0])

    def _set_avatar_photo(self, path):
        try:
            data = _avatar_square_jpeg(path)
            with open(AVATAR_PATH, "wb") as f:
                f.write(data)
            cfg = load_json(CONFIG_PATH, {})
            cfg["avatar_photo"] = True
            save_json(CONFIG_PATH, cfg)
            self._my_avatar = CoreImage(AVATAR_PATH)
            self.close_modal()
            self._apply_my_avatar_widgets()
            self.set_conn("Фото установлено", "ok")
            try:
                self.backend.push_my_prof()
            except Exception:
                pass
        except Exception:
            traceback.print_exc()
            self.set_conn("Не удалось открыть фото", "bad")

    def _clear_avatar_photo(self):
        try:
            if os.path.isfile(AVATAR_PATH):
                os.remove(AVATAR_PATH)
            cfg = load_json(CONFIG_PATH, {})
            cfg["avatar_photo"] = False
            save_json(CONFIG_PATH, cfg)
            self._my_avatar = None
            self._apply_my_avatar_widgets()
            self.set_conn("Фото убрано", "ok")
            try:
                self.backend.push_my_prof()
            except Exception:
                pass
        except Exception:
            self.set_conn("Не удалось убрать фото", "bad")

    def peer_photo(self, nick):
        """v3.1.0: фото пира из кэша (CoreImage или None)."""
        cache = getattr(self, "_peer_photo_cache", None)
        if cache is None:
            cache = {}
            self._peer_photo_cache = cache
        if nick in cache:
            return cache[nick]
        e = load_json(PEERS_PATH, {}).get(nick) or {}
        b64 = str(e.get("pav") or "")
        if not b64:
            return None
        try:
            core = CoreImage(io.BytesIO(base64.b64decode(b64)), ext="jpg")
        except Exception:
            core = None
        cache[nick] = core
        return core

    def open_profile_screen(self):
        """v3.0.0: профиль на весь экран — аватар, описание, адрес, настройки."""
        if self.call_open or getattr(self, "_prof_open", False):
            return
        self.close_modal()
        r = self.chat_root
        if r is None:
            return
        self._prof_open = True
        be = self.backend
        pf = BoxLayout(orientation="vertical",
                       padding=[dp(12), dp(10)], spacing=dp(6))
        with pf.canvas.before:
            Color(*BG)
            pf._bg = Rectangle(pos=pf.pos, size=pf.size)
        pf.bind(pos=lambda i, p: setattr(i._bg, "pos", p),
                size=lambda i, s: setattr(i._bg, "size", s))
        self._prof_screen = pf

        hrow = BoxLayout(size_hint=(1, None), height=dp(48), spacing=dp(8))
        back = icon_button("\u2190")
        back.bind(on_release=lambda i: self.close_profile_screen())
        hrow.add_widget(back)
        ttl = Label(markup=True, text="[b]Профиль[/b]",
                    color=TXT, font_size=dp(17), halign="left",
                    valign="middle")
        ttl.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        hrow.add_widget(ttl)
        pf.add_widget(hrow)

        sc = ScrollView(do_scroll_x=False, bar_width=dp(3),
                        bar_color=(1, 1, 1, 0.15))
        inner = BoxLayout(orientation="vertical", size_hint_y=None,
                          padding=[dp(4), dp(10)], spacing=dp(12))
        inner.bind(minimum_height=inner.setter("height"))
        sc.add_widget(inner)
        pf.add_widget(sc)

        card = BoxLayout(orientation="vertical", size_hint=(None, None),
                         size=(dp(320), dp(282)), spacing=dp(10),
                         padding=[dp(14), dp(12)],
                         pos_hint={"center_x": 0.5})
        card_bg(card, radius=(16,))
        core = getattr(self, "_my_avatar", None)
        if core is not None:
            av = photo_avatar(core, dp(92))
        else:
            av = avatar_label(be.my_nick or "", dp(92))
            try:
                av._av_col.rgba = self._my_acolor()
            except Exception:
                pass
        self._prof_av = av

        def _tap_av(w, touch):
            if w.collide_point(*touch.pos):
                self._open_avatar_picker()
                return True
            return False
        av.bind(on_touch_down=_tap_av)
        avh = AnchorLayout(size_hint=(1, None), height=dp(96))
        avh.add_widget(av)
        card.add_widget(avh)
        nick = Label(markup=True,
                     text="[b]" + esc(be.my_nick or "—") + "[/b]",
                     color=TXT, font_size=dp(20), halign="center",
                     valign="middle", size_hint_y=None, height=dp(28))
        card.add_widget(nick)
        cap = status_label()
        cap.text = "Цвет аватара"
        cap.halign = "center"
        card.add_widget(cap)
        crow = BoxLayout(size_hint=(1, None), height=dp(36), spacing=dp(12))
        for idx, col in enumerate(AV_COLORS):
            dot = RoundButton(radius=15, size_hint=(None, None),
                              size=(dp(30), dp(30)), fill=col)
            dot.bind(on_release=lambda i, _i=idx: self._pick_acolor(_i))
            crow.add_widget(dot)
        card.add_widget(crow)
        prow = BoxLayout(size_hint=(1, None), height=dp(40), spacing=dp(8))
        pset = styled_button("Установить фото", ACCENT_BTN,
                             size_hint=(1, None), height=dp(40),
                             font_size=dp(12), radius=dp(12))
        pset.bind(on_release=lambda i: self._open_avatar_picker())
        prow.add_widget(pset)
        pdel = styled_button("Убрать фото", GRAY_BTN,
                             size_hint=(1, None), height=dp(40),
                             font_size=dp(12), radius=dp(12))
        pdel.bind(on_release=lambda i: self._clear_avatar_photo())
        prow.add_widget(pdel)
        card.add_widget(prow)
        inner.add_widget(card)

        self._prof_nat = status_label()
        self._prof_nat.halign = "center"
        try:
            self._prof_nat.text = be.nat_line() + "\n" + be.mqtt_line()
        except Exception:
            self._prof_nat.text = ""
        inner.add_widget(self._prof_nat)

        bio_cap = status_label()
        bio_cap.text = "[b]О себе[/b]"
        inner.add_widget(bio_cap)
        self._prof_bio = styled_input(multiline=True, size_hint=(1, None),
                                      height=dp(84), font_size=dp(14))
        self._prof_bio.text = str(load_json(CONFIG_PATH, {}).get("bio") or "")
        inner.add_widget(self._prof_bio)

        bsave = styled_button(
            "Сохранить описание",
            ACCENT_BTN, size_hint=(1, None), height=dp(48),
            font_size=dp(14), radius=dp(14))
        bsave.bind(on_release=lambda i: self.save_my_bio())
        inner.add_widget(bsave)

        baddr = styled_button(
            "Скопировать мой адрес",
            GRAY_BTN, size_hint=(1, None), height=dp(48),
            font_size=dp(14), radius=dp(14))
        baddr.bind(on_release=lambda i: self.copy_addr())
        inner.add_widget(baddr)

        bset = styled_button(
            "Настройки",
            GRAY_BTN, size_hint=(1, None), height=dp(48),
            font_size=dp(14), radius=dp(14))
        bset.bind(on_release=lambda i: self.open_audio_settings())
        inner.add_widget(bset)

        ver = status_label()
        ver.halign = "center"
        ver.text = "HEARYOU v" + VERSION
        inner.add_widget(ver)

        r.add_widget(pf)
        pf.opacity = 0
        Animation(opacity=1, d=0.15).start(pf)

    def close_profile_screen(self, *a):
        pf = getattr(self, "_prof_screen", None)
        if pf is not None:
            try:
                self.chat_root.remove_widget(pf)
            except Exception:
                pass
        self._prof_screen = None
        self._prof_open = False
        self._prof_av = None
        self._prof_nat = None
        self._prof_bio = None

    def save_my_bio(self):
        bio = getattr(self, "_prof_bio", None)
        cfg = load_json(CONFIG_PATH, {})
        cfg["bio"] = (bio.text or "").strip() if bio is not None else ""
        save_json(CONFIG_PATH, cfg)
        self.set_conn("Описание сохранено", "ok")
        try:
            self.backend.push_my_prof()
        except Exception:
            pass

    def _pages_sync(self, *a):
        """Телефон: обе страницы на всю ширину окна."""
        r = self.chat_root
        w = r.width
        self.drawer.width = w
        self.conv_page.width = w
        self.conv_page.x = r.x + (0 if self._chat_page_open else w)

    def _pc_sync(self, *a):
        """ПК: сайдбар слева фиксированной ширины, переписка справа.
        v3.0.0: панель можно скрыть кнопкой «≡» в шапке диалога."""
        r = self.chat_root
        vis = getattr(self, "_sb_visible", True)
        self.drawer.width = self._sb_w
        self.drawer.x = r.x if vis else r.x - self._sb_w
        off = self._sb_w if vis else 0
        self.conv_page.width = r.width - off
        self.conv_page.x = r.x + off

    # ---------------------------------------------------------------- список
    def refresh_chat_list(self):
        grid = getattr(self, "chat_list_grid", None)
        if grid is None:
            return
        be = self.backend
        grid.clear_widgets()
        sessions = sorted(be.sessions.values(), key=lambda s: -s.last_active)
        if not sessions:
            empty = hint_label("Пока нет чатов.\nНажми «+ Новый чат»")
            empty.size_hint_y = None
            empty.height = dp(90)
            grid.add_widget(empty)
            return
        for s in sessions:
            row = styled_button("", ROW if s.key != self.active_key
                                else ROW_ACTIVE,
                                size_hint_y=None, height=dp(64),
                                radius=dp(14))
            row.bind(on_release=lambda i, k=s.key: self.switch_chat(k))
            inner = BoxLayout(padding=[dp(10), dp(8)], spacing=dp(10))
            pphoto = self.peer_photo(s.nick)
            if pphoto is not None:
                av = photo_avatar(pphoto, dp(44), online=s.online)
            else:
                av = avatar_label(s.nick, dp(44), online=s.online)
            # v3.1.1: аватар строго по центру строки — AnchorLayout не
            # зависит от выравнивания size_hint_y=None-детей в BoxLayout.
            avh = AnchorLayout(size_hint=(None, 1), width=dp(44))
            avh.add_widget(av)
            inner.add_widget(avh)

            mid = BoxLayout(orientation="vertical", size_hint=(1, 1),
                            spacing=dp(2))
            # v3.1.1: метки заполняют mid, text_size=(w, h) центрирует текст
            nl = Label(markup=True, text="[b]" + esc(s.nick) + "[/b]",
                       color=TXT, font_size=dp(15),
                       halign="left", valign="middle")
            nl.bind(size=lambda i, s: setattr(i, "text_size", s))
            pl = Label(markup=True,
                       text="[color=" + MUTED + "]" + esc(s.preview())
                       + "[/color]",
                       font_size=dp(12), halign="left", valign="middle")
            pl.bind(size=lambda i, s: setattr(i, "text_size", s))
            mid.add_widget(nl)
            mid.add_widget(pl)
            inner.add_widget(mid)

            badge = Label(markup=True,
                          text="[color=" + OK + "][b]" + str(s.unread)
                          + "[/b][/color]" if s.unread else "",
                          size_hint=(None, 1), width=dp(20), font_size=dp(14))
            inner.add_widget(badge)

            dots = styled_button("···", (0, 0, 0, 0),
                                 size_hint=(None, 1), width=dp(44),
                                 font_size=dp(18), radius=dp(10))
            dots.color = TXT_MUTED
            dots.bind(on_release=lambda i, k=s.key: self.open_chat_menu(k))
            inner.add_widget(dots)

            row.add_widget(inner)
            # v3.1.2: Kivy-Button не раскладывает дочерние виджеты (это не
            # Layout), поэтому inner навсегда оставался 100x100 в левом
            # нижнем углу строки: аватар вылезал за верх строки, ник и
            # превью сжимались в нулевую ширину и переносились «столбиком»
            # по одной букве, а «···» уезжала в середину строки.
            inner.size = row.size
            row.bind(size=inner.setter("size"))
            grid.add_widget(row)

    # ---------------------------------------------------------------- действия
    def new_chat(self):
        self.close_chat_page()
        self.open_new_chat()

    def delete_chat(self, key):
        self.close_chat_page()
        self.backend.delete_session(key)
        # v2.9.2: удалили активный чат — снова «ничего не выбрано»
        if self.active_key == key:
            self.active_key = None
            self.update_title()
            self.update_send_btn()
            self.rebuild_messages()

    def switch_chat(self, key):
        self.active_key = key
        sess = self.backend.sessions.get(key)
        if sess is not None:
            sess.unread = 0
        # очистить поле ввода при смене чата (иначе чужой текст/«?» висят)
        try:
            self.msg_input.text = ""
        except AttributeError:
            pass
        self.update_title()
        self.rebuild_messages()
        self.update_send_btn()
        self.refresh_chat_list()
        # v2.9.0: телефон — после выбора чата показываем переписку
        self.open_chat_page()

# ----------------------------------------------------------------------
# UI: события сети
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — события сети → UI (вызываются через очередь из Backend).



class EventsMixin:
    def on_node_ready(self):
        be = self.backend
        # если ник уже известен (автологин или регистрация до готовности
        # сети) — announce сразу, не ждём presence-цикл
        try:
            be._mqtt_publish_presence()
        except Exception:
            pass
        self.my_id = be.own_id()
        self.my_port = be.my_port
        self.ready_since = time.time()
        self._refresh_addr()
        self.drawer_avatar.text = (be.my_nick or "")[:1].upper()
        try:
            self._drawer_av._av_col.rgba = self._my_acolor()
        except Exception:
            pass
        if self._auto_login:
            self.on_registered()
        else:
            self.set_nick_status("Сеть готова — проверь ник", "ok")

    def _refresh_addr(self):
        be = self.backend
        self.my_addr = be.my_addr()

    def on_node_failed(self, err):
        # v2.6.1: чаще всего это отсутствие librats (Android) — прикладной
        # режим "только ретранслятор" полностью рабочий
        self.set_conn("Прямой P2P недоступен — работаем через ретранслятор",
                      "warn")

    def on_registered(self):
        self.sm.current = "chat"
        # объявляем себя на ретрансляторе сразу (не ждём 45-секундный тик):
        # это и presence, и подписка на want/<мой ник>
        try:
            self.backend._mqtt_publish_presence()
        except Exception:
            pass
        self.drawer_avatar.text = (self.backend.my_nick or "")[:1].upper()
        self.backend.restore_sessions()
        self.refresh_chat_list()
        # v2.9.2: при старте ничего не открыто — справа завеса «выбери чат»;
        # звонок и ввод появляются только когда пользователь зашёл в чат
        self.rebuild_messages()
        self.update_title()
        self.update_send_btn()
        self.set_conn("Сеть готова", "ok")

    def on_new_msg(self, key, text, mine, ts):
        be = self.backend
        sess = be.sessions.get(key)
        if sess is None:
            return
        if self.active_key == key:
            self.add_bubble_now(key, text, mine, ts)
            if not mine:
                sess.unread = 0
        elif not mine:
            sess.unread += 1
        self.refresh_chat_list()
        if self.active_key == key:
            self.update_title()
            self.update_send_btn()

    def on_chat_added(self, key):
        self.refresh_chat_list()

    def on_chat_renamed(self, key):
        self.refresh_chat_list()
        if self.active_key == key:
            self.update_title()

    def on_chat_merged(self, old_key, new_key):
        if self.active_key == old_key:
            self.active_key = new_key
            self.rebuild_messages()
        self.refresh_chat_list()
        self.update_title()
        self.update_send_btn()

    def on_chat_removed(self, key):
        if self.active_key == key:
            self.active_key = None
            self.rebuild_messages()
            self.update_title()
            self.update_send_btn()
        self.refresh_chat_list()

    def on_peer_online(self, key):
        be = self.backend
        sess = be.sessions.get(key)
        if sess is None:
            return
        self.refresh_chat_list()
        if self.active_key == key:
            self.update_title()
            self.update_send_btn()
            if key.startswith("mqtt:"):
                self.set_conn("Пир найден через ретранслятор — можно писать", "ok")
            else:
                self.set_conn("Подключено напрямую", "ok")
        if self.modal_open:
            self.close_modal()
        if be.hunt and be.hunt.get("nick") == sess.nick:
            be.stop_hunt()

    def on_peer_offline(self, key):
        self.refresh_chat_list()
        if self.active_key == key:
            self.update_title()
            self.update_send_btn()
            self.set_conn("Пир отключился", "bad")

    def on_prof_updated(self, key):
        """v3.1.0: у пира изменились фото/описание."""
        try:
            cache = getattr(self, "_peer_photo_cache", None)
            sess = self.backend.sessions.get(key)
            if cache is not None and sess is not None:
                cache.pop(sess.nick, None)
        except Exception:
            pass
        self.refresh_chat_list()
        try:
            sess = self.backend.sessions.get(key)
            if sess is not None:
                self.set_conn("Профиль обновлён: " + (sess.nick or ""), "ok")
        except Exception:
            pass

    def _net_tick(self, dt):
        # раз в 2 сек обновляем статус сети в боковой панели:
        # NAT + состояние ретранслятора (важно видеть, что брокер подключен)
        try:
            be = self.backend
            pf = getattr(self, "_prof_nat", None)
            if pf is not None:
                pf.text = be.nat_line() + "\n" + be.mqtt_line()
        except Exception:
            pass

    def on_dial_failed(self, address):
        pass  # не спамим: hunt всё равно продолжает попытки

    def on_hunt_found(self, nick, ok):
        be = self.backend
        if not ok:
            self.set_conn("Пир «" + nick + "» не найден", "bad")
            return
        sess = be.find_by_nick(nick)
        if sess is None:
            return
        if self.active_key != sess.key:
            self.switch_chat(sess.key)
        else:
            self.update_title()
            self.update_send_btn()
        self.refresh_chat_list()
        if self.modal_open:
            self.close_modal()
        self.set_conn("Пир найден — можно писать", "ok")

# ----------------------------------------------------------------------
# UI: карточка звонка
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — интерфейс звонков: карточка поверх чата (аватар, статус, кнопки).



GREEN = (0.2902, 0.8706, 0.502, 1)   # #4ADE80
RED = (0.9725, 0.4431, 0.4431, 1)    # #F87171
GRAY = (0.2275, 0.2549, 0.3137, 1)   # #3A4150


class CallUiMixin:
    # ---------------------------------------------------------------- старт
    def start_call(self):
        if self.call_open:
            return
        be = self.backend
        key = self.active_key
        sess = be.sessions.get(key) if key else None
        if sess is None:
            self.set_conn("Сначала выбери чат", "warn")
            return
        be.call_peer(key)

    # ---------------------------------------------------------------- карточка
    def _open_call_card(self, status_text):
        # отменяем отложенное автозакрытие прошлой карточки (гонка таймеров)
        if self._call_close_ev is not None:
            try:
                self._call_close_ev.cancel()
            except Exception:
                pass
            self._call_close_ev = None
        self._close_call_card()
        widgets = []

        scrim = Scrim(cb=lambda *a: None)   # блокирует касания к чату
        self.chat_root.add_widget(scrim)
        widgets.append(scrim)

        be = self.backend
        call = be.call or {}
        sess = be.sessions.get(call.get("key"))
        nick = sess.nick if sess else ""

        phone = is_phone()
        if phone:
            card = BoxLayout(
                orientation="vertical", size_hint=(None, None),
                width=min(dp(360), self.chat_root.width - dp(24)),
                height=min(dp(470), self.chat_root.height - dp(24)),
                padding=[dp(24), dp(28)], spacing=dp(12))
        else:
            card = BoxLayout(orientation="vertical", size_hint=(None, None),
                             width=dp(300), height=dp(340),
                             padding=[dp(18), dp(20)], spacing=dp(10))
        card_bg(card, radius=(20,))
        card.pos = ((self.chat_root.width - card.width) / 2.0,
                    max(dp(8), (self.chat_root.height - card.height) / 2.0))

        av = avatar_label(nick, dp(120) if phone else dp(84))
        av.pos_hint = {"center_x": 0.5}
        self._call_av = av
        self._call_av_size = dp(120) if phone else dp(84)
        self._call_card = card
        vbox = BoxLayout(size_hint=(1, None), height=dp(1), opacity=0,
                         padding=[dp(2)])
        with vbox.canvas.before:
            Color(0.04, 0.06, 0.09, 1)
            self._vid_bg = RoundedRectangle(pos=vbox.pos, size=vbox.size,
                                            radius=(dp(14),))
            Color(0.2902, 0.8706, 0.502, 0.85)
            self._vid_border = Line(rounded_rectangle=(0, 0, 1, 1, dp(14)),
                                    width=dp(1.2))
        vbox.bind(pos=self._vid_geom, size=self._vid_geom)
        self._vid_img = Image(fit_mode="contain")
        vbox.add_widget(self._vid_img)   # v2.6.10: ИСПРАВЛЕНО. С v2.5.0
        # картинка не добавлялась в бокс — текстура рисовалась «в пустоту»,
        # поэтому видео было чёрным квадратом с рамкой
        self._vid_box = vbox
        self._vid_shown = False
        card.add_widget(Widget(size_hint_y=None, height=dp(6)))
        card.add_widget(vbox)
        card.add_widget(av)
        card.add_widget(Widget(size_hint_y=None, height=dp(6)))

        nick_lbl = Label(markup=True,
                         text="[b]" + esc(nick) + "[/b]",
                         color=TXT,
                         font_size=dp(22) if phone else dp(18),
                         size_hint_y=None,
                         height=dp(32) if phone else dp(26))
        card.add_widget(nick_lbl)

        self.call_status = Label(markup=True, text=esc(status_text),
                                 color=TXT_MUTED,
                                 font_size=dp(15) if phone else dp(14),
                                 size_hint_y=None,
                                 height=dp(26) if phone else dp(22))
        card.add_widget(self.call_status)

        self.call_timer = Label(markup=True, text="",
                                color=(0.70, 0.76, 0.82, 1),
                                font_size=dp(13), size_hint_y=None,
                                height=dp(20))
        card.add_widget(self.call_timer)

        # v2.0.0 HY-БАР: индикатор «запаса связи» — глубина джиттер-буфера.
        # Показывает, сколько звука (кадров по 50 мс) лежит в баке: пока бар
        # зелёный, краткие сбои сети вообще не слышны — звук играет из запаса.
        lvl = BoxLayout(size_hint=(1, None), height=dp(10),
                        padding=[dp(2), dp(3)])
        with lvl.canvas.before:
            Color(0, 0, 0, 0.40)
            self._call_lvl_bg = RoundedRectangle(pos=lvl.pos, size=lvl.size,
                                                 radius=(dp(3),))
            self._call_lvl_col = Color(*GREEN_BTN)
            self._call_lvl = Rectangle(pos=lvl.pos, size=(0, dp(4)))
        self._call_lvl_frac = 0.0
        self._call_lvl_w = 0.0
        lvl.bind(pos=self._lvl_sync, size=self._lvl_sync)
        card.add_widget(lvl)
        self._call_lvl_holder = lvl

        self.call_btn_box = BoxLayout(
            size_hint=(1, None), height=dp(165) if phone else dp(46),
            spacing=dp(10),
            orientation="vertical" if phone else "horizontal")
        card.add_widget(self.call_btn_box)
        self._spk_on = False
        self._cam_ui_on = False

        self.chat_root.add_widget(card)
        widgets.append(card)

        self._call_widgets = widgets
        self.call_open = True
        # сторож карточки: если звонок исчез из бэкенда, а событие потерялось —
        # принудительно закрываем, чтобы карточка не висла вечно
        if self._call_ui_watch is None:
            self._call_ui_watch = Clock.schedule_interval(self._call_watch, 1.0)

    def _call_watch(self, dt):
        if not self.call_open:
            return
        if self.backend.call is None and self._call_close_ev is None:
            self._close_call_card()

    def _close_call_card(self):
        if self._call_ui_watch is not None:
            try:
                self._call_ui_watch.cancel()
            except Exception:
                pass
            self._call_ui_watch = None
        if self._call_timer_ev is not None:
            try:
                self._call_timer_ev.cancel()
            except Exception:
                pass
            self._call_timer_ev = None
        for w in self._call_widgets:
            p = w.parent
            if p is not None:
                p.remove_widget(w)
            try:
                w.clear_widgets()
            except Exception:
                pass
        self._call_widgets = []
        self.call_open = False
        self._call_lvl = None
        self._call_lvl_col = None
        self._call_lvl_frac = 0.0
        if self._call_close_ev is not None:
            try:
                self._call_close_ev.cancel()
            except Exception:
                pass
            self._call_close_ev = None
        self._vid_shown = False
        self._cam_ui_on = False
        self._vid_err_shown = False
        vbox = getattr(self, "_vid_box", None)
        if vbox is not None:
            vbox.opacity = 0
            vbox.height = dp(1)
        if getattr(self, "_vid_img", None) is not None:
            self._vid_img.texture = None
        self._call_card = None
        self._keep_screen_on(False)

    def _set_call_buttons(self, state):
        box = self.call_btn_box
        box.clear_widgets()
        self._mute_btn = None
        self._spk_btn = None
        phone = is_phone()
        fnt = dp(15) if phone else dp(13)

        def add(text, color, cb):
            b = styled_button(text, color, size_hint=(1, 1), font_size=fnt)
            b.bind(on_release=cb)
            box.add_widget(b)

        if state == "in":
            add("Ответить", GREEN, lambda i: self.backend.accept_call())
            add("Отклонить", RED, lambda i: self.backend.reject_call())
        elif state == "out":
            add("Отменить", RED, lambda i: self.backend.hangup())
        elif state == "active":
            self._mute_btn = styled_button("Микрофон: вкл", GRAY,
                                           size_hint=(1, 1), font_size=fnt)
            self._mute_btn.bind(on_release=lambda i: self._toggle_mute())
            android = self._activity() is not None
            cam_on = getattr(self, "_cam_ui_on", False)

            def add_cam():
                b = styled_button(
                    "Видео: вкл" if cam_on else "Видео: выкл",
                    GREEN if cam_on else GRAY,
                    size_hint=(1, 1), font_size=fnt)
                b.bind(on_release=lambda i: self._toggle_video_btn())
                box.add_widget(b)

            if phone and android:
                row = BoxLayout(size_hint_y=None, height=dp(52),
                                spacing=dp(10))
                row.add_widget(self._mute_btn)
                self._spk_btn = styled_button("Динамик: выкл", GRAY,
                                              size_hint=(1, 1), font_size=fnt)
                self._spk_btn.bind(on_release=lambda i: self._toggle_speaker())
                row.add_widget(self._spk_btn)
                box.add_widget(row)
                add_cam()
                add("Завершить", RED, lambda i: self.backend.hangup())
            else:
                box.add_widget(self._mute_btn)
                if android:
                    self._spk_btn = styled_button(
                        "Динамик: выкл", GRAY, size_hint=(1, 1), font_size=fnt)
                    self._spk_btn.bind(
                        on_release=lambda i: self._toggle_speaker())
                    box.add_widget(self._spk_btn)
                add_cam()
                add("Завершить", RED, lambda i: self.backend.hangup())

    # ---------------------------------------------------------------- события
    def on_call_outgoing(self, key, cid):
        self._keep_screen_on(True)
        self._open_call_card("Вызов…")
        self._set_call_buttons("out")

    def on_call_incoming(self, key, cid):
        self._keep_screen_on(True)
        self._open_call_card("Входящий звонок")
        self._set_call_buttons("in")

    def on_call_active(self, key, cid):
        if not self.call_open:
            self._open_call_card("Соединено")
        _key = str((self.backend.call or {}).get("key", ""))
        self.call_status.text = (
            "[color=" + OK + "]Соединено (релей)[/color]"
            if _key.startswith("mqtt:")
            else "[color=" + OK + "]Соединено (P2P)[/color]")
        self._set_call_buttons("active")
        if self._call_timer_ev is None:
            self._call_timer_ev = Clock.schedule_interval(self._call_tick, 1.0)

    def on_call_ended(self, key, why):
        if self.call_open:
            self.call_status.text = esc(why)
            self._call_close_ev = Clock.schedule_once(
                lambda dt: self._close_call_card(), 1.2)
        else:
            self.set_conn(why, "warn")

    def on_call_status(self, text, kind=""):
        if self.call_open and self.call_status is not None:
            # ошибки (нет микрофона, нет звука) — крупно и красно, чтобы их
            # видно было
            self.call_status.color = ((0.9725, 0.4431, 0.4431, 1) if kind == "bad"
                                      else TXT_MUTED)
            self.call_status.text = esc(text)
        else:
            self.set_conn(text, kind)

    # ---------------------------------------------------------------- кнопки
    def _activity(self):
        try:
            autoclass, _ja = _jni()
        except Exception:
            return None
        for cls, attr in (("org.kivy.android.PythonActivity", "mActivity"),
                          ("ru.iiec.pydroid3.PydroidActivity", "mActivity"),
                          ("ru.iiec.pydroid3.MainActivity", "mActivity")):
            try:
                act = getattr(autoclass(cls), attr, None)
            except Exception:
                act = None
            if act is not None:
                return act
        return None

    def _keep_screen_on(self, on):
        # v2.3.0: не гасить экран во время звонка (FLAG_KEEP_SCREEN_ON)
        act = self._activity()
        if act is None:
            return
        try:
            win = act.getWindow()
            if win is None:
                return
            if on:
                win.addFlags(128)
            else:
                win.clearFlags(128)
        except Exception:
            pass

    def _toggle_speaker(self):
        self._spk_on = not bool(getattr(self, "_spk_on", False))
        act = self._activity()
        if act is not None:
            try:
                am = act.getSystemService("audio")
                if am is not None:
                    am.setSpeakerphoneOn(self._spk_on)
            except Exception:
                pass
        if self._spk_btn is not None:
            self._spk_btn.text = ("Динамик: вкл" if self._spk_on
                                  else "Динамик: выкл")
            self._spk_btn.fill = ACCENT_BTN if self._spk_on else GRAY

    def _toggle_mute(self):
        mute = self.backend.toggle_mute()
        if self._mute_btn is not None:
            self._mute_btn.text = "Микрофон: выкл" if mute else "Микрофон: вкл"
            self._mute_btn.fill = RED if mute else GRAY

    def _toggle_video_btn(self):
        on = self.backend.toggle_camera()
        self._cam_ui_on = bool(on)
        if self.call_open:
            self._set_call_buttons("active")
        return on

    def on_video_state(self, on):
        self._cam_ui_on = bool(on)
        if not on and getattr(self, "_vid_shown", False):
            self._vid_shown = False
            vbox = getattr(self, "_vid_box", None)
            if vbox is not None:
                vbox.opacity = 0
                vbox.height = dp(1)
            img = getattr(self, "_vid_img", None)
            if img is not None:
                img.texture = None
            av = getattr(self, "_call_av", None)
            d = getattr(self, "_call_av_size", None)
            if av is not None and d:
                av.opacity = 1
                av.size_hint = (None, None)
                av.size = (d, d)
        if self.call_open:
            self._set_call_buttons("active")

    def on_peer_video(self, on):
        """v2.6.7: собеседник включил/выключил свою камеру (сигнал a=="video")."""
        if not on and getattr(self, "_vid_shown", False):
            self._vid_shown = False
            vbox = getattr(self, "_vid_box", None)
            if vbox is not None:
                vbox.opacity = 0
                vbox.height = dp(1)
            img = getattr(self, "_vid_img", None)
            if img is not None:
                img.texture = None
            av = getattr(self, "_call_av", None)
            d = getattr(self, "_call_av_size", None)
            if av is not None and d:
                av.opacity = 1
                av.size_hint = (None, None)
                av.size = (d, d)
        if self.call_open:
            self._set_call_buttons("active")

    def on_video_frame(self, jpeg):
        if not self.call_open or not jpeg:
            return
        img = getattr(self, "_vid_img", None)
        if img is None:
            return
        # v2.6.8: два пути отрисовки. На Android первым идёт прямой
        # PIL -> rgba-текстура OpenGL: CoreImage/img_pil на Pydroid умеет
        # отдавать текстуру, которая рисуется чёрной. На ПК — наоборот.
        try:
            from kivy.utils import platform as _plat
            _android = (_plat == "android")
        except Exception:
            _android = False
        order = (["pil", "ci"] if _android else ["ci", "pil"])
        tex = None
        err1 = err2 = None
        used = "?"
        for which in order:
            try:
                if which == "ci":
                    from kivy.core.image import Image as CoreImage
                    tex = CoreImage(io.BytesIO(jpeg), ext="jpg",
                                    nocache=True).texture
                else:
                    from kivy.graphics.texture import Texture
                    import PIL.Image as _PIL
                    im = _PIL.open(io.BytesIO(jpeg))
                    im = im.convert("RGBA").transpose(_PIL.FLIP_TOP_BOTTOM)
                    if not getattr(self, "_vid_ext_logged", False):
                        self._vid_ext_logged = True
                        try:
                            g = im.convert("L")
                            print("[VID] яркость кадра: min=%s max=%s"
                                  % g.getextrema())
                        except Exception:
                            pass
                    tex = Texture.create(size=im.size, colorfmt="rgba")
                    tex.blit_buffer(im.tobytes(), colorfmt="rgba",
                                    bufferfmt="ubyte")
                used = which
                break
            except Exception as e:
                if order[0] == which:
                    err1 = e
                else:
                    err2 = e
        if tex is None:
            if not getattr(self, "_vid_err_shown", False):
                self._vid_err_shown = True
                print("[VID] кадр получен, но не отрисовался: "
                      "%r / %r" % (err1, err2))
                try:
                    self.set_conn("Кадры видео не отображаются", "warn")
                except Exception:
                    pass
            return
        if not getattr(self, "_vid_dec_logged", False):
            self._vid_dec_logged = True
            print("[VID] декодер: %s" % used)
        img.texture = tex
        img.canvas.ask_update()   # v2.6.7: явная перерисовка
        if not self._vid_shown:
            try:
                self._vid_shown = True
                vbox = getattr(self, "_vid_box", None)
                if vbox is None:
                    print("[VID] нет _vid_box — карточка звонка старая?")
                    return
                inner_w = max(vbox.width - dp(4), dp(10))
                h = min(inner_w * 3.0 / 4.0, dp(230))
                vbox.height = h + dp(4)
                vbox.opacity = 1
                av = getattr(self, "_call_av", None)
                d = getattr(self, "_call_av_size", dp(120))
                if av is not None:
                    av.opacity = 0
                    av.size_hint = (None, None)
                    av.size = (av.width, 0)
                card = getattr(self, "_call_card", None)
                if card is not None and h + dp(4) > d:
                    card.height = min(card.height + (h + dp(4) - d),
                                      self.chat_root.height - dp(24))
                    card.pos = ((self.chat_root.width - card.width) / 2.0,
                                (self.chat_root.height - card.height) / 2.0)
                self._vid_geom(vbox)
                print("[VID] окно видео: box=%dx%d op=%.1f tex=%s"
                      % (vbox.width, vbox.height, vbox.opacity,
                         (tex.width, tex.height)))
            except Exception as e:
                print("[VID] ошибка разворачивания видео-окна: %r" % (e,))

    def _vid_geom(self, i, _v=None):
        bg = getattr(self, "_vid_bg", None)
        ln = getattr(self, "_vid_border", None)
        if bg is not None:
            bg.pos = i.pos
            bg.size = i.size
        if ln is not None:
            ln.rounded_rectangle = (i.x, i.y, i.width, i.height, dp(14))

    def _lvl_sync(self, i, _v=None):
        # v2.0.0: геометрия HY-БАРа следует за раскладкой карточки
        bg = getattr(self, "_call_lvl_bg", None)
        fr = getattr(self, "_call_lvl", None)
        if bg is None or fr is None:
            return
        bg.pos = i.pos
        bg.size = i.size
        self._call_lvl_w = max(i.width - dp(4), 0.0)
        fr.pos = (i.x + dp(2), i.y + dp(3))
        fr.size = (self._call_lvl_w * self._call_lvl_frac, dp(4))

    def _call_tick(self, dt):
        call = self.backend.call
        if call is None or call.get("state") != "active" \
                or not call.get("started"):
            return
        s = int(time.time() - call["started"])
        if self.call_timer is not None:
            self.call_timer.text = "%02d:%02d" % (s // 60, s % 60)
        if call.get("wrtc_on") and self.call_status is not None:
            _t = "[color=" + OK + "]WebRTC P2P (Opus)[/color]"
            if self.call_status.text != _t:
                self.call_status.text = _t
        # v2.0.0 HY-БАР: сколько кадров (по 20 мс) ждёт в джиттер-буфере.
        # Зелёный >= 15 кадров (300 мс), жёлтый >= 8, красный — бак пуст.
        fr = getattr(self, "_call_lvl", None)
        if fr is not None:
            audio = call.get("audio")
            depth = 0
            if audio is not None:
                oq = getattr(audio, "_out_q", None)
                if oq is not None:
                    depth = len(oq) + len(getattr(audio, "_residual",
                                                  b"")) // FRAME
            self._call_lvl_frac = max(0.0, min(1.0, depth / 25.0))
            if depth >= 15:
                self._call_lvl_col.rgba = (0.2902, 0.8706, 0.502, 1)
            elif depth >= 8:
                self._call_lvl_col.rgba = (0.9843, 0.749, 0.1412, 1)
            else:
                self._call_lvl_col.rgba = (1.0, 0.42, 0.42, 1)
            fr.size = (self._call_lvl_w * self._call_lvl_frac, dp(4))

# ----------------------------------------------------------------------
# UI: модальные окна
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — модальные окна: новый чат, меню чата, профиль пира.



class ModalMixin:
    # ---------------------------------------------------------------- каркас
    def _show_modal(self, title, rows):
        self.close_modal()

        widgets = []
        scrim = Scrim(cb=self.close_modal)
        self.chat_root.add_widget(scrim)
        widgets.append(scrim)

        card = BoxLayout(orientation="vertical", size_hint=(None, None),
                         width=min(dp(330), self.chat_root.width - dp(24)),
                         padding=[dp(16), dp(14)],
                         spacing=dp(10))
        card_bg(card, radius=(16,))

        tlb = Label(markup=True, text="[b][color=" + FG + "]"
                    + esc(title) + "[/color][/b]",
                    font_size=dp(17), halign="left", valign="middle",
                    size_hint_y=None, height=dp(24))
        tlb.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        card.add_widget(tlb)

        total = dp(24) + dp(28)
        for w in rows:
            p = w.parent
            if p is not None:
                p.remove_widget(w)
            card.add_widget(w)
            total += w.height + dp(10)
        card.height = total
        card.pos = ((self.chat_root.width - card.width) / 2.0,
                    max(dp(8), (self.chat_root.height - card.height) / 2.0))
        self.chat_root.add_widget(card)
        widgets.append(card)

        self._modal_widgets = widgets
        self.modal_open = True
        # высоты строк (статусы) подгоняются после первого кадра — пересчитаем
        Clock.schedule_once(lambda dt: self._fit_modal(card, tlb, rows), 0)
        Clock.schedule_once(lambda dt: self._fit_modal(card, tlb, rows), 0.1)

    def _fit_modal(self, card, tlb, rows):
        if not self.modal_open or card not in self._modal_widgets:
            return
        h = tlb.height + dp(28)
        for w in rows:
            h += w.height + dp(10)
        card.height = h
        card.pos = ((self.chat_root.width - card.width) / 2.0,
                    max(dp(8), (self.chat_root.height - card.height) / 2.0))

    def close_modal(self):
        for w in self._modal_widgets:
            p = w.parent
            if p is not None:
                p.remove_widget(w)
            try:
                w.clear_widgets()
            except Exception:
                pass
        self._modal_widgets = []
        self.modal_open = False
        self.modal_status = None

    def _nav_btn(self, text, color, cb):
        """v3.1.3: маленькая кнопка навигации в выборе файла (ширина по тексту)."""
        b = styled_button(text, color, size_hint=(None, 1),
                          width=max(dp(40), min(dp(120), dp(16)
                                  + dp(9) * len(text))),
                          font_size=dp(13))
        b.bind(on_release=cb)
        return b

    def _modal_btn(self, text, color, cb):
        b = styled_button(text, color, size_hint=(1, None), height=dp(48),
                          font_size=dp(13))
        b.bind(on_release=cb)
        return b

    # ------------------------------------------------- настройки аудио
    def get_audio_device_list(self, direction):
        # direction: "in" или "out"
        import sounddevice as sd
        devices = [("По умолчанию (система)", -1)]
        try:
            for i, dev in enumerate(sd.query_devices()):
                if direction == "in" and dev.get("max_input_channels", 0) > 0:
                    devices.append((str(dev.get("name", "?")) + " (" + str(i) + ")", i))
                elif direction == "out" and dev.get("max_output_channels", 0) > 0:
                    devices.append((str(dev.get("name", "?")) + " (" + str(i) + ")", i))
        except Exception:
            pass
        return devices

    def open_audio_settings(self):
        if self.call_open:
            return
        cap = status_label()
        cap.text = "[b]СВЯЗЬ[/b]"
        cap.color = TXT_MUTED
        try:
            _jni()
            android = True
        except Exception:
            android = False
        # v2.3.0: общие настройки (брокер, автологин) — на всех платформах
        cfg = load_json(CONFIG_PATH, {})
        self._audio_spin_in = None
        self._audio_spin_out = None
        self._broker_input = styled_input(hint_text="broker.emqx.io:1883",
                                          size_hint_y=None, height=dp(44),
                                          multiline=False)
        self._broker_input.text = str(cfg.get("mqtt_broker") or "")
        broker_cap = status_label()
        broker_cap.text = "MQTT-брокер (хост:порт, пусто — авто)"
        self._autolog_toggle = ToggleButton(
            size_hint_y=None, height=dp(44), background_color=CARD,
            color=TXT, font_size=dp(13))
        self._autolog_toggle.state = "down" if cfg.get("auto_login", True) \
            else "normal"
        self._autolog_toggle.text = ("Автологин: вкл"
                                     if self._autolog_toggle.state == "down"
                                     else "Автологин: выкл")
        self._autolog_toggle.bind(on_release=self._autolog_lbl)
        self._vidrelay_toggle = ToggleButton(
            size_hint_y=None, height=dp(44), background_color=CARD,
            color=TXT, font_size=dp(13))
        self._vidrelay_toggle.state = "down" if cfg.get("vid_relay", False) \
            else "normal"
        self._vidrelay_toggle.text = ("Видео через ретранслятор: вкл"
                                      if self._vidrelay_toggle.state == "down"
                                      else "Видео через ретранслятор: выкл")
        self._vidrelay_toggle.bind(on_release=self._vidrelay_lbl)
        vid_cap = status_label()
        vid_cap.text = ("Видео через MQTT-реле может привести к бану брокера "
                        "— на свой риск")
        common = [broker_cap, self._broker_input, self._autolog_toggle,
                  divider(), vid_cap, self._vidrelay_toggle, divider()]

        def _save_row():
            r = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
            r.add_widget(self._modal_btn("Сохранить", ACCENT_BTN,
                                         lambda i: self.save_audio_settings()))
            r.add_widget(self._modal_btn("Отмена", GRAY_BTN,
                                         lambda i: self.close_modal()))
            return r
        if android:
            # выбор устройств влияет только на _SDAudio (ПК); на телефоне
            # звонок идёт через системный аудио-движок pyjnius
            warn = status_label()
            warn.text = ("На Android звук работает через системный "
                         "аудио-движок — выбор устройств применяется на ПК.")
            self._show_modal("Настройки",
                             [cap] + common + [warn, _save_row()])
            return
        try:
            import sounddevice
        except ModuleNotFoundError:
            warn = status_label()
            warn.text = "sounddevice не установлен: pip install sounddevice"
            warn.color = (1.0, 0.42, 0.42, 1)
            self._show_modal("Настройки", [cap] + common + [warn, _save_row()])
            return
        except Exception as e:
            # пакет есть в pip, но не загружается: sounddevice требует
            # нативную библиотеку PortAudio (libportaudio2)
            warn = status_label()
            warn.text = ("sounddevice установлен, но не запускается: "
                         + repr(e)[:110]
                         + "\n\nНужна нативная PortAudio: в Pydroid — "
                           "установи Pydroid repository plugin, затем "
                           "sounddevice, и перезапусти приложение.")
            warn.color = (1.0, 0.42, 0.42, 1)
            self._show_modal("Настройки", [cap] + common + [warn, _save_row()])
            return
        ins = self.get_audio_device_list("in")
        outs = self.get_audio_device_list("out")
        self._audio_names_in = [n for n, _ in ins]
        self._audio_idx_in = [i for _, i in ins]
        self._audio_names_out = [n for n, _ in outs]
        self._audio_idx_out = [i for _, i in outs]
        cfg = load_json(CONFIG_PATH, {})
        ad = cfg.get("audio_devices") or {}

        def _spinner(names, idxs, cur):
            txt = names[idxs.index(cur)] if cur in idxs else names[0]
            return Spinner(values=names, text=txt, size_hint=(1, None),
                           height=dp(44), font_size=dp(13),
                           background_color=CARD, color=TXT)

        mic_cap = status_label()
        mic_cap.text = "Микрофон"
        spk_cap = status_label()
        spk_cap.text = "Колонки/наушники"
        self._audio_spin_in = _spinner(self._audio_names_in,
                                       self._audio_idx_in,
                                       int(ad.get("in", -1)))
        self._audio_spin_out = _spinner(self._audio_names_out,
                                        self._audio_idx_out,
                                        int(ad.get("out", -1)))
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        row.add_widget(self._modal_btn("Сохранить", ACCENT_BTN,
                                       lambda i: self.save_audio_settings()))
        row.add_widget(self._modal_btn("Отмена", GRAY_BTN,
                                       lambda i: self.close_modal()))
        self._show_modal("Настройки", [cap] + common
                         + [mic_cap, self._audio_spin_in,
                            spk_cap, self._audio_spin_out, row])

    def _autolog_lbl(self, btn):
        btn.text = ("Автологин: вкл" if btn.state == "down"
                    else "Автологин: выкл")

    def _vidrelay_lbl(self, btn):
        btn.text = ("Видео через ретранслятор: вкл" if btn.state == "down"
                    else "Видео через ретранслятор: выкл")

    def save_audio_settings(self):
        cfg = load_json(CONFIG_PATH, {})
        old_broker = str(cfg.get("mqtt_broker") or "")
        new_broker = self._broker_input.text.strip()
        cfg["mqtt_broker"] = new_broker
        cfg["auto_login"] = (self._autolog_toggle.state == "down")
        if getattr(self, "_vidrelay_toggle", None) is not None:
            cfg["vid_relay"] = (self._vidrelay_toggle.state == "down")
        if getattr(self, "_audio_spin_in", None) is not None \
                and getattr(self, "_audio_spin_out", None) is not None:
            def _pick(names, idxs, sp):
                try:
                    return idxs[names.index(sp.text)]
                except Exception:
                    return -1
            cfg["audio_devices"] = {
                "in": _pick(self._audio_names_in, self._audio_idx_in,
                            self._audio_spin_in),
                "out": _pick(self._audio_names_out, self._audio_idx_out,
                             self._audio_spin_out),
            }
            _SDAudio.apply_settings(cfg)
        save_json(CONFIG_PATH, cfg)
        self.close_modal()
        if new_broker != old_broker:
            self.set_conn("Брокер применится после перезапуска", "warn")
        elif self.backend.call is not None:
            self.set_conn("Новые аудиоустройства применятся к следующему звонку",
                          "warn")

    # ---------------------------------------------------------------- новый чат
    def open_new_chat(self):
        if self.call_open:
            return
        self.peer_input.text = ""
        self.peer_input.size_hint_y = None
        self.peer_input.height = dp(44)

        status = status_label()
        status.text = "Ник (a-z0-9_-) или IP:PORT"
        self.modal_status = status

        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        row.add_widget(self._modal_btn("Открыть", ACCENT_BTN,
                                       lambda i: self.try_connect()))
        row.add_widget(self._modal_btn("Отмена", GRAY_BTN,
                                       lambda i: self.close_modal()))
        self._show_modal("Новый чат", [self.peer_input, status, row])

    # ---------------------------------------------------------------- меню чата
    def open_chat_menu(self, key):
        if self.call_open:
            return
        self.menu_key = key
        rows = [
            self._modal_btn("Профиль", GRAY_BTN,
                            lambda i: self.open_profile(key)),
            self._modal_btn("Переподключиться", ACCENT_BTN,
                            lambda i: self.menu_reconnect(key)),
            self._modal_btn("Удалить чат", RED_BTN,
                            lambda i: self.menu_delete(key)),
            self._modal_btn("Отмена", GRAY_BTN,
                            lambda i: self.close_modal()),
        ]
        sess = self.backend.sessions.get(key)
        nick = sess.nick if sess else key
        self._show_modal("Чат: " + nick, rows)

    def menu_reconnect(self, key):
        self.close_modal()
        be = self.backend
        sess = be.sessions.get(key)
        nick = key[5:] if key.startswith("mqtt:") \
            else (sess.nick if sess else "")
        be.stop_hunt()
        if nick:
            be.start_hunt(nick)
            self.set_conn("Переподключение к «" + nick + "»…", "warn")
        else:
            self.set_conn("Не знаю адрес этого пира", "bad")

    def menu_delete(self, key):
        self.close_modal()
        self.delete_chat(key)

    # ---------------------------------------------------------------- профиль
    def open_profile(self, key):
        be = self.backend
        sess = be.sessions.get(key)
        nick = sess.nick if sess else key
        if sess is not None and sess.online:
            st = "в сети (" + (sess.last_mode or "p2p") + ")"
            col = OK
        else:
            st = "не в сети"
            col = BAD
        pid = sess.peer_id if sess is not None else ""
        addr = ""
        try:
            if sess is not None and sess.online and be.node is not None \
                    and not key.startswith("mqtt:"):
                addr = getattr(be.node.peer_info(pid), "address", "") or ""
        except Exception:
            addr = ""
        if not addr:
            peers = load_json(PEERS_PATH, {})
            e = peers.get(nick) or {}
            addr = str(e.get("addr") or "")
        pbio = str((load_json(PEERS_PATH, {}).get(nick)
                    or {}).get("pbio") or "")

        info = status_label()
        info.text = ("[b]Ник:[/b] " + esc(nick)
                     + "\n[b]Статус:[/b] [color=" + col + "]" + esc(st)
                     + "[/color]"
                     + "\n[b]ID:[/b] " + esc(short_id(pid))
                     + "\n[b]Адрес:[/b] " + (esc(addr) if addr else "неизвестен"))

        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        row.add_widget(self._modal_btn("Копировать адрес", GRAY_BTN,
                                       lambda i: self._copy_peer_addr(addr)))
        row.add_widget(self._modal_btn("Закрыть", GRAY_BTN,
                                       lambda i: self.close_modal()))
        rows = []
        pcore = self.peer_photo(nick)
        if pcore is not None:
            avh = AnchorLayout(size_hint=(1, None), height=dp(56))
            avh.add_widget(photo_avatar(pcore, dp(52)))
            rows.append(avh)
        rows.append(info)
        if pbio:
            bcap = status_label()
            bcap.text = "[b]О себе:[/b]\n" + esc(pbio)
            rows.append(bcap)
        rows.append(row)
        self.close_modal()
        self._show_modal("Профиль", rows)

    def _copy_peer_addr(self, addr):
        from kivy.core.clipboard import Clipboard
        if addr:
            Clipboard.copy(addr)
            self.close_modal()
            self.set_conn("Адрес скопирован: " + addr, "ok")
        else:
            self.set_conn("Адрес пока неизвестен", "warn")

# ----------------------------------------------------------------------
# UI: приложение
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — приложение: экраны, цикл событий, состояние UI.




class HearyouApp(RegScreenMixin, ChatScreenMixin, DrawerMixin, ChatViewMixin,
                 ComposeMixin, ModalMixin, CallUiMixin, EventsMixin, App):
    def build(self):
        # v3.0.1: версия всегда видна в заголовке окна (защита от запуска старой копии)
        try:
            self.title = "HEARYOU v" + VERSION
        except Exception:
            pass
        Window.clearcolor = BG
        try:
            Window.softinput_mode = "below_target"
        except Exception:
            pass
        Window.bind(on_keyboard=self._on_back_key)
        # v2.8.1: на ПК не даём сжать окно в неюзабельное состояние
        if not is_phone():
            try:
                Window.minimum_width = dp(380)
                Window.minimum_height = dp(520)
            except Exception:
                pass

        # v3.1.0: своё фото-аватар из кэша
        try:
            self._load_my_avatar()
        except Exception:
            self._my_avatar = None
        self.my_id = ""
        self.my_port = 0
        self.my_addr = ""
        self.ready_since = 0.0
        self.check_seq = 0
        self.nick_ev = None
        self._nick_state = None
        self.active_key = None
        self._chat_page_open = False
        self.modal_open = False
        self.modal_status = None
        self._modal_widgets = []
        self.menu_key = None
        self.call_open = False
        self._call_widgets = []
        self._call_timer_ev = None
        self._call_close_ev = None
        self._call_ui_watch = None
        self._mute_btn = None
        self._call_lvl = None
        self._call_lvl_col = None
        self._call_lvl_bg = None
        self._call_lvl_frac = 0.0
        self._call_lvl_w = 0.0
        self._spk_on = False
        self._spk_btn = None

        cfg = load_json(CONFIG_PATH, {})
        if not isinstance(cfg.get("audio_devices"), dict):
            cfg["audio_devices"] = {"in": -1, "out": -1}
        _SDAudio.apply_settings(cfg)
        nick = str(cfg.get("nick") or "")
        self._auto_login = (bool(NICK_RE.match(nick))
                            and bool(cfg.get("auto_login", True)))

        self.backend = Backend(self)
        if self._auto_login:
            # КРИТИЧНО: при автологине ник из конфига сразу в бэкенд.
            # Без этого my_nick остаётся "" — ретранслятор «подключен»,
            # но глухой: нет presence, нет подписки на want, E2E-ключ
            # строится от пустого ника и пир не может расшифровать.
            self.backend.my_nick = nick

        from kivy.uix.screenmanager import Screen, ScreenManager
        sm = ScreenManager()
        self.sm = sm
        reg = Screen(name="reg")
        reg.add_widget(self.build_reg_screen())
        sm.add_widget(reg)
        chat = Screen(name="chat")
        chat.add_widget(self.build_chat_screen())
        sm.add_widget(chat)
        sm.current = "chat" if self._auto_login else "reg"

        Clock.schedule_interval(self._drain, 0.05)
        Clock.schedule_interval(self._net_tick, 2.0)
        self.backend.start()
        return sm

    def _drain(self, dt):
        self.backend.drain(dt)

    def _on_back_key(self, win, keycode, *rest):
        # v2.3.0: «Назад» на Android закрывает модалку/drawer, а не выходит
        # из приложения; во время звонка не мешаем
        if keycode not in (27, 1001):
            return False
        if self.call_open:
            return False
        # v2.9.0: телефон — «Назад» возвращает из переписки к списку чатов
        if is_phone() and self._chat_page_open:
            self.close_chat_page()
            return True
        # v3.0.0: профиль закрывается «Назад» раньше модалок
        if getattr(self, "_prof_open", False):
            self.close_profile_screen()
            return True
        if self.modal_open:
            self.close_modal()
            return True
        # v2.8.1: на телефоне выход только двойным «Назад» — случайный тап
        # по системной кнопке не выкидывает из приложения
        if is_phone():
            now = time.time()
            if now - getattr(self, "_back_ts", 0.0) < 2.5:
                from kivy.base import stopTouchApp
                Clock.schedule_once(lambda dt: stopTouchApp(), 0)
                return True
            self._back_ts = now
            self.set_conn("Нажми «Назад» ещё раз, чтобы выйти", "warn")
            return True
        return False

    def on_stop(self):
        try:
            self.backend.shutdown()
        except Exception:
            pass

# ------------------------------------------------------------------ ЗАПУСК

print("HEARYOU v" + VERSION + ": старт")

if IMPORT_ERROR:
    # v2.6.1: librats ставится не везде (на Android готовых сборок нет) —
    # НЕ завершаемся: работаем в MQTT-режиме (чаты/звонки через релей).
    print("librats недоступен — режим ретранслятора (MQTT):", IMPORT_ERROR)
    try:
        with open(os.path.join(os.path.expanduser("~"), "hearyou_error.txt"),
                  "w", encoding="utf-8") as fp:
            fp.write("librats недоступен (режим ретранслятора): "
                     + IMPORT_ERROR)
    except Exception:
        pass

try:
    HearyouApp().run()
except BaseException:
    err = traceback.format_exc()
    print("HEARYOU: ОШИБКА:")
    print(err)
    try:
        with open(os.path.join(os.path.expanduser("~"), "hearyou_error.txt"),
                  "w", encoding="utf-8") as fp:
            fp.write(err)
    except Exception:
        pass
    try:
        input("[Нажми Enter чтобы закрыть] ")
    except Exception:
        pass