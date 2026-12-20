package com.kloninghp.companion;

import android.app.PendingIntent;
import android.content.Intent;
import android.os.Build;
import android.provider.Settings;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

/**
 * Quick Settings Tile pasif (0 beban baterai/RAM di latar belakang).
 * Menampilkan status Opsi Pengembang langsung di panel atas Android dan membuka AirDeck dalam 1 ketukan.
 */
public class AirDeckTileService extends TileService {

    @Override
    public void onTileAdded() {
        super.onTileAdded();
        updateTileState();
    }

    @Override
    public void onStartListening() {
        super.onStartListening();
        updateTileState();
    }

    @Override
    public void onClick() {
        super.onClick();
        Runnable launch = () -> {
            try {
                Intent intent = new Intent(this, MainActivity.class);
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
                if (Build.VERSION.SDK_INT >= 34) {
                    PendingIntent pi = PendingIntent.getActivity(
                            this,
                            0,
                            intent,
                            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
                    );
                    startActivityAndCollapse(pi);
                } else {
                    launchLegacy(intent);
                }
            } catch (Exception ignored) {
            }
        };
        if (isLocked()) {
            unlockAndRun(launch);
        } else {
            launch.run();
        }
    }

    @SuppressWarnings("deprecation")
    private void launchLegacy(Intent intent) {
        startActivityAndCollapse(intent);
    }

    private void updateTileState() {
        Tile tile = getQsTile();
        if (tile == null) return;
        boolean devOn = Settings.Global.getInt(
                getContentResolver(),
                Settings.Global.DEVELOPMENT_SETTINGS_ENABLED,
                0
        ) == 1;
        tile.setLabel("AirDeck");
        if (Build.VERSION.SDK_INT >= 29) {
            tile.setSubtitle(devOn ? "Siap PC" : "M-Banking");
        }
        tile.setState(devOn ? Tile.STATE_ACTIVE : Tile.STATE_INACTIVE);
        tile.updateTile();
    }
}
