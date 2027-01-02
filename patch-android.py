# Runs after "npx cap add android": sets version + signing, adds the native helpers
# (save-backup-to-file, in-app updater) and the install permission.
import json, os, re, sys

run = os.environ.get('GITHUB_RUN_NUMBER', '1')

# ---------- build.gradle: version + release signing ----------
path = 'android/app/build.gradle'
if not os.path.exists(path):
    sys.exit('Could not find ' + path + ' (the Capacitor template may have changed)')
s = open(path).read()
s, n1 = re.subn(r'versionCode\s*=?\s*\d+', 'versionCode ' + run, s, count=1)
s, n2 = re.subn(r'versionName\s*=?\s*"[^"]*"', 'versionName "1.0.' + run + '"', s, count=1)
block = """lint {
        checkReleaseBuilds false
        abortOnError false
    }
    signingConfigs {
        release {
            storeFile file(System.getenv('KEYSTORE_PATH'))
            storePassword System.getenv('KS_PASS')
            keyAlias System.getenv('KEY_ALIAS')
            keyPassword System.getenv('KS_PASS')
            storeType 'pkcs12'
        }
    }
    buildTypes {
        release {
            signingConfig signingConfigs.release"""
s, n3 = re.subn(r'buildTypes\s*\{\s*release\s*\{', lambda m: block, s, count=1)
if not (n1 and n2 and n3):
    print(s)
    sys.exit('Could not patch build.gradle (versionCode=%d versionName=%d signing=%d)' % (n1, n2, n3))
if 'play-services-auth' not in s:
    s, nd = re.subn(r'dependencies\s*\{', "dependencies {\n    implementation 'com.google.android.gms:play-services-auth:21.2.0'", s, count=1)
    print('Added play-services-auth' if nd else 'WARNING: could not add play-services-auth to build.gradle')
open(path, 'w').write(s)
print('Patched build.gradle, versionCode', run)

# ---------- AndroidManifest.xml: vibrate permission (no install permission: Play builds do not self-update) ----------
mpath = 'android/app/src/main/AndroidManifest.xml'
if os.path.exists(mpath):
    m = open(mpath).read()
    m = open(mpath).read()
    if 'android.permission.VIBRATE' not in m:
        m = m.replace('</manifest>', '    <uses-permission android:name="android.permission.VIBRATE" />\n</manifest>')
        open(mpath, 'w').write(m)
        print('Added VIBRATE')
else:
    sys.exit('Could not find ' + mpath)

# ---------- file provider paths (needed to hand the downloaded APK to Android) ----------
xdir = 'android/app/src/main/res/xml'
os.makedirs(xdir, exist_ok=True)
open(xdir + '/file_paths.xml', 'w').write('''<?xml version="1.0" encoding="utf-8"?>
<paths xmlns:android="http://schemas.android.com/apk/res/android">
    <external-path name="my_images" path="." />
    <cache-path name="my_cache_images" path="." />
    <files-path name="my_files" path="." />
</paths>
''')

# ---------- native plugins ----------
app_id = json.load(open('capacitor.config.json'))['appId']
jdir = 'android/app/src/main/java/' + app_id.replace('.', '/')
os.makedirs(jdir, exist_ok=True)

