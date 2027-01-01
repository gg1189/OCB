#!/usr/bin/env python3
"""Overlay VSOCB on a fresh Shizuku-Next checkout (tested source: v14.0.48-next).

Run only on a fresh disposable checkout; the upstream source stays attributable.
"""
import pathlib
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET

if len(sys.argv) != 2:
    sys.exit("Usage: prepare-integrated.py <fresh Shizuku-Next checkout>")

def patch_once(source, old, new, description):
    if source.count(old) != 1:
        raise RuntimeError(f"Incompatible source: expected exactly one {description}")
    return source.replace(old, new, 1)

def patch_pattern_once(source, pattern, new, description):
    source, count = re.subn(pattern, lambda _: new, source, flags=re.MULTILINE)
    if count != 1:
        raise RuntimeError(f"Incompatible source: expected exactly one {description}")
    return source

upstream = pathlib.Path(sys.argv[1]).resolve()
app = pathlib.Path(__file__).resolve().parents[1] / 'app/src/main'
manager = upstream / 'manager'
android = 'http://schemas.android.com/apk/res/android'
tools = 'http://schemas.android.com/tools'
ET.register_namespace('android', android)
ET.register_namespace('tools', tools)
attr = lambda name: '{' + android + '}' + name

# Check before copying OCB files. A regular Shizuku checkout, a missing API
# submodule or a previously overlaid manager must not be patched silently.
provider = upstream / 'api/provider/src/main/java/rikka/shizuku/ShizukuProvider.java'
pairing_service = manager / 'src/main/java/moe/shizuku/manager/adb/AdbPairingService.kt'
for required in (upstream / 'build.gradle', manager / 'build.gradle', provider,
                 pairing_service, manager / 'proguard-rules.pro',
                 manager / 'src/main/AndroidManifest.xml'):
    if not required.is_file():
        sys.exit(f"Missing {required}. Clone rushiranpise/Shizuku-Next with --recurse-submodules.")
if 'applicationId = "moe.shizuku.privileged.api"' not in (manager / 'build.gradle').read_text(encoding='utf-8'):
    sys.exit("Expected a fresh compatible Shizuku-Next manager checkout.")
if 'ShizukuSettings.setAdbPaired(true)' not in pairing_service.read_text(encoding='utf-8'):
    sys.exit("Expected upstream pairing auto-start (use the pinned v14.0.48-next checkout).")


for folder in ('java', 'aidl', 'assets', 'jniLibs'):
    src = app / folder
    if src.exists():
        shutil.copytree(src, manager / 'src/main' / folder, dirs_exist_ok=True)

# Copy VSOCB's icon resources into manager so APK shows VSOCB identity
vsocb_res = app / 'res'
manager_res = manager / 'src/main/res'
for mipmap_dir in sorted(vsocb_res.glob('mipmap-*')):
    shutil.copytree(mipmap_dir, manager_res / mipmap_dir.name, dirs_exist_ok=True)
ic_fg = vsocb_res / 'drawable/ic_launcher_foreground.xml'
if ic_fg.exists():
    (manager_res / 'drawable').mkdir(parents=True, exist_ok=True)
    shutil.copy2(ic_fg, manager_res / 'drawable/ic_launcher_foreground.xml')
# Copy all other VSOCB drawables (icons, etc.) into the manager
(manager_res / 'drawable').mkdir(parents=True, exist_ok=True)
for f in sorted((vsocb_res / 'drawable').glob('*.xml')):
    if f.name == 'ic_launcher_foreground.xml':
        continue
    shutil.copy2(f, manager_res / 'drawable' / f.name)
# Merge ic_launcher_background color so the adaptive icon has a background
for colors_xml in (vsocb_res / 'values/colors.xml', vsocb_res / 'values-night/colors.xml'):
    if colors_xml.exists():
        dest = manager_res / colors_xml.parent.name / 'vsocb_colors.xml'
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(colors_xml, dest)

# Keep the manager namespace (and its generated R/BuildConfig), but give the
# combined APK VSOCB's identity. Server/starter derive this ID from :manager.
gradle = manager / 'build.gradle'
source = gradle.read_text(encoding='utf-8')
source = patch_once(source, 'applicationId = "moe.shizuku.privileged.api"',
                    'applicationId = "com.bhlnk.ocb"\n        minSdk = 30', 'manager applicationId')
