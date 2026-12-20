package com.kloninghp.companion;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.graphics.Color;
import android.graphics.Outline;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.HapticFeedbackConstants;
import android.view.View;
import android.view.ViewOutlineProvider;
import android.view.Window;
import android.widget.Button;
import android.widget.ImageButton;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.util.Collections;
import java.util.Enumeration;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

public class MainActivity extends Activity {

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService bgExecutor = Executors.newSingleThreadExecutor();
    private final AtomicInteger refreshSeq = new AtomicInteger(0);

    private TextView txtSubtitle;
    private LinearLayout statusPill;
    private View statusDot;
    private TextView txtModeBadge;
    private TextView txtModeDesc;
    private TextView txtRestartTip;

    private TextView txtUsbVal;
    private TextView txtWirelessVal;
    private TextView txtBatteryVal;
    private ImageView icoBatStat;

    private TextView txtWifiIp;
    private TextView txtTailscaleIp;
    private TextView txtTailscaleSub;
    private TextView txtDnsSub;
    private Button btnCopyWifi;
    private Button btnCopyTailscale;

    private String currentWifiIp = "";
    private String currentTailscaleIp = "";
    private boolean devEnabled = false;
    private boolean tcp5555Active = false;
    private boolean wifiAdbOn = false;

    private Runnable wifiCopyResetRunnable;
    private Runnable tsCopyResetRunnable;

    private ConnectivityManager connectivityManager;
    private ConnectivityManager.NetworkCallback networkCallback;
    private boolean networkCallbackRegistered = false;
    private boolean batteryReceiverRegistered = false;