BACKUP = '''package __PKG__;

import android.app.Activity;
import android.content.Intent;
import android.content.ContentResolver;
import android.content.ContentUris;
import android.content.ContentValues;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import androidx.activity.result.ActivityResult;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.ActivityCallback;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.FileInputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

@CapacitorPlugin(name = "BackupFile")
public class BackupFilePlugin extends Plugin {
    private static final String PREFS = "backup_file";
    private static final String KEY = "uri";

    private SharedPreferences prefs() {
        return getContext().getSharedPreferences(PREFS, 0);
    }

    private boolean write(Uri uri, String data) {
        return write(uri, data, null);
    }

    // writes either a text string or (srcPath) the bytes of an existing file, streamed in small pieces
    private boolean write(Uri uri, String data, String srcPath) {
        try (OutputStream os = getContext().getContentResolver().openOutputStream(uri, "wt")) {
            if (os == null) return false;
            if (srcPath != null) {
                String p = srcPath.startsWith("file:") ? Uri.parse(srcPath).getPath() : srcPath;
                try (InputStream in = new FileInputStream(p)) {
                    byte[] buf = new byte[65536];
                    int n;
                    while ((n = in.read(buf)) > 0) os.write(buf, 0, n);
                }
            } else {
                os.write(data.getBytes(StandardCharsets.UTF_8));
            }
            os.flush();
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    @PluginMethod
    public void save(PluginCall call) {
        String data = call.getString("data");
        if (data == null) {
            call.reject("No data");
            return;
        }
        String saved = prefs().getString(KEY, null);
        if (saved != null && write(Uri.parse(saved), data)) {
            JSObject ret = new JSObject();
            ret.put("saved", true);
            ret.put("created", false);
            call.resolve(ret);
            return;
        }
        prefs().edit().remove(KEY).apply();
        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("application/json");
        intent.putExtra(Intent.EXTRA_TITLE, call.getString("fileName", "watch-drawer-backup.json"));
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        startActivityForResult(call, intent, "pickResult");
    }

    // Saves (and later overwrites) one file in Documents/WatchDrawer without opening any picker
    @PluginMethod
    public void saveToDocuments(PluginCall call) {
        String data = call.getString("data");
        String name = call.getString("fileName", "watch-drawer-backup.json");
        String src = call.getString("srcPath");
        if (data == null && src == null) {
            call.reject("No data");
            return;
        }
        if (Build.VERSION.SDK_INT < 29) {
            call.reject("Not supported on this Android version");
            return;
        }
        try {
            ContentResolver resolver = getContext().getContentResolver();
            Uri collection = MediaStore.Files.getContentUri("external");
            String rel = Environment.DIRECTORY_DOCUMENTS + "/WatchDrawer";
            Uri target = null;
            Cursor c = resolver.query(collection, new String[] { MediaStore.MediaColumns._ID },
                MediaStore.MediaColumns.DISPLAY_NAME + "=? AND " + MediaStore.MediaColumns.RELATIVE_PATH + "=?",
                new String[] { name, rel + "/" }, null);
            if (c != null) {
                try {
                    if (c.moveToFirst()) target = ContentUris.withAppendedId(collection, c.getLong(0));
                } finally {
                    c.close();
                }
            }
            boolean created = false;
            boolean written = false;
            if (target != null) written = write(target, data, src);
            if (!written) {
                ContentValues values = new ContentValues();
                values.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
                values.put(MediaStore.MediaColumns.MIME_TYPE, name.endsWith(".zip") ? "application/zip" : "application/json");
                values.put(MediaStore.MediaColumns.RELATIVE_PATH, rel);
                target = resolver.insert(collection, values);
                created = true;
                written = target != null && write(target, data, src);
            }
            if (!written) {
                call.reject("Could not write the backup file");
                return;
            }
            JSObject ret = new JSObject();
            ret.put("saved", true);
            ret.put("created", created);
            ret.put("path", rel + "/" + name);
            call.resolve(ret);
        } catch (Exception e) {
            call.reject("Could not save the backup: " + e.getMessage());
        }
    }

    @ActivityCallback
    private void pickResult(PluginCall call, ActivityResult result) {
        if (call == null) return;
        JSObject ret = new JSObject();
        if (result.getResultCode() != Activity.RESULT_OK || result.getData() == null || result.getData().getData() == null) {
            ret.put("saved", false);
            call.resolve(ret);
            return;
        }
        Uri uri = result.getData().getData();
        try {
            getContext().getContentResolver().takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
        } catch (Exception e) {
            // still usable for this session
        }
        String data = call.getString("data");
        if (data != null && write(uri, data)) {
            prefs().edit().putString(KEY, uri.toString()).apply();
            ret.put("saved", true);
            ret.put("created", true);
            call.resolve(ret);
        } else {
            call.reject("Could not write the backup file");
        }
    }

    @PluginMethod
    public void reset(PluginCall call) {
        prefs().edit().remove(KEY).apply();
        call.resolve();
    }
}
'''

UPDATE = '''package __PKG__;

import android.content.Intent;
import android.content.pm.PackageInfo;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import androidx.core.content.FileProvider;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;

@CapacitorPlugin(name = "AppUpdate")
public class AppUpdatePlugin extends Plugin {

    @PluginMethod
    public void getVersion(PluginCall call) {
        try {
            PackageInfo pi = getContext().getPackageManager().getPackageInfo(getContext().getPackageName(), 0);
            long code = Build.VERSION.SDK_INT >= 28 ? pi.getLongVersionCode() : pi.versionCode;
            JSObject ret = new JSObject();
            ret.put("versionCode", code);
            ret.put("versionName", pi.versionName);
            call.resolve(ret);
        } catch (Exception e) {
            call.reject("Could not read the app version");
        }
    }
}
'''

HAPTIC = '''package __PKG__;

import android.content.Context;
import android.os.Build;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.view.HapticFeedbackConstants;
import android.view.View;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

@CapacitorPlugin(name = "Haptic")
public class HapticPlugin extends Plugin {

    @SuppressWarnings("deprecation")
    private void fallbackVibrate(int level) {
        try {
            Vibrator v = (Vibrator) getContext().getSystemService(Context.VIBRATOR_SERVICE);
            if (v != null && v.hasVibrator()) {
                if (Build.VERSION.SDK_INT >= 29) {
                    int fx = level >= 3 ? VibrationEffect.EFFECT_HEAVY_CLICK : (level == 2 ? VibrationEffect.EFFECT_CLICK : VibrationEffect.EFFECT_TICK);
                    v.vibrate(VibrationEffect.createPredefined(fx));
                } else if (Build.VERSION.SDK_INT >= 26) {
                    v.vibrate(VibrationEffect.createOneShot(level >= 3 ? 40 : (level == 2 ? 28 : 18), level >= 3 ? 255 : (level == 2 ? 200 : 120)));
                } else {
                    v.vibrate(level >= 3 ? 40 : (level == 2 ? 28 : 18));
                }
            }
        } catch (Exception e) {
            // ignore: haptics are optional
        }
    }

    @PluginMethod
    public void tick(final PluginCall call) {
        final int level = call.getInt("level", 2);
        try {
            final View view = getBridge().getWebView();
            getActivity().runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    boolean ok = false;
                    try {
                        // the same "tick" Android uses for scrolling pickers; works while a finger is on the screen
                        int kind = level >= 3 ? HapticFeedbackConstants.LONG_PRESS : (level == 2 ? HapticFeedbackConstants.VIRTUAL_KEY : HapticFeedbackConstants.CLOCK_TICK);
                        ok = view.performHapticFeedback(kind, HapticFeedbackConstants.FLAG_IGNORE_VIEW_SETTING);
                    } catch (Exception e) {
                        ok = false;
                    }
                    if (!ok) fallbackVibrate(level);
                }
            });
        } catch (Exception e) {
            fallbackVibrate(level);
        }
        call.resolve();
    }
}
'''

