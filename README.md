# AirDeck: Virtual Android Controller (Windows + Android)

[![AirDeck CI](https://github.com/wiseunion5/AirDeck/actions/workflows/ci.yml/badge.svg)](https://github.com/wiseunion5/AirDeck/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Platform: Windows 10/11 & Android 8+](https://img.shields.io/badge/Platform-Windows%2010%2F11%20%7C%20Android%208%2B-1E293B)

**AirDeck** adalah aplikasi desktop Windows (`Python / CustomTkinter`) dan aplikasi pendamping Android (`Java / XML`, tanpa Gradle) untuk menampilkan dan mengoperasikan HP Android langsung dari laptop atau PC lewat **USB**, **Wi-Fi lokal**, dan **Tailscale** (beda Wi-Fi atau jaringan seluler 4G/5G).

Dirancang agar **sangat ringan di HP** (pemantauan jaringan 0% CPU HP lewat kernel Windows dan polling notifikasi 2 tahap berbasis `cmd notification list`), aman untuk pemakaian harian, dan siap mendukung multi-HP.

<table>
  <tr>
    <td width="72%" valign="top">
      <img src="docs/preview_pc.png" alt="Tampilan AirDeck v2.3 di Windows" />
    </td>
    <td width="28%" valign="top">
      <img src="docs/preview_android.png" alt="Tampilan Companion Android AirDeck v2.3" />
    </td>
  </tr>
  <tr>
    <td align="center"><sub><b>Aplikasi Desktop Windows</b> (<code>AirDeck.exe</code>)</sub></td>
    <td align="center"><sub><b>Companion Android</b> (<code>AirDeck.apk</code>)</sub></td>
  </tr>
</table>

> **Ingin langsung pakai tanpa repot pasang Python?** Unduh paket siap pakai (`AirDeck_Release.zip` dan `AirDeck.apk`) di halaman [**GitHub Releases**](https://github.com/wiseunion5/AirDeck/releases). Lihat riwayat versi lengkap di [**CHANGELOG.md**](CHANGELOG.md).

---

## Daftar Isi
1. [Fitur Lengkap (v2.3)](#fitur-lengkap-v23)
2. [Persyaratan Sistem & Alat yang Dibutuhkan](#persyaratan-sistem--alat-yang-dibutuhkan)
3. [Struktur Proyek & Penjelasan File](#struktur-proyek--penjelasan-file)
4. [Cara Menjalankan dari Source Code (PC Windows)](#cara-menjalankan-dari-source-code-pc-windows)
5. [Cara Build Aplikasi Standalone (`AirDeck.exe` & `AirDeck.apk`)](#cara-build-aplikasi-standalone-airdeckexe--airdeckapk)
6. [Menjalankan Pengujian (Unit Tests)](#menjalankan-pengujian-unit-tests)
7. [Persiapan & Cara Koneksi di HP Android](#persiapan--cara-koneksi-di-hp-android)
8. [Pintasan Keyboard (Hotkeys)](#pintasan-keyboard-hotkeys)
9. [Keamanan & Privasi](#keamanan--privasi)
10. [Pemecahan Masalah (Troubleshooting)](#pemecahan-masalah-troubleshooting)
11. [Catatan Khusus Pengguna iPhone (iOS)](#catatan-khusus-pengguna-iphone-ios)
12. [Lisensi](#lisensi)

---

## Fitur Lengkap (v2.3)

### 1. Tiga Mode Tampilan
- **Mode Layar Mati (`Layar Mati`)**: layar fisik HP langsung dipadamkan sejak awal sesi untuk privasi dan hemat baterai. Tombol nyalakan layar fisik disembunyikan dan diblokir otomatis selama mode ini aktif, diganti tombol **Padam** untuk memastikan panel tetap gelap.
- **Mode Virtual Display (`Virtual Display`)**: membuka layar Android kedua yang terpisah khusus di jendela PC sehingga aplikasi di laptop berjalan mandiri tanpa mengganggu layar utama HP, lengkap dengan **Daftar Aplikasi** yang terbuka otomatis.
- **Mode Normal (`Normal`)**: mirroring standar dengan layar fisik HP tetap menyala bersamaan, disertai tombol kontrol layar nyala/padam di panel samping.

### 2. Kualitas Video Otomatis (Adaptif) & Ubah Langsung
- Tersedia 4 tingkat kualitas:
  - **HD Tajam** (`1600p / 8 Mbps / 60 fps`): otomatis dipilih saat memakai kabel **USB**.
  - **Seimbang** (`1024p / 4 Mbps / 60 fps`): target stabil otomatis untuk **Wi-Fi lokal** dan **Tailscale** kencang (ditahan agar tidak bolak-balik restart ke HD Tajam).
  - **Hemat** (`720p / 2 Mbps / 30 fps`): otomatis turun jika jaringan melambat nyata.
  - **Ultra Stabil** (`640p / 1 Mbps / 24 fps`): menjaga aplikasi tetap responsif saat koneksi lemah.
- **0% Beban CPU HP**: pengukuran latensi (RTT & jitter) memakai ICMP ping kernel Windows (`iphlpapi.IcmpSendEcho`), bukan proses di HP.
- **Jeda Otomatis Saat Diam**: jika jendela mirror sedang tidak digunakan lebih dari 15 detik, pencatatan kestabilan otomatis dijeda agar kondisi diam tidak disangka jaringan membaik.
- **Ubah Kualitas Langsung**: mengganti dropdown kualitas saat mirror aktif langsung diterapkan tanpa menutup jendela dan tanpa mengunci layar HP (ditunda otomatis bila sedang merekam layar).

### 3. Rotasi Jendela Otomatis (`Portrait <-> Landscape`)
- Membaca perubahan orientasi tekstur langsung dari `scrcpy` secara real-time (0 beban tambahan di HP), baik saat menekan tombol **Rotasi** maupun saat HP otomatis miring (YouTube layar penuh, game, dll.).
- Saat masuk **Landscape**, jendela mirror otomatis menyesuaikan ke ukuran ringkas proporsional (`742x420` dp) dan bergeser aman agar tidak keluar layar monitor.
- Saat kembali ke **Portrait**, jendela otomatis kembali persis ke ukuran dan posisi Portrait awal tanpa perlu menarik tepi jendela manual.

### 4. Multi-Jalur Otomatis & Isolasi Multi-HP
- Menggabungkan jalur **USB**, **Wi-Fi lokal**, dan **Tailscale** dari satu HP fisik menjadi satu entri perangkat dengan prioritas **`USB > Wi-Fi Lokal > Tailscale`**.
- **Auto USB ke Wi-Fi (port 5555)**: saat kabel USB dicolok, AirDeck otomatis membersihkan soket offline, mengaktifkan port `5555` (jika belum aktif), dan menyambungkan Wi-Fi lokal sehingga kabel USB boleh langsung dicabut.
- **Failover & Upgrade Otomatis**: jika kabel USB dicabut saat mirroring berjalan, AirDeck otomatis berpindah ke Wi-Fi lokal atau Tailscale tanpa mengunci HP dan tanpa membajak HP lain yang ikut tersambung.
- Judul jendela mirror menampilkan merek & model HP, jalur aktif, kualitas, latensi, serta timer rekaman `[REC mm:ss]`, lengkap dengan ikon taskbar khusus sesuai merek HP.

### 5. Produktivitas & Kendali Cepat
- **Drag-and-Drop Berkas & Folder Utuh**: seret satu atau banyak berkas maupun **folder utuh** dari Windows Explorer langsung ke jendela Mirror atau dialog Transfer File (berkas `.apk` otomatis dipasang ke HP, berkas/folder lain dikirim ke `/sdcard/Download` atau folder tujuan aktif).
- **Transfer File Lengkap + Buka File Langsung**: menampilkan ukuran & tanggal berkas, navigasi folder (termasuk symlink `/sdcard/`), pencarian cepat, pilih banyak file sekaligus untuk diambil ke PC, tombol **Buka File** langsung setelah proses ambil selesai, buat folder baru, dan hapus berkas dengan proteksi folder sistem.
- **Notifikasi, Auto-Copy OTP & Panel Riwayat (`Notif & OTP`)**: polling 2 tahap berbasis `cmd notification list` (~80 ms) dengan interval adaptif (8 detik saat aktif, 15 detik saat di tray), ekstraksi OTP berbasis batas kata (mendukung format `123-456`, menyaring nomor telepon dan nominal Rupiah), serta panel **Notif & OTP** untuk melihat riwayat masuk sesi ini dan menyalin kode OTP/pesan dalam 1 klik.
- **Pengingat Baterai Opsional**: opsi **Pengingat baterai (90% / 20%)** langsung di layar utama untuk menyalakan atau mematikan notifikasi pengisian penuh/baterai rendah di laptop.
- **Alat Cepat Lainnya**: Rekam layar + audio HP ke `.mp4`, Tangkapan layar ke `.png`, Tempel clipboard PC ke HP, Buka URL dari PC langsung di browser HP, Daftar Aplikasi HP, kontrol Volume/Mute/Navigasi/Status Bar, Profil Multi-HP, System Tray, dan **Auto-start Windows (`--tray`)**.

### 6. Companion Android v2.3 (`android_companion/`)
- Ringan, tanpa layanan latar belakang yang menguras baterai, dibangun dengan Java murni + XML (tanpa Gradle bloat), dilengkapi badge versi dinamis `v2.3` di bilah atas.
- Menampilkan status **Opsi Pengembang** (*Siap Mirror ke PC* vs *Mode Aman M-Banking*), status **USB Debugging**, status **Port 5555 / Wireless Debugging** (deteksi TCP loopback `127.0.0.1:5555` di thread latar agar akurat di Android 10–15), baterai, dan **DNS Pribadi**.
- Deteksi IP **Wi-Fi lokal** dan **Tailscale VPN** secara akurat via `ConnectivityManager` (`TRANSPORT_VPN` vs `TRANSPORT_WIFI`, tidak terkecoh CGNAT operator seluler), dengan tombol **Salin** dan **Bagikan IP**.
- **Quick Settings Tile "AirDeck"** pasif di panel atas Android (mendukung `unlockAndRun` dan Android 14+ `PendingIntent`).

---

## Persyaratan Sistem & Alat yang Dibutuhkan

### Untuk Menjalankan di Laptop / PC Windows
| Komponen | Kebutuhan | Keterangan |
| :--- | :--- | :--- |
| Sistem Operasi | Windows 10 / 11 (64-bit) | Menggunakan Win32 API (`DPAPI`, `ComCtl32`, `iphlpapi`) |
| Python | Python 3.11 – 3.13 | Wajib bila menjalankan atau build dari source code |
| Dependensi Python | Lihat `requirements.txt` | `customtkinter`, `Pillow`, `pystray`, `pyinstaller` |
| ADB (`adb.exe`) | Android Platform-Tools | Taruh di folder `tools/`, pasang lewat WinGet, atau masukkan ke `PATH` |
| scrcpy (`scrcpy.exe`) | Genymobile `scrcpy` 3.x / 5.x | Taruh di folder `tools/` (beserta `scrcpy-server` & DLL) atau pasang lewat WinGet |
| Tailscale *(opsional)* | Tailscale for Windows & Android | Hanya dibutuhkan untuk koneksi beda Wi-Fi atau jaringan seluler 4G/5G |

> **Cara cepat pasang ADB & scrcpy lewat WinGet (PowerShell)**:
> ```powershell
> winget install Google.PlatformTools
> winget install Genymobile.scrcpy
> ```
> AirDeck otomatis mendeteksi `adb.exe` dan `scrcpy.exe` dari: (1) folder lokal `tools/`, (2) `PATH` sistem, dan (3) folder instalasi WinGet.

### Untuk Build Ulang Companion Android (`AirDeck.apk`)
| Komponen | Kebutuhan |
| :--- | :--- |
| Java JDK | JDK 17 (misalnya Microsoft OpenJDK 17 atau set `JAVA_HOME`) |
| Android SDK | `platforms\android-34` dan `build-tools\34.0.0` di `%LOCALAPPDATA%\Android\Sdk` |

### Untuk HP Android
- Minimal **Android 8.0 (API 26)**; disarankan **Android 11+** untuk fitur Wireless Debugging (tanpa kabel) dan polling notifikasi 2 tahap super ringan.

---

## Struktur Proyek & Penjelasan File

```text
AirDeck/
├── app.py                     # Aplikasi utama desktop PC (UI CustomTkinter, Mirror, Rail, Dialog, Tray)
├── adb_manager.py             # Engine backend ADB & scrcpy (koneksi, adaptif, OTP, file transfer, VD)
├── ui_icons.py                # Generator 47 ikon vektor line-art (4x supersampled HiDPI, tanpa file eksternal)
├── win_drop.py                # Drag-and-drop berkas & folder native Windows (ComCtl32 SetWindowSubclass)
├── win_security.py            # Enkripsi Windows DPAPI, sesi volatile per-boot, Windows Hello, Auto-start
├── brand_icons.py             # Generator ikon taskbar otomatis berdasarkan merek HP (Samsung, Xiaomi, dll.)
├── make_icon.py               # Skrip pembuat ikon aplikasi assets/airdeck.ico & assets/airdeck.png
├── AirDeck.spec               # Konfigurasi PyInstaller untuk build AirDeck.exe (--onefile --windowed)
├── requirements.txt           # Daftar library Python yang dibutuhkan
├── assets/
│   ├── airdeck.ico            # Ikon Windows aplikasi AirDeck
│   └── airdeck.png            # Logo PNG aplikasi AirDeck
├── docs/
│   ├── preview_pc.png         # Tangkapan layar pratinjau aplikasi desktop AirDeck v2.3
│   ├── preview_android.png    # Pratinjau tampilan Companion Android AirDeck v2.3
│   └── social_preview.png     # Banner Social Preview GitHub (1280x640)
├── tests/
│   └── test_core.py           # Unit test lintas platform (Windows & Linux CI) untuk logika inti AirDeck
├── .github/
│   ├── workflows/ci.yml       # Alur GitHub Actions CI (PC Windows/Linux + validasi build Android)
│   └── ISSUE_TEMPLATE/        # Template laporan bug dan usulan fitur
├── android_companion/         # Source code aplikasi pendamping Android v2.3
│   ├── AndroidManifest.xml    # Manifest izin, MainActivity, dan AirDeckTileService
│   ├── build_apk.ps1          # Skrip PowerShell compile, dex (d8), zipalign, dan sign APK
│   ├── src/com/kloninghp/companion/
│   │   ├── MainActivity.java        # Layar utama status debug, deteksi IP Wi-Fi/Tailscale, port 5555, DNS
│   │   └── AirDeckTileService.java  # Quick Settings Tile pasif di panel atas Android
│   └── res/                   # Layout activity_main.xml, 22 vector/ripple drawable, ikon mipmap
├── installer_scripts/
│   ├── 01_Install_AirDeck_PC.bat    # Installer PC (salin ke %LOCALAPPDATA%\AirDeck + pintasan)
│   └── 02_Uninstall_AirDeck_PC.bat  # Uninstaller bersih (tutup proses + hapus Auto-start & pintasan)
├── CHANGELOG.md               # Riwayat perubahan tiap versi
├── LICENSE                    # Lisensi MIT
├── .gitignore                 # Mengecualikan config pribadi, keystore, .venv, media, dan biner hasil build
├── .gitattributes             # Normalisasi akhir baris (CRLF untuk .bat, LF untuk source code)
└── README.md                  # Dokumentasi lengkap proyek
```

---

## Cara Menjalankan dari Source Code (PC Windows)

1. **Clone repository ini**:
   ```powershell
   git clone https://github.com/wiseunion5/AirDeck.git
   cd AirDeck
   ```
2. **Buat virtual environment & pasang dependensi Python**:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r requirements.txt
   ```
3. **Pastikan `adb.exe` dan `scrcpy.exe` sudah terpasang** (via WinGet, `PATH`, atau salin ke folder `tools/` di dalam folder proyek).
4. **Jalankan aplikasi**:
   ```powershell
   .\.venv\Scripts\python.exe app.py
   ```
   *(Tambahkan `--tray` untuk langsung berjalan di System Tray: `.\.venv\Scripts\python.exe app.py --tray`.)*

---

## Cara Build Aplikasi Standalone (`AirDeck.exe` & `AirDeck.apk`)

### 1. Build `AirDeck.exe` (Windows)
```powershell
.\.venv\Scripts\pyinstaller.exe --noconfirm --clean AirDeck.spec
```
Hasil biner akan keluar di `dist\AirDeck.exe`. Untuk distribusi installer portable, taruh `AirDeck.exe` beserta folder `tools\` (`adb.exe`, `scrcpy.exe`, `scrcpy-server`, dan seluruh DLL bawaan `scrcpy`) ke dalam subfolder `app_files\`, sejajar dengan skrip dari `installer_scripts\` (`01_Install_AirDeck_PC.bat` dan `02_Uninstall_AirDeck_PC.bat`).

### 2. Build `AirDeck.apk` (Android Companion v2.3.1)
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\android_companion\build_apk.ps1
```
Skrip otomatis mengompilasi resource (`aapt2`), Java (`javac`), DEX (`d8 --min-api 26 --release`), `zipalign`, membuat debug keystore lokal jika belum ada, lalu menandatangani dan memverifikasi `android_companion\AirDeck.apk`.

---

## Menjalankan Pengujian (Unit Tests)

Jalankan rangkaian unit test lintas platform tanpa memerlukan perangkat ADB:
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
Pengujian ini juga dijalankan otomatis di GitHub Actions (`.github/workflows/ci.yml`) pada `ubuntu-latest` dan `windows-latest`, bersama validasi kompilasi penuh Companion Android (`aapt2`, `javac`, `d8`, `zipalign`) di setiap push atau Pull Request ke branch `main`.

---

## Persiapan & Cara Koneksi di HP Android

1. **Aktifkan Opsi Pengembang (*Developer Options*)**:
   - Buka **Pengaturan -> Tentang Ponsel -> Informasi Perangkat Lunak**, ketuk **Nomor Versi (*Build Number*)** 7 kali.
2. **Aktifkan USB Debugging**:
   - Buka **Pengaturan -> Opsi Pengembang** -> nyalakan **Proses debug USB (*USB Debugging*)**.
   - Khusus **Xiaomi / Redmi / POCO**: aktifkan juga **USB Debugging (Security Settings)** agar input klik/ketik dan rotasi berjalan penuh.
3. **Pasang Companion Android *(disarankan)***:
   - Pasang `AirDeck.apk` di HP (lewat tombol **Pasang APK** atau seret file `.apk` ke jendela mirror).
   - Tambahkan ubin **Quick Settings "AirDeck"** di panel atas HP untuk akses cepat.
4. **Pilih jalur koneksi**:
   - **USB (otomatis menyiapkan Wi-Fi)**: pastikan HP dan PC di Wi-Fi yang sama, colok USB, ketuk **Izinkan** di HP. Dengan opsi *Otomatis aktifkan Wi-Fi (port 5555)* aktif di tab **USB**, port `5555` dan Wi-Fi tersambung otomatis sehingga kabel USB boleh dicabut.
   - **Wi-Fi Tanpa Kabel (Android 11+)**: buka **Opsi Pengembang -> Proses debug nirkabel -> Pasangkan dengan kode**, masukkan IP:Port & kode 6 digit di tab **Pair**, lalu klik **Pindai** untuk langsung tersambung.
   - **Beda Wi-Fi / 4G (Tailscale)**: pasang **Tailscale** di HP dan PC dengan akun yang sama, nyalakan VPN, buka tab **Tailscale** di AirDeck PC, lalu klik **Auto-Deteksi**.

---

## Pintasan Keyboard (Hotkeys)

| Pintasan | Fungsi |
| :--- | :--- |
| `Ctrl + M` | Mulai / Hentikan HP Virtual (Mirroring) |
| `Ctrl + U` | Buka kunci layar HP (Unlock PIN Sesi) |
| `Ctrl + R` | Muat ulang daftar perangkat |
| `Ctrl + S` | Ambil tangkapan layar ke folder `screenshots\` |
| `Ctrl + F` | Buka dialog Transfer File HP - PC |
| `Ctrl + L` | Buka URL / tautan di browser HP |

---

## Keamanan & Privasi

- **Enkripsi PIN Windows DPAPI**: PIN lockscreen HP tidak pernah disimpan dalam teks polos; disimpan terenkripsi terikat akun Windows lokal (`CryptProtectData`).
- **Sesi Volatile Per-Boot**: status verifikasi Windows Hello / PIN disimpan di Windows Registry `REG_OPTION_VOLATILE` (hanya di RAM, otomatis hilang begitu laptop dimatikan/restart).
- **Proteksi Ubah/Hapus PIN & Akses OTP**: mengubah atau menghapus PIN tersimpan maupun mengaktifkan penerusan Notifikasi & Auto-Copy OTP mewajibkan verifikasi sesi terlebih dahulu.
- **Data Pribadi Terisolasi**: `.gitignore` mengecualikan `config.json`, `*.jks`, `screenshots/`, `recordings/`, `downloads/`, dan log lokal agar tidak pernah ikut terunggah ke Git.

---

## Pemecahan Masalah (Troubleshooting)

- **Perangkat berstatus `unauthorized` / "Cek izin di HP"**: buka kunci layar HP, cabut lalu colok ulang USB (atau matikan/nyalakan Wireless Debugging), lalu centang *Selalu izinkan dari komputer ini* dan ketuk **Izinkan**.
- **Setelah HP restart, Wi-Fi port 5555 tidak tersambung**: Android mereset port TCP/IP 5555 setiap kali HP restart. Colok kabel USB 3 detik (Auto Wi-Fi akan mengaktifkan port 5555 lagi secara otomatis) atau aktifkan **Wireless Debugging** lalu klik **Pindai**.
- **Tailscale aktif tetapi tidak bisa terhubung**: buka **Pengaturan -> Koneksi -> DNS Pribadi** di HP dan ubah ke **Otomatis** (mode hostname manual dapat mengganggu resolusi Tailscale). Jika ingin DNS Cloudflare `1.1.1.1`, atur dari Tailscale Admin Console.
- **Aplikasi M-Banking meminta Opsi Pengembang dimatikan**: ketuk ubin Quick Settings **AirDeck** di HP -> ketuk **Buka Opsi Pengembang** -> matikan sementara saat memakai M-Banking, lalu nyalakan lagi saat ingin tersambung ke PC.

---

## Catatan Khusus Pengguna iPhone (iOS)

AirDeck memanfaatkan protokol **ADB (Android Debug Bridge)** dan **scrcpy**, sehingga **hanya dapat mengendalikan perangkat Android** dan tidak dapat langsung melakukan mirroring atau kontrol sentuh ke **iPhone (iOS)**.

Alternatif resmi bagi pengguna iPhone:
- **Tampilkan layar iPhone di Windows (tanpa kendali klik)**: gunakan penerima protokol **AirPlay** seperti [UxPlay](https://github.com/FDH2/UxPlay) (open-source).
- **Mirroring + kontrol penuh iPhone dari laptop**: tersedia resmi dari Apple melalui fitur **iPhone Mirroring** di **macOS Sequoia (15+)**.

---

## Lisensi

Dirilis di bawah [**MIT License**](LICENSE). Bebas digunakan, dimodifikasi, dan dibagikan kembali dengan tetap mencantumkan pemberitahuan lisensi.
