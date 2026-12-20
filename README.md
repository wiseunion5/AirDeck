# AirDeck — Virtual Android Controller (Windows + Android)

**AirDeck** adalah aplikasi desktop Windows dan pendamping Android (v2.2) untuk mengoperasikan HP Android langsung dari laptop atau PC lewat **USB**, **Wi-Fi lokal**, dan **Tailscale** (beda Wi-Fi atau jaringan seluler), dengan pemantauan sangat ringan agar tidak membebani HP.

## Cara Pemasangan

### 1. Pasang di Laptop / PC Windows
1. Ekstrak seluruh isi file ZIP ini ke satu folder (klik kanan -> *Extract All*).
2. Jalankan **`01_Install_AirDeck_PC.bat`**.
3. Tunggu beberapa detik sampai pintasan **AirDeck** muncul di **Desktop** dan **Start Menu**, lalu aplikasi terbuka otomatis.
   (Tidak perlu memasang Python, ADB, atau scrcpy secara terpisah. Jika Windows SmartScreen muncul saat pertama kali dibuka, pilih **More info -> Run anyway**.)

### 2. Persiapan & Pemasangan di HP Android
1. Aktifkan **Opsi Pengembang (*Developer Options*)** di HP:
   - Buka **Pengaturan -> Tentang Ponsel -> Informasi Perangkat Lunak**, lalu ketuk **Nomor Versi (*Build Number*)** sebanyak 7 kali.
2. Buka **Pengaturan -> Opsi Pengembang**, lalu aktifkan **Proses debug USB (*USB Debugging*)** (untuk Xiaomi, Redmi, dan POCO, aktifkan juga **USB Debugging (Security Settings)**).
3. Pasang **`03_Aplikasi_HP_Android\AirDeck_Android.apk`** di HP (bisa langsung dipasang dengan menyeret berkas `.apk` ke jendela mirror atau lewat tombol **Pasang APK** di AirDeck PC).
4. Tambahkan ubin **Quick Settings "AirDeck"** di panel atas HP untuk akses cepat satu usap.

### 3. Hubungkan HP ke Laptop
- **USB ke Wi-Fi otomatis**:
  1. Pastikan HP dan laptop berada di jaringan Wi-Fi yang sama, lalu colok kabel USB dan ketuk **Izinkan** pada dialog di HP.
  2. Jika opsi **Otomatis aktifkan Wi-Fi (port 5555)** di tab **USB** aktif, AirDeck langsung menyiapkan port `5555` dan menyambungkan Wi-Fi secara otomatis (termasuk setelah HP restart). Setelah siap, kabel USB boleh dicabut.
- **Tanpa Kabel (Android 11+)**:
  - Di HP buka **Opsi Pengembang -> Proses debug nirkabel -> Pasangkan dengan kode**, masukkan IP:Port serta kode 6 digit di tab **Pair**, lalu klik **Pindai** untuk langsung tersambung.
- **Beda Wi-Fi atau Kuota 4G (Tailscale)**:
  - Pasang **Tailscale** di HP dan PC menggunakan akun yang sama, buka tab **Tailscale** di AirDeck PC, lalu klik **Auto-Deteksi**.

## Ringkasan Fitur
- **Mode Layar Mati, Virtual Display, dan Normal**: pada Mode **Layar Mati**, layar fisik HP padam sejak awal dan fitur menyalakan layar fisik dinonaktifkan sepenuhnya demi privasi dan hemat daya; mode **Virtual Display** membuka layar Android kedua dan otomatis menampilkan Daftar Aplikasi.
- **Rotasi Jendela Otomatis (Portrait <-> Landscape)**: ukuran jendela mirror otomatis menyesuaikan ke proporsi Landscape ringkas saat HP diputar (lewat tombol Rotasi maupun rotasi otomatis aplikasi/video) dan kembali ke ukuran serta posisi Portrait semula tanpa perlu menarik tepi jendela manual.
- **Kualitas Video Otomatis (Adaptif) & Ubah Langsung**: `USB` otomatis `HD Tajam`, `Wi-Fi`/`Tailscale` stabil di `Seimbang` tanpa bolak-balik restart ke `HD Tajam`, menurunkan kualitas otomatis bila jaringan benar-benar melambat atau frame drop beruntun, serta menjeda pencatatan kestabilan saat HP sedang didiamkan. Kualitas juga dapat diganti langsung saat HP aktif.
- **Pindah Jalur Otomatis & Isolasi Multi-HP**: menggabungkan USB, Wi-Fi lokal, dan Tailscale dari satu HP fisik dengan prioritas `USB > Wi-Fi Lokal > Tailscale`, failover otomatis tanpa membajak HP lain, serta menampilkan jalur aktif, kualitas, latensi, dan timer rekaman (`REC mm:ss`) di judul jendela mirror.
- **Ringan di HP**: notifikasi + Auto-Copy OTP memakai pengecekan 2 tahap berbasis `cmd notification list` (~80 ms) dengan interval adaptif dan proteksi agar tidak memutar ulang notifikasi lama.
- **Drag-and-Drop & Transfer File Lengkap**: seret berkas dari Explorer langsung ke jendela Mirror atau dialog Transfer File (`.apk` otomatis terpasang, berkas lain masuk ke `/sdcard/Download`); dilengkapi ukuran & tanggal file, ambil banyak berkas sekaligus, buat folder baru, dan hapus berkas dengan proteksi folder sistem.
- **Keamanan & Otomatisasi**: PIN terenkripsi Windows DPAPI + verifikasi Windows Hello 1x/sesi laptop (termasuk proteksi sebelum mengubah/menghapus PIN tersimpan), profil multi-HP, opsi **Auto-start Windows** ke System Tray, dan **AirDeck Android v2.2** dengan deteksi port 5555 akurat di Android 10–15, pemisahan Tailscale VPN vs CGNAT seluler, status DNS Pribadi live, bagikan IP, dan Quick Settings Tile.

## Cara Menghapus Aplikasi (Uninstall)
- Jalankan **`02_Uninstall_AirDeck_PC.bat`** (menutup seluruh proses termasuk `adb.exe`, menghapus entri Auto-start Windows, pintasan, dan folder aplikasi).