VAULT = '''package __PKG__;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import android.util.Base64;
import com.getcapacitor.JSArray;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.File;
import java.io.FileOutputStream;
import java.util.HashSet;
import java.util.Iterator;
import java.util.Random;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONObject;

@CapacitorPlugin(name = "VaultDb")
public class VaultDbPlugin extends Plugin {

    private static class Helper extends SQLiteOpenHelper {
        Helper(Context c) {
            super(c, "watchdrawer.db", null, 1);
        }

        @Override
        public void onCreate(SQLiteDatabase db) {
            db.execSQL("CREATE TABLE watch (id INTEGER PRIMARY KEY, pos INTEGER NOT NULL, data TEXT NOT NULL)");
            db.execSQL("CREATE TABLE photo (watch_id INTEGER NOT NULL, idx INTEGER NOT NULL, file TEXT NOT NULL, PRIMARY KEY (watch_id, idx))");
            db.execSQL("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)");
        }

        @Override
        public void onUpgrade(SQLiteDatabase db, int oldV, int newV) {
        }
    }

    private Helper helper;

    private synchronized Helper helper() {
        if (helper == null) helper = new Helper(getContext());
        return helper;
    }

    private File photosDir() {
        File d = new File(getContext().getFilesDir(), "photos");
        if (!d.exists()) d.mkdirs();
        return d;
    }

    private static boolean isLocalRef(String f) {
        return !(f.startsWith("http://") || f.startsWith("https://") || f.startsWith("data:"));
    }

    private String metaGet(SQLiteDatabase db, String k) {
        Cursor c = db.rawQuery("SELECT v FROM meta WHERE k = ?", new String[] { k });
        try {
            return c.moveToFirst() ? c.getString(0) : null;
        } finally {
            c.close();
        }
    }

    @PluginMethod
    public void init(PluginCall call) {
        try {
            SQLiteDatabase db = helper().getWritableDatabase();
            JSObject r = new JSObject();
            r.put("dir", photosDir().getAbsolutePath());
            Cursor c = db.rawQuery("SELECT COUNT(*) FROM watch", null);
            int n = 0;
            if (c.moveToFirst()) n = c.getInt(0);
            c.close();
            r.put("count", n);
            r.put("migrated", "1".equals(metaGet(db, "migrated")));
            call.resolve(r);
        } catch (Exception e) {
            call.reject("init failed: " + e.getMessage());
        }
    }

    @PluginMethod
    public void loadAll(PluginCall call) {
        try {
            SQLiteDatabase db = helper().getReadableDatabase();
            File dir = photosDir();
            int missing = 0;
            JSONObject photoMap = new JSONObject();
            Cursor pc = db.rawQuery("SELECT watch_id, file FROM photo ORDER BY watch_id, idx", null);
            while (pc.moveToNext()) {
                String key = String.valueOf(pc.getLong(0));
                String file = pc.getString(1);
                JSONArray arr = photoMap.optJSONArray(key);
                if (arr == null) {
                    arr = new JSONArray();
                    photoMap.put(key, arr);
                }
                arr.put(file);
                if (isLocalRef(file)) {
                    File f = new File(dir, file);
                    if (!f.exists() || f.length() == 0) missing++;
                }
            }
            pc.close();
            JSArray list = new JSArray();
            Cursor wc = db.rawQuery("SELECT id, pos, data FROM watch ORDER BY pos", null);
            while (wc.moveToNext()) {
                JSObject o = new JSObject();
                long id = wc.getLong(0);
                o.put("id", id);
                o.put("pos", wc.getInt(1));
                o.put("data", wc.getString(2));
                JSONArray ph = photoMap.optJSONArray(String.valueOf(id));
                o.put("photos", ph == null ? new JSONArray() : ph);
                list.put(o);
            }
            wc.close();
            JSObject meta = new JSObject();
            Cursor mc = db.rawQuery("SELECT k, v FROM meta", null);
            while (mc.moveToNext()) meta.put(mc.getString(0), mc.getString(1));
            mc.close();
            JSObject r = new JSObject();
            r.put("watches", list);
            r.put("meta", meta);
            r.put("missing", missing);
            r.put("dir", dir.getAbsolutePath());
            call.resolve(r);
        } catch (Exception e) {
            call.reject("load failed: " + e.getMessage());
        }
    }

    @PluginMethod
    public void writePhoto(PluginCall call) {
        try {
            String data = call.getString("data");
            String ext = call.getString("ext", "jpg");
            if (!ext.matches("[a-z0-9]{2,4}")) ext = "jpg";
            byte[] bytes = Base64.decode(data, Base64.DEFAULT);
            String name = "p_" + System.currentTimeMillis() + "_" + Long.toHexString(new Random().nextLong() & 0xffffffffL) + "." + ext;
            FileOutputStream out = new FileOutputStream(new File(photosDir(), name));
            try {
                out.write(bytes);
                out.flush();
            } finally {
                out.close();
            }
            JSObject r = new JSObject();
            r.put("file", name);
            call.resolve(r);
        } catch (Exception e) {
            call.reject("photo write failed: " + e.getMessage());
        }
    }

    @PluginMethod
    public void saveBatch(PluginCall call) {
        SQLiteDatabase db = null;
        try {
            db = helper().getWritableDatabase();
            db.beginTransaction();
            try {
                JSArray ups = call.getArray("upserts");
                if (ups != null) {
                    for (int i = 0; i < ups.length(); i++) {
                        JSONObject o = ups.getJSONObject(i);
                        long id = o.getLong("id");
                        ContentValues cv = new ContentValues();
                        cv.put("id", id);
                        cv.put("pos", o.getInt("pos"));
                        cv.put("data", o.getString("data"));
                        db.replace("watch", null, cv);
                        db.delete("photo", "watch_id = ?", new String[] { String.valueOf(id) });
                        JSONArray ph = o.optJSONArray("photos");
                        if (ph != null) {
                            for (int j = 0; j < ph.length(); j++) {
                                ContentValues pv = new ContentValues();
                                pv.put("watch_id", id);
                                pv.put("idx", j);
                                pv.put("file", ph.getString(j));
                                db.insertOrThrow("photo", null, pv);
                            }
                        }
                    }
                }
                JSArray dels = call.getArray("deleteIds");
                if (dels != null) {
                    for (int i = 0; i < dels.length(); i++) {
                        String id = String.valueOf(dels.getLong(i));
                        db.delete("watch", "id = ?", new String[] { id });
                        db.delete("photo", "watch_id = ?", new String[] { id });
                    }
                }
                JSObject meta = call.getObject("meta");
                if (meta != null) {
                    Iterator<String> keys = meta.keys();
                    while (keys.hasNext()) {
                        String k = keys.next();
                        ContentValues mv = new ContentValues();
                        mv.put("k", k);
                        mv.put("v", meta.getString(k));
                        db.replace("meta", null, mv);
                    }
                }
                db.setTransactionSuccessful();
            } finally {
                db.endTransaction();
            }
            collectGarbage(db);
            call.resolve();
        } catch (Exception e) {
            call.reject("save failed: " + e.getMessage());
        }
    }

    // remove photo files that no watch uses any more (only files older than 2 minutes, so a photo that was just written is never lost)
    private void collectGarbage(SQLiteDatabase db) {
        try {
            Set<String> used = new HashSet<String>();
            Cursor c = db.rawQuery("SELECT file FROM photo", null);
            while (c.moveToNext()) used.add(c.getString(0));
            c.close();
            File[] files = photosDir().listFiles();
            if (files == null) return;
            long cutoff = System.currentTimeMillis() - 120000L;
            for (File f : files) {
                if (f.getName().startsWith("p_") && !used.contains(f.getName()) && f.lastModified() < cutoff) f.delete();
            }
        } catch (Exception e) {
            // cleaning up is optional
        }
    }

    @PluginMethod
    public void wipe(PluginCall call) {
        try {
            SQLiteDatabase db = helper().getWritableDatabase();
            db.delete("watch", null, null);
            db.delete("photo", null, null);
            db.delete("meta", null, null);
            File[] files = photosDir().listFiles();
            if (files != null) {
                for (File f : files) {
                    if (f.getName().startsWith("p_")) f.delete();
                }
            }
            call.resolve();
        } catch (Exception e) {
            call.reject("wipe failed: " + e.getMessage());
        }
    }
}
'''

