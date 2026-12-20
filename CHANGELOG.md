# Changelog

Seluruh perubahan penting pada **AirDeck** (Desktop Windows & Companion Android) dicatat di berkas ini.

## [v2.3] - 2026-12-20

### Ditambahkan
- **Panel Riwayat Notifikasi & OTP (`Notif & OTP`)**: menampilkan riwayat notifikasi dan kode OTP masuk pada sesi aktif (maksimal 60 entri) dengan tombol 1-klik **Salin OTP / Salin** dan **Bersihkan**.
- **Drag-and-Drop Folder Utuh**: menyeret folder dari Windows Explorer ke jendela Mirror maupun dialog Transfer File otomatis mengirim seluruh isi folder ke HP.
- **Toggle Pengingat Baterai (90% / 20%)**: opsi langsung di layar utama untuk menyalakan atau mematikan notifikasi pengisian penuh dan baterai rendah.
- **Tombol "Buka File" Inline**: muncul langsung di bilah status Transfer File setelah selesai mengambil berkas dari HP.
- **Badge Versi `v2.3`**: tampil konsisten di header aplikasi PC dan bilah atas Companion Android (membaca versi dinamis dari `PackageManager`).
- **Lisensi MIT, Unit Tests & GitHub Actions CI**: penambahan `LICENSE`, 15 unit test portabel (`tests/test_core.py`), template Issue, serta workflow CI lintas platform (PC Windows/Linux dan build Companion Android).

### Diubah & Dibersihkan
- Penyesuaian spasi panel kanan agar jendela `820x624` tetap rapi tanpa pemotongan tombol pada semua mode (normal, banner perubahan pengaturan, dan log terbuka).
- Pembersihan berkas legacy lama, penggantian label resolusi `720x1600 (HD+ Portrait)`, placeholder IP generik `192.168.x.x:5555`, serta tangkapan layar pratinjau PC dan Android bebas data pribadi.

---

## [v2.2] - 2026-12-20

### Ditambahkan
- **Rotasi Jendela Otomatis (`Portrait <-> Landscape`)**: membaca perubahan orientasi tekstur `scrcpy` secara real-time, otomatis menyesuaikan ukuran ringkas proporsional (`742x420` dp) saat Landscape, dan mengembalikan ukuran serta posisi Portrait semula.
- **Kualitas Video Otomatis (Adaptif) & Ubah Langsung**: USB otomatis ke **HD Tajam**, Wi-Fi/Tailscale stabil di **Seimbang** tanpa bolak-balik restart, pengukuran latensi 0% CPU HP lewat ICMP ping kernel Windows, serta jeda pencatatan saat jendela diam lebih dari 15 detik.
- **Mode Layar Mati Tegas**: tombol nyalakan layar fisik disembunyikan dan diblokir otomatis sejak awal sesi, diganti tombol **Padam**.

### Diperbaiki
- **Keamanan Windows (`win_security.py`)**: verifikasi Windows Hello / PIN lama sebelum ubah atau hapus PIN tersimpan, pembersihan memori plaintext, serta penyimpanan sesi volatile per-boot.
- **Isolasi Multi-HP & Failover**: aksi sidebar mirror selalu mengarah ke HP aktif, failover tidak membajak HP lain, dan dua HP bermodel sama tidak digabung.
- **Stabilisasi Engine**: drag-and-drop via `ComCtl32 SetWindowSubclass` + UIPI, penulisan konfigurasi atomik, proteksi hapus folder sistem, listing `/sdcard/`, ekstraksi OTP berbasis batas kata, serta polling notifikasi 2 tahap yang tidak jatuh ke `dumpsys` berat saat timeout Android 11+.
- **Companion Android v2.2 (`versionCode 4`)**: probe TCP loopback `127.0.0.1:5555` di thread latar, deteksi IP Wi-Fi vs Tailscale VPN via `ConnectivityManager`, dan dukungan `unlockAndRun` pada Quick Settings Tile.

---

## [v2.1] - 2026-12-20

### Ditambahkan
- **Desain Ink-Graphite Terpadu**: 47 ikon vektor line-art 4x supersampled HiDPI tanpa emoji, ikon taskbar otomatis sesuai merek HP, dan tata letak adaptif yang tidak memotong tombol mulai pada ukuran jendela kecil.
- **Auto USB ke Wi-Fi (port 5555)**: aktivasi port 5555 dan sambung Wi-Fi otomatis saat kabel USB dicolok.
- **Notifikasi 2 Tahap & Auto-Copy OTP**: polling ringan berbasis `cmd notification list` dengan interval adaptif.
- **Transfer File Lengkap**: ukuran & tanggal berkas, pencarian, pilih banyak berkas, buat folder, dan hapus dengan konfirmasi.
- **Companion Android v2.1**: tampilan baru Ink-Graphite, cek status DNS Pribadi, bagikan IP, dan Quick Settings Tile "AirDeck".

---

## [v2.0] - 2026-12-19

### Ditambahkan
- Rilis awal **AirDeck** dengan 3 mode tampilan (Layar Mati, Virtual Display, Normal), koneksi USB/Wi-Fi/Tailscale, Profil Multi-HP, enkripsi PIN DPAPI, System Tray, Auto-start Windows, dan installer portable.
