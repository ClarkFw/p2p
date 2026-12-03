# HEARYOU в Termux (Android): WebRTC + полный дуплексный звук

В Pydroid 3 библиотеки aiortc/av поставить нельзя (нет нативных сборок под Android),
поэтому полноценный WebRTC на телефоне доступен через **Termux** — там всё собирается
из исходников. Скрипт менять не нужно: он сам находит sounddevice (через PulseAudio)
и aiortc и включает WebRTC.

Как это устроено в Termux:

* **Звук** — PulseAudio с модулями `module-sles-sink` (динамик) и
  `module-sles-source` (микрофон) через OpenSL ES; `sounddevice` (PortAudio)
  работает поверх PulseAudio.
* **GUI** — Kivy запускается в Termux:X11 (или VNC).
* **WebRTC** — aiortc собирается из исходников против ffmpeg из репозитория Termux.

> Ограничения: звук через `module-sles-*` работает на Android 15 и ниже
> (на Android 16 sink временно сломан — termux-packages#27978); на 32-битных
> устройствах микрофон через PulseAudio может не заработать.

## 1. Установка Termux

Ставьте Termux **из F-Droid** или с GitHub (termux/termux-app releases) —
версия из Play Store устарела и не умеет собирать пакеты.

## 2. Пакеты

```bash
pkg install -y python git clang make pkg-config binutils ninja \
  ffmpeg pulseaudio portaudio rust
```

Внимание: `pkg install` атомарен — один неверный пакет отменяет ВСЮ установку.
Поэтому команды дробим и ставим по источникам. Cython в репозиториях Termux
нет — он поставится сам через pip на шаге 3.

```bash
termux-setup-storage
pkg install -y x11-repo
pkg update -y
pkg install -y sdl2 sdl2-image sdl2-mixer sdl2-ttf termux-x11-nightly
```

Если какой-то пакет всё ещё «Unable to locate» — найдите точное имя командой
`pkg search sdl2` / `pkg search termux-x11` (имена периодически меняются).

Разрешение на микрофон: Настройки Android → Приложения → Termux →
Разрешения → Микрофон → «Разрешить» (обязательно, иначе `module-sles-source`
вернёт тишину).

## 3. Kivy — готовый пакет из TUR-репозитория

Не собирайте kivy через pip: под Python 3.14 в Termux его сборка ломается
(`determine_gl_flags ... TypeError: NoneType`). В TUR (Termux User Repository)
есть предсобранный пакет:

```bash
pkg install -y tur-repo
pkg update -y
pkg install -y python-kivy
```

Проверка: `python -c "import kivy; print(kivy.__version__)"`

Если при запуске приложения будет `ModuleNotFoundError: No module named 'filetype'`
(Kivy 2.3 импортирует его, TUR-пакет не притягивает):

```bash
pip install filetype
```

Примечания:
* Пост-установочный скрипт python-kivy может вывести ошибку сборки
  kivy 2.3.2 через pip — это безвредно: сам пакет kivy 2.3.1 уже установлен
  (видно по SyntaxWarning из site-packages/kivy/... в конце вывода).
* Больше НЕ запускайте `pip install kivy` — pip попытается собрать 2.3.2
  из исходников и упадёт. Обновлять kivy не нужно.

## 4. Остальные Python-зависимости (aiortc собирается, 20–60 минут)

Обязательно выставьте ANDROID_API_LEVEL — иначе сборка cryptography (Rust/maturin)
упадёт с «Failed to determine Android API level»:

```bash
export ANDROID_API_LEVEL=24
pip install sounddevice aiortc
```

Чтобы переменная сохранялась между сессиями: `echo 'export ANDROID_API_LEVEL=24' >> ~/.bashrc`

Во время сборки держите termux-wake-lock и не сворачивайте Termux надолго —
Android может убить компиляцию при нехватке памяти.

### Если cryptography падает при импорте (cannot locate symbol "PyModule_Type")

Известный баг: pip-сборка cryptography (Rust/abi3) не линкуется с libpython,
что на Android запрещено. pip-версию заменяем на Termux-овский пакет:

```bash
pip uninstall -y cryptography
pkg install -y python-cryptography
python -c "import aiortc; print('WebRTC OK')"
```

Если пакета нет (`pkg search cryptography` пуст) — обходной путь через предзагрузку
libpython при запуске приложения:

```bash
LD_PRELOAD=$PREFIX/lib/libpython3.14.so python hearyou_single.py
```

Также безвредно предупреждение google_crc32c про pure-python реализацию —
просто чуть медленнее, на звонок не влияет.

Сборка aiortc/av/cryptography идёт из исходников — это нормально и может
занять 20–40 минут. Если что-то не собралось — проверьте, что установлены
`ffmpeg`, `clang`, `pkg-config`, `rust`, `cython` из шага 2.

## 5. Запуск перед каждым сеансом

Один раз: положите скрипт в домашнюю папку и установите Android-приложение
Termux:X11 (APK, не путать с пакетом termux-x11-nightly):

```bash
pkg install -y wget
wget https://raw.githubusercontent.com/ClarkFw/p2p/main/hearyou_single.py -O ~/hearyou_single.py
```

APK: termux-x11-universal-debug.apk из релиза nightly (https://github.com/termux/termux-x11/releases/tag/nightly) — установить как обычное приложение.

Каждый сеанс:

```bash
termux-wake-lock
pulseaudio --start \
  --load="module-sles-sink" \
  --load="module-sles-source" \
  --exit-idle-time=-1
termux-x11 :0 &
export DISPLAY=:0
python hearyou_single.py
```

После `termux-x11 :0 &` откройте приложение **Termux:X11** — там появится окно HEARYOU.

Проверка звука без звонка:

```bash
pacmd list-sources | grep -E "name:|OpenSL"   # должен быть OpenSL ES источник (микрофон)
parecord --channels=1 --rate=16000 --format=s16le test.wav   # скажите что-нибудь, Ctrl+C
paplay test.wav                               # должно проиграть ваш голос
```

## 6. Проверка WebRTC

1. Обе стороны — v2.2.0+, на ПК установлен `pip install aiortc`.
2. Позвоните с ПК на телефон (Termux).
3. В статусе обеих сторон появится «WebRTC: соединено (Opus + шифрование)» —
   голос идёт напрямую P2P через Opus/DTLS-SRTP, а не через PCM-канал.

Если статуса нет — WebRTC не согласился (нет aiortc с одной стороны или
STUN/UDP заблокирован), звонок автоматически продолжится по обычному
HD-PCM транспорту, ничего не сломается.

## 7. librats (прямой P2P) — сборка из исходников

`pip install librats` под Android не ставится (готовые сборки — только
Windows/macOS/Linux-glibc). Биндинг — чистый ctypes, поэтому достаточно
собрать нативную `librats.so`:

```bash
pkg install -y cmake git
git clone https://github.com/librats/librats.git ~/librats
cd ~/librats/python
python build.py --build-native
pip install -e .
python -c "from librats_py import RatsNode; print('librats OK')"
```

Сборка занимает 10–20 минут. Без librats приложение работает в
MQTT-режиме (чаты и звонки через релей), с ним — добавляется прямой P2P.

## Быстрые клавиши Termux

* `termux-wake-lock` — не дать Android уснуть во время звонка.
* Громкость+Q → выйти из сессии; громкость+K → переключить клавиатуру.