    private final BroadcastReceiver batteryReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            updateBatteryTile(intent);
        }
    };

    private final Runnable debouncedRefresh = this::refreshStatus;

    private static final class ProbeResult {
        final String wifiIp;
        final String tailscaleIp;
        final boolean tcp5555;

        ProbeResult(String wifiIp, String tailscaleIp, boolean tcp5555) {
            this.wifiIp = wifiIp;
            this.tailscaleIp = tailscaleIp;
            this.tcp5555 = tcp5555;
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Window w = getWindow();
        w.setStatusBarColor(Color.parseColor("#0B0D12"));
        w.setNavigationBarColor(Color.parseColor("#0B0D12"));

        setContentView(R.layout.activity_main);

        ImageView imgLogo = findViewById(R.id.imgLogo);
        if (imgLogo != null) {
            final float radiusPx = 10f * getResources().getDisplayMetrics().density;
            imgLogo.setOutlineProvider(new ViewOutlineProvider() {
                @Override
                public void getOutline(View view, Outline outline) {
                    outline.setRoundRect(0, 0, view.getWidth(), view.getHeight(), radiusPx);
                }
            });
            imgLogo.setClipToOutline(true);
        }

        txtSubtitle = findViewById(R.id.txtSubtitle);
        TextView txtVersionBadge = findViewById(R.id.txtVersionBadge);
        if (txtVersionBadge != null) {
            try {
                String vName = getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
                if (vName != null && !vName.trim().isEmpty()) {
                    txtVersionBadge.setText("v" + vName.trim());
                }
            } catch (Exception ignored) {
            }
        }
        statusPill = findViewById(R.id.statusPill);
        statusDot = findViewById(R.id.statusDot);
        txtModeBadge = findViewById(R.id.txtModeBadge);
        txtModeDesc = findViewById(R.id.txtModeDesc);
        txtRestartTip = findViewById(R.id.txtRestartTip);

        txtUsbVal = findViewById(R.id.txtUsbVal);
        txtWirelessVal = findViewById(R.id.txtWirelessVal);
        txtBatteryVal = findViewById(R.id.txtBatteryVal);
        icoBatStat = findViewById(R.id.icoBatStat);

        txtWifiIp = findViewById(R.id.txtWifiIp);
        txtTailscaleIp = findViewById(R.id.txtTailscaleIp);
        txtTailscaleSub = findViewById(R.id.txtTailscaleSub);
        txtDnsSub = findViewById(R.id.txtDnsSub);

        btnCopyWifi = findViewById(R.id.btnCopyWifi);
        btnCopyTailscale = findViewById(R.id.btnCopyTailscale);
        View rowWifiIp = findViewById(R.id.rowWifiIp);
        View rowTailscaleIp = findViewById(R.id.rowTailscaleIp);
        ImageButton btnShare = findViewById(R.id.btnShare);
        ImageButton btnRefresh = findViewById(R.id.btnRefresh);
        View btnDevOptions = findViewById(R.id.btnDevOptions);
        View btnWirelessDebug = findViewById(R.id.btnWirelessDebug);
        View btnOpenTailscale = findViewById(R.id.btnOpenTailscale);
        View btnNetworkSettings = findViewById(R.id.btnNetworkSettings);

        String brand = Build.MANUFACTURER != null ? Build.MANUFACTURER.trim() : "";
        String model = Build.MODEL != null ? Build.MODEL.trim() : "";
        String deviceLabel = model.toLowerCase(Locale.ROOT).startsWith(brand.toLowerCase(Locale.ROOT))
                ? model
                : (brand.isEmpty() ? model : capitalize(brand) + " " + model);
        txtSubtitle.setText(deviceLabel + "  •  Android " + Build.VERSION.RELEASE);

        btnCopyWifi.setOnClickListener(v -> copyAddress(v, btnCopyWifi, currentWifiIp, "IP Wi-Fi", true));
        rowWifiIp.setOnClickListener(v -> copyAddress(v, btnCopyWifi, currentWifiIp, "IP Wi-Fi", true));

        btnCopyTailscale.setOnClickListener(v -> copyAddress(v, btnCopyTailscale, currentTailscaleIp, "IP Tailscale", false));
        rowTailscaleIp.setOnClickListener(v -> copyAddress(v, btnCopyTailscale, currentTailscaleIp, "IP Tailscale", false));

        btnShare.setOnClickListener(v -> {
            v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
            shareAddresses();
        });
        btnDevOptions.setOnClickListener(v -> {
            v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
            openDeveloperOptions();
        });
        btnWirelessDebug.setOnClickListener(v -> {
            v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
            openWirelessDebugging();
        });
        btnOpenTailscale.setOnClickListener(v -> {
            v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
            openTailscaleApp();
        });
        btnNetworkSettings.setOnClickListener(v -> {
            v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
            openNetworkSettings();
        });
        btnRefresh.setOnClickListener(v -> {
            v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
            refreshStatus();
            Toast.makeText(this, "Status diperbarui", Toast.LENGTH_SHORT).show();
        });

        connectivityManager = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
        networkCallback = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(Network network) {
                scheduleLiveRefresh();
            }

            @Override
            public void onLost(Network network) {
                scheduleLiveRefresh();
            }

            @Override
            public void onLinkPropertiesChanged(Network network, LinkProperties linkProperties) {
                scheduleLiveRefresh();
            }
        };
    }

    @Override
    protected void onStart() {
        super.onStart();
        if (!batteryReceiverRegistered) {
            try {
                registerReceiver(batteryReceiver, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
                batteryReceiverRegistered = true;
            } catch (Exception ignored) {
            }
        }
        if (connectivityManager != null && !networkCallbackRegistered) {
            try {
                NetworkRequest req = new NetworkRequest.Builder()
                        .removeCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)
                        .build();
                connectivityManager.registerNetworkCallback(req, networkCallback);
                networkCallbackRegistered = true;
            } catch (Exception ignored) {
            }
        }
    }

    @Override
    protected void onStop() {
        super.onStop();
        mainHandler.removeCallbacks(debouncedRefresh);
        if (batteryReceiverRegistered) {
            try {
                unregisterReceiver(batteryReceiver);
            } catch (Exception ignored) {
            }
            batteryReceiverRegistered = false;
        }
        if (connectivityManager != null && networkCallbackRegistered) {
            try {
                connectivityManager.unregisterNetworkCallback(networkCallback);
            } catch (Exception ignored) {
            }
            networkCallbackRegistered = false;
        }
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        mainHandler.removeCallbacksAndMessages(null);
        bgExecutor.shutdownNow();
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshStatus();
    }

    private void scheduleLiveRefresh() {
        mainHandler.removeCallbacks(debouncedRefresh);
        mainHandler.postDelayed(debouncedRefresh, 250);
    }

    private static String capitalize(String s) {
        if (s == null || s.isEmpty()) return "";
        return Character.toUpperCase(s.charAt(0)) + s.substring(1).toLowerCase(Locale.ROOT);
    }

    private static boolean isTailscaleCgnat(String ip) {
        if (ip == null) return false;
        String[] parts = ip.split("\\.");
        if (parts.length != 4) return false;
        try {
            int o1 = Integer.parseInt(parts[0]);
            int o2 = Integer.parseInt(parts[1]);
            return o1 == 100 && o2 >= 64 && o2 <= 127;
        } catch (NumberFormatException e) {
            return false;
        }
    }

    private static boolean isPort5555ListeningBg() {
        // Uji koneksi TCP loopback 127.0.0.1:5555 langsung ke kernel (tanpa positif palsu getprop saat Opsi Pengembang dimatikan)
        try (Socket sock = new Socket()) {
            sock.connect(new InetSocketAddress("127.0.0.1", 5555), 150);
            return true;
        } catch (Exception ignored) {
            return false;
        }
    }

    private ProbeResult runNetworkAndPortProbeBg() {
        String wifiIp = "";
        String tailscaleIp = "";
        String fallbackWifi = "";

        // 1. Prioritaskan ConnectivityManager + NetworkCapabilities (membedakan VPN Tailscale vs CGNAT seluler secara akurat)
        if (connectivityManager != null) {
            try {
                Network[] networks = connectivityManager.getAllNetworks();
                if (networks != null) {
                    for (Network net : networks) {
                        NetworkCapabilities caps = connectivityManager.getNetworkCapabilities(net);
                        LinkProperties lp = connectivityManager.getLinkProperties(net);
                        if (caps == null || lp == null) continue;
                        boolean isVpn = caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN);
                        boolean isWifi = caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI);
                        boolean isEth = caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET);
                        if (!isVpn && !isWifi && !isEth) continue;

                        for (LinkAddress la : lp.getLinkAddresses()) {
                            InetAddress addr = la.getAddress();
                            if (!(addr instanceof Inet4Address)) continue;
                            if (addr.isLoopbackAddress() || addr.isLinkLocalAddress()) continue;
                            String ip = addr.getHostAddress();
                            if (ip == null || ip.isEmpty()) continue;
                            if (isVpn && isTailscaleCgnat(ip)) {
                                tailscaleIp = ip;
                            } else if (isWifi && !isVpn) {
                                if (wifiIp.isEmpty()) wifiIp = ip;
                            } else if (isEth && !isVpn) {
                                if (fallbackWifi.isEmpty()) fallbackWifi = ip;
                            }
                        }
                    }
                }
            } catch (Exception ignored) {
            }
        }

        // 2. Fallback NetworkInterface bila Wi-Fi atau VPN belum terbaca (kecualikan semua antarmuka seluler modern & SoftAP)
        if (wifiIp.isEmpty() || tailscaleIp.isEmpty()) {
            try {
                Enumeration<NetworkInterface> en = NetworkInterface.getNetworkInterfaces();
                if (en != null) {
                    List<NetworkInterface> ifaces = Collections.list(en);
                    for (NetworkInterface nif : ifaces) {
                        if (!nif.isUp() || nif.isLoopback()) continue;
                        String name = nif.getName().toLowerCase(Locale.ROOT);
                        boolean isCellular = name.startsWith("rmnet")
                                || name.startsWith("v4-rmnet")
                                || name.startsWith("ccmni")
                                || name.startsWith("v4-ccmni")
                                || name.startsWith("pdp")
                                || name.startsWith("clat")
                                || name.startsWith("seth_lte")
                                || name.startsWith("wwan");
                        if (isCellular || name.startsWith("swlan")) continue;
                        boolean isTunnel = name.contains("tun") || name.contains("tailscale") || name.contains("wg");
                        for (InetAddress addr : Collections.list(nif.getInetAddresses())) {
                            if (!(addr instanceof Inet4Address)) continue;
                            if (addr.isLoopbackAddress() || addr.isLinkLocalAddress()) continue;
                            String ip = addr.getHostAddress();
                            if (ip == null || ip.isEmpty()) continue;
                            if (isTunnel && isTailscaleCgnat(ip) && tailscaleIp.isEmpty()) {
                                tailscaleIp = ip;
                            } else if (name.equals("wlan0") && !isTailscaleCgnat(ip) && wifiIp.isEmpty()) {
                                wifiIp = ip;
                            } else if ((name.startsWith("wlan") || name.startsWith("eth")) && !isTailscaleCgnat(ip) && fallbackWifi.isEmpty()) {
                                fallbackWifi = ip;
                            }
                        }
                    }
                }
            } catch (Exception ignored) {
            }
        }

        if (wifiIp.isEmpty()) wifiIp = fallbackWifi;
        boolean port5555 = isPort5555ListeningBg();
        return new ProbeResult(wifiIp, tailscaleIp, port5555);
    }

    private String formatAddressForDisplay(String ip, boolean isWifi) {
        if (ip == null || ip.isEmpty()) return "";
        // Wireless Debugging bawaan Android 11+ hanya mengikat antarmuka Wi-Fi (port acak), sedangkan Tailscale selalu butuh port TCP 5555
        if (isWifi && wifiAdbOn && !tcp5555Active) {
            return ip;
        }
        return ip + ":5555";
    }

    private void refreshStatus() {
        devEnabled = Settings.Global.getInt(getContentResolver(), Settings.Global.DEVELOPMENT_SETTINGS_ENABLED, 0) == 1;
        final boolean adbOn = devEnabled && (Settings.Global.getInt(getContentResolver(), Settings.Global.ADB_ENABLED, 0) == 1);
        wifiAdbOn = devEnabled && (Settings.Global.getInt(getContentResolver(), "adb_wifi_enabled", 0) == 1);

        if (devEnabled) {
            statusPill.setBackgroundResource(R.drawable.bg_pill_ready);
            statusDot.setBackgroundResource(R.drawable.dot_green);
            txtModeBadge.setText("Siap Mirror ke PC");
            txtModeBadge.setTextColor(Color.parseColor("#4ADE80"));
            txtModeDesc.setText("Opsi Pengembang aktif. Laptop dapat terhubung lewat USB, Wi-Fi lokal, atau Tailscale.");
        } else {
            statusPill.setBackgroundResource(R.drawable.bg_pill_warn);
            statusDot.setBackgroundResource(R.drawable.dot_amber);
            txtModeBadge.setText("Mode Aman M-Banking");
            txtModeBadge.setTextColor(Color.parseColor("#FBBF24"));
            txtModeDesc.setText("Opsi Pengembang nonaktif. Nyalakan kembali saat ingin terhubung ke AirDeck di laptop.");
        }

        txtUsbVal.setText(adbOn ? "Aktif" : "Mati");
        txtUsbVal.setTextColor(Color.parseColor(adbOn ? "#4ADE80" : "#8692AB"));

        updatePrivateDnsStatus();

        Intent bat = registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
        updateBatteryTile(bat);

        // Jalankan probe jaringan & port 5555 di thread latar agar UI thread 0 ms macet
        final int seq = refreshSeq.incrementAndGet();
        try {
            bgExecutor.execute(() -> {
                ProbeResult res = runNetworkAndPortProbeBg();
                mainHandler.post(() -> {
                    if (isFinishing() || isDestroyed() || seq != refreshSeq.get()) return;
                    applyProbeResult(res, adbOn);
                });
            });
        } catch (Exception ignored) {
        }
    }

    private void applyProbeResult(ProbeResult res, boolean adbOn) {
        currentWifiIp = res.wifiIp;
        currentTailscaleIp = res.tailscaleIp;
        tcp5555Active = devEnabled && adbOn && res.tcp5555;

        if (wifiAdbOn) {
            txtWirelessVal.setText(tcp5555Active ? "Aktif (5555)" : "Aktif");
            txtWirelessVal.setTextColor(Color.parseColor("#4ADE80"));
        } else if (tcp5555Active) {
            txtWirelessVal.setText("Port 5555");
            txtWirelessVal.setTextColor(Color.parseColor("#4ADE80"));
        } else {
            txtWirelessVal.setText("Mati");
            txtWirelessVal.setTextColor(Color.parseColor("#8692AB"));
        }

        boolean hasWifi = !currentWifiIp.isEmpty();
        boolean hasTs = !currentTailscaleIp.isEmpty();
        boolean tsInstalled = getPackageManager().getLaunchIntentForPackage("com.tailscale.ipn") != null;

        boolean needWirelessHint = devEnabled && adbOn && ((!wifiAdbOn && !tcp5555Active) || (hasTs && !tcp5555Active));
        if (needWirelessHint) {
            if (hasTs && wifiAdbOn && !tcp5555Active) {
                txtRestartTip.setText("Koneksi Tailscale membutuhkan port 5555: colok USB ke laptop sebentar agar AirDeck PC mengaktifkan port 5555.");
            } else {
                txtRestartTip.setText("Baru restart? Colok kabel USB ke laptop sebentar (atau aktifkan Debug Nirkabel) agar koneksi Wi-Fi aktif kembali.");
            }
            txtRestartTip.setVisibility(View.VISIBLE);
        } else {
            txtRestartTip.setVisibility(View.GONE);
        }

        txtWifiIp.setText(hasWifi ? formatAddressForDisplay(currentWifiIp, true) : "Tidak terhubung Wi-Fi");
        txtWifiIp.setTextColor(Color.parseColor(hasWifi ? "#F1F4F9" : "#8692AB"));
        btnCopyWifi.setEnabled(hasWifi);
        btnCopyWifi.setAlpha(hasWifi ? 1.0f : 0.4f);

        txtTailscaleIp.setText(hasTs ? formatAddressForDisplay(currentTailscaleIp, false) : (tsInstalled ? "VPN belum aktif" : "Belum terpasang"));
        txtTailscaleIp.setTextColor(Color.parseColor(hasTs ? "#60A5FA" : "#8692AB"));
        btnCopyTailscale.setEnabled(hasTs);
        btnCopyTailscale.setAlpha(hasTs ? 1.0f : 0.4f);

        if (hasTs) {
            String vpnPrefix = tsInstalled ? "Tailscale aktif  •  " : "VPN aktif  •  ";
            txtTailscaleSub.setText(vpnPrefix + currentTailscaleIp + (tcp5555Active ? " (port 5555 siap)" : " (port 5555 belum aktif)"));
            txtTailscaleSub.setTextColor(Color.parseColor(tcp5555Active ? "#4ADE80" : "#FBBF24"));
        } else if (tsInstalled) {
            txtTailscaleSub.setText("Ketuk untuk membuka dan mengaktifkan VPN");
            txtTailscaleSub.setTextColor(Color.parseColor("#8692AB"));
        } else {
            txtTailscaleSub.setText("Tailscale belum terpasang di HP ini");
            txtTailscaleSub.setTextColor(Color.parseColor("#8692AB"));
        }
    }

    private void updatePrivateDnsStatus() {
        try {
            String mode = Settings.Global.getString(getContentResolver(), "private_dns_mode");
            String host = Settings.Global.getString(getContentResolver(), "private_dns_specifier");
            if ("hostname".equalsIgnoreCase(mode)) {
                String label = (host != null && !host.trim().isEmpty()) ? host.trim() : "Manual";
                txtDnsSub.setText("DNS Manual (" + label + ")\nUbah ke Otomatis agar Tailscale lancar");
                txtDnsSub.setTextColor(Color.parseColor("#FBBF24"));
            } else if ("off".equalsIgnoreCase(mode)) {
                txtDnsSub.setText("DNS Pribadi: Nonaktif (aman untuk Tailscale)");
                txtDnsSub.setTextColor(Color.parseColor("#9CA6BA"));
            } else {
                txtDnsSub.setText("DNS Pribadi: Otomatis (aman untuk Tailscale)");
                txtDnsSub.setTextColor(Color.parseColor("#4ADE80"));
            }
        } catch (Exception ignored) {
            txtDnsSub.setText("Setel DNS Pribadi Otomatis untuk Tailscale");
            txtDnsSub.setTextColor(Color.parseColor("#8692AB"));
        }
    }

    private void updateBatteryTile(Intent bat) {
        if (bat == null) {
            txtBatteryVal.setText("—");
            return;
        }
        int level = bat.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
        int scale = bat.getIntExtra(BatteryManager.EXTRA_SCALE, 100);
        int status = bat.getIntExtra(BatteryManager.EXTRA_STATUS, -1);
        boolean charging = (status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL);
        int pct = (level >= 0 && scale > 0) ? (level * 100 / scale) : -1;
        if (pct < 0) {
            txtBatteryVal.setText("—");
            return;
        }
        txtBatteryVal.setText(pct + "%");
        if (charging) {
            icoBatStat.setImageResource(R.drawable.ic_bolt);
            txtBatteryVal.setTextColor(Color.parseColor("#4ADE80"));
        } else if (pct <= 20) {
            icoBatStat.setImageResource(R.drawable.ic_battery);
            txtBatteryVal.setTextColor(Color.parseColor("#F87171"));
        } else {
            icoBatStat.setImageResource(R.drawable.ic_battery);
            txtBatteryVal.setTextColor(Color.parseColor("#F1F4F9"));
        }
    }

    private void copyAddress(View view, Button btn, String ip, String label, boolean isWifi) {
        view.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
        if (ip == null || ip.isEmpty()) {
            Toast.makeText(this, label + " belum tersedia", Toast.LENGTH_SHORT).show();
            return;
        }
        String text = formatAddressForDisplay(ip, isWifi);
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm != null) {
            cm.setPrimaryClip(ClipData.newPlainText(label, text));
            btn.setText("Tersalin");
            btn.setTextColor(Color.parseColor("#4ADE80"));
            Runnable prev = isWifi ? wifiCopyResetRunnable : tsCopyResetRunnable;
            if (prev != null) mainHandler.removeCallbacks(prev);
            Runnable resetTask = () -> {
                if (isFinishing() || isDestroyed()) return;
                btn.setText("Salin");
                btn.setTextColor(Color.parseColor("#F1F4F9"));
            };
            if (isWifi) {
                wifiCopyResetRunnable = resetTask;
            } else {
                tsCopyResetRunnable = resetTask;
            }
            mainHandler.postDelayed(resetTask, 1600);
            // Android 13+ sudah menampilkan pratinjau clipboard sistem
            if (Build.VERSION.SDK_INT <= 32) {
                Toast.makeText(this, "Disalin: " + text, Toast.LENGTH_SHORT).show();
            }
        }
    }

    private void shareAddresses() {
        StringBuilder sb = new StringBuilder();
        sb.append("AirDeck (").append(Build.MODEL).append(")\n");
        if (!currentWifiIp.isEmpty()) {
            sb.append("Wi-Fi: ").append(formatAddressForDisplay(currentWifiIp, true)).append("\n");
        }
        if (!currentTailscaleIp.isEmpty()) {
            sb.append("Tailscale: ").append(formatAddressForDisplay(currentTailscaleIp, false)).append("\n");
        }
        if (currentWifiIp.isEmpty() && currentTailscaleIp.isEmpty()) {
            Toast.makeText(this, "Belum ada alamat IP aktif untuk dibagikan", Toast.LENGTH_SHORT).show();
            return;
        }
        try {
            Intent send = new Intent(Intent.ACTION_SEND);
            send.setType("text/plain");
            send.putExtra(Intent.EXTRA_SUBJECT, "Alamat AirDeck");
            send.putExtra(Intent.EXTRA_TEXT, sb.toString().trim());
            startActivity(Intent.createChooser(send, "Bagikan alamat AirDeck"));
        } catch (Exception e) {
            Toast.makeText(this, "Tidak ada aplikasi untuk berbagi teks", Toast.LENGTH_SHORT).show();
        }
    }

    private void openDeveloperOptions() {
        try {
            startActivity(new Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS));
        } catch (Exception e) {
            try {
                startActivity(new Intent(Settings.ACTION_DEVICE_INFO_SETTINGS));
                Toast.makeText(this, "Ketuk Nomor Versi 7x untuk mengaktifkan Opsi Pengembang", Toast.LENGTH_LONG).show();
            } catch (Exception e2) {
                try {
                    startActivity(new Intent(Settings.ACTION_SETTINGS));
                } catch (Exception ignored) {
                }
            }
        }
    }

    private void openWirelessDebugging() {
        if (!devEnabled) {
            Toast.makeText(this, "Aktifkan Opsi Pengembang terlebih dahulu", Toast.LENGTH_SHORT).show();
            openDeveloperOptions();
            return;
        }
        if (Build.VERSION.SDK_INT < 30) {
            Toast.makeText(this, "Debug Nirkabel kode 6 digit butuh Android 11+; gunakan kabel USB (port 5555) di Android ini.", Toast.LENGTH_LONG).show();
            openDeveloperOptions();
            return;
        }
        // Langsung startActivity tanpa resolveActivity() agar tidak terhalang package visibility <queries> di Android 11+
        try {
            startActivity(new Intent("android.settings.WIFI_DEBUGGING_SETTINGS"));
            return;
        } catch (ActivityNotFoundException | SecurityException ignored) {
        }
        try {
            Intent dev = new Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS);
            Bundle args = new Bundle();
            args.putString(":settings:fragment_args_key", "toggle_adb_wireless");
            dev.putExtra(":settings:fragment_args_key", "toggle_adb_wireless");
            dev.putExtra(":settings:show_fragment_args", args);
            startActivity(dev);
        } catch (Exception e) {
            openDeveloperOptions();
        }
    }

    private void openTailscaleApp() {
        try {
            Intent launch = getPackageManager().getLaunchIntentForPackage("com.tailscale.ipn");
            if (launch != null) {
                startActivity(launch);
            } else {
                Toast.makeText(this, "Aplikasi Tailscale belum terpasang di HP", Toast.LENGTH_SHORT).show();
            }
        } catch (Exception e) {
            Toast.makeText(this, "Gagal membuka Tailscale", Toast.LENGTH_SHORT).show();
        }
    }

    private void openNetworkSettings() {
        try {
            startActivity(new Intent(Settings.ACTION_WIRELESS_SETTINGS));
        } catch (Exception e) {
            try {
                startActivity(new Intent(Settings.ACTION_SETTINGS));
            } catch (Exception ignored) {
            }
        }
    }
}
