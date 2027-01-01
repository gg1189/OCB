# OCB — OTA Control Bridge（OTA 控制橋接器）

[English](README.md) | **繁體中文**

OCB 是一個 Android 應用程式，供相容的 OPPO／Realme A/B 分區裝置安裝 OTA 更新。專案提供獨立 APK 及整合 Shizuku-Next 的 APK 兩種建置方式。裝置相容性取決於型號、系統版本及更新套件；安裝前請備份資料。

> **注意：** OCB 現有 OTA 流程會使用特權作業。本文件不代表所有 Locked Bootloader 裝置、韌體版本或分區配置均受支援。刷入不相容韌體可能導致資料遺失或裝置無法開機。

---

## 功能概覽

- 讀取 A/B OTA ZIP 套件，透過 Android Update Engine 安裝。
- 透過 Shizuku UserService 進行服務通訊，顯示安裝狀態及進度。
- 支援取消 OTA、重新連接進行中的更新及完成後重新啟動。
- 提供 OTA 憑證設定（Stock／Custom）。
- 提供 Manifest Image 套件完整性驗證。
- 可建置內嵌 Shizuku-Next 服務的 Integrated APK，無須另外安裝 Shizuku App。

### OTA 安裝流程

1. 選擇相容的 OTA ZIP。
2. 讀取 `payload_properties.txt` 中的 `FILE_HASH`、`FILE_SIZE`、`METADATA_HASH` 及 `METADATA_SIZE`。
3. 現有 OCB 安裝流程透過 Shizuku UserService 將檔案描述符交給 `IUpdateEngineStable.applyPayloadFd()`。
4. 透過 `onStatusUpdate` 及 `onPayloadApplicationComplete` 接收進度與安裝結果。
5. 安裝成功後提示重新啟動，讓 Update Engine 完成 A/B 更新。