# Store .so uncompressed for 16 KB page-alignment (Android 15+)
source = patch_once(source, '            useLegacyPackaging = true',
                    '            useLegacyPackaging = false', 'native packaging option')
# Only build for arm64-v8a — skips emulator ABIs, cuts lib/ size and cmake build time
source = patch_once(source,
    '        externalNativeBuild {\n            cmake {\n                arguments = ["-DANDROID_STL=none"]\n            }\n        }',
    '        externalNativeBuild {\n            cmake {\n                arguments = ["-DANDROID_STL=none"]\n            }\n        }\n        ndk {\n            abiFilters "arm64-v8a"\n        }', 'defaultConfig native build block')
# Enable R8 shrinking on debug too — Compose deps shrink from ~86 MB to ~15 MB
source = patch_once(source,
    '        debug {\n            signingConfig = signingConfigs.sign\n        }',
    '        debug {\n            signingConfig = signingConfigs.sign\n            minifyEnabled = true\n            shrinkResources = true\n            proguardFiles = ["proguard-rules.pro"]\n        }', 'debug build type')
gradle.write_text(source, encoding='utf-8')

# Release signing: set OCB_SIGN=1 and provide signing.properties.
# Debug builds use the default debug keystore.
sign_release = os.environ.get('OCB_SIGN') == '1'
with gradle.open('a', encoding='utf-8') as out:
    if not sign_release:
        out.write('\nandroid.buildTypes.release.signingConfig = null\n')
    if os.environ.get('VSOCB_VERSION_CODE'):
        code = 3000 + int(os.environ['VSOCB_VERSION_CODE'])
        out.write(f'android.defaultConfig.versionCode = {code}\n')
        out.write('android.defaultConfig.versionName = "3.1"\n')
with (manager / 'proguard-rules.pro').open('a', encoding='utf-8') as out:
    out.write('\n-keep class com.bhlnk.ocb.UserService { *; }\n')

# Use OCB's identity independently of upstream's version (no hard-coded Next number).
root_gradle = upstream / 'build.gradle'
source = root_gradle.read_text(encoding='utf-8')
source = patch_pattern_once(source, r'^def baseVersionName\s*=\s*"[^"\n]+"\s*$',
                            'def baseVersionName = "3.1"', 'upstream base version')
source = patch_pattern_once(source, r'^    versionName\s*=\s*[^\n]+$',
                            '    versionName = "${baseVersionName}"', 'root versionName')
source = patch_pattern_once(source, r'^    versionCode\s*=\s*gitCommitCount\s*$',
                            '    versionCode = 3001', 'root versionCode')
root_gradle.write_text(source, encoding='utf-8')

manifest = manager / 'src/main/AndroidManifest.xml'
tree = ET.parse(manifest)
application = tree.getroot().find('application')
application.set(attr('label'), 'VSOCB')
application.set(attr('icon'), '@mipmap/ic_launcher')
application.set(attr('roundIcon'), '@mipmap/ic_launcher')
application.set(attr('allowBackup'), 'false')
application.attrib.pop(attr('extractNativeLibs'), None)  # AGP controls this via useLegacyPackaging
# Remove TV banner (references Shizuku's drawable)
if attr('banner') in application.attrib:
    del application.attrib[attr('banner')]
for activity in application.findall('activity'):
    for intent in list(activity.findall('intent-filter')):
        if any(c.get(attr('name')) in ('android.intent.category.LAUNCHER',
                'android.intent.category.LEANBACK_LAUNCHER') for c in intent.findall('category')):
            activity.remove(intent)
activity = ET.SubElement(application, 'activity', {
    attr('name'): 'com.bhlnk.ocb.MainActivity', attr('exported'): 'true',
    attr('configChanges'): 'orientation|screenSize|screenLayout',
    attr('theme'): '@android:style/Theme.DeviceDefault.NoActionBar'})