DRIVE_CLIENT_ID = '434762016409-iv45j7caka1qrj7h26116lg0pq995bom.apps.googleusercontent.com'
DRIVE_CLIENT_SECRET = os.environ.get('DRIVE_CLIENT_SECRET', '')
if not DRIVE_CLIENT_SECRET:
    print('WARNING: DRIVE_CLIENT_SECRET is not set, Google Drive sign-in will not work in this build')

DRIVE = r'''package __PKG__;

import android.app.Activity;
import android.app.PendingIntent;
import androidx.activity.ComponentActivity;
import androidx.activity.result.ActivityResult;
import androidx.activity.result.ActivityResultCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.IntentSenderRequest;
import androidx.activity.result.contract.ActivityResultContracts;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.google.android.gms.auth.api.identity.AuthorizationRequest;
import com.google.android.gms.auth.api.identity.AuthorizationResult;
import com.google.android.gms.auth.api.identity.Identity;
import com.google.android.gms.auth.api.signin.GoogleSignInAccount;
import com.google.android.gms.common.api.ApiException;
import com.google.android.gms.common.Scopes;
import com.google.android.gms.common.api.Scope;
import com.google.android.gms.tasks.OnFailureListener;
import com.google.android.gms.tasks.OnSuccessListener;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.Arrays;
import org.json.JSONArray;
import org.json.JSONObject;

@CapacitorPlugin(name = "DriveBackup")
public class DriveBackupPlugin extends Plugin {
    private static final String SCOPE = "https://www.googleapis.com/auth/drive.appdata";
    private static final String CLIENT_ID = "__DRIVE_CLIENT_ID__";
    private static final String CLIENT_SECRET = "__DRIVE_CLIENT_SECRET__";
    private static final String PREFS = "wd_drive_auth";
    private String cachedToken = null;
    private long cachedExpiry = 0;
    private volatile boolean busy = false;

    private android.content.SharedPreferences prefs() {
        return getContext().getSharedPreferences(PREFS, android.content.Context.MODE_PRIVATE);
    }

    private static String enc(String s) {
        try {
            return URLEncoder.encode(s, "UTF-8");
        } catch (Exception e) {
            return s;
        }
    }

    private String postForm(String url, String body) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(20000);
        c.setReadTimeout(30000);
        c.setRequestMethod("POST");
        c.setDoOutput(true);
        c.setRequestProperty("Content-Type", "application/x-www-form-urlencoded");
        OutputStream os = c.getOutputStream();
        os.write(body.getBytes("UTF-8"));
        os.close();
        int code = c.getResponseCode();
        InputStream s = code >= 400 ? c.getErrorStream() : c.getInputStream();
        String text = s == null ? "" : readAll(s);
        if (code >= 400) throw new IOException("HTTP " + code + " " + text);
        return text;
    }

    private JSONObject getJson(String url, String token) {
        try {
            HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
            c.setConnectTimeout(15000);
            c.setReadTimeout(15000);
            c.setRequestProperty("Authorization", "Bearer " + token);
            if (c.getResponseCode() != 200) return null;
            return new JSONObject(readAll(c.getInputStream()));
        } catch (Throwable t) {
            return null;
        }
    }

    private String refreshAccess(String rt) throws Exception {
        String body = "client_id=" + enc(CLIENT_ID) + "&client_secret=" + enc(CLIENT_SECRET) + "&refresh_token=" + enc(rt) + "&grant_type=refresh_token";
        JSONObject o = new JSONObject(postForm("https://oauth2.googleapis.com/token", body));
        String at = o.getString("access_token");
        cachedToken = at;
        cachedExpiry = System.currentTimeMillis() + o.optLong("expires_in", 3600) * 1000L;
        return at;
    }

    private void resolveStored(PluginCall call, String token) {
        android.content.SharedPreferences p = prefs();
        JSObject ret = new JSObject();
        ret.put("token", token);
        ret.put("email", p.getString("email", ""));
        ret.put("photo", p.getString("photo", ""));
        ret.put("name", p.getString("name", ""));
        call.resolve(ret);
    }

    private void mark(String stage, String err) {
        try {
            prefs().edit().putString("stage", stage).putString("err", err == null ? "" : err).apply();
        } catch (Throwable t) {
            // ignore
        }
    }

    @PluginMethod
    public void status(PluginCall call) {
        android.content.SharedPreferences p = prefs();
        JSObject ret = new JSObject();
        boolean on = p.getString("rt", "").length() > 0;
        ret.put("signedIn", on ? "1" : "0");
        ret.put("email", p.getString("email", ""));
        ret.put("photo", p.getString("photo", ""));
        ret.put("name", p.getString("name", ""));
        String stage = p.getString("stage", "");
        ret.put("stage", stage);
        ret.put("err", p.getString("err", ""));
        if (!on && stage.length() > 0 && !stage.equals("started")) p.edit().putString("stage", "").apply();
        call.resolve(ret);
    }

    private static String randomUrlSafe(int bytes) {
        byte[] b = new byte[bytes];
        new java.security.SecureRandom().nextBytes(b);
        return android.util.Base64.encodeToString(b, android.util.Base64.URL_SAFE | android.util.Base64.NO_PADDING | android.util.Base64.NO_WRAP);
    }

    private void reply(java.net.Socket s, int status, String html) {
        try {
            byte[] body = html.getBytes("UTF-8");
            String head = "HTTP/1.1 " + status + (status == 200 ? " OK" : " Not Found") + "\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: " + body.length + "\r\nConnection: close\r\n\r\n";
            OutputStream os = s.getOutputStream();
            os.write(head.getBytes("UTF-8"));
            os.write(body);
            os.flush();
        } catch (Throwable t) {
            // ignore
        }
    }

    private String pageHtml(String title, String msg, boolean button) {
        String pkg = getContext().getPackageName();
        String link = button ? "<p><a href=\"intent:#Intent;action=android.intent.action.MAIN;category=android.intent.category.LAUNCHER;package=" + pkg + ";end\" style=\"display:inline-block;padding:14px 28px;border-radius:999px;background:#4f46e5;color:#fff;text-decoration:none;font-size:18px\">Open Watch Drawer</a></p>" : "";
        return "<!doctype html><html><head><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Watch Drawer</title></head><body style=\"font-family:sans-serif;background:#0b0b10;color:#eee;text-align:center;padding:64px 24px\"><h2>" + title + "</h2><p style=\"font-size:17px;color:#bbb\">" + msg + "</p>" + link + "</body></html>";
    }

    private void handleConn(java.net.Socket s, String state, java.util.concurrent.LinkedBlockingQueue<String[]> results) {
        try {
            s.setSoTimeout(10000);
            java.io.BufferedReader br = new java.io.BufferedReader(new java.io.InputStreamReader(s.getInputStream(), "UTF-8"));
            String line = br.readLine();
            if (line == null || !line.startsWith("GET ")) {
                reply(s, 404, "");
                return;
            }
            int q = line.indexOf('?');
            int sp = line.lastIndexOf(" HTTP");
            if (q < 0 || sp < q) {
                reply(s, 404, "");
                return;
            }
            String query = line.substring(q + 1, sp);
            String gotCode = null;
            String gotErr = null;
            String gotState = null;
            for (String part : query.split("&")) {
                int eq = part.indexOf('=');
                if (eq < 0) continue;
                String k = part.substring(0, eq);
                String v = java.net.URLDecoder.decode(part.substring(eq + 1), "UTF-8");
                if (k.equals("code")) gotCode = v;
                else if (k.equals("error")) gotErr = v;
                else if (k.equals("state")) gotState = v;
            }
            if (gotState == null || !gotState.equals(state)) {
                reply(s, 404, "");
                return;
            }
            if (gotCode != null) {
                reply(s, 200, pageHtml("Signed in", "Tap the button to go back to Watch Drawer.", true));
                results.offer(new String[] { gotCode, null });
            } else if (gotErr != null) {
                reply(s, 200, pageHtml("Sign-in cancelled", "You can go back to Watch Drawer.", true));
                results.offer(new String[] { null, gotErr });
            } else {
                reply(s, 404, "");
            }
        } catch (Throwable t) {
            // an idle or broken connection must never stop the sign-in
        } finally {
            try {
                s.close();
            } catch (Throwable t) {
                // ignore
            }
        }
    }

    private void interactive(PluginCall call) throws Exception {
        if (busy) {
            call.reject("Google sign-in is already open");
            return;
        }
        busy = true;
        mark("started", "");
        java.net.ServerSocket ss = null;
        try {
            ss = new java.net.ServerSocket(0, 5, java.net.InetAddress.getByName("127.0.0.1"));
            ss.setSoTimeout(300000);
            String redirect = "http://127.0.0.1:" + ss.getLocalPort();
            String verifier = randomUrlSafe(48);
            byte[] h = java.security.MessageDigest.getInstance("SHA-256").digest(verifier.getBytes("US-ASCII"));
            String challenge = android.util.Base64.encodeToString(h, android.util.Base64.URL_SAFE | android.util.Base64.NO_PADDING | android.util.Base64.NO_WRAP);
            String state = randomUrlSafe(16);
            String url = "https://accounts.google.com/o/oauth2/v2/auth?client_id=" + enc(CLIENT_ID)
                + "&redirect_uri=" + enc(redirect)
                + "&response_type=code&scope=" + enc("openid email profile " + SCOPE)
                + "&code_challenge=" + challenge + "&code_challenge_method=S256"
                + "&state=" + state + "&access_type=offline&prompt=" + enc("consent select_account");
            final android.content.Intent view = new android.content.Intent(android.content.Intent.ACTION_VIEW, android.net.Uri.parse(url));
            view.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK);
            getActivity().runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    try {
                        getActivity().startActivity(view);
                    } catch (Throwable t) {
                        // reported below by the timeout
                    }
                }
            });
            final String fstate = state;
            final java.net.ServerSocket fss = ss;
            final java.util.concurrent.LinkedBlockingQueue<String[]> results = new java.util.concurrent.LinkedBlockingQueue<String[]>();
            Thread acc = new Thread(new Runnable() {
                @Override
                public void run() {
                    while (!fss.isClosed()) {
                        try {
                            final java.net.Socket sock = fss.accept();
                            new Thread(new Runnable() {
                                @Override
                                public void run() {
                                    handleConn(sock, fstate, results);
                                }
                            }).start();
                        } catch (Throwable t) {
                            break;
                        }
                    }
                }
            });
            acc.setDaemon(true);
            acc.start();
            String[] res = results.poll(300, java.util.concurrent.TimeUnit.SECONDS);
            if (res == null) {
                mark("failed", "timed out waiting for Google");
                call.reject("Cancelled (timed out)");
                return;
            }
            String code = res[0];
            String err = res[1];
            mark("got-code", "");
            if (code == null) {
                mark("failed", "google said: " + err);
                call.reject("Cancelled (" + err + ")");
                return;
            }
            String body = "client_id=" + enc(CLIENT_ID) + "&client_secret=" + enc(CLIENT_SECRET) + "&code=" + enc(code)
                + "&code_verifier=" + enc(verifier) + "&redirect_uri=" + enc(redirect) + "&grant_type=authorization_code";
            JSONObject tok = new JSONObject(postForm("https://oauth2.googleapis.com/token", body));
            String at = tok.getString("access_token");
            String rt = tok.optString("refresh_token", "");
            mark("exchanged", "refresh token " + (rt.length() > 0 ? "yes" : "NO") + (CLIENT_SECRET.length() == 0 ? " (secret empty)" : ""));
            String email = "";
            String photo = "";
            String name = "";
            JSONObject u = getJson("https://www.googleapis.com/oauth2/v3/userinfo", at);
            if (u != null) {
                email = u.optString("email", "");
                photo = u.optString("picture", "");
                name = u.optString("name", "");
            }
            android.content.SharedPreferences.Editor ed = prefs().edit();
            if (rt.length() > 0) ed.putString("rt", rt);
            ed.putString("email", email).putString("photo", photo).putString("name", name).apply();
            mark("saved", "");
            cachedToken = at;
            cachedExpiry = System.currentTimeMillis() + tok.optLong("expires_in", 3600) * 1000L;
            JSObject ret = new JSObject();
            ret.put("token", at);
            ret.put("email", email);
            ret.put("photo", photo);
            ret.put("name", name);
            call.resolve(ret);
            getActivity().runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    try {
                        android.content.Intent back = new android.content.Intent(getContext(), getActivity().getClass());
                        back.addFlags(android.content.Intent.FLAG_ACTIVITY_REORDER_TO_FRONT | android.content.Intent.FLAG_ACTIVITY_SINGLE_TOP);
                        getActivity().startActivity(back);
                    } catch (Throwable t) {
                        // the page has an Open button
                    }
                }
            });
        } catch (java.net.SocketTimeoutException e) {
            mark("failed", "timed out");
            call.reject("Cancelled (timed out)");
        } catch (Throwable t) {
            mark("failed", String.valueOf(t.getMessage()));
            call.reject("Google sign-in failed: " + t.getMessage());
        } finally {
            busy = false;
            try {
                if (ss != null) ss.close();
            } catch (Throwable t) {
                // ignore
            }
        }
    }

    @PluginMethod
    public void authorize(final PluginCall call) {
        final boolean silent = Boolean.TRUE.equals(call.getBoolean("silent", false));
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    String rt = prefs().getString("rt", "");
                    if (rt.length() > 0) {
                        if (cachedToken != null && System.currentTimeMillis() < cachedExpiry - 60000) {
                            resolveStored(call, cachedToken);
                            return;
                        }
                        try {
                            resolveStored(call, refreshAccess(rt));
                            return;
                        } catch (IOException e) {
                            String m = String.valueOf(e.getMessage());
                            if (m.contains("invalid_grant")) {
                                prefs().edit().remove("rt").apply();
                                cachedToken = null;
                            } else {
                                call.reject("Could not reach Google: " + m);
                                return;
                            }
                        }
                    }
                    if (silent) {
                        call.reject("needs-consent");
                        return;
                    }
                    interactive(call);
                } catch (Throwable t) {
                    call.reject("Google sign-in failed: " + t.getMessage());
                }
            }
        }).start();
    }

    @PluginMethod
    public void signOut(final PluginCall call) {
        final String rt = prefs().getString("rt", "");
        prefs().edit().clear().apply();
        cachedToken = null;
        cachedExpiry = 0;
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    if (rt.length() > 0) postForm("https://oauth2.googleapis.com/revoke", "token=" + enc(rt));
                } catch (Throwable t) {
                    // best effort
                }
            }
        }).start();
        call.resolve();
    }

    private static String readAll(InputStream in) throws IOException {
        ByteArrayOutputStream bo = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        while ((n = in.read(buf)) > 0) bo.write(buf, 0, n);
        in.close();
        return bo.toString("UTF-8");
    }

    private HttpURLConnection open(String url, String method, String token) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(20000);
        c.setReadTimeout(120000);
        c.setRequestMethod(method);
        c.setRequestProperty("Authorization", "Bearer " + token);
        return c;
    }

    private String errText(HttpURLConnection c, int code) {
        String body = "";
        try {
            InputStream es = c.getErrorStream();
            if (es != null) body = readAll(es);
        } catch (Exception e) {
            // ignore
        }
        if (body.length() > 220) body = body.substring(0, 220);
        return "Drive error " + code + (body.length() > 0 ? ": " + body : "");
    }

    private JSONObject findFile(String token, String name) throws Exception {
        String q = URLEncoder.encode("name='" + name + "' and trashed=false", "UTF-8");
        String url = "https://www.googleapis.com/drive/v3/files?spaces=appDataFolder&pageSize=1&orderBy=modifiedTime%20desc&fields="
            + URLEncoder.encode("files(id,name,modifiedTime,size)", "UTF-8") + "&q=" + q;
        HttpURLConnection c = open(url, "GET", token);
        int code = c.getResponseCode();
        if (code != 200) throw new IOException(errText(c, code));
        JSONObject o = new JSONObject(readAll(c.getInputStream()));
        JSONArray a = o.optJSONArray("files");
        return (a != null && a.length() > 0) ? a.getJSONObject(0) : null;
    }

    @PluginMethod
    public void info(final PluginCall call) {
        final String token = call.getString("token");
        final String name = call.getString("name");
        if (token == null || name == null) {
            call.reject("Missing details");
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    JSONObject f = findFile(token, name);
                    JSObject ret = new JSObject();
                    ret.put("exists", f != null);
                    if (f != null) {
                        ret.put("modifiedTime", f.optString("modifiedTime", ""));
                        ret.put("size", f.optLong("size", 0));
                    }
                    call.resolve(ret);
                } catch (Throwable t) {
                    call.reject("Could not check Google Drive: " + t.getMessage());
                }
            }
        }).start();
    }

    @PluginMethod
    public void upload(final PluginCall call) {
        final String token = call.getString("token");
        final String path = call.getString("path");
        final String name = call.getString("name");
        if (token == null || path == null || name == null) {
            call.reject("Missing details");
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    File f = new File(path);
                    if (!f.exists()) {
                        call.reject("Backup file not found");
                        return;
                    }
                    long len = f.length();
                    JSONObject existing = findFile(token, name);
                    JSONObject meta = new JSONObject();
                    meta.put("name", name);
                    HttpURLConnection c;
                    if (existing == null) {
                        c = open("https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable", "POST", token);
                        meta.put("parents", new JSONArray().put("appDataFolder"));
                    } else {
                        c = open("https://www.googleapis.com/upload/drive/v3/files/" + existing.getString("id") + "?uploadType=resumable", "POST", token);
                        c.setRequestProperty("X-HTTP-Method-Override", "PATCH");
                    }
                    c.setDoOutput(true);
                    c.setRequestProperty("Content-Type", "application/json; charset=UTF-8");
                    c.setRequestProperty("X-Upload-Content-Type", "application/zip");
                    c.setRequestProperty("X-Upload-Content-Length", String.valueOf(len));
                    byte[] mb = meta.toString().getBytes("UTF-8");
                    c.setFixedLengthStreamingMode(mb.length);
                    OutputStream mo = c.getOutputStream();
                    mo.write(mb);
                    mo.close();
                    int code = c.getResponseCode();
                    if (code != 200) {
                        call.reject(errText(c, code));
                        return;
                    }
                    String loc = c.getHeaderField("Location");
                    if (loc == null) {
                        call.reject("Google Drive did not return an upload address");
                        return;
                    }
                    HttpURLConnection u = (HttpURLConnection) new URL(loc).openConnection();
                    u.setConnectTimeout(20000);
                    u.setReadTimeout(300000);
                    u.setRequestMethod("PUT");
                    u.setDoOutput(true);
                    u.setRequestProperty("Content-Type", "application/zip");
                    u.setFixedLengthStreamingMode(len);
                    InputStream in = new FileInputStream(f);
                    OutputStream os = u.getOutputStream();
                    byte[] buf = new byte[65536];
                    int n;
                    while ((n = in.read(buf)) > 0) os.write(buf, 0, n);
                    in.close();
                    os.close();
                    int uc = u.getResponseCode();
                    if (uc != 200 && uc != 201) {
                        call.reject(errText(u, uc));
                        return;
                    }
                    JSObject ret = new JSObject();
                    ret.put("size", len);
                    call.resolve(ret);
                } catch (Throwable t) {
                    call.reject("Upload failed: " + t.getMessage());
                }
            }
        }).start();
    }

    @PluginMethod
    public void download(final PluginCall call) {
        final String token = call.getString("token");
        final String name = call.getString("name");
        final String dest = call.getString("dest");
        if (token == null || name == null || dest == null) {
            call.reject("Missing details");
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    JSONObject f = findFile(token, name);
                    if (f == null) {
                        call.reject("No backup found in Google Drive");
                        return;
                    }
                    HttpURLConnection c = open("https://www.googleapis.com/drive/v3/files/" + f.getString("id") + "?alt=media", "GET", token);
                    c.setReadTimeout(300000);
                    int code = c.getResponseCode();
                    if (code != 200) {
                        call.reject(errText(c, code));
                        return;
                    }
                    File out = new File(getContext().getCacheDir(), dest);
                    InputStream in = c.getInputStream();
                    FileOutputStream fo = new FileOutputStream(out);
                    byte[] buf = new byte[65536];
                    int n;
                    long total = 0;
                    while ((n = in.read(buf)) > 0) {
                        fo.write(buf, 0, n);
                        total += n;
                    }
                    fo.close();
                    in.close();
                    JSObject ret = new JSObject();
                    ret.put("path", out.getAbsolutePath());
                    ret.put("size", total);
                    call.resolve(ret);
                } catch (Throwable t) {
                    call.reject("Download failed: " + t.getMessage());
                }
            }
        }).start();
    }
}
'''

MAIN = '''package __PKG__;

import android.os.Bundle;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(BackupFilePlugin.class);
        registerPlugin(AppUpdatePlugin.class);
        registerPlugin(HapticPlugin.class);
        registerPlugin(VaultDbPlugin.class);
        registerPlugin(DriveBackupPlugin.class);
        super.onCreate(savedInstanceState);
    }
}
'''

for name, src in (('BackupFilePlugin', BACKUP), ('AppUpdatePlugin', UPDATE), ('HapticPlugin', HAPTIC), ('VaultDbPlugin', VAULT), ('DriveBackupPlugin', DRIVE), ('MainActivity', MAIN)):
    open(jdir + '/' + name + '.java', 'w').write(src.replace('__PKG__', app_id).replace('__DRIVE_CLIENT_ID__', DRIVE_CLIENT_ID).replace('__DRIVE_CLIENT_SECRET__', DRIVE_CLIENT_SECRET))
print('Added native plugins in', jdir)