現有程式的底層實作與服務介面請參閱 [英文 README](README.md#how-it-works) 及原始碼。

### OTA 憑證設定

| 模式 | 說明 |
|---|---|
| Stock（預設） | 使用裝置原有的 OTA 憑證 |
| Custom | 使用者提供的自訂憑證 ZIP 設定 |

應使用來源可信、與裝置相容且具有適用簽章的韌體。

---

## 環境要求

### 獨立版本（Standalone）

| 項目 | 要求 |
|---|---|
| Android SDK | API 36 |
| Build Tools | 37.0.0 |
| Java | 11 或以上（視 SDK 工具要求而定） |
| Shizuku | 裝置上已執行 13 或以上版本 |
| 目標裝置 | 相容的 OPPO／Realme A/B 裝置（原文件列出 Android 11–15；其他版本需另外驗證） |

### 整合版本（Integrated）

| 項目 | 要求 |
|---|---|
| Shizuku-Next | [v14.0.48-next](https://github.com/rushiranpise/Shizuku-Next/releases/tag/v14.0.48-next) |
| JDK | 21 |
| Android SDK | API 36 |
| Build Tools | 37.0.0 |
| NDK | 29.0.14206865 |
| CMake | 3.31.0 或以上 |
| Gradle Wrapper | 8.14（上游提供） |
| 其他 | Git、Python 3 |

---

## 專案結構

```text
OCB/
├── app/
│   └── src/main/
│       ├── java/com/bhlnk/ocb/
│       │   ├── MainActivity.java          # UI、OTA 流程
│       │   ├── UserService.java           # Shizuku 使用者服務
│       │   ├── ImagePackageVerifier.java  # 映像套件完整性驗證
│       │   └── AdbBridge.java             # ADB 備用通訊
│       ├── aidl/com/bhlnk/ocb/
│       │   ├── IUserService.aidl          # 服務介面
│       │   └── IUpdateCallback.aidl       # 更新進度回呼
│       ├── assets/                       # APK 資源
│       ├── res/                          # 圖示等資源
│       └── AndroidManifest.xml
├── Shizuku-API/                          # Shizuku API
└── scripts/
    ├── build.sh                          # 獨立建置腳本
    └── prepare-integrated.py             # 整合版本 Overlay 腳本
```

---

## Image 韌體包（目前僅支援驗證）

Local Update 頁面的 **Images** 按鈕支援 ZIP 或包含以下結構的資料夾：

```text
firmware/
├── manifest.json
└── images/
    ├── system.img
    ├── vendor.img
    ├── boot.img
    └── ...
```

支援的驗證：

- Schema Version 2 的 Manifest。
- 必要分區清單、映像路徑及重複項目。
- 檔案大小、SHA-256 雜湊及宣告的 Logical Partition 群組容量。
- 串流驗證，不需將整個韌體包解壓到儲存空間。

原有 **ROM** 按鈕與 OTA ZIP 安裝流程保持不變。

> **目前 Image 模式不會寫入任何分區、不會切換 Slot，也不會安裝 IMG。** 雜湊一致僅代表檔案與提供的 Manifest 相符，並不證明韌體來源、實際裝置相容性或可安全開機。實際 IMG 刷寫仍需適用的裝置更新後端及測試。

---

## 下載原始碼

```bash
git clone --recurse-submodules https://github.com/gg1189/OCB.git
cd OCB
```

如 Clone 時未取得 Git Submodule：

```bash
git submodule update --init --recursive
```

---

## 獨立 APK 建置（無需 Gradle）

先安裝 Android SDK Command-line Tools，再安裝所需平台與 Build Tools：

```bash
sdkmanager "platforms;android-36" "build-tools;37.0.0"
java -version
bash scripts/build.sh
```

預設輸出：

`build/VSOCB-3.2.apk`

建置腳本依序使用 `aapt2 → javac → d8 → zipalign → apksigner`，預設透過 Android Debug Keystore 簽署 APK，若沒有 Keystore 則會建立。

### 自訂 APK 簽署

```bash
KEYSTORE=/path/to/release.jks \
STORE_PASS=changeme \
KEY_ALIAS=mykey \
KEY_PASS=changeme \
bash scripts/build.sh
```

上述密碼為示例；請勿將自己的簽署密碼提交到 Git。

### 自訂 APK 版本

```bash
VERSION_CODE=100 VERSION_NAME=1.0 bash scripts/build.sh
```

### 安裝 APK

```bash
adb install -r build/VSOCB-3.2.apk
```

---

## Integrated Build（Shizuku-Next 整合版）

此版本將 OCB 與 Shizuku-Next Server 整合為一個 APK，不必另外安裝 Shizuku。

目前固定使用 **v14.0.48-next**（Commit `27e261b58e019659eda02f48ce89ac27d2b3e67e`）。請使用 `rushiranpise/Shizuku-Next` 倉庫，而不是原版 `RikkaApps/Shizuku`。

在 OCB 專案目錄執行：

```bash
# 下載固定版本及其 API Submodule
git clone --recurse-submodules --branch v14.0.48-next \
  https://github.com/rushiranpise/Shizuku-Next.git .integrated-cache/shizuku-next

# 在全新上游 Checkout 套用 OCB
python3 scripts/prepare-integrated.py .integrated-cache/shizuku-next

# 編譯整合版本 Debug APK
cd .integrated-cache/shizuku-next
./gradlew :manager:assembleDebug
```

APK 輸出目錄：

`manager/build/outputs/apk/debug/`

在 Windows PowerShell 中可使用 `python` 及 `gradlew.bat :manager:assembleDebug`；Clone 指令請寫成一行，或使用 PowerShell 的續行語法。

### 整合版本特點

- 保留 VSOCB 的 Application ID、版本資訊及 arm64-v8a 目標架構。
- 保留 Shizuku-Next 最新原生配對成功後的自動啟動流程，避免重複啟動。
- 配對通知返回 OCB 介面。
- 原有 OTA 與 Images 驗證模式共用同一個 APK。
- Overlay 遇到不相容原始碼或已套用 Patch 的 Checkout 時會報錯。重新建置前請準備全新的上游工作目錄。

**測試狀態：** 已在 v14.0.48-next 原始碼測試 Overlay 並確認兩個功能入口均保留；完整 Android APK 編譯及真機配對仍需驗證。

---

## 權限及注意事項

| 權限 | 用途 |
|---|---|
| `moe.shizuku.manager.permission.API_V23` | Shizuku UserService 通訊 |
| `INTERNET` | 原獨立版本宣告，未直接使用 |
| `REBOOT` | 裝置重新啟動相關功能 |

- 取消 OTA 時，現有流程會取消更新並重設狀態至 IDLE。
- 重新開啟 OCB 時，現有流程可嘗試重新連接進行中的 OTA 並恢復進度。
- 特權工作階段相關狀態可能需重新啟動裝置才能清理。
- 請先確認韌體來源、型號和版本，不要將 IMG 驗證成功視為刷機成功。

---

[返回英文 README](README.md)