intent = ET.SubElement(activity, 'intent-filter')
ET.SubElement(intent, 'action', {attr('name'): 'android.intent.action.MAIN'})
ET.SubElement(intent, 'category', {attr('name'): 'android.intent.category.LAUNCHER'})
tree.write(manifest, encoding='utf-8', xml_declaration=True)

# Provider discovery must target the embedded manager, not an external APK.
source = provider.read_text(encoding='utf-8')
provider.write_text(patch_once(source, 'MANAGER_APPLICATION_ID = "moe.shizuku.privileged.api"',
                               'MANAGER_APPLICATION_ID = "com.bhlnk.ocb"', 'provider manager identity'), encoding='utf-8')

# Both screens share the manager Application and its provider/binder lifecycle.
activity_file = manager / 'src/main/java/com/bhlnk/ocb/MainActivity.java'
source = activity_file.read_text(encoding='utf-8')
# This process IS the manager. Server authorization checks its UID; the client
# permission dialog is for other apps and must not be requested from itself.
source = patch_once(source, 'return Shizuku.checkSelfPermission();',
                    'return Shizuku.pingBinder() ? PackageManager.PERMISSION_GRANTED : -1;',
                    'OCB integrated transport permission check')
# Nút "Bắt đầu" riêng không còn cần thiết:
# khi Exploit được nhấn mà Shizuku chưa chạy, onShizukuNotConnected() sẽ mở pairing.
shizuku_not_connected_anchor = '    /** Shizuku chưa chạy khi cần transport. Integrated build override để mở pairing tutorial. */\n    private void onShizukuNotConnected() {\n        showShizuku();\n    }'
source = patch_once(source, shizuku_not_connected_anchor,
'''    /** Integrated: open AdbPairingTutorialActivity, or show setup guide if wireless debugging is off. */
    private void onShizukuNotConnected() {
        if (isWirelessDebuggingEnabled()) {
            startActivity(new Intent().setClassName(getPackageName(),
                    "moe.shizuku.manager.adb.AdbPairingTutorialActivity"));
        } else {
            new AlertDialog.Builder(MainActivity.this)
                    .setTitle("Enable Wireless Debugging")
                    .setMessage("1. Settings → About device → tap Build number 7 times to unlock Developer options.\\n2. Settings → Developer options → enable Wireless debugging.\\n3. Return to VSOCB and tap Shizuku — enter the pairing code from the notification.\\n\\nMenu names may vary by device.")
                    .setNegativeButton("Close", null)
                    .setPositiveButton("Open Settings", (dialog, which) -> {
                        try {
                            startActivity(new Intent("android.settings.APPLICATION_DEVELOPMENT_SETTINGS"));
                        } catch (Throwable ignored) {
                            startActivity(new Intent(android.provider.Settings.ACTION_SETTINGS));
                        }
                    }).show();
        }
    }''', 'OCB pairing entry point')

marker = '    private boolean transportReady() {'
source = patch_once(source, marker, '''    private boolean isWirelessDebuggingEnabled() {
        try {
            return android.provider.Settings.Global.getInt(getContentResolver(), "adb_wifi_enabled", 0) == 1;
        } catch (Throwable ignored) {
            return false;
        }
    }

''' + marker, 'OCB transportReady method')
source = patch_once(source, 'Shizuku.unbindUserService(serviceArgs(), connection, true)',
                    'Shizuku.unbindUserService(serviceArgs(), connection, false)', 'OCB integrated unbind')
activity_file.write_text(source, encoding='utf-8')

# Since v14.0.48-next upstream already starts Shizuku on successful pairing.
# Preserve that lifecycle and notification logic; only return notification taps
# to OCB instead of the upstream manager screen.
source = pairing_service.read_text(encoding='utf-8')
if source.count('ShizukuReceiverStarter.start(') != 1:
    raise RuntimeError("Unexpected upstream pairing start flow; review compatibility")
source = patch_once(source, 'import moe.shizuku.manager.MainActivity\n',
                    'import com.bhlnk.ocb.MainActivity\n', 'pairing notification activity')
pairing_service.write_text(source, encoding='utf-8')
print('Prepared integrated VSOCB manager (upstream pairing lifecycle preserved)')
